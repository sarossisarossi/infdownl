# Ramas de git

| Rama | Estado | Qué contiene |
|---|---|---|
| `master` | consolidada | Hasta `opcionesan` (fusionada el 2026-12-29, `7441e87`). |
| `addbordedcases` | antigua | Extractor JSON en Python (`834a886`). |
| `adddividend` | **cerrada el 2026-12-02**: funciona; no se toca salvo correcciones | Todo lo de abajo. |
| `fundamental` | en curso (desde `adddividend`); commit `9ab8015` el 2026-12-04 | Descarga de los datos fundamentales de las compañías (EODHD). |
| `afp` | **cerrada el 2026-12-15** (desde `fundamental`, 2026-12-04) | Carteras AFP: consolidación de `chistAFP*` y consulta (fila de pestañas AFP); fuentes de precio y emisiones de pago; Estados nuevos (fundamentales). |
| `intraday` | **en curso** (desde `afp`, 2026-12-15) | Descarga de datos intradía de EODHD (EE. UU.) a Parquet en un disco aparte; fila de pestañas Intradía. |
| `opcionesan` | fusionada en `master` el 2026-12-29 (desde `intraday`, 2026-12-24) | Análisis de opciones: Radar (cambio diario de la distribución implícita, OI, lectura conjunta), sondeo cada 15 min de Yahoo, cadenas completas intradía con 30 días rodantes y pestaña Opciones › Intradía. Migraciones `b3d9f1a7c5e2` y `c4e0a2b8d6f3`. |
| `macro` | **en curso** (desde `master`, 2026-12-29) | Módulo Macro (FRED/ALFRED, esquema `macro`, página `/macro`). Migraciones `d5f1b3c9e7a4`, `e6a2c4d8f0b5`, `f7a3d5b9c1e6`. Fases 1–2 confirmadas; fase 3 (cálculos, régimen, recesión) confirmada y en `origin/macro`; fase 4 (página `/macro`) confirmada; fase 5 en curso (calendario EODHD, índice regional; migraciones `a8b4c6d0e2f7`, `b9c5d7e1f3a8`). |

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
- Pestaña Rentabilidad: `app/afp/rentabilidad.py` (cálculo puro `stock_month`/`compute`, archivos guardados con
  huella del parquet y de los eventos de la base, se rearman al consolidar o al consultar si cambiaron), endpoints
  `/api/afp/rentabilidad?fondo=&mes=`, `/api/afp/rentabilidad/serie?fondo=`, `/api/afp/rentabilidad/export`.
  Gráfico de líneas compartido en `web/src/components/AfpLinesChart.tsx`.
- Pestaña Rentabilidad diaria: `app/afp/rentabilidad_diaria.py` (usa `rentabilidad._Ctx` y `stock_month`; días
  estimados con la última cartera; `fecha_mercado` = día SAFP anterior; controles contra la mensual y contra
  EODHD SN; alertas por acción). Se rearma en `afp_consolidate` y en `safp_download` (`_rentabilidad_diaria` en
  `app/jobs/pipelines.py`). Endpoints `/api/afp/rentabilidad/diaria?fondo=&desde=&hasta=`, `/diaria/control?fondo=`,
  `/diaria/export`. Página `web/src/pages/AfpRentDiariaPage.tsx`.
- Fuente de precios `fuente=safp|cierre` en las dos (`rentabilidad.FUENTES`, clase `rentabilidad.Cierre`: boletín →
  EODHD close → boletín anterior → SAFP del día siguiente). Archivos con sufijo `_cierre`. Pestañas
  `afp_rent_cierre` y `afp_rent_diaria_cierre` (mismas páginas con `fuente="cierre"`). `daily_pipeline` (boletín)
  rearma la diaria con cierres.
- Sección Monedas e índices (pestañas EODHD = descarga y Visualización = `MercadoVerPage`, endpoint
  `/api/eodhd/mercado/diaria`): `app/ingest/eodhd_mercado.py` (series fijas, calculadas BRLCLP/MXNCLP),
  endpoints `/api/eodhd/mercado`, `/mercado/descargar`, `/mercado/serie`, `/mercado/export`. El job `eodhd_eod`
  acepta `items` ([[bolsa, código], …]) para bajar de varias bolsas. `INDX` registrada como bolsa virtual
  (`VIRTUAL_EXCHANGES` en `app/ingest/eodhd.py`). Tests en `app/tests/test_eodhd_mercado.py`.
- Sección Análisis › Monto transado por sector: `app/analisis/monto_transado.py` (SQL por acción con LATERAL,
  deshace el ajuste de splits del volumen, días atípicos aparte), API `app/api/analisis.py` (`/api/analisis/monto/…`),
  job `analisis_monto` (migración `c3f6a9d2e5b8`), salida `data/analisis/monto_transado_{BOLSA}.parquet`
  (setting `analysis_dir`). Tests en `app/tests/test_analisis_monto.py`.
- Análisis › Señal semanal por sector: el SQL del monto agrega también por semana (GROUPING SETS mes/semana, con
  último adjusted_close), `app/analisis/senal_semanal.py` (agregado semana × sector × mercado con retornos
  ponderados por el monto de la semana anterior, z sin mirar el futuro, persistencia con intervalo de Wilson,
  estimación vs prueba), salida `monto_semanal_{BOLSA}.parquet` y `monto_semanal_top_{BOLSA}.parquet`;
  API `/api/analisis/semanal/…`. VERSION del cálculo = 4. Tests en `app/tests/test_senal_semanal.py`.
- Para volver a `fundamental`: `git switch fundamental`; los valores `afp_consolidate` y `afp_agregada` del enum de
  jobs quedan (no molestan).

### `afp`, cierre 2026-12-15: lo agregado al final

- Retornos por fuente de precio (`fuente` en `safp_monthly_return`: afp, boletín, eodhd, consolidada; migración
  `d4a7b0e3f6c9`), pestaña Precios › Fuentes de precio (comparación, desglose del factor por día, Emisiones de pago).
- Emisiones de pago ajustadas (valor n·máx(S − K, 0), valor a mano con nota en `valor_derecho`; migración `e5b8c1f4a7d0`).
- EODHD › Estados nuevos (`app/store/fund_updates.py`, tabla `eodhd.fund_update_attempt`, migración `a6c2e9d4b8f1`,
  copias con fecha en `data/raw/eodhd_fund/history/`).
- Para volver a `fundamental` desde aquí hay que bajar tres migraciones: `alembic downgrade e3a7c9d1f5b8` (o la que
  corresponda a esa rama) o restaurar un respaldo.

## `intraday`

Descarga de velas intradía de EODHD (1 min, 5 min y 1 hora; EE. UU.), guardadas en Parquet en un disco aparte
(`/mnt/data/mdhub_intraday`, configurable). Plan y costos en `intraday_plan.md`.
