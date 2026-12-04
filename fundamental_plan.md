# Plan: fundamentales EODHD (rama `fundamental`)

Aprobado el 2026-12-02. Rama: `fundamental` (sale de `adddividend`, ver `RAMAS.md`).

## Estado (2026-12-02)

Hechas F0 a F4 y F6, y `refresh` de F5 (sin `--bulk`). Probado con 3 empresas reales (AAPL, SQM-B, ENRNQ) y
en Docker. **Falta lanzar la carga histórica** (la lanza el usuario).

Cambios respecto del plan original, por lo que mostró el probe (`docs/eodhd_fundamentales_probe.md`):

- El probe se hizo antes que la migración, para definir las columnas con los nombres de campo reales.
- Sin `refresh --bulk`: `bulk-fundamentals` responde 403 con este plan.
- Un 404 y una ficha vacía también cobran 10 llamadas; ~27% de las deslistadas US vienen sin estados.
- Deslistadas US: no hay fecha de deslistado ni precios bajados; se ordenan por la fecha de su último
  dividendo (más reciente primero) y después por código.
- Moneda por período en `fund_statement` (COPEC y SQM-B reportan en USD; MELON mezcla).
- Caja: se usa `cash` (viene mucho más que `cashAndEquivalents`).
- `--force-tickers` quedó como `--force` (con `--scope tickers` o en `refresh`).
- Servicio Docker con perfil `fund` (no arranca con `docker compose up` ni `start.sh`).
- Migraciones: `e3a7c9d1f5b8` (tablas) y `f5c9e1a3b7d2` (job `eodhd_fund`).
- 2026-12-03: a pedido del usuario, dos pestañas en vez de una: **Descarga fundamentales** (elegir bolsa →
  compañías, como Descarga dividendos; corre como job del backend con el mismo código) y **Ver fundamentales**
  (bolsa → compañía → ficha con gráficos de resultados, márgenes, balance, caja y deuda, flujo de caja,
  acciones y UPA; una compañía a la vez). Respaldo previo: `data/backups/mdhub_pre_fundamental_20261202_1959.dump`.


## Objetivo

Descargar la máxima historia disponible de fundamentales de EODHD y cargarla en PostgreSQL (base `mdhub`,
esquema `eodhd`):

- **Estados financieros:** balance (`Balance_Sheet`), resultados (`Income_Statement`) y flujo de caja
  (`Cash_Flow`), anuales y trimestrales.
- **Además:** Earnings, Highlights, Valuation, SharesStats, Technicals, SplitsDividends (solo el resumen),
  outstandingShares y General (sector, industria, descripción, identificadores).
- **No se descargan:** precios, splits ni dividendos históricos (ya están en `eodhd.eod`, `eodhd.split` y
  `eodhd.dividend`); tampoco Holders ni InsiderTransactions (pesados).

La carga histórica se hace una vez y corre desatendida varios días. Después **no hay actualización
diaria**: solo refrescos manuales de las empresas que uno sabe que reportaron.

## Universo

Sale de `eodhd.symbol` (no se vuelve a descargar la lista). Por defecto solo `Common Stock`;
`--include-preferred` agrega `Preferred Stock`.

| Alcance | Empresas | Llamadas (10 c/u) | Días a 90.000/día |
|---|---|---|---|
| Chile (SN) | 258 (113 vigentes, 145 deslistadas) | ~2.600 | <1 |
| US listados | 17.494 | ~175.000 | ~2 |
| US deslistados | 33.456 | ~335.000 | ~3,7 |
| **Total** | **51.208** | **~512.000** | **~6** |

Preferred Stock US: 495 vigentes y 805 deslistadas (~13.000 llamadas más). El resto de `symbol` US (fondos,
ETF, mutual funds, warrants, etc.) queda fuera.

Orden de la primera corrida (el que sigue `--scope all`): ~20 de prueba → Chile → US listados → US
deslistados, estos del más reciente al más antiguo según el último precio bajado
(`eodhd.eod_download.last_date`).

## Decisiones

1. **Proceso aparte, con el código de mdhub.** Lógica en `app/ingest/eodhd_fund.py`, CLI en
   `scripts/eodhd_fund.py`. Reusa token (`get_settings()`), base (`SessionLocal`) y cuota (`quota_from_user`).
   No es un job del backend: el runner tiene 2 hilos y un job de días ocuparía uno, y el backend se reinicia
   con cada cambio de `.py` (`--reload`), lo que cortaría la descarga. Se corre en un panel de tmux o como
   servicio del `docker-compose.yml` existente (`network_mode: host`, `env_file: .env`,
   `restart: unless-stopped`, `stop_grace_period` amplio).
2. **La cuota real manda.** Antes de cada lote (~50 empresas) se consulta `/api/user` (no cobra). Si quedan
   menos de `--reserve` (por defecto 10.000), pausa hasta la medianoche GMT + 5 min y sigue solo. Así convive
   con las descargas de precios y dividendos del backend. `--max-calls` limita el total de la corrida;
   `--from-date`/`--until-date` definen la ventana en que puede descargar.
3. **Ritmo bajo:** 2 workers, ~60 peticiones/minuto. El tope diario se alcanza en ~2,5 h, así que más
   velocidad no sirve, y se deja libre el límite por minuto para el backend.
4. **Renovación de la cuota:** medianoche GMT (21:00 en Chile en verano, 20:00 en invierno). Se calcula en
   GMT, nunca en hora de Santiago.
5. **Archivos raw como fuente de verdad:** `data/raw/eodhd_fund/{EXCH}/{CODE}.json.gz`, uno por empresa,
   escritos a un temporal y renombrados (nunca quedan a medias). Fuera de git. La carga a la base es un paso
   aparte y repetible sin gastar cuota.
6. **Convenciones del proyecto:** tablas en el esquema `eodhd` por migración de Alembic; clave
   `(exchange_code, code)`; `first_seen_at`, `last_seen_at`, `removed_at`. Nada se borra: un período que
   EODHD deja de entregar se marca con `removed_at`; uno reexpresado se sobrescribe.
7. **Secretos:** el token nunca se registra ni se imprime (en errores se reemplaza por `***`). `.env` no se
   lee. Si el token cambia (HTTP 401), el proceso se detiene y hay que reiniciarlo.
8. **Documentación en español:** `USER_README.md`, `RAMAS.md`, `pending.md` y este archivo.

## No repetir lo ya descargado

- Registro por empresa en `eodhd.fund_download` (estados `pending`, `done`, `no_data`, `error`). Una empresa
  `done` se salta siempre.
- Se marca `done` solo cuando el archivo raw quedó completo. Al cortar y relanzar, solo se repite lo que
  estaba en vuelo.
- **Deslistados: una sola vez.** Ni `fetch` ni `refresh` los vuelve a tocar salvo con `--force-tickers`.
- Vigentes: no se repiten en la carga histórica; solo se actualizan con `refresh`.
- `no_data` (404 o vacío): máximo 3 intentos, separados por un día; después se da por cerrado.
- 429, 5xx y timeouts: reintentos con espera creciente y número limitado de intentos.
- 402 (cuota agotada): pausa hasta la renovación, sin marcar error.
- Ctrl+C o SIGTERM: termina lo que está en vuelo, guarda el estado y sale.

## Tablas (PostgreSQL, esquema `eodhd`)

| Tabla | Contenido |
|---|---|
| `fund_download` | Registro por empresa: estado, código HTTP, intentos, bytes, llamadas, `fetched_at`, `ok_at`, último período con datos, `next_retry_at`, error. |
| `fund_general` | Una fila por empresa. Columnas: sector, industria, GICS (sector, grupo, industria, subindustria), **descripción**, CIK, ISIN, CUSIP, LEI, ticker primario, país, sitio web, empleados, fecha de IPO, cierre fiscal, moneda, deslistada, fecha de actualización de EODHD. El resto de General en `data jsonb`. |
| `fund_statement` | Una fila por (empresa, estado, `yearly`/`quarterly`, fin de período). `statement`: `balance_sheet`, `income_statement`, `cash_flow`. Líneas clave como columnas numéricas; todas las demás en `data jsonb`. `filing_date`, moneda, `source` (`full`/`bulk`), `loaded_at`. |
| `fund_shares` | Historia de acciones en circulación (sección `outstandingShares`), anual y trimestral. |
| `fund_earnings` | Historia de resultados: fecha de reporte, EPS real y estimado, sorpresa. |
| `fund_snapshot` | Lo vigente de Highlights, Valuation, SharesStats, Technicals y SplitsDividends (jsonb), con `fetched_at`. |

**Líneas clave de `fund_statement`** (columnas): ingresos, utilidad bruta, resultado operacional, EBITDA,
utilidad neta, activos totales, pasivos totales, patrimonio, caja, deuda total, acciones en circulación
(`commonStockSharesOutstanding`), flujo operacional, capex, flujo libre, dividendos pagados. La lista final se
ajusta con lo que muestre el probe. Pasar otra línea a columna = recargar desde los raw, sin cuota.

**Por qué tabla ancha y no EAV:** con ~15 años promedio, ~225 filas por empresa → ~11 millones de filas.
Una fila por dato serían ~700 millones. El tamaño del jsonb se estima con el probe; si es grande, se guardan
solo los campos no vacíos.

Acciones en circulación quedan en tres lugares: historia en `fund_shares`, en cada balance de
`fund_statement` y lo vigente (free float, % insiders, % institucionales) en `fund_snapshot`.

Los números que llegan como texto, vacíos o `"None"` quedan en NULL sin fallar.

## CLI (`scripts/eodhd_fund.py`)

| Subcomando | Qué hace |
|---|---|
| `probe` | Fase F1 (abajo). |
| `fetch --scope tickers\|chile\|listed\|delisted\|all` | Descarga a raw. `--tickers A.US,B.US` o `--tickers-file`, `--include-preferred`, `--force-tickers`, `--reserve`, `--max-calls`, `--from-date`, `--until-date`. |
| `load` | De los raw a PostgreSQL, empresa por empresa, upserts idempotentes. |
| `refresh --tickers …` / `--tickers-file` | Vuelve a bajar solo esas empresas vigentes y hace upsert. |
| `refresh --reported-between DESDE HASTA` | Busca en el calendario de earnings las vigentes que reportaron en ese rango; muestra la lista y el costo y pide confirmar (salvo `--yes`). |
| `refresh --bulk --tickers …` | Solo si el probe confirma acceso a bulk-fundamentals (100 + N llamadas por cada 500 símbolos; últimos 4 trimestres y 4 años, `source='bulk'`). |
| `status` | Avance por alcance (listados y deslistados por separado), llamadas de hoy, ETA en días, errores. |
| `verify` | Conteos, muestras comparadas contra los raw, empresas con historia sospechosamente corta. |

## Pestaña EODHD → Fundamentales (solo lectura)

1. **Avance** por alcance: hechos, pendientes, sin datos, con error; llamadas de hoy, cuota que queda,
   próxima renovación, ETA en días. Se actualiza sola.
2. **Vistas de problemas:** errores con su mensaje, `no_data`, historia corta (empresa grande con menos de 3
   años), períodos sin ingresos, balances descuadrados (activos ≠ pasivos + patrimonio).
3. **Buscador** por bolsa, sector, industria, vigente o deslistada.
4. **Ficha de empresa:** datos generales con descripción, acciones en circulación en el tiempo, balance,
   resultados y flujo de caja (anual o trimestral, líneas clave y opción de ver todas), historia de EPS.

Más adelante, si sirve: botón para refrescar unas pocas empresas como job corto del backend.

## Fases

| Fase | Qué | Cuota |
|---|---|---|
| **F0** | Respaldo de la base (`pg_dump` desde el contenedor de postgres, sin leer `.env`). Migración con las tablas nuevas. | No |
| **F1** | Probe con ~20 tickers: AAPL, un deslistado antiguo, una microcap, un ETF, 4 chilenos. Mide costo con y sin `filter`, tamaño raw y gzip, secciones y años que vienen (deslistados y Chile), respuestas vacías/404, acceso a bulk-fundamentals (2 símbolos) y costo del calendario de earnings. Resultados en `docs/eodhd_fundamentales_probe.md` con la estimación final de llamadas, días y disco. | ~500 llamadas |
| **F2** | `fetch` con todo lo de "No repetir lo ya descargado" y la pausa por cuota. | Solo pruebas |
| **F3** | `load`. | No |
| **F4** | `status`, `verify` y la pestaña Fundamentales. | No |
| **F5** | `refresh` (tickers, reported-between y bulk si hay acceso). | Al usarlo |
| **F6** | Servicio Docker; `USER_README.md` con los comandos (lanzar el viernes, ver avance, detener, retomar, refrescar); `RAMAS.md`; `pending.md`. | No |

**Pruebas:** parseo con fixtures recortados del probe; saltar lo ya hecho; reanudar después de un corte sin
archivos corruptos ni trabajo repetido; pausa por cuota simulando `/api/user`.

## Calendario de cuota sugerido

- **2026-12-02:** dividendos US deslistados (~60.500 llamadas). En paralelo: F0, F2, F3; el probe con lo que
  sobre.
- **2026-12-03:** dividendos US vigentes (~50.400 llamadas).
- **Viernes en la noche:** `fetch --scope all`; ~6 días, pausando solo en cada renovación.

La descarga masiva la lanza el usuario; nunca se lanza sola.
