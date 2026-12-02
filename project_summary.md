# mdhub — resumen del proyecto

Herramienta personal para curar datos de acciones chilenas y calcular retornos. FastAPI + PostgreSQL +
React/Vite, en `/mnt/data/projects/mdhub`, rama `adddividend` (sin commitear al 2026-11-27).

## Qué hace

1. **Dividendos y acciones corporativas**: carga los JSON de la Bolsa de Santiago que captura la extensión de
   Firefox (`/mnt/data/projects/fedivbs/dividend-capture-ext/` → `/mnt/data/projects/datappl/data/dividendosbolsa/`),
   los clasifica (provisorio, definitivo, split, liberadas, emisión de pago, división…) y permite revisarlos a
   mano con registro de cada cambio.
2. **Precios SAFP**: lee el parquet consolidado de precios diarios (acciones `ACC`), aplica correcciones
   manuales (`price_override`), une series por cambios de nombre (`nemo_alias`) y canjes, y ajusta por splits,
   liberadas, divisiones y dividendos.
3. **Retornos mensuales totales** (dividendos reinvertidos) para todas las acciones SAFP, en
   `safp_monthly_return`; job mensual automático.

## Piezas principales

| Área | Archivos |
|---|---|
| Lectura SAFP con correcciones | `app/ingest/safp_consolidar.py`, `app/store/safp_prices.py` |
| Ajuste por acciones corporativas | `app/store/price_adjust.py`, `app/store/price_links.py` |
| Retornos | `app/store/monthly_returns.py`, `app/api/returns.py`, job en `app/jobs/pipelines.py` |
| Calidad / detectores | `app/store/price_quality.py` (picos), `rename_candidates.py`, `end_dates.py` |
| Dividendos | `app/extract/dividendos.py`, `app/store/dividendos_loader.py`, `app/api/dividends.py` |
| Registro manual exportable | `app/store/manual_registry.py` → `manual_overrides/manual_registry.json` |
| API SAFP | `app/api/safp.py` |
| Web | `web/src/pages/*` (Retornos, Términos, Precios corregidos, Renombres, Dividends…) |
| Revisión de extremos | skill `.claude/skills/revisar-extremos/`, `scripts/extremos_contexto.py` |

## Principios

- Nunca se borran ni se editan datos originales: overrides, exclusiones y `revoked_at`; todo cambio manual en
  `dividend_change_log`.
- Una sola serie de retornos por papel (la del nombre vigente).
- Un evento que no calza con los precios no se aplica y queda listado con el motivo.

## Documentos

`pending.md` (estado y pendientes) · `continueprompt.md` (prompt para retomar) · `USER_README.md` (guía de
uso) · `docs/CHANGELOG_DIVIDENDOS.md` (historial de dividendos) · `README.md`.
