# mdhub

Unified ingestion, extraction, and storage platform for Bolsa de Santiago daily
bulletins — a modular monolith replacing the overlapping `mmp`/`datappl`
scripts with one FastAPI service, a Postgres database, an in-process job
runner, and a React UI.

See `/mnt/data/projects/DEVELOPMENT_PLAN.md` for the full architecture
writeup, rationale, and day-by-day build log.

## Architecture at a glance

- **FastAPI** app (`app/`) exposing `/api/*` — documents ledger, background
  jobs, pipeline triggers, schedule config.
- **PostgreSQL** (`docker-compose.yml`) via SQLAlchemy 2.0 + Alembic.
- **In-process job runner** (`app/jobs/`): a bounded thread pool backed by a
  `jobs` table, plus an APScheduler cron for the unattended daily pipeline.
  Manual API triggers and the cron both submit through the same
  `submit_job()` call, so they're indistinguishable once queued.
- **Domain packages** (`app/ingest`, `app/extract`, `app/store`) are plain
  Python with no FastAPI imports — routers and the job runner both call into
  them the same way.
- **React + Vite** UI (`web/`) — Run / Documents / Jobs tabs.

## Prerequisites

- Python 3.10+
- Docker (for Postgres, and for frontend tooling — see below)
- **Node.js is not required locally.** This machine doesn't have Node
  installed (and apt's only candidate, Node 12, is too old for Vite), so all
  frontend commands here run through the `node:20-alpine` Docker image
  instead. If your machine already has a modern Node (18+), you can drop the
  `docker run` wrapper and use `npm` directly from inside `web/`.

## First-time setup

```bash
cd /mnt/data/projects/mdhub

# Backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env   # edit if your Postgres/paths differ

# Database
docker compose up -d
alembic upgrade head

# Frontend dependencies (via Docker, see Prerequisites above)
docker run --rm -v "$(pwd)/web":/app -w /app node:20-alpine npm install
```

## Running it

Two processes, in separate terminals:

```bash
# Backend (FastAPI + job runner + scheduler), from mdhub/
source .venv/bin/activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

```bash
# Frontend dev server, from mdhub/ (proxies /api to localhost:8000)
docker run --rm -v "$(pwd)/web":/app -w /app --network host node:20-alpine npm run dev
```

Then open http://localhost:5173.

`--network host` is required on Linux so the containerized Vite dev server
can reach the backend at `127.0.0.1:8000` on the host — without it, that
address would resolve inside the container instead.

## Day-to-day use

- **Run tab**: trigger a date-range download, process all pending documents,
  run today's full pipeline, rescan `filesbb` for files not yet registered,
  upload a bulletin manually, or toggle/edit the daily-pipeline cron schedule.
- **Documents tab**: the ledger — every PDF's status (`downloaded` →
  `extracted` → `loaded`, or `error` with a reason), filterable by status,
  with a per-row reprocess button.
- **Jobs tab**: history of every background run, auto-refreshing while
  anything is pending/running, with a log tail per job.

The daily pipeline runs unattended on the configured cron (default: weekdays
18:30) as long as the backend process is running — it downloads that day's
bulletin and processes the full backlog, so a missed day (holiday, the site
not having published yet) gets picked up automatically the next time it runs.

## One-time historical backfill

The archive already on disk (`datappl/data/filesbb`, ~2,567 bulletins back to
2016) isn't downloaded through mdhub, so it needs a one-time pass to get
registered and loaded:

```bash
source .venv/bin/activate
python scripts/backfill.py
```

Safe to re-run — registration is deduplicated by file hash, and loading is an
idempotent upsert keyed by `(business_date, stock_id)`. A large run can take
tens of minutes (PDF table extraction dominates); it commits progress
per-document, so interrupting and re-running picks up where it left off.

Actual result from backfilling the full archive (2,567 files, 2016–2026):
**2,318 loaded (90.3%), 249 flagged for manual review (9.7%)**, producing
219,872 price rows across 334 tickers. Breakdown of the flagged ones (from
`error_detail`, all fail safely rather than loading wrong numbers):

| Cause | Count |
|---|---|
| PyMuPDF's column clustering splits or merges a cell on a sparse page (e.g. a ticker name spanning two cells) | 207 |
| A numeric cell has two values merged together (same root cause, different symptom) | 29 |
| PDF has no page containing the expected header text at all | 8 |
| Corrupted/truncated download — PyMuPDF can't open the file as a PDF | 3 |
| No table detected on any candidate page | 2 |
| A single day (25-Jan-2023) shipped a genuinely different 14-column bulletin format | 1 |

None of these are extraction bugs being silently papered over — each is a real
anomaly in the source data (a PDF layout quirk, a bad download, or an actual
one-off format change), caught and flagged rather than guessed at. Review
flagged documents from the Documents tab and reprocess or hand-correct as
needed.

## Testing

```bash
source .venv/bin/activate
python -m pytest app/tests/ -v
```

Tests run against the same local Postgres as development (no separate test
database yet) — see `app/tests/test_bulletin_loader.py` and
`test_jobs_runner.py` for how they stay isolated from real archived data
(synthetic tickers/far-future dates, or a re-saved copy of a fixture PDF so
its hash doesn't collide with an already-registered real file).

Frontend: `docker run --rm -v "$(pwd)/web":/app -w /app node:20-alpine npm run build`
type-checks and production-builds the UI.

## What's not built yet

- SAFP portfolio ingestion (`app/ingest/safp.py` doesn't exist yet) — deferred
  per the migration plan; the bulletin pipeline was the priority.
- Analysis/regression module (port of `datappl`'s trading-signal simulator).
- Job cancellation — the thread-pool runner has no cooperative cancellation;
  not needed yet since jobs run in single-digit seconds outside of a bulk
  backfill.
- Auth — none. This is a single-user localhost tool.
