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
