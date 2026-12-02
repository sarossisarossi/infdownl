import { PricePanel } from '../lib/PricePanel'
import { basePriceConfig } from '../lib/priceConfig'
import { withCorporateActions } from '../lib/withCorporateActions'

// Se crea una sola vez: PricePanel recarga los datos cuando cambia la config, así que debe ser estable.
const config = withCorporateActions(basePriceConfig)

export function AdjustedPricesPage({ nemo }: { nemo?: string }) {
  return <PricePanel config={config} initialNemo={nemo} />
}
