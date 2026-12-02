import { api, type SafpPricePoint } from './api'
import { fmtNum } from './priceFormat'
import type { PricePanelConfig } from './PricePanel'

export const basePriceConfig: PricePanelConfig<SafpPricePoint, null> = {
  title: 'Price (SAFP, tipo ACC)',
  subtitle: 'Fuente: preciosSafp/safp_precios.parquet. Historia completa desde el primer dato del nemotécnico.',
  load: (nemo) => api.safpAccPrices(nemo).then((rows) => ({ rows, extra: null })),
  lines: [{ label: 'Precio', color: '#2962ff', value: (r) => r.precio }],
  columns: [
    { header: 'Fecha', cell: (r) => r.fecha },
    { header: 'Moneda', cell: (r) => r.moneda },
    { header: 'Precio', cell: (r) => fmtNum(r.precio), right: true },
    { header: 'c5', cell: (r) => fmtNum(r.c5), right: true },
    { header: 'c6', cell: (r) => fmtNum(r.c6), right: true },
    { header: 'c7', cell: (r) => fmtNum(r.c7), right: true },
    { header: 'c8', cell: (r) => r.c8 || '—' },
  ],
}
