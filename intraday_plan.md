# Intradía: plan de descarga (EODHD, EE. UU.)

Rama `intraday` (desde `afp`, 2026-12-15). Medido el 2026-12-15 con el token del proyecto.

## Cómo cobra EODHD (medido)
- `/api/intraday/{CODE}.US`: **5 llamadas por consulta**, traiga datos, venga vacía o dé 404. Un solo ticker por consulta
  (`CODE1,CODE2` → 404). Sin bulk intradía.
- Ventana máxima: **1m 120 días**, 5m 600, 1h 7.200 (120 días + 1 s da 422). Pedir siempre la ventana completa.
- Historia: 1m desde 2004 (con pre y post mercado), 5m y 1h desde 2020-10. Chile casi no tiene (CMPC 1h: 2023-08 a 2025-04).
- Los datos se finalizan 2-3 h después del cierre. Precios **sin ajustar por splits** (AAPL 500 → 129 en 2020-08-31).
- Cuota diaria 100.000 llamadas (máx. 1.000 consultas/min). Se dejan 10.000 libres. Tope propio de 50.000 llamadas intradía por día (configurable, `INTRADAY_DAILY_CAP` o campo en la pestaña).

## Cómo se ahorran llamadas
1. **Grilla fija de ventanas** (origen 2000-01-01, 120/600/7.200 días): la misma ventana no se pide dos veces.
2. **No se pide antes** de la primera fecha con precio diario del ticker ni del inicio del intervalo.
3. **5 min para lo poco transado** (menos de US$ 1 M/día): ~74.000 llamadas en vez de ~225.000 en 1 min.
4. Las velas de 5 min y 1 h se arman desde 1 min sin gastar (pestaña Ver).
5. La última ventana queda abierta y solo se vuelve a pedir cuando hay días nuevos: actualizar cada ~4 meses cuesta
   ~33.000 llamadas por vuelta (no cada mes).

## Almacenamiento
- Carpeta `intraday_dir` (por omisión `/mnt/data/mdhub_intraday`, setting `INTRADAY_DIR`): disco aparte de Postgres.
  Para cambiar de disco: copiar la carpeta y cambiar la ruta.
- `{intervalo}/{TICKER}/{año}.parquet`, columnas `ts` (s UTC), `open`, `high`, `low`, `close`, `volume`; zstd; ~14 B/vela.
  Escritura atómica; volver a pedir una ventana mezcla por `ts`.
- Postgres solo guarda `eodhd.intraday_window` (qué ventanas se pidieron y cómo salieron).

## Universo y costo (plan, 2026-12-15)
| Grupo | Tickers | Intervalo | Período | Ventanas | Llamadas | Días de cuota | GB (est.) |
|---|---|---|---|---|---|---|---|
| Más de US$ 1 M/día | 6.692 | 1m | 5 años | 98.054 | 490.270 | 5,4 | ~32 |
| Menos de US$ 1 M/día | 4.619 | 5m | desde 2020-10 | 14.728 | 73.640 | 0,8 | ~1 |

El estimado de GB es conservador: el piloto pesó ~1,7 veces menos de lo estimado.

## Piloto (2026-12-15)
50 tickers (mezcla de liquidez y ETF), 1m, 2025-12-15 a 2026-12-15: 200 ventanas, **1.000 llamadas**, 4,35 M de velas,
**60 MB** (13,8 B/vela), 195 ventanas con datos y 5 vacías, sin errores. Contra `eodhd.eod_price`:
- Cobertura de días: la mediana de los tickers tiene todos los días hábiles.
- Cierre de la última vela regular vs cierre diario: dentro de 0,1 % el 85 % de los días (mediana), dentro de 1 % el 97 %
  (la vela de 1 min no incluye la subasta de cierre).
- Volumen sesión regular / volumen diario: mediana 0,83; con pre y post mercado, 1,14.
- Casos a mirar: PARA (símbolo reutilizado, 87 días) y HCTI (volumen diario 16× distinto).

## Fuera del alcance (por ahora)
Chile, deslistadas (sesgo de sobrevivencia en pruebas de trading), historia anterior a 2021, programar la actualización.

## Calidad de datos y normalización (plan)

**Hallazgo (muestra de 50 tickers, ~400 días, 6,3 M de velas de 1 min).** 1.599 saltos de más de 5 % entre velas
seguidas del mismo día: 1.550 en pre/postmercado (volumen mediano de 51 a 61 acciones, casi la mitad se deshace en la
vela siguiente) y 49 en sesión regular (casi todos en la vela de las 9:30). 41 están a más de 30 % del cierre diario del
mismo día: errores casi seguros (p. ej. CL 2026-04-07 postmercado: 273,29 con 1 acción, el cierre fue 83,13; LRCX
2026-01-09: 98,41 y 218,25; AMP 2026-09-14; STRL 2026-06-03; ALAB 2026-05-18). Además, en las pruebas el volumen de las velas
de 1 min suma hasta ~2× el volumen diario en algunos días (CL 2026-04-06: 6,97 M contra 3,51 M): por revisar.

**Principio:** el dato crudo (Parquet) no se toca, igual que el esquema `eodhd`. Todo lo que se corrige se hace al leer,
con reglas explícitas y editables, y cada hallazgo queda registrado en `eodhd.intraday_anomaly` (estado nuevo /
reportado / descartado, con nota). Nada se borra.

**Pasos**
1. **Detectar y mostrar (hecho, pestaña Intradía › Calidad datos):** tabla de saltos con el día anterior, el del salto y el
   siguiente. Tipos: fuera de escala (> 30 % del cierre diario), pico (se deshace en la vela siguiente), salto de nivel.
2. **Revisar a mano una muestra** de cada tipo y sesión para fijar los umbrales (¿cuánto es ruido real y cuánto error?).
   Marcar los errores como «reportado» y los reales como «descartado».
3. **Reglas de lectura limpia (a decidir tras el paso 2):**
   a. ajuste por splits (ya existe, opción «ajustar» de Ver);
   b. quitar las velas fuera de escala (precio a > 30 % del cierre diario del mismo día);
   c. opcional: ignorar velas de pre/postmercado con menos de N acciones, o con precio fuera del rango de las velas vecinas;
   d. opcional: sin picos (salto > X % que se deshace en 1–2 velas) con volumen bajo.
4. **Otros controles (aún no hechos):** saltos entre un día y el siguiente (splits sin ajustar), días con velas faltantes
   o duplicadas, y el volumen de las velas contra el volumen diario.
5. **Exportar para EODHD:** CSV con ticker, hora (UTC y Nueva York), valor recibido, valor esperado (cierre diario),
   volumen y la consulta que lo reproduce, sin el token. Lo envía el usuario; mdhub no escribe a EODHD.
6. **Que el backtest y el monitor usen la lectura limpia**, con la misma regla, para que ninguna señal salga de un error.
