# Dividendos: registro de cambios y revisiones

Registro de lo que se hizo sobre los datos de dividendos y acciones corporativas
(`datappl/data/dividendosbolsa/` -> base de datos `mdhub`). Se actualiza en cada paso.
Nada de lo registrado aquí se ha borrado de la base de datos.

## 1. Archivos JSON (datappl/data/dividendosbolsa)

- Eliminados 36 duplicados (sufijo `(1)`/`(2)`) con contenido idéntico al original.
- 24 duplicados con contenido distinto (copia más nueva, con 1–2 filas extra) reemplazaron
  al original y se renombraron al nombre base. Verificado antes: la copia nueva contiene
  todas las filas del original.
- Quedan 219 JSON. 39 tienen `payload: {}` (sin datos; página sin respuesta, empresas
  deslistadas).

## 2. Cambios de código (mdhub)

| Cambio | Archivo | Motivo |
|---|---|---|
| Tabla `dividend_source_empty` + migración `a7d3c1e2f9b0` | `app/models.py`, `alembic/versions/` | Registrar los tickers sin datos para no volver a descargarlos |
| Captura vacía se salta (no aborta la carga) | `app/extract/dividendos.py` (`read_capture_files`) | La carga fallaba en el primer archivo vacío |
| Fila sin `descrip_vc` se salta y se registra en el log | `app/extract/dividendos.py` | `CHILE-T.json` tiene una fila sin descripción |
| `dedup_seq` en acciones corporativas + migración `b4e9f0a1c2d3` | `app/models.py`, `app/extract/dividendos.py`, `app/store/dividendos_loader.py` | PIZARRENO: dos filas idénticas el mismo día |
| El upsert actualiza `action_type_id` y `classification_source` | `app/store/dividendos_loader.py` | Antes los overrides y revisiones no llegaban a filas existentes |
| Patrón de dividendo tolera `dDIVIDENDO` e `IVIDENDO` | `app/extract/dividendos.py` (`DIV_PREFIX_RE`) | FASA y CALICHERAB se clasificaban como acciones corporativas |
| Endpoints CSV: `/api/dividends/export.csv`, `/api/dividends/mr/export.csv`, `/api/dividends/corporate-actions/export.csv`, `/api/dividends/corporate-actions/mr/export.csv` | `app/api/dividends.py` | Exportar datos a CSV |

Nota: al editar `app/api/dividends.py` se borró por error el `POST /dividends`, el listado de
acciones corporativas y el helper `_corp_action_out`. Se restauraron desde `git HEAD`
(commit 26a7307). Todas las rutas originales están presentes.

## 3. Acciones corporativas revisadas (overrides)

Creados con `POST /api/dividends/corporate-actions/overrides`. Se aplican en cada carga.
El campo `note` guarda el texto DETALLE tal como lo dio el usuario.

| Ticker | Fecha | Descripción original | Tipo asignado | Ratio | Contraparte |
|---|---|---|---|---|---|
| NITRATOS | 2026-03-16 | `0,01235 POTASIOS-A 0.00082 POTASIOS-B X1` | spinoff | 0.01235 / 1 | POTASIOS-A (POTASIOS-B solo en la nota) |
| ENJOY | 2021-03-12 | `REMANENTE EMISION DE PAGO $ 5,75` | rights_issue | — | — |
| VAPORES | 2020-08-21 | `REMANENTE EP, 257207603 ACC A US$ 0,0241` | stock_dividend_inkind | 0.005037097 / 1 | — |
| POTASIOS-B | 2013-07-27 | `EMI PROPIA 0,10814437 POTASIOS-A X 1 $78` | rights_issue | — | — |
| PEHUENCHE | 1990-10-19 | `EMI 0,6300547 X1UF.0,017227351` | rights_issue | — | — |
| CHOLGUAN | 1990-05-31 | `EMI 0,091706579 X 1 PAG A $33` | rights_issue | — | — |
| MADERAS | 1990-05-31 | `EMI 0.11036495166 X 1 PAG $25` | rights_issue | — | — |
| CINTAC | 1989-04-05 | `EM 0,446048 X 1 A UF. 0,18198` | rights_issue | — | — |
| CALICHERAA | 1988-12-24 | `EMI 0,1750 NVA X 1 PAG.A $ 650` | rights_issue | — | — |

Los tipos son interpretación a partir del texto DETALLE; NITRATOS (spinoff) y VAPORES
(stock_dividend_inkind) son los menos seguros.

Sin revisar (el usuario indicó que no importan): ANDINA 1979, BANMEDICA 1993 (sin detalle),
CHOLGUAN 1980 (OPC), MADERAS 1980 (LIBERADA), CONCHATORO 1987, ECL 1989.

## 4. Filas que siguen mal en la base de datos

Estas filas son de la carga anterior. El cargador solo inserta y actualiza, nunca borra,
así que sus versiones antiguas siguen ahí:

- **FASA 1999-05-04** (`dDIVIDENDO DEFINITIVO #2 $2.21738`): corporate_actions id 2182 sigue
  como `manual_review`. La versión correcta ya existe en `dividends` como definitivo.
- **CALICHERAB 2019-06-07** (`IVIDENDO PROV 46 US$ 0,002775915`): corporate_actions id 1913
  sigue como `manual_review`. La versión correcta ya existe en `dividends` como provisorio.

Propuesta (pendiente): en vez de borrarlas, marcarlas como excluidas en una tabla de
exclusiones, que los endpoints y la carga respetan. Así no se pierde nada y queda registro.

## 5. Dividendos a revisar

- **SM-CHILE A/B/D/E, 2013–2019 (27 filas en `dividends`).** Son pagos en acciones de Banco de
  Chile (`DIVIDENDO EN ACCIONES CHILE …`, `REPARTO … CHILE X1 …`). Hoy están como `generico` o
  `reparto_capital` con monto pagado 0. Deben ser `stock_dividend_inkind` en acciones
  corporativas. Pendiente: regla del clasificador + exclusión de las 27 filas de `dividends`
  (sin borrar).
- **COPEC 2017-12-15** (`DIVIDENDO DEF 34 US$ 0,,099326`): doble coma, el monto declarado queda
  vacío. Probablemente 0.099326. Pendiente de confirmar; se puede corregir con un override de
  dividendo.
- **CMPC 1977-03-04** (`DIV.OPT. $ 0.07/1X45.8355 LIB.`): clasificado como optativo, pero el
  `LIB.` sugiere acción liberada. Pendiente de revisión.
- **BCI 1992-03-13** (`DIVIDENDO 20,00`): sin moneda; no se sabe si fue en efectivo o en
  acciones. Pendiente de confirmar.
- **BCI en general**: los dividendos en CLP están bien. Los pagos en acciones (`EMISION x X 1 LIB`,
  2009–2023) están en acciones corporativas como `bonus_issue`.

## 6. Carga

- Última carga correcta: 9.801 dividendos, 794 acciones corporativas. El log reporta 6
  `manual_review` (ANDINA, BANMEDICA, CHOLGUAN 1989, CONCHATORO, ECL, MADERAS 1980); en la base
  hay 8 con ese tipo, porque también están FASA (2182) y CALICHERAB (1913), ver sección 4.
- 39 capturas vacías registradas en `dividend_source_empty`.
- Pendiente: ajustar la prueba `test_extract_reconciles_total_row_count` (espera 6.052 filas, el
  total actual es distinto porque hay más archivos).

## 7. Tabla de registro de cambios: `dividend_change_log`

Migración `c5f2a8d1e7b4`. Cada cambio manual queda como una fila con el valor anterior, el valor
nuevo, la **fecha del evento** (`effective_date`, la `fec_lim` de la fila afectada) y la fecha en
que se registró (`recorded_at`). Las filas no se borran; si un cambio se deshace se registra como
una fila nueva.

Filas iniciales (11):

| Ticker | Fecha del evento | Tipo de registro | Valor nuevo |
|---|---|---|---|
| NITRATOS | 2026-03-16 | reclassify | spinoff, ratio 0.01235 / 1, contraparte POTASIOS-A |
| ENJOY | 2021-03-12 | reclassify | rights_issue |
| VAPORES | 2020-08-21 | reclassify | stock_dividend_inkind, ratio 0.005037097 / 1 |
| POTASIOS-B | 2013-07-27 | reclassify | rights_issue |
| PEHUENCHE | 1990-10-19 | reclassify | rights_issue |
| CHOLGUAN | 1990-05-31 | reclassify | rights_issue |
| MADERAS | 1990-05-31 | reclassify | rights_issue |
| CINTAC | 1989-04-05 | reclassify | rights_issue |
| CALICHERAA | 1988-12-24 | reclassify | rights_issue |
| FASA | 1999-05-04 | move_pending | dividend (ya cargado); fila de acción 2182 pendiente de excluir |
| CALICHERAB | 2019-06-07 | move_pending | dividend (ya cargado); fila de acción 1913 pendiente de excluir |

Pendientes de registrar: SM-CHILE (27 filas de dividendos, pendientes de mover a acciones
corporativas), COPEC 2017-12-15 (monto), CMPC 1977-03-04 (optativo o liberada), BCI 1992-03-13
(efectivo o acciones).

## 8. Exclusiones de filas: `row_classification_override`

Migración `d6a1b9c3e4f5`. Una fila capturada se identifica por (tabla actual, ticker, descripción
normalizada, fecha del evento). La acción `exclude` la oculta de la carga y de las exportaciones
sin borrarla. `dividend_override` no sirve para esto: solo cambia el tipo de un dividendo y no puede
quitar una fila de acciones corporativas.

- `POST /api/dividends/row-overrides` crea una exclusión y escribe automáticamente en `dividend_change_log`.
- `GET /api/dividends/row-overrides` lista las exclusiones.
- El paso de extracción descarta las filas excluidas; las exportaciones también las ocultan.

Exclusiones aplicadas (los dos cambios pendientes de la sección 7 quedaron como `exclude`):

- FASA 1999-05-04, `dDIVIDENDO DEFINITIVO #2 $2.21738`, fila de acción 2182: oculta. El dividendo queda en `dividends`.
- CALICHERAB 2019-06-07, `IVIDENDO PROV 46 US$ 0,002775915`, fila de acción 1913: oculta. El dividendo queda en `dividends`.

Con esto el registro de cambios tiene 11 filas: 9 reclasificaciones y 2 exclusiones.

## 9. Pagos en acciones (stock dividend): regla unificada

Un pago en acciones se guarda como acción corporativa con:
- `stock_id` = la compañía que paga (origen)
- `counterparty_nemo` = la acción que se entrega (si es liberada, la misma compañía)
- `ratio_new` / `ratio_old` = cantidad por acción (ratio_old = 1 cuando el texto es "cantidad por acción")

Casos:
- **Acciones propias liberadas** (`EMISION x X 1 LIB`): `bonus_issue`, contraparte = la misma compañía.
  Ejemplo: BCI 2009-06-09, `0,02559 X 1 LIB`, ratio 0.02559 / 1.
- **Acciones de otra compañía** (`DIVIDENDO EN ACCIONES CHILE 0,0203433134`, `REPARTO 3,38 CHILE X1 …`):
  `stock_dividend_inkind`, contraparte = CHILE. Ejemplo: SM-CHILE B 2015-07-31, ratio 0.02250251855 / 1.

Cambios aplicados:
- Reglas nuevas en el clasificador (`STOCK_PAY_RE`, `REPARTO_SHARES_RE`, función `_stock_payment`).
- Las acciones liberadas ahora guardan cantidad y contraparte (antes quedaban vacías).
- 19 filas de dividendos de SM-CHILE (2013–2017 y 2019) excluidas con `row_classification_override`
  y registradas en `dividend_change_log` (19 filas nuevas). No se borraron.
- Recarga: dividendos 9.782 (antes 9.801); acciones corporativas 813. No hay claves duplicadas.
- SM-CHILE: 34 filas de pagos en acciones en `corporate_actions_review`, con CHILE como contraparte.

Pendiente de revisar:
- SM-CHILE B, D y E, 2007-05-04, `DIVIDENDO EN ACCIONES 0,02213 X 1`: el texto no dice qué acción
  se entrega, así que la contraparte queda vacía.
- Ratio con formato `1 X 11.63…` (SM-CHILE 1994): ratio_new = 1, ratio_old = 11.63. Cantidad por acción
  = ratio_new / ratio_old.

### 9.1 Contraparte de SM-CHILE 2007-05-04 (override)

- Override en `corporate_action_override` (descripción `DIVIDENDO EN ACCIONES 0,02213 X 1`):
  `stock_dividend_inkind`, contraparte CHILE, ratio 0.02213 / 1. Es el único par de filas con esa
  descripción (SM-CHILE B, D y E, 2007-05-04).
- Confirmado por el usuario: la acción pagada es CHILE. La descripción no la nombra.
- Tres filas nuevas en `dividend_change_log` (`set_counterparty`), una por ticker. La tabla de
  datos no se editó directamente.
- Pendiente: la sección 9 dejó esta pregunta abierta; queda resuelta aquí.

## 10. Tipo por fila: `PATCH /api/dividends/{id}/tipo`

- Cambia el tipo de un dividendo por `id`. Marca `classification_source = manual` y `reviewed_at`,
  así que las recargas no lo sobrescriben. Escribe una fila en `dividend_change_log` (`set_tipo`).
- Las exportaciones CSV de dividendos ahora incluyen la columna `id` (primera columna).
- Tipos permitidos: provisorio, definitivo, adicional, eventual, optativo, generico, reparto_capital.

Incidente de prueba: al probar el endpoint, el `commit` del endpoint guardó el cambio (el rollback
externo no lo deshizo). Afectó a AESANDES 1992-04-24, `DIVIDENDO $ 20,00`: pasó a `definitivo`
(manual). Se restauró a `generico` (auto), y el registro de cambios tiene dos filas: `set_tipo`
(prueba) y `undo` (restauración). No quedó ningún otro cambio.

## 11. Revisión manual desde `manual_overrides/`

- `dividend_types.csv`: 550 filas de `generico` pasaron a tipo según la abreviatura del archivo:
  `PROV` -> provisorio (294), `DEF` -> definitivo (256). Aplicado con `PATCH /api/dividends/{id}/tipo`.
  Cada fila queda `classification_source = manual` y tiene una fila en `dividend_change_log`.
- `filling_currency.csv`: moneda CLP en 4 filas sin símbolo (ids 690, 20148, 1166, 19016).
  Aplicado con el nuevo `PATCH /api/dividends/{id}/currency`. El monto declarado sigue vacío.
- Recarga: las 550 filas manuales se conservan; dividendos 9.782, acciones corporativas 813.
- Quedan 15 filas `generico`, que no estaban en el archivo.

### 11.1 Monto declarado de las 4 filas en CLP

- Nuevo endpoint `PATCH /api/dividends/{id}/declared-amount`. Sin monto en el cuerpo, copia `paid_amount`
  (solo cuando el monto pagado ya está en la moneda declarada). Registra `set_declared_amount` en el log.
- Aplicado a ids 690 (20,0), 20148 (0,76), 1166 (0,5) y 19016 (0,4). Moneda CLP ya asignada en la sección 11.

## 12. Vista por compañía (web)

- Nueva pestaña **By stock** en la interfaz (http://localhost:5173, pestaña "By stock"): se elige un
  ticker y se muestran dos tablas con todos los campos: dividendos y acciones corporativas.
- Las filas excluidas aparecen marcadas ("Excluido: sí", tachadas), para ver qué está oculto en exportaciones.
- API: `GET /api/dividends/stocks` (tickers con dividendos o acciones). Las listas de dividendos y
  acciones incluyen `excluded`; las acciones incluyen acciones antes/derecha/nuevas, seq y `captured_at`.
- Corrección: el filtro por ticker no encontraba tickers con espacio (`SM-CHILE B`). Ahora compara
  ignorando espacios y guiones (`SM-CHILE-B` y `SM-CHILE B` dan el mismo resultado).
- Compilación de la web: correcta (`npm run build`).

## 13. Casos especiales: las filas excluidas ya no cuentan como pendientes

- `GET /api/dividends/corporate-actions?pending_only=true` y los contadores `manual_review_pending` y
  `unresolved_counterparties` de `/api/dividends/summary` descartan las filas excluidas con
  `row_classification_override`. Antes CALICHERAB 2019-06-07 (id 1913) y FASA 1999-05-04 (id 2182) seguían
  apareciendo aunque estaban excluidas y su dividendo correcto ya existía en `dividends`.
- Con el cambio, la lista pasó de 89 a 87 pendientes.

## 14. Resolve audita y puede vaciar la contraparte

- `PATCH /api/dividends/corporate-actions/{id}/review` ahora escribe una fila `review` en `dividend_change_log`
  (valor anterior y nuevo). Antes no dejaba registro.
- Un `counterparty_nemo` vacío (`""`) borra la contraparte; omitir el campo la deja igual. Sirve para casos como
  FASA 2013-09-16 (`CANJE 10 NUEVA X 1 ANTIGUA`), donde "NUEVA" es una palabra del texto y no un ticker.
  FASA 2180 es un split real 10 por 1 (150.000.000 -> 1.500.000.000 acciones); falta decidir y aplicar el Resolve.

## 15. Alta manual de acciones corporativas (botón Add row)

- `POST /api/dividends/corporate-actions` crea una fila por cada serie (`legs`), en una sola transacción, con
  `source_file = manual_ui`, `classification_source = manual`, el siguiente `dedup_seq` libre y una fila `add_row`
  en `dividend_change_log`. El ticker de origen debe existir.
- Interfaz (pestaña Dividends, Special cases): botón **Add row** general y uno por cada caso, con los datos del
  caso ya rellenados. Acepta coma o punto decimal. Una línea por serie (ejemplo: HF-A 1 / 1 y HF-B 99999 / 1).
- Una absorción no cambia el ticker que sobrevive: se deja como `merger` con la fecha del evento; ratio y
  contraparte no se usan en ningún cálculo.

## 16. OSA de BCI y CHILE (emisiones de pago)

Una OSA es el derecho que reciben los accionistas en una emisión de pago; se guarda como `rights_issue` con
ratio = acciones (OSA) por acción y contraparte = el ticker de la OSA. El precio de ejercicio queda en la descripción.

| Ticker | id | Fecha | Ratio | Contraparte |
|---|---|---|---|---|
| BCI | 25 | 2023-09-14 | 1 / 6,7889 | BCI-OSA |
| BCI | 31 | 2018-10-25 | 0,0765075151 / 1 | BCI-OSA |
| BCI | 35 | 2016-03-15 | 1 / 10,3198196 | BCI-OSA |
| CHILE | 86 | 2012-11-29 | 0,04474769744 / 1 | CHILE-OSA |
| CHILE | 88 | 2011-03-25 | 0,041005205086 / 1 | CHILE-OSA |
| CHILE | 91 | 2007-06-16 | 0,03598412 / 1 | CHILE-OSA |

Aplicado con `PATCH .../review`; cada fila tiene su entrada `review` en el registro de cambios. Las emisiones
liberadas (`EMISION … X 1 LIB`) ya estaban bien. Las filas 86 y 88 nombran CHILE-T y CHILE-S en el texto, pero
corresponden a CHILE-OSA (permiten comprar CHILE-T a $64 y CHILE-S a $62).

## 17. Alta de tickers a mano

- `POST /api/dividends/stocks` (`nemo`, `start_date` opcional, `note`) crea el ticker con
  `origin = manual_added` y escribe `add_stock` en `dividend_change_log`. Responde 409 si ya existe.
- Los 338 tickers creados por los boletines tienen `origin = manual` (valor por defecto); `manual_added`
  distingue los agregados a mano.
- Creado `CHILE-OSA` (id 1925). Las contrapartes de CHILE 86/88/91 quedaron resueltas
  (`unresolved_counterparties` 58 -> 55).

## 18. Registro de lo manual y réplica en otro computador

- `GET /api/dividends/manual-registry` y `python scripts/manual_registry.py export [ruta]` exportan lo hecho a
  mano a `manual_overrides/manual_registry.json`: tickers `manual_added`, overrides por descripción, exclusiones,
  dividendos y acciones con `classification_source = manual`. Las filas se identifican por (ticker normalizado,
  fec_lim, descripción, dedup_seq), no por `id`.
- `python scripts/manual_registry.py import ruta [--apply]` lo vuelve a aplicar. Sin `--apply` solo simula.
  No pisa filas ya manuales con otros valores (las informa como conflicto) y cada cambio queda en
  `dividend_change_log` (`restore`, `restore_override`, `add_row`, `add_stock`, `exclude`).
- Orden en un computador nuevo: `alembic upgrade head` -> cargar el archivo de dividendos -> importar
  (simulación y luego `--apply`) -> volver a cargar el archivo.
- Corrección de migración: `c1ae63fa654a` fallaba en una base vacía (`relation "jobs" already exists`) y el
  enum `job_type` de la base real tiene valores (`backfill_filesbb`, `load_dividendos`) que ninguna migración
  agregaba. Ahora borra y recrea `jobs` y los enums con los valores finales. Las bases que ya pasaron esa
  revisión no la vuelven a ejecutar.
- Los nombres de ticker con espacio (`SM-CHILE B`) se guardan en la base real con espacio y en una base nueva
  como `SM-CHILE_B`; el registro y el importador usan el nombre normalizado.

Verificación (base vacía `mdhub_replay`, distinta de `mdhub`): 9 migraciones, carga del archivo, importación
(550 dividendos, 65 acciones, 10 overrides, 21 exclusiones, 1 ticker), segunda importación sin cambios
(`same`/`exists`), recarga del archivo y nuevo export: **idéntico** al de la base real (0 diferencias).
Simulación del registro sobre la base real: todo `same`/`exists`. No probado: otro computador físico, ni la
importación de filas con conflicto. La base `mdhub_replay` sigue creada (se puede borrar con
`DROP DATABASE mdhub_replay`).

## 19. Pestaña Evolución inversión (`evolucion_inversion`)

Calculadora de acciones, OSA y caja de una posición. No usa precios (la fuente de precios anteriores a 2016 se
verá aparte) y es solo lectura: no escribe en la base.

- API: `POST /api/dividends/investment-evolution` (`nemo`, `shares`, `start_date`, `end_date` opcional,
  `exercise` = claves de OSA a ejercer). Motor puro en `app/store/investment_evolution.py` (`evolve`),
  probado en `app/tests/test_investment_evolution.py` (22 pruebas sin base de datos).
- Reglas: se tiene derecho a un evento si se posee la acción el día `fec_lim` (empezar ese día cuenta, un día
  después no). Todas las cantidades se redondean **hacia abajo** (acciones liberadas, OSA, splits, canjes).
  Si el mismo día hay un pago pendiente y un `fec_lim`, primero se asienta el pago.
- Eventos: dividendos en efectivo (monto pagado en CLP x acciones, a caja CLP en `fec_pago`); acciones liberadas
  y pagos en acciones de otra compañía (costo 0, en `fec_pago` o `fec_lim`); splits; canjes (cambian todas las
  acciones, una fila por serie); spin-offs (acciones de la contraparte); fusiones (informativas, sin cambio para
  el sobreviviente); emisiones de pago.
- Emisión de pago (OSA): en `fec_lim` se reciben `acciones x ratio` OSA; una OSA da una acción. Con la casilla
  **Ejercer**, en `fec_pago` se paga `OSA x precio de ejercicio` (caja negativa en la moneda del precio: CLP, UF
  o USD, la caja es multimoneda) y entran las acciones. Sin ejercer, se vende el día que se recibe y la fila
  muestra una nube "no disponible" (no hay precios).
- Las acciones de otra compañía recibidas (spin-off, canje) reciben a su vez sus propios eventos.
- Si el dato está incompleto o es dudoso (ratio vacío, contraparte distinta en un split, sin monto pagado), la
  fila aparece marcada "no calculado" y no cambia las cantidades.
- Precio de ejercicio y ratio: se toman del texto (`$ 22000`, `US$ 0,65`, `UF. 0,18`) y se pueden **editar** en la
  fila. Lo editado se guarda en la tabla nueva `rights_issue_terms_override` (migración `e7b2c4d9a1f6`) con
  `PUT /api/dividends/rights-terms` (`GET` para listar), nunca se borra y cada cambio queda en
  `dividend_change_log` (`set_rights_terms`). Orden de prioridad: override > ratio guardado en la fila > texto.
  La tabla entra en el registro manual (`rights_terms`, sección 18), con `restore_rights_terms` al importar.
- Verificado con datos reales (BCI, 1000 acciones desde 2016-03-01): 96, 79 y 213 OSA (1000/10,3198196;
  1037 x 0,0765075151; 1451/6,7889, siempre hacia abajo) y acciones liberadas 16, 11, 10, 43, 54, 54, 98 y 165;
  al ejercer la OSA de 2023: -4.686.000 CLP (213 x 22000) y 1664 acciones. Edición de términos probada en la
  base de réplica (no en la base real, donde la tabla sigue vacía).
- Limitaciones: los ratios y contrapartes de canjes, fusiones y spin-offs guardados son poco fiables (muchos
  `1 / 1` con la propia empresa como contraparte), así que ahí el resultado depende de revisar esas filas.
  CHILE no tiene emisiones de pago desde 2016, por lo que no muestra OSA con precios disponibles (las de 2007 a
  2012 son anteriores a la serie de precios). No probado visualmente en el navegador.

## 20. Activo recibido al ejercer una OSA y tab «Carga manual»

- **Activo recibido:** al ejercer una OSA, las acciones entran al ticker que nombra la descripción
  (`… CHILE-T X 1 $ 64` → CHILE-T), no al ticker de origen; si el texto no nombra serie (CHILE 2007), entran al
  mismo ticker. Cada ticker nuevo crea su columna y, desde su fecha de entrada, el motor carga sus eventos de
  capital (`parse_target` en `app/store/investment_evolution.py`). Verificado en la API con CHILE: +44.332 CHILE-S
  y +50.224 CHILE-T. CHILE-S y CHILE-T no existen en `stocks`, y en las capturas solo hay `CHILE-T.json` con una
  fila vacía (sin conversión a CHILE): la conversión de ambas series a CHILE debe ingresarse a mano.
- **Tab «Carga manual»** (`web/src/pages/ManualEntryPage.tsx`): crear ticker, agregar dividendo, agregar acción
  corporativa (mismo formulario multi-serie de «Add row») y lista de lo hecho a mano con botón de exportar el
  registro. Todo entra como manual y queda en `dividend_change_log`.
- **Validadores** (`app/store/manual_validation.py`, espejo en `web/src/lib/manualValidation.ts`): ticker
  normalizado (letras, números, `-`, `.`, `_`, máx. 30), descripción obligatoria (máx. 200), moneda de 2 a 4
  letras, montos finitos y no negativos, monto declarado exige moneda, `fec_pago` no anterior a `fec_lim`, años
  1900–2100, ratios > 0, contraparte distinta del origen en canje/spin-off/fusión y sin series repetidas.
  Números con coma o punto decimal y sin separador de miles. Los endpoints responden 400 con el mensaje.
- **Cambio en `POST /dividends`:** ahora valida y deja registro `add_row` en el historial (antes no lo dejaba).
  Sigue creando el ticker si no existe; la tab exige que exista.
- **Tests:** `app/tests/test_manual_validation.py` (puro), `app/tests/test_manual_entry_api.py` (400, auditoría,
  registro; usa tickers `ZZMANUAL*` y limpia) y `web/src/lib/manualValidation.test.ts` con vitest
  (`npm test`, dependencia de desarrollo nueva). Resultado: 102 de 103 pasan en Python (la que falla es la
  conocida `test_extract_reconciles_total_row_count`) y 18 de 18 en vitest; build y lint del frontend limpios.
  No probado visualmente en el navegador.
- **Conversión fechada antes de la entrada (caso CHILE):** la conversión de CHILE-S a CHILE está ingresada el
  2011-04-19, pero las acciones CHILE-S entran el 2011-04-29 (pago de la OSA). Para una serie recibida, el motor
  ahora carga sus eventos desde la `fec_lim` de la OSA (antes, desde la fecha de entrada) y los que caen entre
  ambas fechas se aplican el día de entrada, con una nota en la fila. Eventos anteriores a la `fec_lim` de la OSA
  se ignoran. Con CHILE y 1.000.000 de acciones desde 2005, ejerciendo ambas OSA: la serie S entra y se convierte
  el 2011-04-29; la serie T entra el 2013-01-03 y se convierte el 2013-05-29. 6 tests nuevos (28 en el motor).
- **Duplicados en la carga manual:** `POST /dividends` y `POST /dividends/corporate-actions` responden 409 si ya
  existe una fila idéntica (dividendo: mismo ticker, fec_lim, descripción, tipo, fec_pago, montos y monedas;
  acción: misma clave y misma contraparte con el mismo ratio). Otra serie del mismo evento, u otro monto o
  ratio, se acepta. Para un pago idéntico de verdad se envía `allow_duplicate: true`; la tab muestra la casilla
  «es otro pago idéntico / otra fila idéntica» después del primer rechazo. 2 tests nuevos en
  `test_manual_entry_api.py` (110 de 111 pasan; falla solo la conocida). Casilla no probada en el navegador.

## 21. Ejercer todas las OSA en el dinero

- En «Evolución inversión», casilla superior **«Ejercer todas las OSA en el dinero»** (`auto_exercise` en
  `POST /dividends/investment-evolution`). Por cada OSA compara el cierre de la acción que se recibe (último
  cierre hasta 7 días antes de la fecha de pago, precios sin ajustar) con el precio de ejercicio: si cierre >
  ejercicio se ejerce; si es menor o igual no. Sin precio de esa serie (o precio de ejercicio en UF/USD, que no se
  convierte) se ejerce igual; sin precio de ejercicio no se puede ejercer. Cada lote informa `itm`, `price`,
  `price_date` y una nota, y la fila muestra «en el dinero» / «fuera del dinero».
- Se puede marcar o desmarcar un lote a mano: `exercise` fuerza ejercer y `skip` impide ejercer (solo con la
  casilla activa). Cambiar la casilla borra esas marcas manuales.
- Con BCI (1000 acciones desde 2016-03-01) las tres OSA con precio resultan en el dinero y se ejercen. 8 tests
  nuevos en el motor (35) y 1 en la API (118 de 119 pasan; falla solo la conocida). No probado en el navegador.

## 22. Tickers antiguos con espacio (`SM-CHILE B`) en la carga manual

- **Problema:** 13 tickers antiguos se guardaron con espacio (`SM-CHILE A`, `SM-CHILE B`, `LAS CONDES`…) y los
  nuevos se normalizan con guion bajo. Las altas manuales buscaban por igualdad exacta, así que `SM-CHILE_B` no
  encontraba `SM-CHILE B`; al crearlo a mano quedó un ticker duplicado (`SM-CHILE_B`, id 2010, origen
  `manual_added`) con una acción corporativa (id 7452, canje del 2019-06-03) fuera del ticker que tiene los datos
  (`SM-CHILE B`, id 1586).
- **Corrección:** `app/store/stock_lookup.py` busca siempre por nombre normalizado y, si existen ambos, gana el
  de menor id. Lo usan las altas manuales (`POST /dividends`, `/dividends/stocks`, `/dividends/corporate-actions`),
  el cargador del archivo, el registro manual, la calculadora y la búsqueda de precios. Crear `SM-CHILE_B` con
  `SM-CHILE B` existente responde 409. 2 tests nuevos (120 de 121 pasan; falla solo la conocida).
- **Pendiente (requiere aprobación):** la fila 7452 sigue en el ticker duplicado 2010, por lo que la calculadora
  no la ve. No se tocó ningún dato.

## 23. Borrar cargas manuales

- Regla: no se borran datos del archivo fuente (se excluyen), pero sí lo ingresado a mano. Endpoints nuevos:
  `GET /dividends/manual-entries` (lo cargado desde la interfaz, con id), `DELETE /dividends/manual/dividends/{id}`,
  `DELETE /dividends/manual/corporate-actions/{id}` y `DELETE /dividends/manual/stocks/{id}`.
- Guardas: solo se borran filas con `source_file = 'manual_ui'` (las del archivo responden 403); un ticker solo
  si su origen es `manual_added` y no tiene dividendos, acciones corporativas ni precios (409 si aún tiene filas).
- Cada borrado deja un registro `delete_row` / `delete_stock` en `dividend_change_log` con los valores borrados; el
  historial nunca se borra.
- La tab «Carga manual» muestra tickers, acciones y dividendos manuales con botón «borrar» (con confirmación).
- Tras borrar, regenerar el registro manual (`python scripts/manual_registry.py export`) y comitearlo: en otro
  computador que ya importó el registro anterior, la fila seguirá hasta borrarla allí también.
- 2 tests nuevos (122 de 123 pasan; falla solo la conocida). No probado en el navegador.

## 24. Precios de Yahoo Finance en parquet

- `scripts/yahoo_prices.py` (lógica en `app/store/yahoo_prices.py`): `init-map`, `download`, `status`. Un parquet por
  ticker en `data/yahoo_prices/` (carpeta ignorada por git), con `date, open, high, low, close, adj_close, volume,
  dividends, stock_splits, nemo, yahoo_ticker`. No escribe en la base. Dependencias nuevas: `yfinance`, `pyarrow`.
- Conversión en `manual_overrides/yahoo_ticker_map.csv` (338 filas; regla `NEMO → NEMO.SN`, `_` → `-`; los 43 `-OSA`
  y las colisiones quedan deshabilitados). `init-map` solo agrega lo que falta. Validaciones: columnas, nemo y
  ticker obligatorios y sin repetir, caracteres válidos.
- Descarga incremental con 7 días de traslape; si el traslape no coincide (ajuste por dividendo nuevo) se rehace todo.
  Escritura atómica; un error o falta de datos no toca el archivo existente; parquet dañado se rehace; pausa de 1 s
  entre tickers.
- Probado con red solo en CMPC.SN (2000-01-03 a hoy, 6.793 filas), BCI.SN y CHILE.SN (desde 2008-01-02, 4.717
  filas); segunda corrida de CMPC = `up_to_date`. Contra los boletines de la base: CMPC coincide en 99,2 % de los
  días (<0,5 %), CHILE en 75 % y BCI en 26 % porque el `close` de Yahoo se ajusta por liberadas y splits. Los otros
  335 tickers no se han descargado ni se sabe cuántos existen en Yahoo con la regla por defecto.
- 28 tests nuevos sin red (`app/tests/test_yahoo_prices.py`).

## 25. Precios SAFP: descarga histórica y proceso diario

- Fuente: `spensiones.cl/apps/GetFile.php?id=006&namefile=AAAA/mes/pAAAAMMDD.zip` (mes en español abreviado; solo días
  hábiles de Chile; desde 2001-01-03). Antes de bajar, un `HEAD` indica si el día existe: `200` + `application/zip` +
  `content-length` si existe; `302` hacia `/405` si no (feriado o aún no publicado), y entonces no se baja nada.
- Lógica en `app/ingest/safp.py`; `scripts/descarga_safp_precios.py` tiene `historico`, `diario` y `estado`. De cada zip
  se guarda solo el `.txt` en `preciosSafp/pAAAAMMDD.txt` (carpeta ignorada por git). Los feriados confirmados quedan
  en `_sin_dato.txt` (los de los últimos 10 días se reconsultan por si aún no estaban publicados). Escritura atómica,
  3 reintentos y validación de tamaño; nunca vuelve a bajar un archivo existente.
- Histórico ya descargado: 6.464 archivos de 2001-01-03 a 2026-11-19 (7,8 GB), 289 feriados, 0 errores; 4 timeouts
  que se recuperaron con reintento. El contenido de los archivos no se ha revisado (el formato cambia en 2016: de
  ~2 MB a ~30 KB por día).
- Proceso diario: nuevo `JobType.safp_download` (migración `f8c3d5e0b2a7`, solo agrega el valor al enum) y un trabajo
  de APScheduler a las 06:00 hora del servidor (`SAFP_CRON`, por defecto `0 6 * * *`; carpeta en `SAFP_DIR`). Cada
  ejecución revisa ayer y los 10 días anteriores, así que recupera días perdidos. Si la app estuvo apagada y hay un
  día hábil sin intentar, se recupera 30 s después de arrancar. Un candado impide dos descargas simultáneas. El job
  queda `failed` si algún día no se pudo bajar. El proceso solo corre mientras la app (uvicorn) esté levantada.
- Tab «Precios SAFP» (`GET /api/safp/status`, `POST /api/safp/run`): estado (al día / descargando / pendiente / error),
  último archivo, última descarga exitosa, última y próxima ejecución, estado de los últimos días hábiles, botón
  «Ejecutar ahora» e historial con log.
- 9 tests nuevos sin red (`app/tests/test_safp.py`); suite: 159 pasan, 1 falla la conocida. Probado en vivo: estado
  por API, ejecución del job y redescarga real de 2026-11-19 (idéntica al original). La pestaña no se ha visto en
  el navegador (solo compila).
