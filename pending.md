# Pendientes — retomar aquí

Actualizado: 2026-11-27. Resumen del proyecto: `project_summary.md`. Detalle y registro de cambios de
dividendos: `docs/CHANGELOG_DIVIDENDOS.md`. Instrucciones para retomar con un asistente: `continueprompt.md`.

## AFP (rama `afp`, 2026-12-04)

- Hecho: fila de pestañas AFP con **CarterasAFP** (antes Consolidar) y **Consultar** (ver `USER_README.md` › AFP).
- Hecho: pestaña **ConsolidaAfp** (cartera agregada de spensiones.cl, 2008/09 en adelante) y copia solo ACC
  (`consolidado_afp_acc.parquet`) que usa Consultar cuando el tipo es ACC.
- Hecho: histórico completo de la cartera agregada (218 meses, 2008-09 a 2026-10, 4,1 millones de valores).
- Hecho: pestaña **Consultar agregada** (2026-12-09).
- Hecho: pestaña **Ranking acciones** (ranking de ACC por AFP para un fondo y mes, con total; 2026-12-09).
- Hecho: inversión activa guardada en `consolidado_afp_inversion_activa.parquet` y `consolidado_afp_peso_activo.parquet`
  (se rearman al consolidar CarterasAFP), con descarga CSV (2026-12-09).
- Hecho: pestaña **Rentabilidad** (cartera ACC a inicio de mes valorizada a fin de mes con dividendos y acciones
  corporativas; guardada en `consolidado_afp_rentabilidad*.parquet`; 2026-12-09).
- Pendiente (Rentabilidad): derechos de suscripción en US$ o UF sin valorar (231 casos). Ya hay USD/CLP en EODHD (FOREX:USDCLP desde 1990);
  la UF de EODHD (CLFCLP) parte en 2025, para lo anterior falta otra fuente;
  cambios de nombre antiguos sin alias (CHILGENER, SOQUIMICHA, ANDINA… casi todos antes de 2001) quedan sin precio
  final; 38 ratios de dividendos en acciones/divisiones guardados al revés en `corporate_actions_review` (la pantalla
  usa el de las carteras y lo avisa; corregirlos en la base requiere decisión del usuario).
- Hecho: pestaña **EODHD › Monedas e índices** (tipos de cambio, DXY, IPSA/IGPA; 2026-12-09).
- Hecho: sección **Monedas e índices** con pestañas EODHD (descarga) y Visualización (gráfico diario con inicio y fin; 2026-12-11).
- [a revisar] Estadísticas de Postgres: `eodhd.eod_price` (157 M filas), `symbol` y `eod_download` nunca tenían
  ANALYZE (el planificador creía 1 fila por ticker y las consultas con cruce tardaban minutos). Se corrió ANALYZE a
  mano el 2026-12-09; revisar por qué autovacuum/autoanalyze no las procesa.
- Hecho: **Análisis › Monto transado por sector** (SN y US; 2026-12-10).
- Hecho: **Análisis › Señal semanal por sector** (2026-12-11).
- Idea: probar la señal semanal también con el monto en dinero (z del monto del sector vs su historia) además de la
  participación, y en EE.UU. contrastar el retorno reconstruido con los índices sectoriales S&P (INDX).
- [a revisar] Monto transado US: cobertura histórica (17.494 de ~51 mil acciones con precios; faltan muchas
  deslistadas) y casos de volumen inflado no detectados (BBD 2002-04). OTC/PINK quedan excluidos por basura.
- [a revisar] Jobs huérfanos: si uvicorn se recarga (--reload) con un job corriendo, el job queda "running" para
  siempre; no hay limpieza al arrancar.
- Hecho: AFP › Rentabilidad compara con el IPSA del mismo período (2026-12-11). Idea: agregar el IPSA al CSV
  resumen y, si EODHD llega a tener un IPSA con dividendos, usarlo.
- Hecho: AFP › **Rentabilidad diaria** con días estimados hasta hoy y validación contra la mensual y EODHD
  (2026-12-11). Ideas: drilldown por acción de un día; estadísticas semanales (los precios SAFP no son de cierre,
  así que la correlación diaria con el IPSA queda en ~0,88).
- Hecho: rentabilidad mensual y diaria con **precios de cierre** (boletín → EODHD → boletín anterior → SAFP),
  2026-12-11.
- Hecho (datos, 2026-12-11): divisiones de abril 2016 y canje de diciembre 2016, cargados a mano y revisados con
  los cierres del boletín:
  - ENERSIS → 1 ENERSIS-AM + 1 ENERSIS-CH, el 20-abr: 184,95 ≈ 97,27 + 88,11. Abril queda en +4,1 % con cierres.
  - ENDESA-AM → 2,8 ENELAM, el 28-dic: 299,98 = 2,8 × 107,14.
- Hecho (datos, 2026-12-14): ENDESA → 1 ENDESA-AM + 1 ENDESA-CH el 20-abr-2016 (892,73 ≈ 623,85 + 281,39), cargado a
  mano. Se borró el canje falso ENDESA → ENELGXCH. Abril 2016, fondo A: +1,59 % con cierres y +1,55 % con SAFP,
  contra +1,64 % del IPSA. De marzo 2016 a febrero 2017, la familia ENERSIS/ENDESA/ENEL no tiene retornos raros:
  las caídas de agosto y septiembre 2016 de ENDESA-CH y ENERSIS-CH son de mercado.
- Corregido (cálculo, 2026-12-14), a raíz de esa revisión:
  - **Diaria.** Una acción que se entrega entera en una división ya no se cuenta dos veces entre el día ex y el
    cierre del mes. Daba +22 % en un día de abril 2016.
  - **Cierre.** El día del cambio de nombre se usa el cierre del nombre viejo, antes que el SAFP del día siguiente
    del nombre nuevo. Daba −4,6 % y +4,6 % el 20 y 21-abr-2016.
- Revisado (2026-12-14): serie ajustada ENERSIS → ENERSIS-AM → ENELAM (Price + CA y Retornos). No había doble
  conteo: la parte de la división hacia ENERSIS-AM se descarta por ser la misma serie. El problema era otro: la
  parte hacia ENERSIS-CH no se aplicaba, porque se validaba con el precio propio de ENERSIS después del cambio de
  nombre (SAFP lo sigue publicando a 186,01 = AM + CH). Corregido en `price_adjust.resolve_events`: las divisiones
  se validan contra la serie empalmada. En las 75 acciones con renombres o canjes, solo cambia este evento. ENELAM
  en abril 2016 pasa de −42,6 % a −6,9 %.
- Pendiente: el −6,9 % de ENELAM en abril 2016 sigue sin ser el retorno real (≈ +2 a +4 %). El primer día ex, SAFP
  valoriza con un reparto teórico: AM 114,58 + CH 71,43. Al día siguiente ya usa precios de mercado: AM 99,82 y
  CH 88,64. Opción: medir el multiplicador de la división con el segundo día ex cuando la serie es SAFP (que va un
  día atrás). Antes de cambiarlo, revisar el efecto en todas las divisiones.
- Hecho (2026-12-14): tabla de Retornos recalculada (270 acciones, 65.290 meses, hasta 2026-11). Cambian ENELAM
  abr-2016 (−42,6 % → −6,9 %) y ENDESA-AM dic-2016 (−1,3 % → −3,4 %); salen 119 meses de ENDESA-AM posteriores al canje.
- Revisión de corporate actions (2026-12-14, solo lectura). Splits, liberadas y divisiones: 286 eventos, 165
  aplicados; de los 121 no aplicados, 106 son anteriores a la serie de precios y 15 caen dentro. Solo 2 distorsionan
  un retorno, ambos por no haber precio de la sociedad entregada:
  - GASCO 2021-07 (GASCOINV, sin precios): −18,8 % en el mes, con −13 % el 29-jul.
  - CGE 2017-01 (CGEGAS, precios desde 2017-08): −29,9 %, caída de 900 a 645 el 31-ene.
  - El ajuste del segundo día ex solo afectaría a ENERSIS: hay 2 divisiones aplicadas y en GASCO 2016 no cambia.
  - ENDESA (nombre viejo) sigue en Retornos con meses en 0 % después de 2016-04: candidata a fecha de término.
- Hecho (datos, 2026-12-14): correcciones SAFP del 21-abr-2016 con el cierre del boletín (ENDESA-CH 623,85,
  ENDESA-AM 281,39, ENERSIS-AM 97,27, ENERSIS-CH 88,11; #32 a #35), alias ENDESA → ENDESA-CH (#39) y sin fecha de
  término en ENDESA. Retornos: ENELGXCH abr-2016 −4,5 % con historia desde 2001; ENELAM abr-2016 +9,3 %. La
  rentabilidad AFP (fondos A a E, SAFP y cierre) no cambia. Reemplaza los pendientes de ENERSIS de arriba.
- Hecho (2026-12-14): Retornos con selector de fuente (`app/store/price_sources.py`, migración `d4a7b0e3f6c9`,
  columna `fuente` en `safp_monthly_return`): EODHD (por defecto en la pantalla), Consolidada, Boletín y AFP.
  Desde 2016 salvo AFP. Sin commit. Limitaciones: EODHD no cubre el 28 % del valor AFP de 2016 (0,4 a 5,6 % desde
  2017) y trae saltos sin ajustar (LTM 2022-09, CAMPOS 2018-05, COPEVAL 2019-06, CEM); el boletín de ESVAL-A salta
  entre 0,001 y 0,03.
- Hecho (2026-12-14): pestaña **Fuentes de precio** (`app/store/price_compare.py`). El «28 % sin EODHD en 2016» era
  un error de medición (no seguía renombres): es 0,14 %. La consolidada cubre el 100 % del valor AFP.
- Saltos contrastados con el boletín: falsos en EODHD CAMPOS 2018-05, COPEVAL 2019-06 y CEM 2021-12; falsos en la
  consolidada INVERNOVA 2016-05 (AFP antiguo) y dudoso ESVAL-A 2017-07 (un solo precio 0,002). 
- **Pendiente, a corregir más adelante** (pedido por el usuario): CGE 2016-10, boletín y consolidada −79 %. Parece el
  canje 4,7339 × 1, que no se ajusta (sin confirmar).
- Por decidir: extender la consolidada antes de 2016; y si la Rentabilidad AFP debe cambiar de orden de precios.
- Test inestable, no relacionado: `test_manual_entry_api.py::test_delete_manual_rows_and_stock_with_audit_and_guards`.
  Lee `dividend_change_log` sin `order_by` y a veces el orden sale distinto.
- Pendiente: pestaña **Performance** (por definir con el usuario; quizás ya cubierta por Rentabilidad).
- Pendiente: consolidar `cartera_mensual_2026.csv`, que cambió desde la última consolidación (2026-11-05).

## Fundamentales EODHD: ficha completa e historial de snapshots (acordado 2026-12-09, después de AFP)

Hoy la ficha se pide con `filter` (`app/ingest/eodhd_fund.py:41`) y tanto el `.json.gz` crudo como
`eodhd.fund_snapshot` se **sobrescriben** en cada descarga: solo queda la última. Decisión del usuario: **no pisar
nada, guardar historial**.

1. Quitar el `filter`: la ficha completa cuesta lo mismo (10 llamadas) y pesa ~3 KB gzip más (probe AAPL: 97 → 100 KB).
   Suma `InsiderTransactions`, `Holders`, `AnalystRatings` y `ESGScores` (confirmar las dos últimas con una ficha real).
2. Crudo con fecha en el nombre (p. ej. `US/AAPL/2026-12-09.json.gz`), sin sobrescribir. ~4,5 GB por vuelta completa.
3. Snapshot histórico: una fila por empresa **y fecha de descarga** (`fetched_at` en la clave) con `highlights`,
   `valuation`, `shares_stats`, `technicals`, `splits_dividends`, `earnings_trend` y `analyst_ratings`. La vista
   "vigente" pasa a ser la última fila de cada empresa.
4. Tablas nuevas `InsiderTransactions` (fecha de transacción y de reporte) y `Holders` (fecha de reporte por
   tenedor), con clave natural para no duplicar entre descargas.
5. `AnalystRatings` de EODHD trae solo promedio (`Rating`, `TargetPrice`) y conteos por recomendación; sin
   máximo/mínimo/mediana ni fecha propia: la fecha de descarga es la única referencia temporal.
6. Las ~47.000 fichas actuales no traen estas secciones: se completan al refrescar cada empresa, o con una vuelta
   completa (~470.000 llamadas, ~5 días). **Preguntar antes** de lanzar la vuelta completa.

## Estado al cierre (2026-11-27)

- Ramas: ver `RAMAS.md`. `adddividend` quedó commiteada el 2026-12-02 (dividendos, precios SAFP, retornos,
  EODHD); el trabajo nuevo va en `fundamental` (datos fundamentales de las compañías).
- Arranque: `./start.sh` (una ventana tmux con 5 paneles: postgres, pgweb, backend, frontend, shell).
  Parada: `./end.sh`. Si al arrancar aparece "no space for new pane", agrandar la terminal.
- Migración actual: `e3a7c9d1f5b8` en la rama `fundamental` (`alembic upgrade head`).

### Datos al 2026-11-27

| Qué | Cantidad |
|---|---|
| Dividendos | 12.727 |
| Acciones corporativas | 1.167 (14 `manual_review`) |
| Alias de nombre vigentes (`nemo_alias`) | 34 (último: #38 BICECORP → BICE) |
| Precios corregidos vigentes (`price_override`) | 1 (PUCOBRE-C 2002-05-30 = 268,86) |
| Fechas de término (`stocks.end_date`) | 0 |
| Retornos mensuales (`safp_monthly_return`) | 270 acciones, 65.175 meses, hasta 2026-10 |
| Registro de cambios | 736 |

## Hecho 2026-11-25 a 27 (precios SAFP y retornos)

- **Retornos mensuales** (retorno total: acciones corporativas + dividendos reinvertidos), tabla
  `safp_monthly_return`, job `monthly_returns` programado (`30 7 1-5 * *`), pestaña **Retornos** (por acción,
  por año, por mes, extremos). Una sola serie por papel (la vigente); se excluyen las que nunca se movieron.
- **Fechas de término** (pestaña Términos) para acciones que dejan de transarse.
- **Precios corregidos** (`price_override`, pestaña Precios corregidos): reemplazar o excluir un día sin tocar
  el parquet SAFP; detector de picos. Todas las lecturas SAFP pasan por `app/store/safp_prices.py`.
- Ajuste de precios: salto de split en dos días (precio intermedio malo) y **divisiones/spinoff** (valor de la
  sociedad nueva a su primer precio; no se aplica si el precio de la madre no cae lo esperado). GASCO 2016 ok.
- Cargado: alias MULTIFOODS→MULTI X, PUCOBRE-A→PUCOBRE, BICECORP→BICE; split MELON 51,97×1 (2011-05-26).
- Skill `/revisar-extremos` (`.claude/skills/revisar-extremos/`) + `scripts/extremos_contexto.py`.

## Hecho 2026-12-01 (EODHD)

- Pestañas en dos filas (Dividendos / Precios). Nueva pestaña **EODHD**: esquema `eodhd` (migración
  `e1a5c7d9b3f2`) con `exchange`, `symbol` y `fetch_log`. Se baja solo con botón: "Actualizar bolsas" y
  "Descargar tickers" por bolsa. `first_seen_at` / `last_seen_at` (fecha del botón) / `removed_at` (si deja
  de venir; se limpia si reaparece). Respuesta vacía = no cambia nada. Token solo en backend.
- Flag `delisted` en `eodhd.symbol` (migración `f2b6d8e0c4a1`): "Descargar" hace 2 llamadas (vigentes y
  `delisted=1`). Al 2026-12-01: SN 146 vigentes + 162 deslistados; US 50.371 + 60.514.
- Ojo: EODHD lista AESANDES de SN como deslistado, con último precio 2024-04-17 (punto 6: candidato a fecha
  de término; SAFP lo sigue publicando congelado).
- Pestañas en tres filas; la tercera es EODHD: **Listas** y **Descarga**. Descarga = precios diarios, historia
  completa (`/api/eod/TICKER.BOLSA`), en `eodhd.eod_price` (upsert, no se borra) + estado por ticker en
  `eodhd.eod_download`. Job `eodhd_eod` (uno a la vez, con "Detener"; el runner ahora respeta `cancelled`).
  Por consola: `scripts/eodhd_eod.py`. Probado: SN CMPC/BCI/AESANDES, US MCD (OHLCV igual al ejemplo de EODHD)
  y 3 deslistados de SN (cancelación). Falta: bajar el resto; US completo es grande (~110 mil llamadas).
- Límite EODHD 1000 llamadas/min: limitador de ventana móvil compartido por todo el backend
  (`eodhd_max_requests_per_minute = 950`, en `.env` se puede cambiar), 16 hilos (`eodhd_eod_workers`), 429 =
  esperar la ventana y reintentar. Guardado con `execute_values` (0,5 s por 7.500 filas). Medido: 12 tickers
  de SN en ~6 s. El script de consola tiene su propio contador: no correrlo junto con una descarga del backend.
  Log de jobs ahora atómico (antes se perdían líneas con varios hilos).
- Pestaña EODHD › **Descarga dividendos** (la de precios pasa a llamarse *Descarga precios*):
  `/api/div/TICKER.BOLSA` va a `eodhd.dividend`, con PK (bolsa, ticker, fecha ex, seq). seq separa dos
  dividendos con la misma fecha ex. Hay `first_seen_at`, `last_seen_at` y `removed_at`: lo que deja de venir
  se marca, no se borra. El estado por ticker va en `eodhd.div_download`. Migración `b5d1f3a7c9e2`, job
  `eodhd_div`, rutas `/api/eodhd/{eod|div}/…` y el mismo motor que los precios (`download_many(kind=…)`).
  Por consola: `scripts/eodhd_eod.py --div`.
  - Probado con SN: CMPC 80, BCI 30, AESANDES 64, FALABELLA 54 y SQM-B 60 dividendos. Repetir la descarga
    no duplicó nada. Un ticker inexistente se rechaza con 400.
  - El usuario bajó SN completo: 308 tickers, 237 con dividendos, 8.197 dividendos.
- Regla automática del valor de relleno `99999.99999`:
  - Se aplica sobre el valor exacto, no con un umbral.
  - Se guarda tal cual. Al leer queda como NULL: en la API (`invalid`) y en la vista `eodhd.dividend_clean`
    (migración `c7e3a9b1d5f4`).
  - Hay un filtro "solo con montos inválidos" y una columna Inválidos.
  - En SN son 8 tickers y 82 montos (70 de ellos también sin ajustar): IVVCL 32, ESTACIONAM 23, IYWCL 13,
    ITAUCL 7, SPORTING 3, HIPICO 2, CFIIMDLAT 1, CFIFALCTAC 1.
  - Aparte: el "sin ajustar" de ITAUCL antes de 2024 viene en la base de acciones actual (×~4.170). Si hace
    falta, se resuelve con un override; por ahora no se hizo nada.

- Pestaña EODHD › **Descarga bulk (por día)**:
  - `eod-bulk-last-day` con los tipos eod, dividends y splits, para un día o un rango, con calendario
    `exchange_calendars` (dependencia nueva): US = XNYS, SN = XSGO, el resto de lunes a viernes.
  - Destino: eod_price, dividend (conserva el `value` ajustado salvo el relleno 99999) y la tabla nueva
    `eodhd.split`. Estado en `eodhd.bulk_download`. Migración `d8f4b2c6e0a3`, job `eodhd_bulk`, endpoint de
    cuota `/api/eodhd/quota`.
  - Medido: cada consulta cobra 100 llamadas, también un sábado vacío. `/api/user` no cobra.
  - Probado con US 2026-11-27: 49.370 precios (solo 2 nuevos; MCD igual que por ticker), 353 dividendos y
    8 splits, 300 llamadas exactas.
  - Costo de historia completa: 27 años son unos 6.800 días × 3 tipos × 100 ≈ 2 millones de llamadas, unos
    20 días de cuota. Por ticker cuesta mucho menos; el bulk conviene para mantener al día.

## Pendientes de precios y retornos (en orden sugerido)

1. ~~Cargar split D&S 4×1~~ **Hecho 2026-12-01**: forward_split 4:1, fec_lim 2004-12-03, cargado en `WMTCL` (id 8747;
   `D&S` no existe en `stocks` y es alias #25 de WMTCL). Dic-2004 pasó de −74,2 % a +3,3 %.
2. **Saltos fuertes sin evento** (buscar en CMF hechos esenciales): INDIVER dic-2014 (×0,018), INFODEMA dic-2020
   (×0,025), COPEFRUT may-2003 (×12), PUCOBRE-C dic-2008/abr-2011 (×8), INDISA may-2004 (×8,4), COVADONGA
   sep-2026 (×21), IPAL mar-2026 (×24,6), COCHRANE nov-2005 (×0,11), TERRANOVA may-2004 (×0,21), MELON mar-2010.
3. **Picos sospechosos** (pestaña Precios corregidos): NAVIERA 2004-08-23, CTC-B 2004-08-27, SQM-A 2018-12-04
   probablemente malos; CONOSUR jun-2004 y MELON abr-2014 parecen acción corporativa faltante.
4. **Emisiones de pago no se ajustan** (LTM 2022, IACSA 2012, EDELPA 2022, CIC 2005, CRUZADOS 2025…) ni
   dividendos en especie (Madeco→INVEXANS 2013) ni fusiones (CGE 2016): siguen apareciendo como extremos.
   Decidir si ajustarlas (valor del derecho / acción entregada).
5. NITRATOS 2026-03-16: reparto de POTASIOS-A no aplicado (el precio no cayó); falta la pata POTASIOS-B.
6. AESANDES congelado en 87,4358 todo 2026: candidato a fecha de término.
7. AGUAS/EMOS alias cruzados (#26, #27): **los revisa el usuario**, no tocar.
8. Detector de renombres: `START_SLACK_DAYS = 7` no detectó MULTIFOODS ni PUCOBRE-A; BICE no se detecta porque
   el nemo nuevo tenía precios viejos congelados. Ofrecido subir a ~15 días (sin respuesta).
9. Ofrecidos sin respuesta: botón "No es renombre", tooltips en Extremos, botón "revisado, es correcto" en
   extremos, buscar BICECORP en Retornos lleve a BICE, relajar `NEMO_PATTERN` en la extensión (proyecto fedivbs).
10. Dividendos: TATTERSALL 2022-04-28 no aplicado (monto ≥ 50 % del precio); 4 nemos sin captura (ISANPA,
    LAFARGE CL, SM UNIMARC, SUD AMER-A); 12 capturas vacías; HF-A/HF-B 2024-05-11 monto US$ 0,00000008171
    (fx_pending, hace fallar `test_extract_no_fx_pending_in_todays_archive`).
11. Pruebas que fallan sin relación: `test_extract_reconciles_total_row_count` (6.052 fijo) y
    `test_delete_manual_rows_and_stock_with_audit_and_guards` (intermitente, `_log_types` sin orden).

## Historial anterior (2026-11-18)

- Migración de entonces: `e7b2c4d9a1f6`.

## Datos (base `mdhub`)

| Qué | Cantidad |
|---|---|
| Dividendos (filas en tabla) | 9.801 (9.782 visibles; 19 excluidas) |
| Dividendos revisados a mano (`manual`) | 550 |
| Acciones corporativas (filas en tabla) | 815 (813 visibles; 2 excluidas) |
| Acciones corporativas `manual_review` | 8 |
| Casos especiales pendientes (vista web) | 102 |
| Registro de cambios (`dividend_change_log`) | 593 |
| Exclusiones de filas (`row_classification_override`) | 21 |
| Overrides de acciones (`corporate_action_override`) | 10 |
| Overrides de dividendos (`dividend_override`) | 0 |
| Capturas vacías (`dividend_source_empty`) | 39 tickers |
| Tickers en `stocks` | 377 (179 con dividendos o acciones) |

## Hecho en esta sesión

- Revisión manual desde `manual_overrides/`: 550 tipos (PROV → provisorio, DEF → definitivo) y
  4 monedas/montos CLP.
- SM-CHILE: pagos en acciones pasan a acciones corporativas (`stock_dividend_inkind`, contraparte
  CHILE); 19 filas de dividendos excluidas; 1 override de contraparte (2007-05-04).
- Regla unificada para pagos en acciones: origen / acción entregada / cantidad por acción.
- Endpoints de revisión por fila: `PATCH /api/dividends/{id}/tipo`, `/currency`, `/declared-amount`;
  exclusiones: `POST /api/dividends/row-overrides`.
- Exportaciones CSV con `id` de dividendo; `/mr/` para dividendos (`generico` + manual) y acciones.
- Pestaña **By stock** (dividendos y acciones de una compañía, todos los campos).
- Tooltip del gráfico: monto pagado en CLP, declarado en su moneda.
- `start.sh` / `end.sh`; `scripts/job_report.py` para jobs huérfanos.

## Hecho después (2026-11-18, detalle en el changelog, secciones 13 a 18)

- Casos especiales ya no cuentan filas excluidas; Resolve audita y puede vaciar la contraparte.
- Botón Add row (alta manual de acciones corporativas) y `POST /api/dividends/stocks` (tickers a mano, CHILE-OSA creado).
- OSA de BCI (ids 25, 31, 35) y CHILE (86, 88, 91) completadas.
- Registro manual (`manual_overrides/manual_registry.json`) con exportador/importador y migración corregida para
  bases vacías. Verificado en una base de prueba; falta probarlo en otro computador.
- Pestaña **Evolución inversión** (calculadora de acciones, OSA y caja) y tabla `rights_issue_terms_override`
  (migración `e7b2c4d9a1f6`). Revisarla en el navegador; ver changelog, sección 19.
- Por decidir/aplicar: FASA 2180 (borrar contraparte `NUEVA`, es un split 10 por 1) y comprobar HF 2199 (HF-A 1 / 1).

## Pendientes, en orden sugerido

1. **Revisar en el navegador** la pestaña By stock y el tooltip de CMPC 2021-09-24
   (solo se verificó con build y API, no visualmente).
2. **Casos especiales: 102 pendientes.** Resolver en la pestaña Dividends (8 `manual_review` +
   contrapartes sin acción conocida). Usar `row-overrides` o overrides por descripción según el caso.
3. **Calidad, decisiones abiertas:**
   - COPEC 2017-12-15 `DIVIDENDO DEF 34 US$ 0,,099326`: monto declarado vacío (probable 0,099326).
   - CMPC 1977-03-04 `DIV.OPT. … LIB.`: ¿optativo o acción liberada?
   - Acciones 2007 SM-CHILE B/D/E: resuelto con override (CHILE).
4. **Commit** de la rama `adddividend` cuando el usuario lo apruebe (no hacerlo sin confirmación).
5. **Bug de carga:** `tipo_id` no se actualiza en filas ya cargadas (`app/store/dividendos_loader.py`,
   lista de columnas excluidas del upsert). Un cambio del clasificador no llega a filas existentes.
6. **Vista previa de carga (dry-run)** antes de escribir. No construida.
7. **Trabajos huérfanos:** 2 jobs (`download_range` 2026-07-09 y `process_pending` 2026-07-06) siguen
   `running` en la base. Decidir si al arrancar el backend se marcan `failed` ("interrupted by restart").
8. **Capturas:**
   - 39 tickers con respuesta vacía (ver `dividend_source_empty`): recapturar si hay otra fuente.
   - ORO BLANCO está en `fedivbs/lista.csv` pero no tiene archivo.
   - 198 tickers en `stocks` sin datos de dividendos: construir cola de captura (sin ETFs CFI… ni `-OSA`).
9. **Prueba desactualizada:** `test_extract_reconciles_total_row_count` espera 6.052 filas (snapshot de 86
   archivos). Ajustar a la cifra actual o hacerla independiente de los datos.
10. **Edición en la interfaz:** tipo, moneda, monto y exclusión por fila solo existen por API.
11. **Probar `start.sh` en una terminal real** (la última prueba fue sin adjuntar) y revisar que el
    layout de 5 paneles se vea bien.

## No bloqueante

- `startverification.sh` / `closeverification.sh` usan la sesión tmux `mdhub-verify`; `start.sh` usa `mdhub`.
  Conviene retirar los antiguos.
- Las capturas de la extensión y la base no se contrastan con otra fuente (CMF). La calidad depende de la
  página de Bolsa de Santiago.

- [hecho] Cuota EODHD: se considera renovada a medianoche GMT aunque `/api/user` muestre el contador del día anterior (campos `renewed`, `counter_date`, `next_reset`; prueba `test_quota_renewed_after_midnight_gmt`).


## Fundamentales EODHD (rama `fundamental`, 2026-12-02)

- [hecho] Plan `fundamental_plan.md`; probe (551 llamadas) en `docs/eodhd_fundamentales_probe.md`; respaldo
  `data/backups/mdhub_pre_fundamental_20261202_1959.dump`; migración `e3a7c9d1f5b8` (tablas `eodhd.fund_*`).
- [hecho] `scripts/eodhd_fund.py` (probe, fetch, load, refresh, status, verify), servicio Docker `eodhd-fund`
  (perfil `fund`), pestañas EODHD › Descarga fundamentales (job `eodhd_fund`) y Ver fundamentales (gráficos),
  14 pruebas en `app/tests/test_eodhd_fund.py`.
- [hecho] Dividendos US por ticker: deslistados y vigentes bajados (deslistados 60.514; 2 con 404: AAC_old, COV1).
- [hecho] Bloque "Actualizar las que reportaron entre fechas" en Descarga fundamentales (2026-12-03): endpoints
  `GET /eodhd/fund/reported` y `POST /eodhd/fund/refresh`. Probado con la semana 2026-10-27 a 11-02 (1.115
  reportes US/SN, 1.107 vigentes del universo, 18 al día) y refresco real de COLBUN.SN (10 llamadas).
- [hecho] Botón "trimestres faltantes" (2026-12-03): 30 en SN y 363 en US, con texto para reportar a EODHD
  (p. ej. CHILE.SN sin resultados ni balance de 2026-06-30). Gráfico de acciones desde el balance (la sección
  `outstandingShares` está atrasada en 109 de 110 chilenas). Impuesto desde `taxProvision` cuando falta.
- [pendiente] Recargar desde raw (`scripts/eodhd_fund.py load --all`, sin llamadas) para que lo ya bajado tome el
  impuesto de `taxProvision`. Pedir permiso antes.
- [pendiente] Mandar a EODHD la lista de trimestres faltantes (lo hace el usuario).
- [hecho] Tope "Cuántas como máximo" en Descarga fundamentales (vigentes: más transadas primero). Probado con
  tope 2 en US vigentes: bajó SNDK y NVDA (20 llamadas).
- [pendiente] Carga histórica de fundamentales: `docker compose --profile fund up -d --build eodhd-fund`
  (~512.000 llamadas, ~6 días). La lanza el usuario.
- [pendiente] Después de la carga: `verify` y revisar en la pestaña los botones "Para revisar".
- [a revisar] Datos de EODHD: UPA de chilenas con cambio de escala USD/CLP entre años (SQM-B); acciones del
  balance de SQM-B suman series A y B; algunos ETF vienen como Common Stock (p. ej. 2WVE) y cuestan 10 igual.
- Hecho (2026-12-14): en Fuentes de precio › Por papel, clic en un día abre el desglose del factor (cierre /
  referencia de cada fuente, eventos y, en emisiones de pago, lo que valía la opción OSA). Sin commit.
- Hecho (2026-12-14, pedido del usuario): las emisiones de pago se ajustan en boletín, consolidada y AFP (y en
  Price + CA): valor n·máx(S − K, 0) al término de la opción, anotado en la fecha ex. Si vale más que la acción,
  queda por revisar. Valor a mano en `rights_issue_terms_override.valor_derecho` (migración `e5b8c1f4a7d0`); LTM
  2022 cargado en 0. Retornos recalculados. Sin commit.
- Resuelto (2026-12-15) con valor a mano y nota en el registro: INVERMAR 2016-10 = 9,31 (referencia 50 = promedio de los
  precios medios del 17 al 20-10; strike ≈ 47,7; retornos del mes +9 % AFP, +12 % boletín, +37 % consolidada);
  TELEX-B 2002-04 = 0 (precio SAFP no refleja la dilución y queda congelado en 24,00 desde el 13-08-2002);
  EDELPA 2022-10 = 60,44 (83,79 − TERP 23,33). Retornos recalculados.
- **Pendiente:** el boletín de EDELPA arrastra el único precio de oct-2022 (83,79) hasta 2026 (+72 % en 2022-10):
  falta marcarlo sin precio. La consolidada de INVERMAR 2016-10 (+37 %) sigue más alta que las otras fuentes.
- **LTM 2022: la caída se reparte en 3 meses** por el short squeeze (acciones nuevas T+18 vs ventas en corto T+2):
  sep −77 % (216 → 50; día ex 8-09: 201 → 35 y rebote hasta 121), oct −74 % (28-10: 45 → 13 al entrar las acciones
  nuevas), nov −59 % (≈6). Acumulado ≈ −97 %. Para pruebas de trading, septiembre 2022 tiene un precio inflado.
- Hecho (2026-12-15): pestaña **EODHD › Estados nuevos** (`app/store/fund_updates.py`, `/eodhd/fund/updates*`,
  tabla `eodhd.fund_update_attempt`, migración `a6c2e9d4b8f1`, copias con fecha en `data/raw/eodhd_fund/history/`).
  «Al día» = la ficha trae el trimestre (antes: solo «bajada después del reporte», fallaba en 12 %). Chile se revisa
  contra el último trimestre vencido (el calendario cubre ~60 %). Prueba real: 44 chilenas atrasadas, 440 llamadas,
  **0 de 44 trajeron el 2026-09-30**: EODHD aún no lo tiene (QUINENCO reportó el 27-11). Reintento el 18-12 y cada
  3 días. Sin commit; la pestaña no se vio en el navegador (extensión desconectada).
  Pendiente: programarlo cada semana (hoy es manual); OTC fuera salvo calendario; el bloque viejo «Actualizar las
  que reportaron» de Descarga fundamentales sigue ahí (se puede quitar).
- Hecho (2026-12-15, rama `intraday`): fila de pestañas **Intradía** (Descarga, Cobertura, Ver): `app/ingest/eodhd_intraday.py`,
  `app/api/intraday.py`, job `intraday`, tabla `eodhd.intraday_window` (migraciones `b7d3f1a5c9e2`, `c8e4a2b6d0f3`),
  Parquet en `/mnt/data/mdhub_intraday`. Piloto: 50 tickers, 1 año, 1.000 llamadas, 60 MB (ver `intraday_plan.md`).
  **Falta pedir el OK del usuario para la descarga grande** (~564.000 llamadas, ~6 días de cuota). Pendiente: deslistadas,
  programar la actualización cada ~4 meses, ver la pantalla en el navegador (extensión desconectada).
- Hecho (2026-12-16, rama `intraday`): tope diario de llamadas intradía (50.000 por día GMT, `INTRADAY_DAILY_CAP` o campo en
  Descarga) y filtro de liquidez editable; pestaña **Intradía › Calidad datos** (paso 1: detectar y mostrar saltos con el día
  anterior, el del salto y el siguiente): `app/ingest/intraday_quality.py`, `app/api/intraday_quality.py`, job
  `intraday_quality`, tabla `eodhd.intraday_anomaly` (migraciones `d9f5b3c7e1a4`, `e0a6c4d8f2b5`). Plan de normalización en
  `intraday_plan.md`. Pendiente: revisar muestras a mano, fijar umbrales, lectura limpia, exportar CSV para EODHD, saltos entre
  días (splits), velas faltantes/duplicadas y volumen de velas vs diario (suma ~2× en algunos días). El usuario lanzó desde la
  web la descarga de >US$300 M/día (1m, 5 años); sigue en curso.
- UF solo hay desde 2025 (EODHD CLFCLP): emisiones en UF anteriores quedan sin ajustar.

## Opciones y automatización (2026-12-25, rama intraday)

- Hecho: tablas `option_snapshot`/`option_quote`, job `options_snapshot`, API `/api/options`, pestañas Opciones (Resumen,
  Cadena con exportar CSV, Probabilidad). La captura diaria de las 15:45 de Nueva York corre sola (confirmada del 21 al 24-dic,
  12 símbolos, ~20 mil contratos). Datos del 18-11, 11-12, 15-12 y 20-11 reconstruidos; 15-12 y 20-11 son ruidosos.
- Hecho: página Configuración (`automation_task`, job `automation`, `/api/automation`) con bulk US/SN, Monedas e índices y
  Estados nuevos (jueves), todos a las 05:45 de Chile, con historial y log. Confirmado el 24-12: las tres corrieron sin errores.
- Pendiente: revisar en el navegador las pantallas de Opciones, Probabilidad y Configuración (solo se probó API y `tsc`);
  la densidad de fechas reconstruidas es poco confiable; exportar todos los vencimientos en un CSV; 3 pruebas antiguas fallan
  (`test_extract_dividendos` x2, `test_manual_entry_api`), ajenas a este trabajo.

## Radar de opciones (2026-12-25, rama opcionesan)

- Hecho: pestaña Opciones › Radar (`/api/options/radar`: dates, overview, detail, market, report), módulos
  `app/analysis/options_radar.py` y `sector_weights.py`, pruebas en `test_options_radar.py`. Sin migraciones nuevas.
  La foto diaria se adelanta a las 12:45 NY en los días de cierre anticipado (`early_close_today`).
- Probado: API con SPY (23-dic vs 22-dic y otros pares), XLK, XLRE (sin modelo: pocos strikes), XLF. `tsc` sin errores.
  **No se vio la pantalla en el navegador** (la extensión de Chrome no estaba conectada).
- Pendiente: revisar la pantalla; confirmar la foto de las 12:45 en el próximo cierre anticipado (31-dic suele ser normal,
  probar con un día cercano); el 18-dic y el 24-dic quedaron con calidad baja (foto tras el cierre).
- Pendiente (decisión del usuario): datos de agresor con ThetaData Standard (~US$ 80/mes) u otro; con eso el reporte podría decir
  quién cruzó el spread. Las etiquetas «puntual» y «amplio» usan umbrales provisorios (50% de vencimientos y strikes, 60%
  de sectores, volumen 2× su referencia): ajustarlos con semanas de datos. Con 5 días de historia los promedios de volumen son pobres.
- Limitaciones conocidas: P(S<K) no sube siempre que sube la IV de los puts (depende de la pendiente de la sonrisa); sectores con
  spread ancho casi nunca muestran cambios significativos; XLRE no tiene strikes suficientes; ejercicio anticipado ignorado.
- 2026-12-28: panel de open interest en el Radar (`GET /api/options/radar/oi`, `oi_change` en `options_radar.py`): cambio por ETF a 30 y 90 días, zonas de cobertura, strikes con más cambio y aviso de OI sin actualizar. Probado con datos reales (23/22-dic) y 1 prueba unitaria. Pendiente: verlo en el navegador; el OI de 24-dic quedó sin actualizar en Yahoo; el cambio solo es fiable si la foto se toma después de que Yahoo publique el OI (hoy se captura a las 15:45 NY y recoge el OI del día previo).
- 2026-12-28: sondeo intradía de Yahoo cada 15 min (`app/ingest/options_probe.py`, tabla `option_probe`, migración b3d9f1a7c5e2 aplicada, job `options_probe` en `schedules.py`). Probado con una pasada real (12 símbolos, 93 s) y 2 pruebas unitarias. Hallazgo: el 28-dic Yahoo ya entrega OI nuevo (la mitad de los strikes de SPY difieren de la foto del 24-dic), así que esa foto tenía OI viejo. Pendiente: tras unos días, consultar a qué hora cambia la huella del OI por día y, según eso, mover la foto completa a una hora con OI ya actualizado; panel en el Radar con esa hora; podar `option_probe` si crece (≈8 mil filas por día).
- 2026-12-29: cadenas completas intradía (`option_intraday_snapshot/quote`, migración c4e0a2b8d6f3 aplicada) con retención de 30 días (purga nocturna 03:30 NY, `purge_intraday`), pestaña **Opciones › Intradía** (`GET /api/options/intraday/days|day`, `app/analysis/options_intraday.py`). Probado: 7 pruebas unitarias (estimación de lado, zonas, ventana de mercado, aislamiento de fallas), `tsc` OK. **No probado con datos reales ni en el navegador**: se escribió antes de la apertura (09:30 NY); verificar tras 2–3 pasadas con mercado abierto. Pendiente: medir el tamaño real tras una semana; revisar el umbral de 30 % de la estimación de lado y qué parte queda «sin clasificar»; confirmar en qué disco vive el volumen de Postgres (corre en Docker, `/var/lib/postgresql/data`).

## Macro (rama macro, desde 2026-12-29)

- Fase 1 (hecha salvo la carga histórica): cliente FRED/ALFRED (`app/ingest/fred.py`: límite por minuto, reintentos, paginación, vintages, calendario), esquema `macro` (migración d5f1b3c9e7a4, job_type `macro_update`), catálogo de 83 indicadores (`macro_catalog.py`), motor de descarga con revisiones sin pisar (`app/ingest/macro.py`), job y API mínima (`app/api/macro.py`). 11 pruebas (parseo, paginación, reintentos, clave enmascarada, mezcla de revisiones, carga inicial e incremental contra la base sin duplicados).
- Carga histórica hecha el 2026-12-29 (desde 1990): 72 series (71 FRED + Russell 2000 de Yahoo), ≈318 mil filas, 45 MB, 0 errores; todos los códigos FRED válidos. Integridad: cada fecha tiene exactamente un valor vigente y no hay períodos solapados. Verificado: desempleo abr-2020 publicado 14,7 el 8-may-2020, hoy 14,8 (con sus 5 vintages); PIB real 2T-2020 y nóminas con sus revisiones.
- Hallazgos: spreads ICE BofA solo desde dic-2023 (límite de FRED) → agregados BAA10Y y AAA10Y (Moody's, historia larga); confianza del consumidor OCDE sin datos desde ene-2024 (la OCDE dejó de actualizarla en FRED) → para la fase 3 usar U. de Michigan; ventas de casas usadas: 14 meses. Russell 2000: el índice viene de Yahoo (^RUT, desde 1987) y IWM queda como serie aparte.
- Series `none` (mercado): su `realtime_start` es el día de la descarga; para backtests se asume publicada el día hábil siguiente a la observación (pendiente implementarlo en la fase 3).
- Monedas e índices: agregados USD/JPY, USD/CNY, USD/CHF, oro (XAUUSD), plata (XAGUSD) y Russell 2000 vía IWM (EODHD no tiene el índice). Bajados el 29-dic. Queda un registro de descarga de `INDX:RUT` vacío (0 filas) que la tarea diaria seguirá pidiendo: 1 llamada por día, sin efecto.
- EODHD trae la composición histórica del S&P 500 (fundamentales de GSPC.INDX: 924 empresas con entrada/salida desde 1957): usarla en la fase 5 para P/E forward, revisiones, recompras y ERP sin sesgo de supervivencia.
- Fase 2 (2026-12-29): tareas automáticas `macro` (diaria 06:30 Chile) y `macro_calendar` (lunes 06:50) en Configuración (migración e6a2c4d8f0b5); calendario FRED (33 publicaciones, ≈4.700 fechas) y reuniones del FOMC (54, de la página de la Fed); reporte de datos atrasados (`/api/macro/health`); `/api/macro/calendar`. 24 pruebas de macro pasan. Verificado con FRED real: segunda corrida = 1 ok y 85 sin cambios, 0 duplicados, integridad intacta.
- Hallazgo: el Russell 2000 de Yahoo había guardado el valor de la sesión en curso (provisorio); corregido para no guardar el día de hoy hasta las 16:30 NY. El valor de hoy ya guardado se corrige solo mañana como revisión (queda en el historial).
- Fase 3 (2026-12-29, sin commit): cálculos (`macro_calc.py`, 111 series, 137 mil valores, 0 errores), datos punto en el tiempo (`macro_data.py`), régimen y riesgo de recesión (`macro_regime.py`, `macro_analysis.py`), tabla `macro.analysis_result` (migración f7a3d5b9c1e6), endpoints `/liquidity`, `/regimes`, `/recession-risk`, `/calculations`, `POST /calculate`; enlazado al job diario. 40 pruebas de macro pasan; integridad: 0 duplicados, 0 NaN, 1 valor vigente por fecha.
- Fase 3, límites conocidos: el puntaje de recesión no es una probabilidad y no está calibrado (AUC 0,85–0,89 contra NBER, 3 recesiones: muestra chica); en 2020 no anticipó; 14 meses con falsas alarmas; ISM sustituido por Filadelfia; la variante `approx` usa valores actuales con rezago supuesto; NFCI/OCDE no son punto en el tiempo. Régimen hoy: Estanflación ambigua (crecimiento −0,03, inflación +0,04).
- Intradía (hallazgo 29-dic): al abrir, Yahoo deja el volumen de la sesión anterior en los contratos que no han operado → el volumen se cuenta solo si el último trade es de hoy (`day_volume`); con eso la primera pasada válida parte de cero. Con 2 pasadas reales 100 % de los contratos con volumen quedan clasificados (compra/venta/medio). Falta verlo en el navegador.
- Fase 4 (2026-12-29, sin commit): página `/macro` (`web/src/macro/`: MacroApp, MacroDashboard, MacroResearch, LineChart; `main.tsx` la elige por la ruta) y API `dashboard`, `indicators/{code}`, `observations` (paginación, fechas, transformaciones, `asof`, CSV). 4 pruebas nuevas de API pasan; tsc, oxlint y `vite build` sin errores. **No se vio renderizada en un navegador** (la extensión de Chrome no está conectada): falta revisar a ojo diseño, tooltips y modo oscuro. Gráficos propios en SVG con paleta categórica validada.
- Fase 4, pendiente: aviso en la página si falla una tarea macro; ISM y consenso no existen en FRED (no se muestran); GDPNow muestra la fecha de primera publicación del trimestre, no la de la última actualización.
- Fase 5 (2026-12-29), parte 1, sin commit: índice regional compuesto (NY, Filadelfia, Dallas) y calendario económico de EODHD (`macro_events.py`, tablas `economic_event` / `economic_event_version`, migración a8b4c6d0e2f7), series ISM, `/events`, `/surprises`, panel de sorpresas y próximos eventos. 31.480 eventos (2019-01 a 2027-02), 0 sin versión, 0 duplicados. Costo EODHD: ≈ 98 llamadas perdidas en una primera carga (los eventos anteriores a oct-2025 no traen `id` y mi código los descartaba) + 84 + 13 + 4 de la carga buena. Los 13 meses oct-2025..oct-2026 se recargaron para incluir sus eventos sin id.
- Fase 5, parte 2 (2026-12-29, sin commit): miembros del S&P 500 (migración b9c5d7e1f3a8), amplitud, put/call, valoración agregada, TGA diaria del Tesoro (validada contra FRED en 1.107 semanas; la liquidez neta usa ahora la TGA del miércoles), entornos por sector/estilo, `/valuation`, `/environments`. 10 pruebas nuevas.
- Fase 5, pendiente: Shiller CAPE (planilla pública de Yale: requiere permiso para descargarla); historias de precio de 243 ex miembros del S&P 500 (243 llamadas a EODHD, requiere permiso) para subir la cobertura de la amplitud antes de 2018; emisiones del Tesoro; calibrar el índice regional al ISM (hoy solo se informa correlación); SPF del Fed de Filadelfia (consenso trimestral largo) y Richmond/Kansas City (no están en FRED).
- Hallazgo en el servidor: los jobs corren como hilos de uvicorn; con `--reload` un reinicio los mata y su fila queda «running» (hay otros así de julio y diciembre, de otros tipos). Le pasó al job c3557bbb (carga del calendario). Arreglado para macro: la API solo considera «en curso» los jobs creados desde el arranque del proceso actual. Relanzada la carga por la API: terminó en 5 s (4 llamadas, 11 eventos de diciembre con dato o consenso nuevo, versionados). La tarea diaria nunca estuvo bloqueada (no usa esa verificación). Pendiente general (no macro): limpiar los jobs huérfanos al arrancar.
- Pendiente fase 2: aviso en la página cuando una tarea macro falla; FRED aún no anuncia fechas de enero-2027 para IPC/empleo (el calendario las muestra como «aún no publicada»).

