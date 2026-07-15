# Current Development Plan — Dividends UI tab (branch `adddividend`)

Status snapshot saved 2026-07-13 so work can resume after a restart.

## Goal

A new **Dividends** tab in the existing mdhub web UI (React 19 + TS + Vite,
plain CSS in `web/src/index.css` — **no Tailwind**), visually consistent with
the existing tabs (Run / Documents / Jobs / Analysis). It must let the user:

- see overview stats + type breakdowns (same numbers as the psql checks in
  `USER_README.md`)
- browse/filter dividends (ticker, tipo, date range, fx_pending, source) with
  pagination and **client-side CSV export**
- see a per-ticker dividend timeline chart (SVG, existing chart chrome +
  `--chart-*` CSS variables, `niceTicks.ts`)
- work special cases: corporate actions pending review (manual_review +
  unresolved counterparties), resolve inline (spinoffs like
  ENERSIS → 0.5 ENELAM + 0.5 ENELCHILE, name changes LAN → LTM as
  exchange_other 1×1), mark reviewed and/or save as override
- add manual dividend rows and classification overrides
- trigger the existing `load_dividendos` pipeline with `JobWatcher`

User decisions (from AskUserQuestion): full CRUD backend scope; edit model =
overrides + resolve special cases + manual dividend rows + equity
conversions/name changes; viz = stat tiles + type breakdown + per-ticker
timeline + exportable table.

## DONE ✅

### Backend (all committed to working tree, tests green)

- `app/api/dividends.py` (new router, mounted in `app/main.py`):
  - `GET /api/dividends/summary` — totals, manual_review_pending, fx_pending,
    unresolved_counterparties, override counts, by_dividend_type,
    by_action_type
  - `GET /api/dividends` — filters nemo/tipo/date_from/date_to/fx_pending/
    source, pagination, returns `{total, rows}` (max limit 10000)
  - `GET /api/dividends/nemos` — distinct tickers having dividends
  - `GET /api/dividends/types` — dividend_types + corporate_action_types codes
  - `POST /api/dividends` — manual row: `classification_source='manual'`,
    `source_file='manual_ui'`, auto dedup_seq (max+1 per natural key),
    creates stock if missing (origin='manual')
  - `GET /api/dividends/corporate-actions` — filters nemo/action_type/
    `pending_only` (pending = reviewed_at null AND (manual_review OR
    unresolved counterparty)); rows carry `counterparty_resolved` flag
  - `PATCH /api/dividends/corporate-actions/{id}/review` — sets provided
    fields, `classification_source='manual'`, `reviewed_at=now` (survives
    reloads via loader's WHERE classification_source != 'manual')
  - `GET/POST/DELETE /api/dividends/overrides` and
    `GET/POST/DELETE /api/dividends/corporate-actions/overrides` — POST
    normalizes descrip via `normalize_descrip`, counterparty via
    `normalize_nemo`; DELETE takes `?descrip_norm=` query param
- `app/api/schemas.py` — added TypeCount, DividendsSummary, DividendOut,
  DividendListOut, DividendCreate, CorporateActionOut/ListOut/ReviewRequest,
  DividendOverrideIn/Out, CorporateActionOverrideIn/Out
- `app/tests/test_api_dividends.py` — 8 tests, all pass; full suite 51 pass.
  Pattern: TestClient + real dev DB + synthetic ticker ZZAPIDIVTEST +
  far-future dates + cleanup in finally.
- Smoke-tested live: summary shows 5665 dividends / 387 corp actions /
  3 manual_review_pending / 47 unresolved counterparties → 50 pending cases.

## DONE ✅ — frontend + verification (completed 2026-07-13)

All items below are implemented and verified: `tsc -b && vite build` passes,
oxlint clean (0 warnings), full backend suite 51 tests green, live round-trip
of override create/delete + summary counts confirmed through the Vite proxy,
chart hue validated light+dark via the dataviz palette validator (docker
node). Not yet committed to git.

### Original plan (implemented as written, details below)

1. `web/src/lib/api.ts` — add types (DividendRow, DividendList, CorpAction,
   CorpActionList, DividendsSummary, overrides) + api functions mirroring the
   endpoints above.
2. `web/src/lib/DividendTimeline.tsx` — NEW SVG chart component.
   **dataviz skill was loaded; design decided:**
   - Form: single-series columns from baseline 0 (paid_amount vs fec_lim),
     time-scaled X with year ticks, `niceTicks` for Y
   - Single hue `var(--chart-series-price)` (project's existing validated
     palette; light/dark auto via CSS vars); **no legend** (single series —
     title names it)
   - Bars thin (2–4px, cap 24px), 4px rounded data-end / square baseline;
     hairline solid gridlines `var(--chart-gridline)`; axis text muted tokens
   - Hover: transparent hit rect ≥24px wide per mark snapping to nearest
     event; tooltip via existing `.chart-tooltip` CSS — value leads (strong),
     then date, tipo, descrip secondary; React textContent-safe by default
   - Table view = the browse table on the same page (satisfies a11y rule)
   - NOTE: `node` not on PATH; validator can be run via docker node:20-alpine
     if needed — but colors are the project's existing dataviz palette, no new
     hues introduced.
3. `web/src/pages/DividendsPage.tsx` — NEW page, sections in existing style
   (`section > h2/h3`, `form.inline`, `button.primary/secondary`, tables,
   `.badge-*`, `.muted`, `.error-text`):
   1. Overview — stat tiles + two type-breakdown tables side by side
   2. Browse dividends — filter form, table, pagination (limit 100
      prev/next), Export CSV button (fetch filtered limit=10000, build Blob)
   3. Timeline — shows when a nemo filter selected (DividendTimeline)
   4. Special cases — pending corp actions table with inline resolve form
      (action_type select, ratio_new/ratio_old, counterparty_nemo; buttons:
      "Save & mark reviewed" = PATCH, "Save as override" = POST override);
      badges: `.badge-error` for manual_review, `.badge-pending` for
      unresolved counterparty, `.badge-loaded`/succeeded for reviewed
   5. Add — manual dividend form + override forms (dividend / corp action)
   6. Reload — trigger `api.triggerLoadDividendos()` (POST
      /pipelines/load_dividendos, needs adding to api.ts) + `JobWatcher`;
      muted note "overrides apply on reload"
4. `web/src/App.tsx` — add `{ id: 'dividends', label: 'Dividends' }` tab +
   render `<DividendsPage />`.
5. `web/src/index.css` — add minimal `.stat-tiles` / `.stat-tile` (grid of
   bg-alt rounded panels, value semibold ~1.5rem, label muted small) and
   `.split-2` (two-column grid, collapses on narrow screens); reuse existing
   variables only.
6. Verify (task #4): typecheck+build via
   `docker run --rm -v "$(pwd)/web":/app -w /app node:20-alpine npm run build`;
   exercise endpoints live; check page at localhost:5173 (tmux session
   `mdhub-verify` runs postgres/pgweb + uvicorn :8000 + vite :5173;
   restart with `./startverification.sh`).

## Key repo facts (re-derived, save re-reading)

- Loader idempotency: upsert on natural keys `uq_dividend_natural_key`
  (stock_id, fec_lim, descrip_vc, dedup_seq) / `uq_corp_action_natural_key`;
  `WHERE classification_source != 'manual'` protects manual rows. Overrides
  keyed by `descrip_norm` are applied during load (`_apply_*_overrides`).
- `normalize_nemo`: upper + space/underscore runs → `_`. `normalize_descrip`:
  upper + collapse whitespace.
- Dividend type codes: provisorio, definitivo, adicional, eventual, optativo,
  generico, reparto_capital. Corp action codes: rights_issue, bonus_issue,
  merger, spinoff, forward_split, exchange_other, stock_dividend_inkind,
  reverse_split, manual_review.
- Frontend has NO Tailwind/router/chart lib — hand-rolled SVG
  (`RegressionChart.tsx`), one CSS file, tab switching via useState.
- Dev stack: `./startverification.sh` / `./closeverification.sh`; frontend
  npm via `docker run --rm -v "$(pwd)/web":/app -w /app --network host
  node:20-alpine npm run dev` (no local Node).
- Git: branch `adddividend`, remote origin adddividend; master behind.
  Backend work NOT yet committed.
