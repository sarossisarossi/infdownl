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
