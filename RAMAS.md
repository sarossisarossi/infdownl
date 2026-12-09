# Ramas de git

| Rama | Estado | Qué contiene |
|---|---|---|
| `master` | base | Commit inicial (`2377bc8 init`). |
| `addbordedcases` | antigua | Extractor JSON en Python (`834a886`). |
| `adddividend` | **cerrada el 2026-12-02**: funciona; no se toca salvo correcciones | Todo lo de abajo. |
| `fundamental` | en curso (desde `adddividend`); commit `9ab8015` el 2026-12-04 | Descarga de los datos fundamentales de las compañías (EODHD). |
| `afp` | **en curso** (desde `fundamental`, 2026-12-04) | Carteras AFP: consolidación de `chistAFP*` y consulta (fila de pestañas AFP). |

## `adddividend`: qué incluye (hasta el 2026-12-02)

- **Dividendos y acciones corporativas** del extractor JSON, con su registro de cambios (`dividend_change_log`):
  carga manual, overrides de clasificación y de derechos preferentes, alias de nemos (`nemo_alias`).
- **Precios SAFP**: descarga diaria, consolidación, precios corregidos (`price_override`), ajuste por splits y
  divisiones, fechas de término.
- **Retornos mensuales** (retorno total) con job programado y pestaña Retornos; skill `/revisar-extremos`.
- **EODHD** (esquema `eodhd`):
  - lista de bolsas y tickers (vigentes y deslistados);
  - precios por ticker y dividendos por ticker (el relleno `99999.99999` se anula en la vista
    `eodhd.dividend_clean`);
  - descarga bulk por día (precios, dividendos, splits) con calendarios NYSE y Bolsa de Santiago;
  - cuota diaria con renovación a medianoche GMT.
- `CLAUDE.md` (reglas: `.env` no se lee ni se muestra), `USER_README.md`, `pending.md`.
- Migración de alembic al cierre: `d8f4b2c6e0a3`.

Para volver a la versión que funciona: `git switch adddividend`. Ojo: git guarda el código, no la base. Si
una rama nueva agrega migraciones, al volver hay que bajar la base con `alembic downgrade d8f4b2c6e0a3` o
restaurar un respaldo.

## `fundamental`

Descarga de datos fundamentales de las compañías desde EODHD. Plan aprobado: `fundamental_plan.md`.

- Tablas `eodhd.fund_*` (migración `e3a7c9d1f5b8`), descargador `scripts/eodhd_fund.py`
  (`app/ingest/eodhd_fund.py`), servicio Docker `eodhd-fund` (perfil `fund`), pestañas EODHD › Descarga fundamentales y Ver fundamentales
  (migraciones `e3a7c9d1f5b8` y `f5c9e1a3b7d2`).
- Probe: `docs/eodhd_fundamentales_probe.md`.
- Para volver a `adddividend`: `alembic downgrade d8f4b2c6e0a3` (quita las tablas `fund_*`; el valor `eodhd_fund`
  del enum de jobs queda) o restaurar
  `data/backups/mdhub_pre_fundamental_20261202_1959.dump`.

## `afp`

Carteras de los fondos de pensiones, traído de `orchestrator/workspace/AfpBdPython` (ese proyecto queda como
archivo; no se sigue modificando).

- Código en `app/afp/` (consolidación incremental, extracción y `service.py` para la API), API `app/api/afp.py`,
  job `afp_consolidate` (migración `a1f4c7e2d9b6`), pestañas AFP › CarterasAFP y Consultar. Tests en `app/tests/afp/`.
- Datos: origen `/mnt/data/projects/AfpAnalisis/chistAFP*` (solo lectura), salida en `AfpAnalisis/output`
  (configurable con `AFP_ROOT`).
- Pestaña ConsolidaAfp: cartera agregada de spensiones.cl (`app/afp/agregada.py`, job `afp_agregada`, migración
  `b2e5d8f1a4c7`). Copia solo ACC del parquet de carteras para consultas rápidas.
- Pestaña Consultar agregada: `app/afp/agregada_query.py` (catálogo de cuadros, etiquetas de glosas, series por mes),
  endpoints `/api/afp/agregada/cuadros` y `/serie`.
- Pestaña Ranking acciones: `app/afp/ranking.py` (ranking e inversión activa), endpoints `/api/afp/ranking?fondo=&mes=`
  y `/api/afp/ranking/activo?fondo=`; dibujo y exportación en `web/src/lib/afpRanking.ts`.
  Inversión activa guardada (`build_activo_files`, llamada al final de la consolidación) y CSV en
  `/api/afp/ranking/activo/export?tabla=resumen|acciones&fondo=`.
- Para volver a `fundamental`: `git switch fundamental`; los valores `afp_consolidate` y `afp_agregada` del enum de
  jobs quedan (no molestan).
