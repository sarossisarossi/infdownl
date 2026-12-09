# Guía de uso — precios SAFP y retornos (actualizado 2026-11-27)

Web en `http://localhost:5173` (arrancar con `./start.sh`). Pestañas nuevas:

| Pestaña | Para qué |
|---|---|
| **Price + CA** | Precio diario SAFP crudo, ajustado (splits, liberadas, divisiones) y ajustado + dividendos (retorno total). Columnas Factor, Origen (qué nemo aportó el día en series empalmadas) y Corrección. Abajo, la tabla de ajustes con estado "aplicado / no aplicado: motivo". |
| **Renombres** | Candidatos a cambio de nombre detectados y alias registrados (botón Anular). Un alias une la serie vieja con la nueva. |
| **Términos** | Fecha de término de acciones que dejaron de transarse (precio congelado). Los meses posteriores no cuentan en retornos. |
| **Retornos** | Retorno total mensual. Vistas: *Por acción* (año × mes), *Por año* (acciones × 12 meses + año; oculta las sin variación), *Por mes*, *Extremos* (umbral %). Botón **Recalcular ahora**. Se recalcula solo los días 1–5 de cada mes a las 7:30. |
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
