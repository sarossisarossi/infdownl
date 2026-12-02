import { useEffect, useState } from 'react'
import { api, type CorporateActionRow, type DividendRow } from '../lib/api'

const ALL = 10000

const fmt = (v: unknown) => (v === null || v === undefined || v === '' ? '—' : String(v))
const num = (v: number | null | undefined) => (v === null || v === undefined ? '—' : v.toLocaleString(undefined, { maximumFractionDigits: 12 }))
const flag = (v: boolean | undefined) => (v ? 'sí' : '—')

export function StockPage() {
  const [stocks, setStocks] = useState<string[]>([])
  const [nemo, setNemo] = useState('')
  const [divs, setDivs] = useState<DividendRow[] | null>(null)
  const [acts, setActs] = useState<CorporateActionRow[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.listDividendStocks().then((s) => {
      setStocks(s)
      if (s.length && !nemo) setNemo(s[0])
    }).catch((e) => setError((e as Error).message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (!nemo) return
    setError(null)
    Promise.all([
      api.listDividends({ nemo, limit: ALL }),
      api.listCorporateActions({ nemo, limit: ALL }),
    ])
      .then(([d, a]) => {
        setDivs(d.rows)
        setActs(a.rows)
      })
      .catch((e) => setError((e as Error).message))
  }, [nemo])

  const shade = (excluded?: boolean) => (excluded ? { opacity: 0.45, textDecoration: 'line-through' as const } : undefined)

  return (
    <>
      <h2>By stock</h2>
      <p className="muted">
        Select a ticker to see every dividend and corporate action stored for it. Rows marked
        “excluido” are kept in the database but hidden from exports and loads.
      </p>

      <form className="inline" onSubmit={(e) => e.preventDefault()}>
        <label>
          Ticker{' '}
          <select value={nemo} onChange={(e) => setNemo(e.target.value)}>
            {stocks.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        </label>
        {divs && acts && (
          <span className="muted">
            {' '}{divs.length.toLocaleString()} dividend row(s), {acts.length.toLocaleString()} corporate action row(s)
          </span>
        )}
      </form>

      {error && <p className="error">{error}</p>}

      {divs && (
        <>
          <h3>Dividends — {nemo}</h3>
          <div style={{ overflowX: 'auto' }}>
            <table>
              <thead>
                <tr>
                  <th>Excluido</th><th>ID</th><th>Fec. límite</th><th>Fec. pago</th><th>Tipo</th>
                  <th>Descripción</th><th>Moneda</th><th>Monto declarado</th><th>Monto pagado</th>
                  <th>FX pendiente</th><th>Acc. antes</th><th>Acc. derecha</th><th>Acc. nuevas</th>
                  <th>Pre ant. VC</th><th>Pre ex VC</th><th>Seq</th><th>Archivo</th><th>Origen</th>
                </tr>
              </thead>
              <tbody>
                {divs.map((d) => (
                  <tr key={d.id} style={shade(d.excluded)}>
                    <td>{flag(d.excluded)}</td>
                    <td>{d.id}</td>
                    <td>{fmt(d.fec_lim)}</td>
                    <td>{fmt(d.fec_pago)}</td>
                    <td>{d.tipo}</td>
                    <td>{d.descrip_vc}</td>
                    <td>{fmt(d.declared_currency)}</td>
                    <td>{num(d.declared_amount)}</td>
                    <td>{num(d.paid_amount)}</td>
                    <td>{d.fx_pending ? 'sí' : '—'}</td>
                    <td>{d.num_acc_ant.toLocaleString()}</td>
                    <td>{d.num_acc_der.toLocaleString()}</td>
                    <td>{d.num_acc_nue.toLocaleString()}</td>
                    <td>{num(d.pre_ant_vc)}</td>
                    <td>{num(d.pre_ex_vc)}</td>
                    <td>{d.dedup_seq}</td>
                    <td>{d.source_file}</td>
                    <td>{d.classification_source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {acts && (
        <>
          <h3>Corporate actions — {nemo}</h3>
          <div style={{ overflowX: 'auto' }}>
            <table>
              <thead>
                <tr>
                  <th>Excluido</th><th>ID</th><th>Fec. límite</th><th>Fec. pago</th><th>Tipo de acción</th>
                  <th>Descripción</th><th>Ratio nuevo</th><th>Ratio viejo</th><th>Contraparte</th>
                  <th>Contraparte resuelta</th><th>Acc. antes</th><th>Acc. derecha</th><th>Acc. nuevas</th>
                  <th>Seq</th><th>Origen</th><th>Revisado</th><th>Archivo</th><th>Capturado</th>
                </tr>
              </thead>
              <tbody>
                {acts.map((a) => (
                  <tr key={a.id} style={shade(a.excluded)}>
                    <td>{flag(a.excluded)}</td>
                    <td>{a.id}</td>
                    <td>{fmt(a.fec_lim)}</td>
                    <td>{fmt(a.fec_pago)}</td>
                    <td>{a.action_type}</td>
                    <td>{a.descrip_vc}</td>
                    <td>{num(a.ratio_new)}</td>
                    <td>{num(a.ratio_old)}</td>
                    <td>{fmt(a.counterparty_nemo)}</td>
                    <td>{a.counterparty_nemo ? (a.counterparty_resolved ? 'sí' : 'no') : '—'}</td>
                    <td>{(a.num_acc_ant ?? 0).toLocaleString()}</td>
                    <td>{(a.num_acc_der ?? 0).toLocaleString()}</td>
                    <td>{(a.num_acc_nue ?? 0).toLocaleString()}</td>
                    <td>{a.dedup_seq ?? 0}</td>
                    <td>{a.classification_source}</td>
                    <td>{fmt(a.reviewed_at)}</td>
                    <td>{a.source_file}</td>
                    <td>{fmt(a.captured_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  )
}
