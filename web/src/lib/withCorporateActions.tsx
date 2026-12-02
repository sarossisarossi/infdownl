import { api, type SafpAdjustedPoint, type SafpAdjusted, type SafpPricePoint } from './api'
import { fmtNum } from './priceFormat'
import type { PriceData, PricePanelConfig } from './PricePanel'

const TIPO_LABEL: Record<string, string> = {
  forward_split: 'Split',
  reverse_split: 'Split inverso',
  bonus_issue: 'Liberadas',
  spinoff: 'División',
  provisorio: 'Dividendo provisorio',
  definitivo: 'Dividendo definitivo',
  adicional: 'Dividendo adicional',
  eventual: 'Dividendo eventual',
  reparto_capital: 'Reparto de capital',
  optativo: 'Dividendo optativo',
}

type Adjusted = PriceData<SafpAdjustedPoint, Pick<SafpAdjusted, 'events' | 'splices'>>

/** Decora una configuración de panel de precios con los ajustes por acciones corporativas (splits y
 *  acciones liberadas): carga el mismo precio desde `/prices-adjusted`, agrega la línea ajustada, las
 *  columnas factor / precio ajustado, un marcador por evento aplicado y la tabla de eventos. */
export function withCorporateActions<X>(base: PricePanelConfig<SafpPricePoint, X>): PricePanelConfig<SafpAdjustedPoint, Adjusted['extra']> {
  return {
    ...base,
    title: `${base.title} · ajustado por acciones corporativas`,
    subtitle: 'Ajustada = precio ÷ factor acumulado de splits, liberadas y divisiones posteriores (en una división se suma el valor de las acciones recibidas de la sociedad nueva). Ajustada + dividendos agrega además los dividendos en efectivo (el precio cae el monto pagado). No ajusta emisiones de pago (OSA), canjes por otra compañía ni dividendos optativos.',
    load: (nemo): Promise<Adjusted> => api.safpAccPricesAdjusted(nemo).then((r) => ({ rows: r.prices, extra: { events: r.events, splices: r.splices } })),
    lines: [
      { label: 'Cruda', color: '#9ca3af', width: 1, value: (r: SafpAdjustedPoint) => r.precio },
      { label: 'Ajustada', color: '#2962ff', value: (r: SafpAdjustedPoint) => r.precio_ajustado },
      { label: 'Ajustada + dividendos', color: '#e11d48', value: (r: SafpAdjustedPoint) => r.precio_ajustado_div },
    ],
    columns: [
      ...base.columns.slice(0, 3),
      { header: 'Factor', cell: (r: SafpAdjustedPoint) => fmtNum(r.factor), right: true },
      { header: 'Precio ajustado', cell: (r: SafpAdjustedPoint) => fmtNum(r.precio_ajustado), right: true },
      { header: 'Ajustado + dividendos', cell: (r: SafpAdjustedPoint) => fmtNum(r.precio_ajustado_div), right: true },
      { header: 'Origen', cell: (r: SafpAdjustedPoint) => r.origen },
      { header: 'Corrección', cell: (r: SafpAdjustedPoint) => (r.corregido ? `corregido (SAFP ${fmtNum(r.precio_safp ?? null)})` : '') },
      ...base.columns.slice(3),
    ],
    markers: (d: Adjusted) => [
      ...d.extra.events.filter((e) => e.applied && e.effective_from && e.categoria === 'accion').map((e) => ({
        date: e.effective_from as string,
        text: `${TIPO_LABEL[e.action_type] ?? e.action_type} ×${fmtNum(e.multiplier)}`,
      })),
      ...d.extra.splices.filter((x) => x.empalmado).map((x) => ({
        date: x.fec_lim,
        text: `Canje ${x.pred} → ${x.succ}`,
        color: '#10b981',
      })),
    ],
    sections: (d: Adjusted) => (
      <>
        <h3>Ajustes ({d.extra.events.length})</h3>
        {d.extra.events.length === 0 ? (
          <p className="muted">Sin splits ni acciones liberadas para este nemotécnico.</p>
        ) : (
          <div style={{ maxHeight: 360, overflow: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>Fecha límite</th>
                <th>Nemo</th>
                <th>Tipo</th>
                <th>Descripción</th>
                <th style={{ textAlign: 'right' }}>Monto (CLP)</th>
                <th style={{ textAlign: 'right' }}>Multiplicador</th>
                <th>Efectivo desde</th>
                <th>Estado</th>
              </tr>
            </thead>
            <tbody>
              {[...d.extra.events].reverse().map((e, i) => (
                <tr key={`${e.fec_lim}-${i}`} style={e.applied ? undefined : { opacity: 0.6 }}>
                  <td>{e.fec_lim}</td>
                  <td>{e.nemo}{e.heredado_de && <span className="muted"> (historial de {e.heredado_de})</span>}</td>
                  <td>{TIPO_LABEL[e.action_type] ?? e.action_type}</td>
                  <td>{e.descrip}</td>
                  <td style={{ textAlign: 'right' }}>{fmtNum(e.monto)}</td>
                  <td style={{ textAlign: 'right' }}>{fmtNum(e.multiplier)}</td>
                  <td>{e.effective_from ?? '—'}</td>
                  <td>{e.applied ? `aplicado${e.reason ? ` (${e.reason})` : ''}` : `no aplicado: ${e.reason}`}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        )}
        {d.extra.splices.length > 0 && (
          <>
            <h3>Empalmes por canje ({d.extra.splices.length})</h3>
            <p className="muted">
              Canjes registrados (tipo exchange_other con contraparte) que unen la serie de otro nemotécnico a esta.
              «Razón» = primer precio nuevo ÷ último precio antiguo (convertido); cerca de 1 significa que el precio es continuo.
            </p>
            <table>
              <thead>
                <tr>
                  <th>Fecha límite</th>
                  <th>Antes</th>
                  <th>Después</th>
                  <th style={{ textAlign: 'right' }}>Razón nuevo:antiguo</th>
                  <th style={{ textAlign: 'right' }}>Razón empalme</th>
                  <th>Estado</th>
                </tr>
              </thead>
              <tbody>
                {d.extra.splices.map((x, i) => (
                  <tr key={`${x.pred}-${x.fec_lim}-${i}`} style={x.empalmado ? undefined : { opacity: 0.6 }}>
                    <td>{x.fec_lim}</td>
                    <td>{x.pred}</td>
                    <td>{x.succ}</td>
                    <td style={{ textAlign: 'right' }}>{fmtNum(x.ratio_new)} : {fmtNum(x.ratio_old)}</td>
                    <td style={{ textAlign: 'right' }}>{fmtNum(x.razon_empalme === null ? null : Math.round(x.razon_empalme * 1000) / 1000)}</td>
                    <td>{x.empalmado ? 'unido' : x.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </>
    ),
  } as PricePanelConfig<SafpAdjustedPoint, Adjusted['extra']>
}
