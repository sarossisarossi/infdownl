# Probe de fundamentales EODHD (fase F1)

Hecho el 2026-12-02. Costo total: **551 llamadas** (55 fichas × 10, incluida la de la ruta v1.1, + 1 del calendario).
Costo medido con `/api/user` antes y después de cada consulta, sin otras descargas corriendo. Archivos raw de
la muestra: `data/raw/eodhd_fund/probe/` (fuera de git).

## Costo y tamaño

| Prueba | Resultado |
|---|---|
| `fundamentals/AAPL.US` sin `filter` | HTTP 200, **10 llamadas**, 990 KB, 100 KB gzip |
| `fundamentals/AAPL.US` con `filter` (9 secciones) | HTTP 200, **10 llamadas**, 974 KB, 97 KB gzip |
| `v1.1/fundamentals/MSFT.US` con `filter` | Igual que la ruta normal: 10 llamadas, mismo contenido |
| Ticker inexistente (`ZZZZQQ.US`) | **HTTP 404, cobra 10 llamadas** |
| `AAC_old.US` (símbolo reutilizado) | HTTP 404, cobra 10 llamadas |
| Empresa sin estados (Enron, RadioShack) | HTTP 200, ~2 KB, **cobra 10 llamadas** |
| `bulk-fundamentals` (2 símbolos) | **HTTP 403 Forbidden, 0 llamadas**: el plan no incluye bulk |
| `calendar/earnings` (1 semana) | HTTP 200, **1 llamada**, 4.326 reportes de todas las bolsas |

Conclusiones:

- `filter` no cambia el costo y casi no reduce el tamaño (Holders e InsiderTransactions pesan poco). Se usa
  igual, para no guardar lo que no se va a cargar.
- Todo cobra 10: datos completos, vacío o 404. No hay forma de saber antes si una empresa trae datos.
- `refresh --bulk` queda fuera (sin acceso). Los refrescos van por empresa (10 llamadas cada una).
- El calendario de earnings sirve para `refresh --reported-between` a costo casi nulo.

## Qué trae cada tipo de empresa

| Empresa | Estados anuales | Trimestrales | gzip |
|---|---|---|---|
| AAPL (grande) | 1985–2026 (42) | 165 | 97 KB |
| KODK | 1985–2025 (41) | 166 | 77 KB |
| AAME (microcap) | 1985–2025 (41) | 163 | 70 KB |
| ADVB (microcap reciente) | 2021–2026 (6) | 18 | 11 KB |
| SIVBQ (deslistada 2023) | 1985–2022 (38) | 132 | 71 KB |
| TWTR (deslistada 2022) | 2010–2021 (12) | 41 | 34 KB |
| YHOO (deslistada 2017) | 2014–2016 (3) | 5 | 6 KB |
| ENRNQ (2004), RSH (2015) | vacío | vacío | <2 KB |
| SPY (ETF) | sin Financials (con el filtro no trae `ETF_Data`) | — | <1 KB |
| FALABELLA, CHILE, SQM-B, MELON, VOLCAN | 2014/2015–2025 | desde 2017/2018 | 15–33 KB |
| COPEC | 2006–2025 (20) | desde 2011 (63) | 43 KB |
| CFIMBIDA-A (fondo, viene como Common Stock) | vacío | vacío | 1 KB |

**Muestra al azar de 30 deslistadas US (Common Stock):** 22 traen estados (73%), 8 vienen vacías. Historia
típica: 1 a 7 años; algunas hasta 23. Promedio ~10 KB gzip. De 4 símbolos `_old`, 2 traen datos, 1 vacío y
`AAC_old` da 404: no se excluyen.

## Detalles de formato

- Números como texto (`"114477000000.00"`) o `null`; hay que convertir sin fallar.
- Cada período trae `date`, `filing_date` (vacío en Chile) y `currency_symbol`.
- **La moneda va por período**: COPEC y SQM-B reportan en USD aunque coticen en CLP, y MELON mezcla USD y CLP
  entre períodos. Se guarda la moneda en cada fila.
- Campos por período: balance 64 (AAPL: 39 con dato), resultados 34 (22), flujo de caja 32 (24).
- `outstandingShares`: `annual` y `quarterly`, indexados `"0"`, `"1"`… con `dateFormatted` y `shares`.
- `Earnings`: `History` (incluye el próximo reporte con `epsActual` nulo), `Trend` y `Annual`.
- `General.IsDelisted` es `true` en deslistadas US, pero `null` en las chilenas deslistadas (MELON, VOLCAN).
- `General.DelistedDate` vale `2026-12-01` cuando EODHD no conoce la fecha: no sirve para ordenar.
- Una deslistada antigua puede traer datos de otra empresa con el mismo símbolo (DC_old: deslistada en 2000
  con estados 2016–2020). Lo marca `verify` como sospechoso.

## Estimación final

| Alcance | Empresas | Llamadas | Días (90.000/día) | Raw gzip |
|---|---|---|---|---|
| Chile (SN, Common Stock) | 258 (13 son fondos CFI) | ~2.600 | <1 | ~6 MB |
| US listados | 17.494 | ~175.000 | ~2 | ~0,7 GB |
| US deslistados | 33.456 (1.773 `_old`) | ~335.000 (~27% vacías) | ~3,7 | ~0,3 GB |
| **Total** | **51.208** | **~512.000** | **~5,7** | **~1 GB** |

Filas esperadas en `fund_statement`: ~5,5 millones (AAPL ~600, deslistada típica ~60). Guardando en el jsonb
solo los campos con dato, ~4 GB en PostgreSQL. Disco libre al probar: 137 GB.

## Cambios al plan

1. Sin `refresh --bulk` (HTTP 403).
2. Orden de los deslistados: no hay fecha de deslistado ni precios bajados (`eod_download` solo tiene los
   vigentes). Se usa como aproximación la fecha del último dividendo en `eodhd.dividend` (más reciente
   primero) y después el resto por código.
3. Moneda por fila en `fund_statement`.
4. `Earnings.Annual` se guarda en `fund_earnings` junto con `History` (columna `kind`); `Trend` va en
   `fund_snapshot`.
