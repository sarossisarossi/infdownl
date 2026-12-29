# Guía de uso — precios SAFP y retornos (actualizado 2026-11-27)

Web en `http://localhost:5173` (arrancar con `./start.sh`). Pestañas nuevas:

| Pestaña | Para qué |
|---|---|
| **Price + CA** | Precio diario SAFP crudo, ajustado (splits, liberadas, divisiones) y ajustado + dividendos (retorno total). Columnas Factor, Origen (qué nemo aportó el día en series empalmadas) y Corrección. Abajo, la tabla de ajustes con estado "aplicado / no aplicado: motivo". |
| **Renombres** | Candidatos a cambio de nombre detectados y alias registrados (botón Anular). Un alias une la serie vieja con la nueva. |
| **Términos** | Fecha de término de acciones que dejaron de transarse (precio congelado). Los meses posteriores no cuentan en retornos. |
| **Fuentes de precio** | Cómo se elige el precio en cada fuente; meses en que EODHD y boletín dan factores distintos (px inicial y final de cada uno); vista por papel con las dos series y los días que difieren, con su explicación. Clic en un día: de dónde sale cada factor y, en emisiones de pago, cuánto valía la opción (OSA). Sección **Emisiones de pago**: valor del derecho que se suma al retorno, las que están por revisar y botón para anotar el valor a mano (después, recalcular Retornos). |
| **Retornos** | Retorno total mensual. **Fuente de precios:** EODHD (por defecto; su cierre ajustado), Consolidada (boletín → EODHD → AFP; si AFP difiere más de 20 % del último boletín o EODHD, mantiene ese precio), Boletín o AFP (retornos antiguos, historia completa; las otras tres parten en 2016). Vistas: *Por acción* (año × mes), *Por año* (acciones × 12 meses + año; oculta las sin variación), *Por mes*, *Extremos* (umbral %). Botón **Recalcular ahora**. Se recalcula solo los días 1–5 de cada mes a las 7:30. |
| **Precios corregidos** | Picos sospechosos (el precio salta y vuelve en 1–3 días) con valor sugerido; **Reemplazar** o **Excluir día**; formulario para cualquier día; lista de correcciones con **Anular**. El archivo SAFP no se toca. |

Columnas de Extremos: *Desde / Hasta* = fechas del último precio del mes anterior y del mes; *Días* = días con
precio en el mes; *Días con cambio* = días en que el precio publicado cambió (0 = mes congelado); *Origen* =
nemo del que viene el precio (en series empalmadas puede ser el nombre antiguo).

Flujo típico cuando un retorno se ve raro:
1. Extremos → clic en la acción → Price + CA: ¿hay un salto de un día?
2. Si es un split/canje/división que falta: cargarlo como acción corporativa (botón Add row en Dividends o
   `POST /api/dividends/corporate-actions`). Si es cambio de nombre: alias en Renombres.
3. Si es un precio mal publicado: Precios corregidos.
4. Recalcular retornos.

Para revisar muchos extremos de una vez: skill `/revisar-extremos [umbral] [nemo]` en Claude Code (busca en la
web si hubo acción corporativa ese mes y entrega un resumen; no carga nada sola).

Qué **no** se ajusta todavía: emisiones de pago (OSA), canjes por otra compañía, fusiones, dividendos en
especie y optativos. Esos meses pueden seguir apareciendo como extremos.

---

# Dividendos Bolsa Ingestion — Manual Testing Guide

This guide walks you through manually testing the dividendos dividend and corporate-action loader in `mdhub`.

## Prerequisites

- `mdhub` repo is cloned and Python venv activated: `source .venv/bin/activate`
- PostgreSQL running via `docker compose up -d` (already running if you started it for the app)
- The Alembic migration `741f3212e2a9` has been applied: `alembic upgrade head`
- The 86 JSON files exist at `/mnt/data/projects/datappl/data/dividendosbolsa/`

## 1. Start the API server

In one terminal:

```bash
cd /mnt/data/projects/mdhub
source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Wait for `Uvicorn running on http://127.0.0.1:8000`.

## 2. Verify the API is healthy

In another terminal:

```bash
curl http://localhost:8000/api/health
```

Expected output: `{"status":"ok"}`

## 3. Trigger the dividendos load job

```bash
curl -X POST http://localhost:8000/api/pipelines/load_dividendos
```

Expected output (example):
```json
{"job_id":"c1a2b3d4-e5f6-4a5b-9c8d-e7f8a9b0c1d2"}
```

Save the `job_id` for the next step.

## 4. Monitor the job status

Replace `{JOB_ID}` with the ID from step 3:

```bash
curl http://localhost:8000/api/jobs/{JOB_ID}
```

Keep polling until `status` changes from `running` to `succeeded` (should take 3–5 seconds):

```json
{
  "id": "c1a2b3d4-e5f6-4a5b-9c8d-e7f8a9b0c1d2",
  "type": "load_dividendos",
  "status": "succeeded",
  "log": "dividends: 5665 rows (0 manual), corporate actions: 387 rows (3 manual_review), 0 new stock(s) auto-created"
}
```

The log line confirms:
- **5,665 dividends** loaded (0 manually overridden)
- **387 corporate actions** loaded (3 marked for manual review)
- **0 stocks auto-created** (all tickers already exist from the bulletin backfill)

## 5. Verify data in the database

```bash
psql -h localhost -U mdhub -d mdhub -c "
  SELECT 
    (SELECT count(*) FROM dividends) AS dividends,
    (SELECT count(*) FROM corporate_actions_review) AS corp_actions,
    (SELECT count(*) FROM dividends) + 
    (SELECT count(*) FROM corporate_actions_review) AS total
;"
```

Expected output:
```
 dividends | corp_actions | total
-----------+--------------+-------
      5665 |          387 |  6052
```

## 6. Inspect dividend types

```bash
psql -h localhost -U mdhub -d mdhub -c "
  SELECT cat.code, count(*) 
  FROM dividends d
  JOIN dividend_type cat ON cat.id = d.tipo_id
  GROUP BY cat.code 
  ORDER BY count(*) DESC
;"
```

Expected output (sample):
```
      code       | count
-----------------+-------
 provisorio      |  2348
 definitivo      |  2077
 adicional       |   668
 generico        |   336
 eventual        |   181
 reparto_capital |    33
 optativo        |    22
```

## 7. Inspect corporate action types

```bash
psql -h localhost -U mdhub -d mdhub -c "
  SELECT cat.code, count(*) 
  FROM corporate_actions_review car
  JOIN corporate_action_type cat ON cat.id = car.action_type_id
  GROUP BY cat.code 
  ORDER BY count(*) DESC
;"
```

Expected output (sample):
```
         code          | count
-----------------------+-------
 rights_issue          |   249
 bonus_issue           |    73
 forward_split         |    18
 merger                |    16
 spinoff               |    15
 stock_dividend_inkind |     6
 exchange_other        |     4
 reverse_split         |     3
 manual_review         |     3
```

## 8. Test idempotency

Trigger the load again:

```bash
curl -X POST http://localhost:8000/api/pipelines/load_dividendos
```

Monitor the new job (its log should show identical row counts). Then verify the DB counts haven't changed:

```bash
psql -h localhost -U mdhub -d mdhub -c "SELECT count(*) FROM dividends;"
```

Should still be **5665** — no duplicates were inserted.

## 9. Spot-check the collision rows

The extractor correctly disambiguated 25 cases where two distinct dividend payments shared an identical `(nemo, fec_lim, descrip_vc)`:

```bash
psql -h localhost -U mdhub -d mdhub -c "
  SELECT s.nemo, d.fec_lim, d.dedup_seq, d.paid_amount, d.descrip_vc
  FROM dividends d
  JOIN stocks s ON s.id = d.stock_id
  WHERE s.nemo = 'AFPCAPITAL' AND d.fec_lim = '2006-05-09'
;"
```

Expected output: **two rows** with `dedup_seq` 0 and 1, distinct `paid_amount` values (e.g., `1.285` and `0.015`), same description.

## 10. View manual-review corporate actions

Three rows failed automatic classification and are flagged for manual inspection:

```bash
psql -h localhost -U mdhub -d mdhub -c "
  SELECT descrip_vc, counterparty_nemo, action_type_id
  FROM corporate_actions_review
  WHERE action_type_id = (SELECT id FROM corporate_action_type WHERE code = 'manual_review')
;"
```

Expected: 3 rows with `manual_review` as `action_type_id`. Inspect `descrip_vc` to understand why they need manual classification (typically typos or compound descriptions).

## 11. Test manual override (optional, advanced)

To reclassify a dividend and verify it survives a re-run:

```bash
psql -h localhost -U mdhub -d mdhub -c "
  INSERT INTO dividend_override (descrip_norm, tipo_code, note)
  VALUES ('DIVIDENDO DEF. TEST', 'reparto_capital', 'test override')
;"
```

Then reload the data:

```bash
curl -X POST http://localhost:8000/api/pipelines/load_dividendos
```

Verify the override was applied:

```bash
psql -h localhost -U mdhub -d mdhub -c "
  SELECT classification_source, tipo_id, descrip_vc
  FROM dividends
  WHERE descrip_vc LIKE '%TEST%'
;"
```

Expected: `classification_source = 'manual'` (not `'auto'`), and the row survived unchanged on the re-run.

## Troubleshooting

### Job shows `status: failed`
Check the `log` field for error details. Common issues:
- Alembic migration not applied: run `alembic upgrade head`
- PostgreSQL not running: `docker ps` should show `mdhub-postgres-1`
- JSON files missing: check `/mnt/data/projects/datappl/data/dividendosbolsa/` exists and has 86 files

### Row counts don't match expected
Run the full test suite to confirm the extractor is working:

```bash
pytest app/tests/test_extract_dividendos.py app/tests/test_dividendos_loader.py -v
```

All 15 tests should pass.

### Counterparty symbols don't resolve to stocks

Some real rows have "other side" symbols that don't match any existing `stocks.nemo`. This is expected and self-mitigating — those rows surface via:

```bash
psql -h localhost -U mdhub -d mdhub -c "
  SELECT s.nemo, car.counterparty_nemo, car.descrip_vc
  FROM corporate_actions_review car
  JOIN stocks s ON s.id = car.stock_id
  WHERE car.counterparty_nemo IS NOT NULL
    AND UPPER(car.counterparty_nemo) NOT IN (SELECT UPPER(nemo) FROM stocks)
  LIMIT 5
;"
```

These are flagged for manual review. No action required — the loader did not invent new stocks.

## Stopping the API

Press `Ctrl+C` in the terminal where the API is running.

---

For full implementation details, see `/mnt/data/projects/DEVELOPMENT_PLAN.md` (Day 6) or the detailed technical plan at `/home/srm/.claude/plans/tender-sparking-duckling.md`.


## EODHD › Listas

Copia de las listas de EODHD en el esquema `eodhd` de la base. Nada se descarga solo: cada botón hace una
llamada a la API.

- **Actualizar bolsas desde EODHD**: baja la lista de bolsas (`exchanges-list`). Se filtra por texto, país y
  "incluir eliminadas".
- **Descargar tickers** (en cada bolsa): baja los tickers de esa bolsa (`exchange-symbol-list/{código}`),
  vigentes y deslistados (2 llamadas). Columna *Estado*: vigente / deslistado / sin dato (bajado antes del flag);
  se filtra con "Solo vigentes" / "Solo deslistados".
  Al hacer clic en el código de una bolsa se ven sus tickers, filtrables por texto (código, nombre, ISIN) y tipo.
- Columnas de fecha: *Visto por primera vez*, *Última descarga* (cuándo se apretó el botón en que vino) y
  *Eliminado/a* (vino en una descarga anterior y ya no). Nada se borra; si reaparece, se quita la fecha de
  eliminación. Si EODHD responde vacío o con error, no se cambia nada.
- **Últimas descargas**: cada botón apretado, con nuevos, cambios, eliminados y reaparecidos.
- El token está en `.env` (`EODHD_API_TOKEN`) y solo lo usa el backend; no se muestra en pantalla ni en errores.


## EODHD › Descarga precios

Precios diarios de EODHD, historia completa (sin fecha desde/hasta), en `eodhd.eod_price`.

- **Bolsa**: solo aparecen las que tienen tickers bajados en *Listas*.
- **Elegir tickers**: filtra y elige con Ctrl + clic (varios) o Shift + clic (rango); lo elegido se mantiene al
  cambiar el filtro. "Descargar historia de los elegidos".
- **Descargar todo**: historia de todos los vigentes o de todos los deslistados de la bolsa. "Saltar los ya
  descargados" permite retomar. Pide confirmación con el número de llamadas si son más de 20.
- Corre en segundo plano (una descarga a la vez), con barra de progreso, log y botón **Detener**; lo bajado
  queda guardado. Un error en un ticker no detiene el resto; token inválido o cuota agotada sí.
- **Descargados**: días, desde, hasta, fecha de descarga y error de cada ticker; clic en el código muestra los
  últimos 30 días.
- Ritmo: EODHD permite 1000 llamadas por minuto. El backend usa como máximo 950/min en total (listas y
  precios) con 16 descargas en paralelo (`EODHD_MAX_REQUESTS_PER_MINUTE`, `EODHD_EOD_WORKERS` en `.env`).
  No correr `scripts/eodhd_eod.py` a la vez que una descarga desde la pestaña: cada proceso cuenta por separado.
- Volver a descargar actualiza los días existentes (EODHD recalcula *adjusted_close* con cada dividendo o split).
- Por consola: `PYTHONPATH=. .venv/bin/python scripts/eodhd_eod.py SN CMPC BCI` o
  `scripts/eodhd_eod.py SN --scope active --skip-downloaded`.

## EODHD › Descarga dividendos

Misma pantalla que *Descarga precios*, para la historia de dividendos (`/api/div/TICKER.BOLSA`), guardada en
`eodhd.dividend`, con el estado de cada ticker en `eodhd.div_download`.

- Cada dividendo trae la fecha ex, el valor ajustado por splits posteriores (`value`), el valor sin ajustar,
  la moneda y, si EODHD los tiene, las fechas de declaración, registro y pago y el período. En SN esas fechas y
  el período vienen vacíos.
- Volver a descargar actualiza lo que vuelve a venir. Si un dividendo deja de venir, se marca con fecha de
  eliminación y se muestra en gris; no se borra. Si reaparece, se le quita la marca. Una respuesta vacía no
  marca nada.
- Un ticker sin dividendos queda descargado con 0. El filtro "solo con dividendos" oculta esos tickers.
- **Montos inválidos:** EODHD informa `99999.99999` cuando no tiene el monto. En la base se guarda tal cual,
  pero la pantalla lo muestra como "inválido" y la vista `eodhd.dividend_clean` lo deja en NULL (con
  `value_invalid` y `unadjusted_invalid`). Los cálculos deben leer esa vista, que además omite los dividendos
  eliminados. La regla usa el valor exacto, no un umbral: hay montos grandes reales, como BOLSASTGO, que pagó
  $76.000.000 por acción antes de su split. El filtro "solo con montos inválidos" lista los tickers afectados.
- Ojo con el "sin ajustar" de EODHD: en ITAUCL antes de 2024 no es el monto original, sino que viene
  multiplicado por ~4.170, la base de acciones de Itaú Chile. El monto original está en ITAUCORP.SN.
- Clic en el código: todos los dividendos guardados de ese ticker.
- Se puede correr a la vez que una descarga de precios: comparten el límite de 950 llamadas por minuto.
- Por consola: `scripts/eodhd_eod.py SN --div CMPC BCI` o `scripts/eodhd_eod.py SN --div --scope active`.


## EODHD › Descarga bulk (por día)

Una consulta (`/api/eod-bulk-last-day/BOLSA?date=…`) trae todos los tickers de una bolsa para un día.

- Se elige la bolsa, **un día** o un rango **desde–hasta**, y los tipos: precios, dividendos y splits.
- Los precios se suman a `eodhd.eod_price` y los dividendos a `eodhd.dividend`, las mismas tablas de la
  descarga por ticker. Los splits van a `eodhd.split` (texto de EODHD y ratio nuevas/antiguas). El estado de
  cada consulta queda en `eodhd.bulk_download`.
- **Cada consulta cobra 100 llamadas** de la cuota diaria (100.000), haya datos o no; un sábado cobra igual.
  Por eso solo se piden los días con sesión según el calendario (`exchange_calendars`): US = NYSE (XNYS) y
  SN = Bolsa de Santiago (XSGO). Las demás bolsas, de lunes a viernes. El calendario se puede desactivar.
- Antes de descargar, la pantalla muestra cuántos días y consultas son, el costo en llamadas y la cuota que
  queda hoy. Si no alcanza, avisa: la descarga se detiene al agotarse la cuota y al día siguiente se retoma
  con "saltar días ya descargados".
- La cuota se renueva a medianoche GMT (21:00 en Chile en verano, 20:00 en invierno). EODHD sigue mostrando el
  contador del día anterior hasta el primer pedido; la pantalla lo detecta y muestra la cuota ya renovada, junto
  con la hora de la próxima renovación.
- El límite por minuto cuenta cada consulta bulk como 100: unas 9 por minuto, o sea 3 días con los 3 tipos.
- Dividendos: si ya estaba bajado por ticker, se conserva su valor ajustado y se completan las fechas
  (registro, pago, período) que falten. Si tenía el relleno 99999.99999, el bulk lo reemplaza. El bulk no
  marca eliminados.
- Ojo: en feriados de NYSE, EODHD igual trae algunos precios (Thanksgiving 2026: unos 4.000 tickers OTC).
  Con el calendario activado esos días no se piden.

## EODHD › Fundamentales

Balance, resultados y flujo de caja (anual y trimestral), acciones en circulación, UPA, datos generales
(sector, industria, descripción, CIK…) y un resumen vigente (capitalización, P/U, etc.) de las empresas US
(vigentes y deslistadas) y chilenas. Plan: `fundamental_plan.md`; lo medido antes de empezar:
`docs/eodhd_fundamentales_probe.md`.

- **Costo:** 10 llamadas por empresa, traiga datos o no (también un 404). Universo por defecto: Common Stock,
  51.208 empresas ≈ 512.000 llamadas ≈ 6 días de cuota. `--include-preferred` agrega Preferred Stock.
- **Tres formas de descargar, con el mismo código:** la pestaña **EODHD › Descarga fundamentales** (como Descarga
  dividendos: elegir bolsa, luego compañías o "Vigentes/Deslistadas de la bolsa"; panel con avance y Detener),
  `scripts/eodhd_fund.py` en un panel de tmux, o el servicio Docker `eodhd-fund`. Para la carga completa de
  varios días conviene Docker: el backend se reinicia cuando cambia el código (igual retoma donde quedó). Cada
  ficha queda en `data/raw/eodhd_fund/{BOLSA}/{CÓDIGO}.json.gz` y se carga a las tablas `eodhd.fund_*` apenas
  llega. No lanzar la pestaña y Docker a la vez sobre las mismas compañías (pagarían doble).
- **Nunca repite lo ya bajado.** Una empresa descargada se salta siempre. Si se corta (Ctrl+C, `docker compose
  stop`, apagón), al relanzar sigue con las que faltan. Las deslistadas se bajan una sola vez.
- **Cuida la cuota sola.** Antes de cada lote mira la cuota real; si quedan menos de 10.000 (`--reserve`)
  espera a la renovación (medianoche GMT: 21:00 en verano, 20:00 en invierno) y sigue. Esas 10.000 quedan para
  el resto de mdhub (precios, dividendos, bulk).
- **Sin datos (404 o vacío):** hasta 3 intentos, uno por día. **Errores** (5xx, red): reintentos con espera
  creciente y hasta 5 intentos.
- **Descarga fundamentales** también muestra el avance de toda la carga, la cuota y los botones "Para revisar"
  (errores, sin datos, ficha vacía, grandes con poca historia, balances descuadrados, posible símbolo
  reutilizado, trimestres faltantes), que filtran la tabla de descargadas.
- **Trimestres faltantes:** resultados o balance sin algún trimestre de los últimos 3 años (salta uno, o el
  flujo de caja lo trae y ellos no; no cuenta a las que reportan cada seis meses). Viene así de EODHD. Al
  elegirlo aparece la columna "Trimestres que faltan" y un **texto listo para copiar** y mandar a
  support@eodhistoricaldata.com; cuando lo corrijan, volver a bajar esas empresas.
- **Acciones en circulación:** el gráfico usa las del balance (`commonStockSharesOutstanding`, al día) y muestra
  como segunda línea la sección `outstandingShares` de EODHD, que en casi todas las chilenas se quedó en 2023.
- **Impuestos:** si falta `incomeTaxExpense` se usa `taxProvision` (bancos y muchas chilenas).
- **Cuántas como máximo** (en "Descargar todas"): tope de compañías por descarga, p. ej. 2.000. Las vigentes van
  de mayor a menor monto transado (precio × volumen, últimos 45 días; las sin precios al final); las
  deslistadas, por su último dividendo. Como salta las ya descargadas, repetir con el mismo tope sigue con las
  siguientes. Sin tope se bajan todas las que faltan.
- **Actualizar las que reportaron entre fechas** (en Descarga fundamentales): se eligen dos fechas (por
  defecto la última semana, máximo 92 días) y "Buscar" consulta el calendario de resultados de EODHD (1 llamada
  por cada 7 días). Muestra las compañías **vigentes de US y SN** que reportaron, con la fecha del reporte, el
  período, el último período ya bajado y si están **al día** (descargadas después del día de su reporte).
  "Refrescar estas" las vuelve a bajar (10 llamadas cada una), por defecto saltando las ya al día. Conviene
  esperar un par de días después del reporte para que EODHD lo tenga cargado. Uso semanal sugerido: el sábado,
  rango lunes a viernes de la semana anterior.
- **EODHD › Estados nuevos** (reemplaza en la práctica al bloque anterior): se elige cuántos días mirar (7 por
  defecto, máx. 92) y "Buscar" consulta el calendario de resultados de EODHD (1 llamada por cada 7 días). Para cada
  empresa vigente de US y SN que reportó mira **si la ficha que tenemos ya trae el trimestre** (resultado y balance con
  ese período, tolerando 10 días), no solo si se bajó después del reporte. Situaciones: *por bajar* (reportó después de
  la última descarga), *falta el trimestre* (se bajó pero EODHD aún no lo cargaba), *espera* (se intentó hace menos de
  3 días), *sin respuesta* (4 intentos sin éxito: p. ej. reporta cada seis meses), *ficha sin estados* (reintentar no
  sirve) y *al día*. **Chile:** el calendario cubre solo ~60 %, así que todas las chilenas con ficha se comparan con el
  último trimestre vencido (cierre + 60 días; hoy 2026-09-30), aparezcan o no en el calendario. "Actualizar" vuelve a
  bajar las *por bajar* y las *falta* (10 llamadas cada una), guarda **una copia con fecha** de cada ficha
  (`data/raw/eodhd_fund/history/{BOLSA}/{CÓDIGO}/{AAAA-MM-DD}.json.gz`, ~20 KB; la ficha vigente no cambia de lugar) y
  anota el intento en `eodhd.fund_update_attempt` (reintento cada 3 días, hasta 4). Abajo, **Novedades**: empresas que al
  volver a bajarse trajeron períodos nuevos. Las OTC solo entran si salen en el calendario.
- **EODHD › Ver fundamentales:** elegir bolsa → compañía (buscador, sector, vigentes/deslistadas, "solo con
  estados financieros") → ficha con datos generales, descripción, indicadores, **gráficos** (resultados,
  márgenes, balance, caja y deuda, flujo de caja, acciones en circulación, UPA real vs estimada; anual o
  trimestral; pasar el mouse muestra los valores) y las tablas de los tres estados (con "todas las líneas").
  Los montos van en millones, o en miles de millones cuando son muy grandes (balances en CLP); si los períodos
  mezclan monedas, el gráfico lo avisa.

Todos los comandos, desde la raíz del proyecto (`PYTHONPATH=. .venv/bin/python scripts/eodhd_fund.py …`, o
con Docker `docker compose --profile fund run --rm eodhd-fund …`):

| Para | Comando |
|---|---|
| Ver avance, cuota y días que faltan | `status` (con `--types`: tipos de `eodhd.symbol`) |
| Probar con unas pocas | `fetch --scope tickers --tickers AAPL.US,SQM-B.SN` |
| Un alcance | `fetch --scope chile` / `listed` / `delisted` |
| Todo (Chile → US vigentes → US deslistadas) | `fetch --scope all --yes` |
| Volver a bajar una ya descargada | `fetch --scope tickers --tickers AAPL.US --force` |
| Cargar los raw a las tablas (sin cuota) | `load` (`--all` recarga todo, p. ej. tras agregar una columna) |
| Revisar | `verify` |
| Refrescar empresas que reportaron | `refresh --tickers AAPL.US,MSFT.US` |
| Refrescar las que reportaron en un rango | `refresh --reported-between 2027-01-20 2027-01-31` (muestra la lista y pide confirmar) |

Opciones de `fetch` y `refresh`: `--reserve N` (llamadas que se dejan libres cada día), `--max-calls N` (tope de
la corrida), `--from-date` / `--until-date` (ventana, hora local, p. ej. `2026-12-04T21:00`), `--workers`
(2), `--rpm` (60 consultas por minuto), `--no-load` (solo descargar).

### Carga histórica de un viernes en la noche

1. Revisar que no haya otra descarga grande pendiente para esos días (precios o dividendos por ticker).
2. Lanzar el servicio (queda corriendo aunque se cierre la terminal, y vuelve solo si se reinicia el
   computador):

   ```
   docker compose --profile fund up -d --build eodhd-fund
   ```

   Hace `fetch --scope all --stay`: baja Chile, luego US vigentes, luego US deslistadas, pausando en cada
   renovación de cuota. Al terminar queda en espera sin hacer nada (`--stay`).
3. Ver el avance: pestaña EODHD › Fundamentales, o

   ```
   docker compose logs -f --tail 20 eodhd-fund      # una línea de resumen cada 5 minutos
   docker compose --profile fund run --rm eodhd-fund status
   ```

   El log también queda en `data/logs/eodhd_fund.log`.
4. Detenerlo (termina las fichas en vuelo y guarda el estado): `docker compose stop eodhd-fund`.
5. Retomarlo: `docker compose --profile fund up -d eodhd-fund` (sigue con lo que falta).
6. Al terminar: `docker compose stop eodhd-fund` y `… run --rm eodhd-fund verify`.

Sin Docker es lo mismo en un panel de tmux:
`PYTHONPATH=. .venv/bin/python scripts/eodhd_fund.py fetch --scope all --yes` (Ctrl+C para detener).

**Si se cambia el token en `.env`:** el proceso se detiene con "HTTP 401 … token rechazado"; relanzarlo
(lee `.env` al arrancar).

**Ojo con los datos de EODHD:** la moneda puede cambiar entre períodos (COPEC y SQM-B reportan en USD; MELON
mezcla USD y CLP) y cada columna de la ficha la muestra; la UPA de algunas chilenas cambia de escala entre años;
las deslistadas antiguas suelen venir sin estados financieros.


## Monedas e índices

Sección propia, con dos pestañas:
- **EODHD:** descarga de las series.
- **Visualización:** gráfico de una serie entre dos fechas.

### Monedas e índices › EODHD

Tipos de cambio e índices de EODHD en una sola tabla: último valor, fecha y variación en 1 día, 1 mes, en el año
y en 12 meses.

- **Series fijas:** USD/CLP, EUR/CLP, GBP/CLP, UF (CLF/CLP); EUR/USD, GBP/USD, BRL/USD, USD/BRL, MXN/USD,
  USD/MXN, CLP/USD; índice dólar DXY e ICE (NYICDX); IPSA (`SPIPSA`) e IGPA.
  - **EE.UU.:** S&P 500 de precio (`GSPC`, desde 1927) y con dividendos (`SP500TR`, desde 1988); S&P 500
    equiponderado; Nasdaq 100 y Composite; Dow Jones; VIX.
  - **Los 11 sectores del S&P 500**, desde 1993; Inmobiliario desde 2002 y Energía desde 1989.
  - **Mundo:** Euro Stoxx 50, DAX, CAC 40, IBEX, Nikkei, Hang Seng, Shanghai, Bovespa, IPC México.
  - **Cobre:** Bloomberg Copper, de precio y total return.
  - Todos en su moneda local; EODHD no tiene índices MSCI ni el FTSE 100.
- **Calculadas:** BRL/CLP y MXN/CLP no existen en EODHD. Se arman como USDCLP / USDBRL y USDCLP / USDMXN, solo en
  los días que tienen las dos.
- **Descargar:** "Actualizar todas", "Actualizar marcadas" o "Bajar" en cada fila. Cada serie es 1 llamada y trae
  la historia completa (una calculada baja sus dos patas). Usa el mismo job que *Descarga precios* y no puede
  correr a la vez que otra descarga de precios. Los datos quedan en `eodhd.eod_price` (bolsas `FOREX` e `INDX`).
- **Agregar serie:** cualquier código de `FOREX` o `INDX` (ej. `FOREX:CHFCLP`, `INDX:GSPC`). Se recuerda en este
  navegador; "Quitar" lo saca de la tabla sin borrar precios. Si EODHD › Listas no tiene la lista de `FOREX` o
  `INDX`, hay que actualizarla primero.
- **Marcar:** sirve para "Actualizar marcadas" y para el CSV de las marcadas.
- **Ver:** abre esa serie en la pestaña Visualización.
- **CSV:** historia completa, diaria o de fin de mes; separador `;` y coma decimal.

Ojo:
- `CLPUSD` viene con 5 decimales (0,00097), muy grueso; mejor usar USD/CLP.
- La UF (`CLFCLP`) en EODHD parte recién en enero de 2025.
- El IPSA es de precio, sin dividendos. Desde sept. 2026, con el cambio de S&P a MSCI, EODHD sigue la serie con
  el mismo código `SPIPSA` y sin salto. EODHD no tiene índices MSCI.
- `INDX` no aparece en la lista de bolsas de EODHD; mdhub la agrega como bolsa virtual.

### Monedas e índices › Visualización

Gráfico diario de **una** serie de la tabla anterior, incluidas las agregadas a mano y las calculadas.

- **Serie:** se elige en la lista. Las que no están descargadas aparecen deshabilitadas.
- **Inicio y Fin:** se pueden escribir, o usar los botones de rango rápido (1 mes, 3 meses, 6 meses, año
  actual, 1, 3, 5 o 10 años, o todo). Los rangos se cuentan hacia atrás desde el último dato de la serie. Fin
  vacío = hasta el último dato.
- **Modo:** nivel, o variación en % desde el primer día del tramo (con una línea en 0).
- **Estadísticas del tramo:**
  - valor de inicio y de fin, y variación;
  - variación anualizada, solo si el tramo dura un año o más;
  - máximo y mínimo, con su fecha;
  - volatilidad anual: desviación de los retornos diarios × √252;
  - días con dato.
- **Al pasar el mouse** se ve la fecha, el valor y la variación desde el inicio.
- **CSV del tramo:** diario o de fin de mes.

## Análisis › Monto transado por sector

Cuánto se transó en dinero cada mes o año en una bolsa, en total y por sector, y si algún sector pesó más que
de costumbre. Cada bolsa por separado, en su moneda y en valores nominales. Hoy están SN (Chile, CLP) y US
(EE.UU., USD); cualquier bolsa cuyos precios se bajen en EODHD › Descarga precios aparece en la lista.

**Cálculo**
- Monto de una acción en un día = precio promedio `(open + high + low + close) / 4` × acciones transadas.
- Solo acciones (Common Stock) con precios de EODHD, incluidas las deslistadas que estén descargadas.
- Sector GICS de los fundamentales de EODHD. Si no viene, se traduce el sector de EODHD; si tampoco, queda en
  "Sin sector".
- **Calcular / Recalcular** corre en la base, por bolsa: Chile tarda segundos y EE.UU. unos 15 minutos. El
  resultado queda en `data/analisis/monto_transado_{BOLSA}.parquet`. Si después se bajan precios más nuevos, la
  pestaña avisa que conviene recalcular.

**Problemas de los datos de EODHD que el cálculo corrige**
- **Volumen ajustado por splits.** El precio viene sin ajustar y el volumen casi siempre en acciones de hoy. Sin
  corregir, AAPL antes de su split 4:1 de 2020 saldría ×4, e ITAUCL antes de su agrupación de 2023 saldría
  ÷4.500. El cálculo deshace el ajuste split por split. Un split se detecta en el salto de
  `adjusted_close / close`: un salto ≥ ×1,9 o una razón típica (6:5, 5:4, 4:3, 3:2, 5:3), para no confundirlo
  con un dividendo grande como los de VAPORES.
- **Volumen bruto.** En algunos tickers el volumen viene sin ajustar (por ejemplo SOS). Para cada split se mira
  si el volumen salta ese día en la misma proporción: si salta, ya venía bruto y no se toca.
- **Relleno 999999,9999.** EODHD lo pone en el precio o en `adjusted_close` de algunas acciones con agrupaciones
  de acciones sucesivas. Esos días se descartan.
- **Días atípicos.** Son días con más de 100 veces el monto normal de la acción (media geométrica de los 20 días
  antes y los 20 después). Pueden ser datos malos o una operación real, como la OPA de CEMENTOS en septiembre de
  2025 o una salida a bolsa. La casilla **Sin días atípicos**, marcada por omisión, los deja fuera de las sumas.
  En el detalle de cada celda se ven igual.

**Pantalla**
- **Mercados:** en US, NYSE, NASDAQ, AMEX, etc. Por omisión solo las bolsas principales. Los mercados OTC y PINK
  traen datos basura de EODHD (montos absurdos) y se marcan aparte.
- **Monto del mercado:** barras por año o mes, con el total del período o el promedio diario.
- **Mapa de calor sector × período:**
  - *Desvío vs su promedio (pp)*: naranja = el sector pesó más que su promedio del rango; azul = menos.
  - *Participación (%)*: más oscuro = mayor participación.
  - Clic en una celda: acciones que explican ese sector en ese período, con su peso, el día mayor y los días
    atípicos.
- **Líneas:** participación de hasta 7 sectores en el tiempo.
- **CSV:** por sector y período, o por acción y mes.

**Ojo**
- **Cobertura en años antiguos.** EODHD tiene historia de pocas acciones viejas: en US hay 17.494 acciones con
  precios descargados de unas 51 mil existentes, y muchas deslistadas no tienen precios. Antes de ~1995 en US (y
  de ~2000 en Chile) hay pocas acciones, así que la participación por sector es poco representativa: mire la
  cantidad de acciones de cada celda.
- **Sector actual.** El sector es el de hoy según EODHD; si una empresa cambió de giro, todo su historial va al
  sector actual.
- **Casos no detectados.** Quedan algunos con volumen inflado en todo un mes, por ejemplo BBD (ADR de Bradesco)
  en abril de 2002. Conviene revisar el detalle de las celdas que destaquen.

## Análisis › Señal semanal por sector

Para decidir con horizonte de una semana. Muestra qué sectores tuvieron esta semana una participación en el
monto transado de la bolsa anormalmente alta o baja, con qué probabilidad histórica eso siguió la semana
siguiente, y qué retorno tuvo el sector la semana siguiente.

Usa el mismo cálculo que la pestaña anterior: el botón **Calcular / Recalcular** hace las dos cosas a la vez. Si
una bolsa se calculó antes de que existiera esta pestaña, aparece «falta el cálculo semanal: recalcular».

**Cómo se calcula**

- **Semana.** De lunes a viernes, con la fecha del lunes como nombre. La participación de un sector es su monto
  de la semana dividido por el de toda la bolsa (o de los mercados marcados), sin días atípicos si está marcada
  esa casilla.
- **Puntaje z.** Mide cuántas desviaciones estándar está la participación de esta semana sobre o bajo su
  promedio de las semanas *anteriores*: 52 por omisión, cambiable en «Ventana». Usa solo semanas anteriores, así
  que no mira el futuro.
  - **Alto** = z mayor que el umbral (1 σ por omisión).
  - **Bajo** = z menor que menos el umbral.
- **Sectores con poco peso.** No se usan en la señal ni en las estadísticas los sectores cuya participación
  normal es menor a 1 %. Ahí una sola operación mueve todo y la señal es ruido. Aparecen en gris como
  «poco peso».
- **Probabilidad de que siga.** Se calcula sobre las semanas del período en que el sector estuvo alto (o bajo):
  es la fracción en que la semana siguiente también lo estuvo. Se muestra de tres formas:
  - con la historia del mismo sector;
  - con todos los sectores, en semanas de intensidad parecida (mismo rango de z);
  - con todos los sectores, con las mismas semanas seguidas en ese estado.

  Al lado va «vs»: la probabilidad de estar en ese estado una semana cualquiera. La señal aporta solo si la
  primera es claramente mayor. Pase el mouse sobre una probabilidad para ver su intervalo de 95 %. En gris, menos
  de 20 casos.
- **Retorno en exceso de la semana siguiente.** Es el retorno del sector menos el del mercado, del cierre del
  viernes al cierre del viernes siguiente, con dividendos (adjusted_close de EODHD).
  - Cada acción pesa según su monto de la semana de la señal, que ya se conoce al decidir.
  - No se usan los saltos semanales de más de ×4 o menos de ÷4, que son datos malos.
  - El retorno del mercado reconstruido así calza con el IPSA: correlación semanal de 0,96 desde 2000. Rinde unos
    0,09 puntos porcentuales más por semana porque incluye dividendos.
- **Estimación y prueba.** Las tablas «¿Se sostiene?» separan:
  - **Estimación**: desde «Desde» hasta «Prueba desde»;
  - **Prueba**: desde «Prueba desde» hasta hoy, con los últimos 5 años por omisión.

  Si algo aparece en la estimación y no en la prueba, probablemente fue casualidad.
- **«Desde» por omisión.** Es la primera semana en que transaban al menos 30 % del máximo de acciones. Antes
  había pocas y la participación es poco representativa.
- **Semana en curso.** Si la última semana no llegó al viernes, se considera «en curso». Su z aparece aparte,
  como referencia, y las probabilidades son para la última semana completa.

**Qué hay en la pestaña**

- **Señal de la semana:** tabla por sector con participación, normal, z, estado, semanas seguidas,
  probabilidades y exceso histórico.
- **Mapa de calor del z** de las últimas 1, 2 o 5 años de semanas. Al hacer clic en una celda aparecen las
  acciones con más monto esa semana, con su retorno semanal.
- **Persistencia y retorno por sector**, para las semanas altas y para las bajas, en estimación y en prueba.
- **Todos los sectores juntos**, según la intensidad del z y las semanas seguidas.
- **CSV del panel semana × sector**: participación, normal, desviación, z y retornos del sector, del mercado y
  en exceso.

**Cómo leerlo y límites**

- **La t es solo orientativa.** Va al lado de cada retorno medio, en negrita si |t| ≥ 2. No está corregida por
  la correlación entre sectores de una misma semana ni por la cantidad de sectores y umbrales que se prueban. Con
  12 sectores × 2 direcciones, alguno sale «significativo» por azar.
- **Persistencia no es retorno.** Que el sector siga transando más de lo normal no dice si su precio sube o baja.
- **El sector es el de hoy**, igual que en la pestaña anterior.

## AFP › CarterasAFP

Junta los archivos de cartera de las AFP (`/mnt/data/projects/AfpAnalisis/chistAFP*`) en
`AfpAnalisis/output/consolidado_afp.parquet`. Los archivos de origen nunca se modifican.

1. Copiar el archivo nuevo (o el que se actualizó) a la carpeta `chistAFP_*` que corresponda.
2. Abrir AFP › CarterasAFP: la tabla marca los archivos **nuevos** o **modificados**.
3. Presionar **Consolidar**. Solo se procesan esos archivos y luego se rearma el parquet (unos minutos). El avance
   se ve en la misma pestaña y el log completo queda en Jobs; las líneas `REVISAR:` son avisos para mirar.

Opciones: **reconstruir todo** reprocesa los 31 archivos (por ejemplo, si cambian las reglas de lectura);
**aceptar fechas repetidas** permite un archivo con fechas que ya están en otro (por defecto se rechaza y no se
cambia nada, para no duplicar datos).

Por línea de comandos (mismo código): `PYTHONPATH=. .venv/bin/python -m app.afp.cli --dry-run` muestra qué se
procesaría sin escribir nada; sin `--dry-run` consolida.

## AFP › ConsolidaAfp

Cartera **agregada** de los Fondos de Pensiones que publica la Superintendencia de Pensiones
(spensiones.cl › Centro de Estadísticas › Estadísticas financieras › «2. Cartera de inversiones agregada»): un zip
por mes, desde 2008/09, con un XML de ~30 cuadros (por fondo, por AFP, por instrumento, sector, zona, moneda,
emisor, forwards, swaps…) en millones de dólares, pesos y porcentaje.

1. Elegir **Desde** y **Hasta** (los meses que ofrece el sitio).
2. **Descargar N meses y consolidar**: baja solo los que faltan (o todos con «volver a bajar los que ya están»),
   con 3 s de pausa entre pedidos (el histórico completo ≈ 25 min), y luego consolida. Un mes que falla no detiene
   los demás; queda en el log y se reintenta en la próxima ejecución. Se puede cancelar desde Jobs.
3. **Solo consolidar**: vuelve a armar el parquet con los zips que ya están.

Archivos: zips en `/mnt/data/projects/AfpAnalisis/cartera_agregada/`, parquet en
`AfpAnalisis/output/cartera_agregada.parquet` (una fila por valor: periodo, cuadro, título, sección p. ej.
`tipofondo=A`, fila, glosa, detalle, tipo de columna, columna, medida, valor). Los cuadros cambian con los años
(2008 trae 26), por eso el formato largo.

Cómo baja cada mes (por si el sitio cambia): página del mes `loadCarAgr.php?…&periodo=AAAAMM` → primer enlace
`GetFile_v2.0.php?param=…` (cifrado, cambia por mes). El sitio exige la cabecera Referer; sin ella responde vacío
o 403.

## AFP › Consultar

Filtra el parquet consolidado. AFP y fondo: botones, se pueden marcar varios; **Todos** (marcado al abrir) = sin
filtro. Tipo instrumento: lista, por defecto `ACC` (acciones nacionales). Período: **Desde** y **Hasta** (año y mes;
mes «Todos» = el año completo, año «—» = sin límite); al abrir quedan los últimos 12 meses con datos. Texto: busca
en el nemotécnico o el nombre del emisor. Junto a Consultar se ve hasta qué mes llegan los datos.

Resultado: **tabla por mes** (un mes por columna; filas por AFP, fondo, AFP y fondo o nemotécnico; valor inversión
en millones, unidades o precio promedio; fila Total en las sumas; botón para bajarla en CSV), los indicadores y el resumen por AFP, y las primeras 200 filas.

La inversión es un **saldo a fin de mes en pesos chilenos** (manual, nota 6), así que no se suma entre meses. Los
indicadores son: inversión al último mes del período, promedio de los totales mensuales, variación del primer al
último mes y número de filas. El resumen por AFP trae lo mismo por AFP, más su % del total del último mes. Ejemplo: texto `falabella`, ACC, 12 meses, filas AFP →
cuánto tiene cada AFP en Falabella mes a mes.
**Descargar CSV** baja todas las columnas de las filas filtradas (separador `;`, con BOM para Excel; avisa si
pasa el límite de filas de Excel).

Por línea de comandos: `PYTHONPATH=. .venv/bin/python -m app.afp.extract --help`.

## AFP › Ranking acciones

Para un **fondo** (A…E) y un **mes**, un ranking de las acciones nacionales (ACC) en la cartera de cada AFP: un
gráfico por AFP, uno al lado del otro, y a la derecha el **Total** de todas las AFP. Cada fila: puesto, nemotécnico,
barra y valor; el mouse sobre una acción la resalta en todos los gráficos (y muestra el emisor).

- **Valor**: monto (millones de $), % del fondo (sobre toda la cartera del fondo de esa AFP) o % de la cartera en
  acciones (sobre lo invertido en ACC).
- **Mostrar**: todas, las XX mayores o las XX menores.
- **Mes**: lista, ◀ ▶, deslizador y **▶ Animar** (avanza mes a mes para ver cómo cambia el ranking). Hay datos por
  fondo desde 2002-09.
- **Misma escala**: las barras se comparan entre AFP (en monto el total usa su propia escala).

- **Peso activo** (vs industria sin la AFP, o vs promedio de las AFP): peso de la acción en la AFP menos su peso en
  el benchmark, en puntos porcentuales; barras a la derecha = sobreponderada, a la izquierda = subponderada. Incluye
  las acciones del benchmark que la AFP no tiene. «Mayores/menores» pasan a ser las más sobre/subponderadas.
- **Inversión activa** (cabecera de cada gráfico y gráfico de evolución abajo): ½ Σ |peso en la AFP − peso en el
  benchmark|, sobre la cartera de acciones; 0 % = igual al benchmark, 100 % = nada en común. Dos benchmarks:
  **industria sin la AFP** (las demás AFP sumadas, ponderadas por monto) y **promedio de las AFP del mes** (promedio
  simple de los pesos, cada AFP pesa igual, ella incluida). En el gráfico de evolución, clic en un punto = ir a ese mes.
- **Exportar**: imagen PNG del mes, o **animación en video** (MP4 si el navegador lo permite, si no WebM) entre dos
  meses, con los segundos por mes elegidos. Dibuja todos los gráficos completos (no lo que cabe en la ventana) con los
  filtros de la pantalla. En el video cada AFP queda **siempre en el mismo lugar**: primero las vigentes al final del
  rango (por tamaño en ese mes) y después las que desaparecieron; en los meses en que una AFP no existe su gráfico
  queda vacío con "Sin cartera este mes". La grabación dura lo mismo que el video y conviene dejar la pestaña visible mientras graba.

Sale de la copia solo ACC del parquet de carteras; el total del fondo, del parquet completo (la primera vez tarda
~2 s, después queda en memoria).

**Inversión activa guardada.** Al consolidar CarterasAFP (o la primera vez que se pide el CSV, si quedó atrás) se
guardan junto al parquet dos archivos con todos los meses y fondos:

- `consolidado_afp_inversion_activa.parquet` (~10 mil filas): por mes, fondo y AFP (y `total`): `total_fondo`,
  `total_acc` ($), `n_acciones`, `activo_ind` y `activo_prom` (%; el total solo tiene `activo_prom`).
- `consolidado_afp_peso_activo.parquet` (~800 mil filas): por mes, fondo, AFP y acción: `inversion` ($), `peso`,
  `bench_ind`, `bench_prom` (% de la cartera de acciones) y `activo_ind`, `activo_prom` (peso − benchmark, en
  puntos porcentuales). Incluye las acciones del benchmark que la AFP no tiene (peso 0), así ½ Σ |activo| da la
  inversión activa.

Debajo del gráfico de inversión activa hay enlaces para bajarlos en CSV (separador `;`, decimales con punto): la
inversión activa del fondo, el peso activo por acción del fondo y la inversión activa de todos los fondos.

## AFP › Rentabilidad (SAFP)

Pestaña de la rentabilidad mensual con los precios de valorización SAFP. Hay una igual con precios de cierre;
ver «AFP › Rentabilidad con precios de cierre» más abajo.


Rentabilidad mensual de la cartera de **acciones nacionales (ACC)** de cada AFP, por fondo, con el total de las AFP.

**Cálculo.** Para el mes m se toma la cartera al cierre del mes anterior (nominales y precio) y se valoriza al cierre
del mes con **los mismos nominales** (no considera compras ni ventas del mes):

    retorno = (nominales × precio final + dividendos + lo recibido por eventos) / (nominales × precio inicial) − 1

La rentabilidad de la AFP es la suma de los valores finales / la suma de los iniciales − 1 (ponderada por monto).

- **Qué eventos entran**: los que tienen fecha límite (último día con derecho) desde la fecha de la cartera inicial
  hasta el día antes de la final. Un dividendo con fecha límite el mismo día de la cartera final es del mes siguiente,
  porque ese día el precio todavía lo incluye.
- **Dividendos** en efectivo (también "optativo"): nominales × monto pagado por acción (pesos).
- **Split y liberadas** de la misma acción: multiplican los nominales.
- **División, dividendo en acciones, canje**: se reciben nominales × ratio de la otra acción, a su precio final. Van
  en una fila debajo de la acción (p. ej. VAPORES → SMSAAM en marzo 2012). Si el texto nombra varias series se
  reciben todas (NITRATOS → POTASIOS-A y POTASIOS-B). En un canje, o si la acción desaparece de todas las carteras y
  éstas muestran lo recibido, la acción original se entrega.
- **Ratio contrastado con las carteras**: lo que recibieron las AFP / sus nominales (mediana). Si calza con el ratio
  guardado al revés, se usa el de las carteras y se avisa con ⚠.
- **Emisión de pago**: valor teórico del derecho, ratio × (precio ex teórico − suscripción), con precio ex teórico =
  (precio con derecho + ratio × suscripción) / (1 + ratio). Si la suscripción es en US$ o UF no se valoriza (no hay
  tipo de cambio) y se avisa.
- **Fusión** y eventos sin clasificar: se anotan, sin cálculo.
- **Precio final**: el de las carteras de las AFP a fin de mes; si ninguna AFP tiene la acción, el último precio
  SAFP hasta 7 días antes; si cambió de nombre (alias registrado), el del nombre nuevo. Una acción sin precio final
  queda fuera del cálculo y el panel muestra cuántas son y qué parte de la cartera representan.

**Pantalla.** Un panel por AFP, uno al lado del otro, más el total. Columnas: peso a inicio de mes, nominales
iniciales, precio inicial y final, dividendo por acción y retorno total. Debajo de cada acción, sus eventos del
mes: en la columna Retorno va lo que aporta cada uno sobre el valor inicial de la acción. Se puede ordenar por
peso, retorno o aporte (peso × retorno) y mostrar todas o las primeras N. ⚠ = hay una nota (pasa el mouse).
Abajo, la rentabilidad **acumulada** o **mensual** de cada AFP desde el mes elegido (clic = ir a ese mes).

**Comparación con el IPSA.** Cada mes muestra el retorno del IPSA en las **mismas fechas** que la cartera: el
cierre del día de la cartera inicial y el del día del precio final. Si una fecha no tiene cierre, se usa el
último cierre anterior, hasta 7 días antes. Con la serie del IPSA:

- Arriba de los paneles van su retorno y los valores usados. Cada panel trae «vs IPSA», la diferencia en
  puntos porcentuales.
- El gráfico de abajo agrega una línea gris del IPSA, en acumulado o mensual; se puede ocultar con la casilla.
  En acumulado se muestra el total AFP y el IPSA del período elegido.

**Video.** La fila «Video» genera una animación (MP4 si el navegador lo permite, si no WebM) entre dos meses, con
los segundos por mes elegidos (el último mes queda el doble). Cada cuadro es un mes:

- Arriba, el fondo y el mes, con el retorno del total AFP y del IPSA.
- Un panel por AFP y el total, con su retorno, «vs IPSA», y las acciones con peso, una barra de retorno (verde
  sube, rojo baja; escala común a todo el video, y una marca negra en la punta si la barra se sale) y el retorno.
- Abajo, la rentabilidad acumulada desde el primer mes del video, que se va dibujando hasta el mes del cuadro,
  con ejes fijos para todo el video.

Usa el orden, la cantidad de acciones y la casilla IPSA de la pantalla. Cada AFP queda siempre en el mismo lugar,
como en el video del Ranking. La grabación dura lo mismo que el video: conviene dejar la pestaña visible.

Cuidados:

- **Precio vs dividendos.** El IPSA de EODHD es el índice de **precio**, sin dividendos, y la rentabilidad de
  las carteras incluye dividendos. La comparación favorece a las carteras en unos 2 % a 4 % al año.
- **De dónde sale el IPSA.** Es la serie `INDX:SPIPSA`, que se baja en Monedas e índices › EODHD. Si no está
  bajada, la comparación no aparece.
- **El rezago es real.** Pese a los dividendos, el total AFP del fondo A rindió menos que el IPSA en la mayoría
  de los años. Se revisó con precios de EODHD para 2023–2024: la misma cartera da 9,7 % y 4,8 %, frente a 11,8 %
  y 3,6 % del cálculo, así que el rezago no es un error de cálculo. Viene de la composición: más peso en LTM,
  Enel Américas y retail, y menos en bancos que el índice.

**Archivos y CSV.** Se guardan junto al parquet consolidado `consolidado_afp_rentabilidad.parquet` (por mes, fondo
y AFP) y `consolidado_afp_rentabilidad_detalle.parquet` (por acción, con sus eventos como filas de nivel 1). Se
rearman al consolidar CarterasAFP, o al consultar si cambiaron los dividendos, eventos, alias o precios corregidos de
la base (~30 s). Enlaces para bajarlos en CSV al final de la pestaña.

Comparado con la tabla de Retornos (precio SAFP ajustado), el retorno por acción coincide (diferencia mediana 0);
difiere en ~1 % de los casos, en general porque aquí se cuenta un evento que allá no (dividendos en acciones,
emisiones de pago, repartos de capital).

## AFP › Rentabilidad diaria (SAFP)

La rentabilidad de la pestaña Rentabilidad, día a día. La cartera de acciones (ACC) de cada AFP al cierre del mes
anterior se mantiene con **los mismos nominales** y se valoriza cada día hábil con el precio SAFP. Los dividendos y
eventos entran el primer día en que la acción queda ex, es decir, el día siguiente a su fecha límite. El total AFP
suma las carteras de todas las AFP del fondo. Hay datos desde 2001, cuando empiezan los precios SAFP diarios; cada
fondo empieza cuando tuvo acciones.

**Fechas de mercado.** El precio SAFP de un día es el del **día hábil anterior**: con él se valoriza el fondo ese
día. Se verificó contra el IPSA: con la misma fecha la correlación diaria es 0,04, y corrida un día, 0,85. Por eso
la pantalla muestra cada retorno en la fecha de mercado, el día en que ocurrió, y así se compara con el IPSA. El CSV
trae las dos fechas: `fecha` (valorización, la de las carteras) y `fecha_mercado`.

**Días estimados.** Después de la última cartera publicada, esa cartera se mantiene congelada y se valoriza hasta el
último día con precios SAFP. Esos días se marcan como estimados: en el gráfico, una línea vertical marca dónde
empiezan. Cuando se consolida una cartera nueva, el archivo se rearma completo y los días estimados se reemplazan por
los calculados con la cartera real.

**Pantalla.**

- Fondo y rango de fechas, con atajos (1M, 3M, 6M, año actual, 1A, 3A, 5A, todo).
- Gráfico **acumulado** desde el primer día del rango, con el IPSA, o **diferencia contra el IPSA** en puntos.
- Tabla por AFP: acumulado, anualizado (solo con un año o más), volatilidad anual, máxima caída, mejor y peor día,
  correlación, beta y tracking error contra el IPSA, y diferencia con el IPSA.

**Validación.** Mes a mes, por AFP:

- **Control 1, contra la mensual.** Los días del mes encadenados tienen que dar la rentabilidad mensual (tolerancia
  0,01 pp). Una acción sin precio un día queda en su último valor, como en la valorización del fondo, así que el
  encadenado cuadra; solo difiere cuando la mensual deja fuera una acción sin precio final. Con los datos de hoy
  cuadra el 99,2 % de los meses × AFP.
- **Control 2, contra EODHD.** La misma cartera, con los precios de cierre ajustados de EODHD (bolsa SN) en las
  fechas de mercado. Como SAFP no usa precios de cierre, la diferencia normal del mes es de unos 0,5 pp (p90
  1,3 pp desde 2015): ok hasta 1,5 pp y revisar hasta 3 pp. Hay que mirar también la cobertura EODHD, porque
  EODHD no tiene todas las acciones chicas.
- **Cobertura.** Fracción del valor que tuvo precio SAFP ese día. Bajo 95 % se marca.
- **Acciones con diferencias.** Acciones cuyo retorno del mes con SAFP y eventos difiere en más de 5 pp del de
  EODHD. Es lo primero que hay que mirar cuando el control 2 marca un mes: un precio SAFP malo (se corrige en
  Precios corregidos) o un dividendo o evento mal cargado.

**Actualización.** El archivo `consolidado_afp_rentabilidad_diaria.parquet` (por fondo, AFP y día, más
`…_alertas.parquet`) se rearma completo, en ~1 minuto, cuando cambia algo de lo que usa: carteras, dividendos,
eventos, alias, precios corregidos, precios SAFP o precios EODHD de Chile. Esto pasa:

- al **consolidar CarterasAFP**, después de la rentabilidad mensual;
- en el **job diario de precios SAFP**, después de consolidar los precios: agrega los días estimados nuevos;
- y, si nada de eso corrió, al abrir la pestaña.

## AFP › Rentabilidad con precios de cierre

Las pestañas **Rentabilidad (cierre)** y **Rent. diaria (cierre)** son iguales a las de SAFP: misma cartera, mismos
eventos, mismo video, IPSA, estadísticas y validación. Lo único que cambia es el precio de cada acción en cada fecha
de mercado, que se busca en este orden:

1. el cierre del **boletín bursátil** de ese día, también con condición N;
2. el cierre de **EODHD** de ese día, sin ajustar (`close`), porque los dividendos y eventos ya los suma el cálculo;
3. el **último cierre del boletín** anterior, aunque sea viejo (acciones ilíquidas);
4. el precio **SAFP del día hábil siguiente**, que trae los precios del mercado de ese día.

Si la acción cambió de nombre, primero se busca el nombre nuevo. El precio inicial del mes también es un cierre, no
el precio informado en la cartera, así que el valor inicial difiere un poco del de la AFP. Si una acción no tiene
precio en ninguna fuente al inicio, se usa el de la cartera.

- **Boletines.** Empiezan el 20-ene-2016. Hasta 2015, las fuentes son EODHD (dos tercios del valor) y SAFP.
- **Cuál es la fuente de cada precio.** En la pestaña mensual, cada panel dice qué fracción del valor final salió de
  cada fuente. Junto a la acción, una letra indica la fuente del precio final cuando no es el boletín del día:
  E = EODHD, A = boletín anterior, S = SAFP, C = cartera.
- **La diaria.** Usa el calendario de los boletines y EODHD, con fechas de mercado: no hay desfase de un día. Contra
  el IPSA, la correlación diaria es 0,98 y el tracking error 3,6 % (con SAFP, 0,88 y 8,4 %).
- **Control 3 en la validación.** Compara el mes con la rentabilidad con precios SAFP. Difieren porque SAFP va un día
  atrás y no es un cierre, sobre todo en meses volátiles. Por ejemplo, en marzo 2020 el fondo A da −18,9 % con
  cierres y −25,2 % con SAFP, contra −15,4 % del IPSA.
- **Control 1 antes de 2014.** Hay meses que no cuadran, porque algunas acciones no tienen precio en ninguna fuente al
  cierre del mes: la mensual las deja fuera y la diaria las mantiene en su último precio.

Lo que estos precios dejaron a la vista: en **abril 2016** falta en la base la división de Enersis en Enersis
Américas y Enersis Chile. Está el cambio de nombre ENERSIS → ENERSIS-AM, pero no las acciones de Enersis Chile
recibidas, así que el mes da −39,5 % para ENERSIS con cierres. Con SAFP no se notaba, porque las carteras aún la
valorizaban a 186. Hay que cargar esa división en las acciones corporativas.

**Archivos.** Se guardan como `consolidado_afp_rentabilidad_cierre*.parquet` y
`consolidado_afp_rentabilidad_diaria_cierre*.parquet`. Se rearman igual que los de SAFP y, además, cuando cambian los
boletines o los precios EODHD de Chile. El job diario del boletín agrega los días nuevos de la diaria con cierres.

## AFP › Consultar agregada

Muestra los cuadros de la cartera agregada (lo que baja ConsolidaAfp, desde 2008/09). Se elige:

- **Cuadro**: los ~30 cuadros de la Superintendencia (p. ej. 9 = acciones nacionales por fondo, 2 = cartera por
  AFP). Los derivados que hasta 2012-03 eran los cuadros 25 y 26 aparecen dentro del 27 y 28, para que la serie
  siga; el 25 y 26 empiezan en 2012-04 (inversión en el extranjero por emisor).
- **Sección** (si el cuadro se divide): Total, Fondo A…E, tipo de emisor, moneda.
- **Medida**: millones de US$, millones de $, porcentaje, % sobre el emisor, tasa, plazo (según el cuadro).
- **Columnas**: fondos, AFP, instrumentos o zonas; por defecto TOTAL; «Todas» = sin filtro.
- **Desde / Hasta** (por defecto los últimos 12 meses; «Solo un mes» y «Todo»), y texto que busca en la glosa o el
  nemotécnico.

Con **un mes** se ve el cuadro como lo publica el sitio (glosas × columnas). Con **varios meses**, una fila por
glosa (y columna, si hay varias) con los meses en las columnas y la variación del primer al último mes en los
montos. Botón para bajar la tabla en CSV. Se muestran hasta 500 filas.

Glosas repetidas: el XML no tiene jerarquía, así que la misma glosa puede aparecer dos veces (ACC en instituciones
financieras y en empresas; DERIVADOS nacional y extranjero). Se les agrega el contexto entre paréntesis, el grupo
(`SWAP NACIONAL DE MONEDA › BANCO X`), la unidad (`BCS · UF`) o el nemotécnico, siempre igual en todos los meses
para que la serie no se corte. La primera consulta de un cuadro tarda 1 a 4 s; después queda en memoria.

## Intradía (velas de EODHD, EE. UU.)

Nueva fila de pestañas **Intradía**. Plan, costos y piloto en `intraday_plan.md`.

- **Descarga:** se elige qué bajar (líquidas en 1 min, poco transadas en 5 min, todas en 1 hora, o tickers a mano), las
  fechas y un tope de tickers. **1. Calcular costo** muestra tickers, ventanas, llamadas, días de cuota y GB estimados
  sin gastar nada, y cuántas ventanas ya bajadas no se repiten (y cuántas llamadas se ahorran). El filtro de liquidez
  (transado mínimo y máximo en US$ millones/día) es editable en cada grupo; **2. Descargar** pide confirmación. Cada consulta cuesta 5 llamadas y trae una ventana fija (1 min:
  120 días; 5 min: 600; 1 h: 7.200), así que se pide la más larga y no se repite lo ya bajado. Deja 10.000 llamadas
  libres cada día y, si se acaba la cuota, espera a la renovación y sigue. **Tope diario propio:** por omisión 50.000
  llamadas intradía por día GMT (campo «Tope de llamadas por día»; 0 = sin tope; el valor por omisión se cambia con
  `INTRADAY_DAILY_CAP` en `.env`). Cuenta también lo gastado antes hoy; al llegar al tope espera a las 00:02 GMT y sigue
  (con 50.000/día, la descarga grande de ~564.000 llamadas toma ~11 días). Se puede detener. Un solo job a la vez.
- **Calidad datos (paso 1):** revisa lo ya descargado y registra los **saltos** de más de 5 % entre dos velas seguidas
  del mismo día (tabla `eodhd.intraday_anomaly`). «Revisar» lee las velas guardadas (sin gastar cuota ni tocarlas); se
  puede limitar a unos tickers, a un tope o a una fecha. Cada salto es de un tipo: **fuera de escala** (precio a más de 30 %
  del cierre diario de ese día: error casi seguro), **pico** (se deshace en la vela siguiente) o **salto de nivel**. La tabla
  se filtra por tipo, sesión (pre, regular, post), estado y ticker. Al elegir una fila salen tres gráficos: el día anterior,
  el día del salto y el siguiente, con el salto marcado, el cierre diario, la sesión regular y el volumen. Se puede marcar
  **reportado** o **descartado (es real)** y dejar una nota. Las velas no se modifican; el plan de normalización está en
  `intraday_plan.md`.
- **Cobertura:** por ticker, ventanas con datos, vacías y con error, velas y rango. «Con error» se vuelve a pedir en la
  próxima descarga. Clic en un ticker lo abre en Ver.
- **Ver:** velas de un ticker (hora UTC), con volumen. «Mostrar» agrega a 5 min, 15 min, 1 h o 1 día sin gastar cuota;
  en automático agrega hasta que quepan 1.500 velas. «Ajustar por splits» usa `eodhd.split` (EODHD entrega el intradía
  sin ajustar).
- **Dónde se guarda:** `/mnt/data/mdhub_intraday/{intervalo}/{TICKER}/{año}.parquet` (cambiar con `INTRADAY_DIR`). En
  Postgres solo queda `eodhd.intraday_window` (qué ventanas se pidieron).

## Opciones (SPY y sectores del S&P)

Fotos diarias de las cadenas de opciones de SPY y los 11 ETF sectoriales, desde Yahoo (el plan EODHD no las incluye).

- **Resumen**: una fila por símbolo con volumen, open interest, put/call e IV, comparados contra otra fecha guardada.
- **Cadena**: un vencimiento, con gráfico por strike (open interest, volumen, precio o IV) y la tabla calls | strike | puts.
- **Tomar foto ahora** guarda la del último día hábil; con el mercado abierto solo desde 20 minutos antes del cierre.
- La captura diaria (15:45 de Nueva York) está encendida (`options_auto`); requiere la app encendida. Si estaba
  apagada a esa hora, se recupera al arrancar, mientras no haya abierto la sesión siguiente.
- Las fechas marcadas **parcial** se reconstruyeron: solo contratos transados y aún listados, sin OI, bid/ask ni IV.
- Carga de CSV de una descarga manual: `app.ingest.options_yahoo.load_files(db, carpeta)`.
- **Exportar CSV** (en Cadena, junto al precio): todos los strikes del vencimiento y la fecha elegidos, con calls | strike |
  puts (open interest, volumen, IV, bid, ask, último). Si hay una fecha en «Comparar con», agrega las mismas columnas con
  sufijo `_cmp`. Separador `;`, coma decimal y BOM (como Monedas e índices); el enlace admite `sep=,` para punto decimal.
  La IV queda en blanco donde no hay bid/ask, porque la de Yahoo ahí no sirve.
- **Probabilidad**: cómo el mercado ve el futuro del subyacente, a partir de las opciones de un vencimiento (densidad
  neutral al riesgo, método Breeden-Litzenberger). Superpone la densidad de varias fechas (por defecto la última, hace 7 días
  y hace 1 mes) y muestra, con deltas contra «hoy»: rango de ±1σ, percentiles, probabilidad de caer más de 2 %, 5 % o 10 %
  y de subir más de 2 %, 5 % o 10 %, y asimetría. Las fechas reconstruidas (parcial) usan precios del último trade y pocos
  strikes: sirven de referencia, pero son más ruidosas.
- Reconstruir días pasados: `app.ingest.options_yahoo.backfill_hist(db, días, símbolos)` arma una foto `yahoo_hist` con el
  historial diario de los contratos que Yahoo aún lista. Nunca pisa una foto `yahoo`.

### Radar (Opciones › Radar)

Muestra cómo cambia, de un día al otro, la distribución de precios que descuentan las opciones. Usa solo fotos completas
(`yahoo`, con bid/ask); las reconstruidas quedan fuera. Es la distribución del mercado (incluye el premio por cubrirse),
no la probabilidad real. Las opciones se tratan como europeas y solo se usan las fuera del dinero.

- **Reporte** (arriba): una lectura en palabras, por ejemplo «Terminar bajo 95% del forward: 6,1% → 7,9%», con cuánto del
  cambio es desplazamiento del forward y cuánto cambio de forma, cuántos strikes, vencimientos y sectores se movieron en el
  mismo sentido, volumen y OI de la zona, VIX y contexto, y si el cambio persistió al día siguiente. Termina con una
  etiqueta: *Dentro del ruido*, *Movimiento del subyacente*, *Cambio amplio de percepción de riesgo*, *Probable demanda
  puntual*, *Cambio localizado sin flujo anómalo* o *Mixto*. Se puede elegir símbolo, vencimiento y nivel (−10, −5, −2, +2,
  +5, +10% del forward).
- **Mercado**: VIX, IV de SPY a 1 y 3 meses (y su razón), IV menos volatilidad realizada de 20 días, correlación implícita
  entre los sectores (pesos aproximados en `app/analysis/sector_weights.py`, revisar cada trimestre) y un ranking de ETF por
  cambio de su cola bajista.
- **Todos los vencimientos** de un día: abanico de percentiles (hoy contra la fecha de comparación) y tabla con IV ATM,
  movimiento esperado (straddle), probabilidades de las colas ±5% y ±10%, skew y curvatura a 25 delta. Los cambios en negrita
  superan la banda de ruido (2× el ruido del spread, mínimo 0,5 pp). Clic en una fila abre el detalle.
- **Detalle de un vencimiento**: curvas de densidad o acumulada en precio fijo o relativo al forward, descomposición del cambio
  en desplazamiento y forma, colas en desviaciones, IV por strike y flujo (volumen y OI) en las colas.
- **Qué no dice**: no se sabe quién compró (agresor): para eso hacen falta trades con su lado (por ejemplo ThetaData u OPRA).
  El OI que informa Yahoo es el del cierre anterior, así que su cambio de hoy refleja lo transado ayer.
- **Calidad**: cada vencimiento lleva una marca *ok* o *baja* (pasa el mouse para ver el motivo): pocos bid/ask, spread ATM
  sobre 15%, foto tomada después del cierre, pocos strikes, 3 días o menos, plazo largo o ex-dividendo cerca del vencimiento.
- La foto de las 15:45 de Nueva York se adelanta en los días de cierre anticipado (por ejemplo 24-dic): se toma a las 12:45.

**Open interest (panel «Open interest», bajo Mercado).** Para SPY y cada sector muestra, en el vencimiento más cercano a 30 y a 90 días
(el mismo en los dos días, solo strikes presentes en ambos), el cambio del OI de puts y calls, de los puts bajo 95 % del spot y los calls sobre
105 %, la razón puts/calls y cuánto del volumen del día previo quedó como posición abierta. Un clic en la fila abre los strikes con más cambio.
Cómo leerlo:
- Yahoo entrega el OI del cierre anterior, así que el cambio de hoy contra ayer es lo operado **ayer**.
- Sube el OI: se abrieron posiciones (compra y venta a la vez); no dice si fue compra o venta ni quién. Baja: se cerraron o vencieron.
- Es útil junto con el cambio de la cola: si la cola se encareció y el OI de puts bajo 95 % subió con volumen, hay posiciones nuevas de cobertura
  (más creíble que sea demanda real de protección); si se encareció sin que el OI se mueva, fue ajuste de precios de los market makers.
- **Lectura conjunta** (tabla sobre el panel de OI): cruza, por ETF a ≈30 días, el cambio de la cola bajista de la sesión previa con el cambio del OI de
  hoy (que recoge esa misma sesión) y da una lectura: cobertura nueva probable, solo ajuste de precios, cierre de posiciones, etc. El cambio de la cola de
  hoy queda sin confirmar hasta que mañana se publique su OI.
- Si el OI es idéntico al día anterior, Yahoo no lo había actualizado (pasó el 24-dic) y el panel lo avisa.

**Sondeo intradía de Yahoo.** Cada 15 minutos (07:00 a 19:45 de Nueva York, días hábiles de NYSE) el servidor baja las 12 cadenas. Siempre guarda en
`option_probe`, por símbolo y vencimiento, los totales de OI y volumen, el precio y una huella del OI (sirve para saber cuándo Yahoo actualiza el OI).
Con el mercado abierto (de la apertura al cierre, cierres anticipados incluidos) guarda además la cadena completa en `option_intraday_snapshot` /
`option_intraday_quote` (≈20 mil filas por pasada, ≈540 mil por día). **Retención: 30 días.** Cada noche a las 03:30 de Nueva York se borra lo más
antiguo de esas dos tablas (las fotos diarias `option_snapshot` no se borran nunca). Estado estable ≈1,5–2 GB. Una pasada tarda ≈1,5 minutos.
Se activa con `options_auto`, igual que la foto de las 15:45.

### Intradía (Opciones › Intradía)
Elige símbolo, día y vencimiento (por defecto el más cercano a 30 días, o «Todos»). Muestra el precio del subyacente por pasada, el volumen acumulado de
puts y calls, el volumen nuevo de cada pasada separado en compra y venta estimadas (por zona: puts bajo 95 %, calls sobre 105 % o todos), un resumen
del día, los strikes con más volumen nuevo y el OI y la IV ATM por pasada.
- **Estimación de lado.** El volumen que sube entre dos pasadas se atribuye a compra si el último precio operado quedó en el 30 % superior del
  bid/ask, y a venta si quedó en el 30 % inferior. Si el último trade no es de ese intervalo, o no hay bid/ask, queda «sin clasificar». Es una señal de
  sesgo, no el dato de agresor real: Yahoo entrega solo el último trade de cada contrato.
- El OI no cambia durante la sesión; lo que se mueve es el precio y el volumen.

## Macro (página `/macro`, en construcción)

Módulo de datos macroeconómicos de EE. UU. FRED es la fuente central; los precios de mercado (DXY, monedas, oro, plata,
cobre, S&P 500, Nasdaq 100, Dow Jones, IWM, VIX) se leen de lo que ya baja EODHD, sin copiarlos. El índice Russell 2000
viene de Yahoo (`^RUT`; EODHD no lo tiene) y se guarda en `macro.observation`.

**Clave.** `FRED_API_KEY` en `.env` (gratis, en fred.stlouisfed.org › My Account › API Keys). Nunca se muestra.
Configurable también: `MACRO_HISTORY_START` (por omisión 1990-01-01) y `FRED_MAX_REQUESTS_PER_MINUTE` (100; FRED permite 120).

**Catálogo.** `app/ingest/macro_catalog.py`: 83 indicadores (69 de FRED, 14 de EODHD) en 9 categorías, con su código
FRED y una nota cuando hay sustituto o limitación. No disponibles gratis y su sustituto: ISM → encuestas de la Fed de
Filadelfia y Nueva York; Consumer Confidence y Leading Index de Conference Board → los de la OCDE; ventas de casas usadas
de NAR → solo 12 meses en FRED; spreads ICE BofA → FRED limita a ~3 años (para historia larga: BAA10Y y AAA10Y de
Moody's). La confianza del consumidor de la OCDE dejó de actualizarse en ene-2024.

**Revisiones (modelo ALFRED).** Cada valor se guarda con el período en que estuvo vigente (`realtime_start`,
`realtime_end`). Una revisión agrega una fila y cierra la anterior el día antes: nada se pisa.
- `full`: todos los vintages de ALFRED (empleo, IPC, PIB, ventas…). Se puede saber qué se sabía en cada fecha.
- `current`: valor vigente, y desde la primera descarga cada revisión (NFCI y series OCDE, que revisan toda su historia).
- `none`: mercado diario sin revisiones (tasas, spreads, petróleo); se asume publicado el día hábil siguiente.
- Fecha de publicación de una observación = su primer `realtime_start` (vista `macro.observation_first`). Para
  observaciones anteriores al primer vintage de ALFRED esa fecha es la del primer vintage, no la real: se marca.
- **Backtests:** usar solo valores con `realtime_start` ≤ la fecha simulada; nunca `observation_latest`.

**Actualización automática.** Dos tareas en Configuración (hora de Chile): `Macro (FRED)` todos los días a las 06:30 y
`Macro: calendario de publicaciones` los lunes a las 06:50. Se pueden apagar, cambiar de hora y ejecutar a mano como las de EODHD;
la ejecución es un job `macro_update`/`automation` con su historial. Si la app estuvo apagada, se recuperan al arrancar.
La actualización solo baja una serie si FRED la modificó después de la última descarga buena (≈1 llamada por serie sin
cambios y 2–3 si cambió); las series de mercado diarias piden solo las últimas semanas. No usa cuota de EODHD.

**Calendario** (`GET /api/macro/calendar`): fechas de publicación de FRED (IPC, empleo, PCE, PIB, ventas minoristas,
solicitudes de desempleo, JOLTS, etc.) y reuniones del FOMC (página oficial de la Fed, con su marca de proyecciones).
FRED anuncia solo unas semanas hacia adelante: si una publicación no tiene fecha futura, queda «aún no publicada» y
no se estima. No hay consenso de analistas (sin fuente gratuita fiable): no se muestra ni se inventa.

**Datos atrasados** (`GET /api/macro/health`): series sin datos, con el último intento con error o más atrasadas de lo
esperable para su frecuencia (el límite suma el largo del período y el rezago normal de publicación).

**Tablas** (esquema `macro`): `source`, `indicator`, `observation`, `calculation`, `release`, `release_date`, `calendar_event`, `update_log`;
vistas `observation_latest` y `observation_first`.

**Actualizar.** `POST /api/macro/update` (todo, o `{"category": "labor"}`), `POST /api/macro/update/{code}`; corre como
job `macro_update` (pestaña Jobs) y no se solapa con otro. Solo baja una serie si FRED la actualizó después de la última
descarga buena. Historial por serie: `GET /api/macro/update-history`. La actualización completa recalcula al final los
indicadores derivados, el régimen y el riesgo de recesión; `POST /api/macro/calculate` los recalcula solo con lo ya
guardado (sin llamar a FRED).

### Cálculos, régimen y riesgo de recesión (fase 3)

**Cálculos** (`macro.calculation`, versión 1; categoría «analysis» del catálogo). 111 series derivadas de las descargadas:
variación anual y mensual, anualizadas a 3 y 6 meses, medias móviles, cambios a 4 semanas, regla de Sahm, retornos
mensuales de mercado, deuda/PIB, déficit/PIB (12 meses), intereses/ingresos y liquidez neta. Se consultan con
`GET /api/macro/calculations?indicator=CPI&calc=YOY`. Usan el valor vigente (son descriptivos); solo el régimen y la
recesión son «punto en el tiempo». Valores comprobados contra cifras conocidas: IPC anual jun-2022 ≈ 9 %, PIB real
2T-2020 −28 % anualizado, Sahm ago-2024 0,57, empleo abr-2020 −20,5 millones, M2 anual feb-2021 +26,8 %.

**Liquidez** (`GET /api/macro/liquidity`): M2, activos de la Fed, reservas, TGA, ON RRP, tasas y la **liquidez neta**
(activos de la Fed − TGA − ON RRP, miles de millones de USD). Es una aproximación de uso en el mercado, no una medida oficial.

**Régimen** (`GET /api/macro/regimes`): Goldilocks / Reflación / Estanflación / Recesión según la **dirección** del
crecimiento (producción industrial, ventas minoristas, empleo, solicitudes de desempleo invertidas, Filadelfia, U. de
Michigan, permisos) y de la inflación (IPC, IPC subyacente, PCE subyacente, inflación implícita 10 años, petróleo). Cada
puntaje es el promedio de z-scores del cambio a 6 meses frente a los 10 años previos; la respuesta trae cada componente con su
valor, z, peso y contribución, y marca `ambiguous` si el puntaje más débil está cerca de cero. No predice nada.

**Riesgo de recesión** (`GET /api/macro/recession-risk`): puntaje de 0 a 100, **no es una probabilidad**. Promedio ponderado
de 7 componentes (curva 10a−3m, regla de Sahm, solicitudes iniciales y continuas, Filadelfia en lugar del ISM, cambio de
la U. de Michigan, cambio del spread Baa); cada uno es lineal entre un valor «sin riesgo» y otro de «riesgo máximo»
(los umbrales vienen en la respuesta). Si falta más del 40 % del peso, no hay puntaje. Se valida contra las recesiones
NBER (2001, 2008, 2020): con rezagos de publicación aproximados el puntaje promedia 65 en recesión y 17 en expansión,
AUC 0,89 para «recesión en curso o dentro de 6 meses»; con solo vintages reales de ALFRED (desde 1998), AUC 0,85. En 2020
la señal llega con la recesión (no la anticipa); en 2001 y 2008 aparece entre 0 y 2 meses antes o al inicio. Hay 14 meses
sobre 50 fuera de las recesiones (falsas alarmas).

### Página `/macro` (fase 4)

Se abre en `http://localhost:5173/macro` (misma app; enlace «← mdhub» para volver). Tiene dos pestañas.

**Macro dashboard.** Régimen actual (cuadrante crecimiento/inflación con la huella de los últimos 12 meses y sus componentes),
puntaje de recesión con su historia, validación y componentes, la lectura de liquidez y tarjetas por categoría (liquidez,
inflación, empleo, crecimiento, tasas y condiciones financieras, mercado/dólar/oro). Cada tarjeta muestra el último valor,
el anterior y su cambio, fecha del dato, fecha de primera publicación, tendencia (▲▼ contra 3 observaciones atrás; no
dice si es bueno o malo), fuente y frecuencia; las series de ingreso de precios (IPC, M2…) se muestran como variación
anual. Clic en una tarjeta la abre en el explorador.

**Research dashboard.** Lista con búsqueda y filtro por categoría; hasta 6 series a la vez; períodos 1/5/10/20 años o todo;
transformaciones (nivel, variación anual, variación del período, diferencia); base 100; sombreado de recesiones NBER;
descarga CSV; comparaciones históricas listas (M2 vs S&P 500, liquidez neta vs S&P 500, curva vs desempleo, inflación vs
tasa de la Fed, dólar vs oro, tasa 10 años vs inflación implícita, HY vs VIX, puntaje de recesión vs desempleo). No hay doble eje:
con escalas muy distintas se avisa y se usa base 100 o variación anual. Ficha del indicador (descripción, fuente,
próxima publicación, revisiones primera publicación → vigente, cálculos que se pueden agregar) y calendario económico.

**API** (`/api/macro/…`): `dashboard`; `indicators` y `indicators/{code}`; `observations?codes=CPI,M2.YOY&start=&end=&transform=level|yoy|pct|diff&asof=&limit=&offset=&max_points=&format=csv`
(`CODIGO.CALCULO` pide un cálculo; `asof` entrega lo que se sabía ese día).

### Calendario económico, consenso e ISM (fase 5, EODHD)

Tabla `macro.economic_event` (+ `economic_event_version`, una fila cada vez que cambian el dato, el consenso, el anterior o la
fecha de un evento): calendario de EE. UU. de EODHD **desde enero de 2019** (antes no hay nada; se probó 2000–2018) hasta
~60 días adelante, con dato publicado, consenso de analistas (`estimate`), anterior e importancia. El consenso viene solo en
una parte de los eventos (en los principales —ISM, empleo, IPC, PIB— casi siempre): donde falta se deja vacío, nunca se
completa. Los eventos anteriores a oct-2025 no traen `id`; se les arma una clave propia.

- **Actualización.** Cada corrida completa de la tarea macro (diaria, 06:30 Chile) pide de 35 días atrás a 60 adelante (≈ 4 llamadas
  a EODHD) y recalcula las series ISM. `POST /api/macro/events/load` completa el historial: una llamada por mes no cargado.
- **Series ISM.** `ISM_MFG_PMI` e `ISM_SERVICES_PMI` (valores publicados, 50 = sin cambio, desde 2019; ISM renombró la de servicios
  en 2023: se unen). Comparados con el ISM publicado coinciden (p. ej. abr-2020 41,5; mar-2020 49,1; mar-2019 55,3).
- **Índice regional compuesto vs ISM.** Sobre 96 meses (2019–2026) la correlación de niveles con el ISM manufacturero es 0,80
  (0,50 en cambios mensuales; R² 0,64 en una regresión simple): sigue la dirección pero no es el ISM ni está calibrado a él.
- **API.** `GET /api/macro/events?start=&end=&importance=high,medium|all&type=` y `GET /api/macro/surprises?n=` (dato − consenso de
  las publicaciones clave y cuántas veces superó / quedó bajo el consenso). En la página: panel «Sorpresas» en el tablero y los
  próximos eventos de alta importancia con su consenso en el calendario del Research dashboard.

### Mercado: amplitud, put/call, valoración, TGA diaria y entornos (fase 5)

- **Miembros del S&P 500** (`macro.index_member`): composición histórica de EODHD (GSPC.INDX, 924 períodos; una empresa que sale
  y vuelve tiene dos). Se actualiza cada lunes con la tarea «Macro: calendario de publicaciones» (1 consulta de fundamentales).
  Antes de ~2012 la lista está incompleta (304 miembros en 2001, 404 en 2008).
- **Amplitud** (`SP500_BREADTH`): % de miembros sobre su media de 200 y de 50 días, avances/declives y su línea acumulada,
  nuevos máximos y mínimos de 52 semanas, con los miembros de cada fecha. Cobertura de precios < 80 % antes de dic-2017
  (faltan las historias de 243 empresas que salieron del índice); la cobertura de cada día se guarda (`COVERAGE`).
  Comprobado: 0,7 % sobre la media de 200 días el 20-nov-2008, 2,7 % el 23-mar-2020, 95 % en abr-2021.
- **Put/call** (`PUT_CALL`): volumen y open interest de puts / calls de SPY y de los 11 sectores, de las cadenas diarias de
  Yahoo (captura de las 15:45 NY: volumen parcial). Historia desde el 21-dic-2026. No es el total de Cboe.
- **Valoración** (`SP500_VALUATION`, `GET /api/macro/valuation`): P/E forward y de 12 meses agregados (Σ capitalización / Σ
  utilidades), rendimiento de utilidades, prima de riesgo contra el Tesoro y los TIPS a 10 años, revisiones de la utilidad
  estimada del próximo año (30 y 90 días), recompras y dividendos. Una empresa por CIK (GOOG/GOOGL una vez). Es una foto de
  las fichas de EODHD (bajadas en fechas distintas); la historia se arma con cada foto nueva.
- **TGA diaria** (`TGA_DAILY`, fuente Tesoro de EE. UU., API pública sin clave): saldo de cierre diario desde oct-2005.
  Comprobado: su promedio de 7 días corridos coincide al millón con la serie semanal de FRED en las 1.107 semanas. La liquidez
  neta ahora resta la TGA del mismo miércoles (antes, el promedio semanal): cambió entre 0 y ~30 mil millones.
- **Entornos** (`GET /api/macro/environments`, panel en el tablero): exceso mensual promedio sobre SPY de sectores, estilos,
  bonos largos y oro el mes siguiente a cada régimen y a cada nivel de riesgo de recesión (punto en el tiempo, 1996–2026), con
  número de meses, % de meses sobre SPY y estadístico t. La mayoría de las diferencias no son significativas (|t| < 2).

**Punto en el tiempo.** Para una fecha solo entra lo publicado hasta ese día (con las revisiones conocidas entonces); las
series de mercado se consideran publicadas el día hábil siguiente. Hay dos variantes: `strict` (solo vintages de ALFRED;
solicitudes desde 2009, Filadelfia desde 2015) y `approx` (donde ALFRED no llega, usa el rezago típico de publicación con
el valor actual, que pudo revisarse). Las series que solo guardan su valor vigente (NFCI, OCDE, NBER) no son estrictamente
punto en el tiempo; NBER solo se usa para validar, no para calcular el puntaje.

## Configuración (descargas automáticas)

Botón **⚙ Configuración** arriba a la derecha. Todas las horas son de Chile (America/Santiago) y siguen el cambio de hora.

- **Descarga bulk diaria (US y SN)**: precios, dividendos y splits por día; salta lo ya descargado, usa el calendario de
  feriados de cada bolsa y recupera hasta las últimas N sesiones pendientes. Costo: 100 llamadas por consulta.
- **Monedas e índices**: vuelve a bajar las series fijas y todo FOREX/INDX que ya esté en la base (~46 llamadas).
- **Estados nuevos (fundamentales)**: por defecto solo los jueves; empresas que reportaron en los últimos 7 días.
- Por tarea: encender/apagar, hora, días, parámetros, **Guardar** y **Ejecutar ahora** (muestra antes el costo en llamadas
  y pide confirmar).
- Por defecto las tres corren a las 05:45. Si la app estaba apagada, al arrancar recupera lo que tocaba (hasta 3 días atrás).
- **Historial**: cada corrida con hora, estado, resumen y el log completo desplegable; se actualiza solo cada 10 s.
