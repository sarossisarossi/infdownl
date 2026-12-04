import { useEffect, useMemo, useState } from 'react'
import {
  api,
  type EodhdExchange,
  type FundCompany,
  type FundCompanyDetail,
  type FundRecord,
  type FundStatement,
  type FundStatementRows,
} from '../lib/api'
import { FundChart, type FundSeries } from '../lib/FundChart'

// EODHD › Ver fundamentales: elegir bolsa → compañía → ficha con gráficos y tablas. Solo lectura.

const PAGE = 100
const pad = (n: number) => String(n).padStart(2, '0')
export const fmtTs = (s: unknown) => {
  if (!s) return '—'
  const d = new Date(String(s))
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}
export const nf = (n: number) => n.toLocaleString('es-CL')
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const str = (v: unknown): string => (v === null || v === undefined || v === '' ? '—' : String(v))
const mill = (v: unknown) => {
  const n = num(v)
  return n === null ? '' : (n / 1e6).toLocaleString('es-CL', { maximumFractionDigits: 1, minimumFractionDigits: 1 })
}
export const big = (v: unknown) => {
  const n = num(v)
  if (n === null) return '—'
  if (Math.abs(n) >= 1e9) return `${(n / 1e9).toLocaleString('es-CL', { maximumFractionDigits: 1 })} mil millones`
  if (Math.abs(n) >= 1e6) return `${(n / 1e6).toLocaleString('es-CL', { maximumFractionDigits: 1 })} millones`
  return n.toLocaleString('es-CL')
}
export const STATUS_LABEL: Record<string, string> = { done: 'descargada', no_data: 'sin datos', error: 'error', pending: 'pendiente' }

const STATEMENT_LABEL: Record<FundStatement, string> = {
  income_statement: 'Resultados',
  balance_sheet: 'Balance',
  cash_flow: 'Flujo de caja',
}
const COL_LABEL: Record<string, string> = {
  total_revenue: 'Ingresos',
  cost_of_revenue: 'Costo de ventas',
  gross_profit: 'Utilidad bruta',
  operating_income: 'Resultado operacional',
  ebit: 'EBIT',
  ebitda: 'EBITDA',
  interest_expense: 'Gasto financiero',
  income_before_tax: 'Utilidad antes de impuestos',
  income_tax_expense: 'Impuestos',
  net_income: 'Utilidad neta',
  total_assets: 'Activos totales',
  total_current_assets: 'Activos corrientes',
  total_liab: 'Pasivos totales',
  total_current_liabilities: 'Pasivos corrientes',
  total_equity: 'Patrimonio',
  cash_and_equivalents: 'Caja y equivalentes',
  cash_and_short_term_investments: 'Caja e inversiones de corto plazo',
  total_debt: 'Deuda total',
  long_term_debt: 'Deuda de largo plazo',
  net_debt: 'Deuda neta',
  shares_outstanding: 'Acciones en circulación (unidades)',
  operating_cash_flow: 'Flujo operacional',
  capex: 'Capex',
  free_cash_flow: 'Flujo libre',
  dividends_paid: 'Dividendos pagados',
  investing_cash_flow: 'Flujo de inversión',
  financing_cash_flow: 'Flujo de financiamiento',
  stock_repurchase: 'Compra/venta de acciones propias',
}
const HIGHLIGHTS: [string, string, 'big' | 'num' | 'pct' | 'txt'][] = [
  ['MarketCapitalization', 'Capitalización', 'big'],
  ['PERatio', 'P/U', 'num'],
  ['EarningsShare', 'UPA', 'num'],
  ['DividendYield', 'Rentabilidad por dividendo', 'pct'],
  ['ProfitMargin', 'Margen neto', 'pct'],
  ['ReturnOnEquityTTM', 'ROE (12 m)', 'pct'],
  ['RevenueTTM', 'Ingresos (12 m)', 'big'],
  ['MostRecentQuarter', 'Último trimestre', 'txt'],
]
const fmtHl = (v: unknown, kind: 'big' | 'num' | 'pct' | 'txt') => {
  if (kind === 'txt') return str(v)
  const n = num(v)
  if (n === null) return '—'
  if (kind === 'big') return big(n)
  if (kind === 'pct') return `${(n * 100).toLocaleString('es-CL', { maximumFractionDigits: 2 })} %`
  return n.toLocaleString('es-CL', { maximumFractionDigits: 2 })
}

export function EodhdFundPage() {
  const [exchanges, setExchanges] = useState<EodhdExchange[]>([])
  const [ex, setEx] = useState('US')
  const [q, setQ] = useState('')
  const [sector, setSector] = useState('')
  const [delisted, setDelisted] = useState<'' | 'false' | 'true'>('')
  const [withData, setWithData] = useState(true)
  const [offset, setOffset] = useState(0)
  const [list, setList] = useState<{ total: number; rows: FundCompany[] } | null>(null)
  const [sectors, setSectors] = useState<{ sector: string; n: number }[]>([])
  const [sel, setSel] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.eodhdExchanges().then((all) => setExchanges(all.filter((e) => !e.removed_at && e.n_symbols > 0)))
      .catch((e) => setError((e as Error).message))
  }, [])
  useEffect(() => {
    api.fundSectors(ex).then(setSectors).catch(() => setSectors([]))
  }, [ex])
  useEffect(() => {
    const h = setTimeout(() => {
      api.fundCompanies({
        exchange: ex, q, sector, delisted: delisted === '' ? undefined : delisted === 'true',
        status: withData ? 'with_data' : '', limit: PAGE, offset,
      }).then(setList).catch((e) => setError((e as Error).message))
    }, 250)
    return () => clearTimeout(h)
  }, [ex, q, sector, delisted, withData, offset])

  const reset = () => setOffset(0)
  return (
    <section className="fund">
      <h2>EODHD › Ver fundamentales</h2>
      <p className="muted">
        Elige la bolsa y la compañía para ver su ficha: datos generales, gráficos y estados financieros. Las descargas se
        hacen en EODHD › Descarga fundamentales.
      </p>
      {error && <p className="error-text">{error}</p>}
      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label>Bolsa{' '}
          <select value={ex} onChange={(e) => { setEx(e.target.value); setSector(''); setSel(null); reset() }}>
            {exchanges.length === 0 && <option value={ex}>{ex}</option>}
            {exchanges.map((e) => <option key={e.code} value={e.code}>{e.code} — {e.name}</option>)}
          </select>
        </label>
        <input placeholder="Buscar (código o nombre)" value={q} onChange={(e) => { setQ(e.target.value); reset() }} />
        <select value={sector} onChange={(e) => { setSector(e.target.value); reset() }}>
          <option value="">Todos los sectores</option>
          {sectors.map((s) => (
            <option key={s.sector || '-'} value={s.sector || '(sin sector)'}>{s.sector || '(sin sector)'} ({nf(s.n)})</option>
          ))}
        </select>
        <select value={delisted} onChange={(e) => { setDelisted(e.target.value as typeof delisted); reset() }}>
          <option value="">Vigentes y deslistadas</option>
          <option value="false">Solo vigentes</option>
          <option value="true">Solo deslistadas</option>
        </select>
        <label><input type="checkbox" checked={withData} onChange={(e) => { setWithData(e.target.checked); reset() }} /> solo con estados financieros</label>
      </div>

      {list && (
        <p className="muted" style={{ margin: '0 0 0.25rem' }}>
          {nf(list.total)} compañías{withData ? ' con estados financieros descargados' : ''}.
          {list.total === 0 && withData && ' Descárgalas en EODHD › Descarga fundamentales.'}
        </p>
      )}
      {list && list.rows.length > 0 && (
        <div className="scroll-box" style={{ maxHeight: '20rem' }}>
          <table>
            <thead>
              <tr>
                <th>Código</th><th>Nombre</th><th>Sector</th><th>Industria</th><th>Situación</th>
                <th style={{ textAlign: 'right' }}>Períodos</th><th>Desde</th><th>Hasta</th>
                <th style={{ textAlign: 'right' }}>Capitalización</th>
              </tr>
            </thead>
            <tbody>
              {list.rows.map((r) => (
                <tr key={r.code} className={sel === r.code ? 'selected' : undefined}>
                  <td className="nowrap">
                    <a href="#" onClick={(e) => { e.preventDefault(); setSel(r.code) }}><b>{r.code}</b></a>
                  </td>
                  <td>{r.name}</td>
                  <td>{r.sector}</td>
                  <td>{r.industry}</td>
                  <td className="nowrap">{r.delisted == null ? '—' : r.delisted ? 'deslistada' : 'vigente'}</td>
                  <td style={{ textAlign: 'right' }}>{r.n_periods == null ? '' : nf(r.n_periods)}</td>
                  <td className="nowrap">{r.first_period ?? ''}</td>
                  <td className="nowrap">{r.last_period ?? ''}</td>
                  <td style={{ textAlign: 'right' }} className="nowrap">{r.market_cap ? `${big(r.market_cap)} ${r.currency ?? ''}` : ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list && list.total > PAGE && (
        <p>
          <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>← Anterior</button>{' '}
          {offset + 1}–{Math.min(offset + PAGE, list.total)} de {nf(list.total)}{' '}
          <button disabled={offset + PAGE >= list.total} onClick={() => setOffset(offset + PAGE)}>Siguiente →</button>
        </p>
      )}

      {sel && <CompanyCard key={`${ex}.${sel}`} ex={ex} code={sel} onClose={() => setSel(null)} />}
    </section>
  )
}

// ------------------------------------------------------------------------------------------- ficha

export function CompanyCard({ ex, code, onClose }: { ex: string; code: string; onClose: () => void }) {
  const [d, setD] = useState<FundCompanyDetail | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [stmt, setStmt] = useState<FundStatement>('income_statement')
  const [ptype, setPtype] = useState<'yearly' | 'quarterly'>('yearly')
  const [allLines, setAllLines] = useState(false)
  const [all, setAll] = useState<Partial<Record<FundStatement, FundStatementRows>>>({})
  const [nCols, setNCols] = useState(12)

  useEffect(() => {
    api.fundCompany(ex, code).then(setD).catch((e) => setErr((e as Error).message))
  }, [ex, code])
  useEffect(() => {
    setAll({})
    const sts: FundStatement[] = ['income_statement', 'balance_sheet', 'cash_flow']
    Promise.all(sts.map((s) => api.fundStatements(ex, code, s, ptype)))
      .then((res) => setAll(Object.fromEntries(sts.map((s, i) => [s, res[i]]))))
      .catch((e) => setErr((e as Error).message))
  }, [ex, code, ptype])

  const g = d?.general ?? null
  const sym = d?.symbol ?? null
  const dl = d?.download ?? null
  const hl = (d?.snapshot?.highlights ?? null) as FundRecord | null
  const ss = (d?.snapshot?.shares_stats ?? null) as FundRecord | null
  const rows = all[stmt] ?? null

  const periods = useMemo(() => (rows?.rows ?? []).slice(0, nCols), [rows, nCols])
  const lines = useMemo(() => {
    if (!rows) return [] as { key: string; label: string; fromData: boolean }[]
    const out = rows.key_columns.map((k) => ({ key: k, label: COL_LABEL[k] ?? k, fromData: false }))
    if (allLines) {
      const extra = new Set<string>()
      for (const r of rows.rows) for (const k of Object.keys((r.data as FundRecord | null) ?? {})) extra.add(k)
      for (const k of [...extra].sort()) out.push({ key: k, label: k, fromData: true })
    }
    return out
  }, [rows, allLines])
  const cell = (r: FundRecord, l: { key: string; fromData: boolean }) =>
    l.fromData ? ((r.data as FundRecord | null)?.[l.key]) : r[l.key]

  // acciones: las del balance (al día) junto a la sección outstandingShares de EODHD (atrasada en muchas chilenas)
  const shareRows = useMemo(() => {
    const sec = new Map((d?.shares ?? []).filter((s) => s.period_type === (ptype === 'yearly' ? 'annual' : 'quarterly') && !s.removed_at)
      .map((s) => [String(s.period_end), num(s.shares)]))
    const bal = new Map((all.balance_sheet?.rows ?? []).map((r) => [String(r.period_end), num(r.shares_outstanding)]))
    return [...new Set([...bal.keys(), ...sec.keys()])]
      .filter((k) => bal.get(k) != null || sec.get(k) != null).sort().reverse().slice(0, 12)
      .map((k) => ({ end: k, bal: bal.get(k) ?? null, sec: sec.get(k) ?? null }))
  }, [d, all, ptype])
  const eps = (d?.earnings ?? []).filter((e) => e.kind === 'history' && !e.removed_at).slice(0, 12)

  return (
    <div className="card fund" style={{ marginTop: '1.5rem', padding: '1rem', border: '1px solid var(--border)' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: '1rem' }}>
        <h3 style={{ margin: 0 }}>{code}.{ex} — {str(g?.name ?? sym?.name)}</h3>
        <button onClick={onClose}>Cerrar</button>
      </div>
      {err && <p className="error-text">{err}</p>}
      {d && !g && (
        <p className="muted">
          {dl ? `Descarga: ${STATUS_LABEL[String(dl.status)] ?? str(dl.status)}${dl.error ? ` (${str(dl.error)})` : ''}. ` : 'Aún no descargada. '}
          No hay datos generales cargados.
        </p>
      )}
      {g && (
        <>
          <p className="muted" style={{ margin: '0.25rem 0' }}>
            {str(g.sector)} › {str(g.industry)}
            {g.gic_sub_industry ? ` · GICS: ${str(g.gic_sector)} › ${str(g.gic_sub_industry)}` : ''}
            {' · '}{g.is_delisted || sym?.delisted ? `deslistada${g.delisted_date ? ` (${str(g.delisted_date)})` : ''}` : 'vigente'}
            {' · '}moneda {str(g.currency)}
          </p>
          {g.description ? <p style={{ maxWidth: '60rem' }}>{String(g.description)}</p> : null}
          <p className="muted" style={{ margin: '0.25rem 0' }}>
            CIK {str(g.cik)} · ISIN {str(g.isin ?? sym?.isin)} · empleados {num(g.employees) !== null ? nf(num(g.employees)!) : '—'}
            {' · '}IPO {str(g.ipo_date)} · cierre fiscal {str(g.fiscal_year_end)}
            {g.web_url ? <> · <a href={String(g.web_url)} target="_blank" rel="noreferrer">{String(g.web_url)}</a></> : null}
            {' · '}EODHD actualizó {str(g.eodhd_updated_at)} · descargada {fmtTs(dl?.ok_at)}
          </p>
        </>
      )}
      {hl && (
        <div style={{ display: 'flex', gap: '1.5rem', flexWrap: 'wrap', margin: '0.75rem 0' }}>
          {HIGHLIGHTS.map(([k, label, kind]) => (
            <div key={k}><div className="muted" style={{ fontSize: '0.8rem' }}>{label}</div><b>{fmtHl(hl[k], kind)}</b></div>
          ))}
          {ss && (
            <>
              <div><div className="muted" style={{ fontSize: '0.8rem' }}>Acciones en circulación</div><b>{big(ss.SharesOutstanding)}</b></div>
              <div><div className="muted" style={{ fontSize: '0.8rem' }}>Free float</div><b>{big(ss.SharesFloat)}</b></div>
            </>
          )}
        </div>
      )}

      {d && d.statements.length > 0 && (
        <>
          <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap', margin: '1rem 0 0.5rem' }}>
            <h4 style={{ margin: 0 }}>Gráficos</h4>
            <button className={ptype === 'yearly' ? 'active' : undefined} onClick={() => setPtype('yearly')}>Anual</button>
            <button className={ptype === 'quarterly' ? 'active' : undefined} onClick={() => setPtype('quarterly')}>Trimestral</button>
            <select value={nCols} onChange={(e) => setNCols(Number(e.target.value))}>
              {[8, 12, 20, 40, 200].map((n) => <option key={n} value={n}>{n === 200 ? 'todos los períodos' : `últimos ${n}`}</option>)}
            </select>
            <span className="muted">Pasa el mouse sobre un período para ver los valores.</span>
          </div>
          <CompanyCharts all={all} detail={d} ptype={ptype} nCols={nCols} />

          <h4>Estados financieros <span className="muted">(millones; moneda en cada columna)</span></h4>
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
            {(Object.keys(STATEMENT_LABEL) as FundStatement[]).map((s) => (
              <button key={s} className={stmt === s ? 'active' : undefined} onClick={() => setStmt(s)}>{STATEMENT_LABEL[s]}</button>
            ))}
            <span className="muted">{ptype === 'yearly' ? 'anual' : 'trimestral'} (se cambia arriba)</span>
            <label><input type="checkbox" checked={allLines} onChange={(e) => setAllLines(e.target.checked)} /> todas las líneas</label>
            <span className="muted">
              {d.statements.filter((s) => s.statement === stmt).map((s) => `${s.period_type === 'yearly' ? 'anual' : 'trimestral'}: ${s.n} (${s.first} a ${s.last})`).join(' · ')}
            </span>
          </div>
          {rows && periods.length > 0 && (
            <div className="scroll-box" style={{ maxHeight: '32rem' }}>
              <table>
                <thead>
                  <tr>
                    <th>Línea</th>
                    {periods.map((p) => (
                      <th key={String(p.period_end)} style={{ textAlign: 'right' }} className="nowrap">
                        {String(p.period_end)}<div className="muted" style={{ fontWeight: 'normal' }}>{str(p.currency)}</div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l) => (
                    <tr key={l.key}>
                      <td className="nowrap" style={l.fromData ? { fontFamily: 'monospace', fontSize: '0.85rem' } : undefined}>{l.label}</td>
                      {periods.map((p) => {
                        const v = cell(p, l)
                        return (
                          <td key={String(p.period_end)} style={{ textAlign: 'right' }} className="nowrap">
                            {l.key === 'shares_outstanding' ? (num(v) !== null ? nf(num(v)!) : '') : typeof v === 'number' ? mill(v) : v == null ? '' : String(v)}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {rows && periods.length === 0 && <p className="muted">Sin períodos de este tipo.</p>}
        </>
      )}
      {d && d.statements.length === 0 && g && <p className="muted">La ficha no trae estados financieros.</p>}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1.5rem', marginTop: '1rem' }}>
        {shareRows.length > 0 && (
          <div>
            <h4>Acciones en circulación ({ptype === 'yearly' ? 'anual' : 'trimestral'})</h4>
            <table>
              <thead><tr><th>Fin</th><th style={{ textAlign: 'right' }}>Según balance</th><th style={{ textAlign: 'right' }}>Sección acciones EODHD</th></tr></thead>
              <tbody>
                {shareRows.map((r) => (
                  <tr key={r.end}>
                    <td className="nowrap">{r.end}</td>
                    <td style={{ textAlign: 'right' }}>{r.bal !== null ? nf(r.bal) : '—'}</td>
                    <td style={{ textAlign: 'right' }} className="muted">{r.sec !== null ? nf(r.sec) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted" style={{ marginTop: '0.25rem' }}>
              Vale la del balance; la sección de acciones de EODHD se quedó atrás en casi todas las chilenas (p. ej. hasta 2023-06-30).
            </p>
          </div>
        )}
        {eps.length > 0 && (
          <div>
            <h4>Utilidad por acción (UPA) por trimestre</h4>
            <table>
              <thead>
                <tr><th>Período</th><th>Reporte</th><th style={{ textAlign: 'right' }}>Real</th><th style={{ textAlign: 'right' }}>Estimado</th><th style={{ textAlign: 'right' }}>Sorpresa</th></tr>
              </thead>
              <tbody>
                {eps.map((e) => (
                  <tr key={String(e.period_end)}>
                    <td className="nowrap">{str(e.period_end)}</td><td className="nowrap">{str(e.report_date)}</td>
                    <td style={{ textAlign: 'right' }}>{num(e.eps_actual) !== null ? num(e.eps_actual)!.toLocaleString('es-CL') : '—'}</td>
                    <td style={{ textAlign: 'right' }}>{num(e.eps_estimate) !== null ? num(e.eps_estimate)!.toLocaleString('es-CL') : '—'}</td>
                    <td style={{ textAlign: 'right' }}>{num(e.surprise_percent) !== null ? `${num(e.surprise_percent)!.toLocaleString('es-CL', { maximumFractionDigits: 1 })} %` : ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------------------------------ gráficos

function CompanyCharts({ all, detail, ptype, nCols }: {
  all: Partial<Record<FundStatement, FundStatementRows>>
  detail: FundCompanyDetail
  ptype: 'yearly' | 'quarterly'
  nCols: number
}) {
  const label = (pe: unknown) => (ptype === 'yearly' ? String(pe).slice(0, 4) : String(pe).slice(0, 7))
  // filas en orden ascendente, últimos nCols períodos
  const asc = (s: FundStatement) => [...(all[s]?.rows ?? [])].slice(0, nCols).reverse()
  // escala de los montos: millones, o miles de millones si son muy grandes (p. ej. balances en CLP)
  const maxRaw = Math.max(0, ...[...asc('balance_sheet'), ...asc('income_statement')]
    .flatMap((r) => [num(r.total_assets), num(r.total_revenue)]).filter((v): v is number => v !== null).map(Math.abs))
  const [div, unitName] = maxRaw >= 1e12 ? [1e9, 'miles de millones'] : [1e6, 'millones']
  const M = (rows: FundRecord[], k: string) => rows.map((r) => (num(r[k]) === null ? null : num(r[k])! / div))
  const pct = (rows: FundRecord[], k: string) => rows.map((r) => {
    const rev = num(r.total_revenue)
    const v = num(r[k])
    if (rev === null || v === null || rev <= 0) return null
    const m = (100 * v) / rev
    return Math.abs(m) > 1000 ? null : m // ingresos casi nulos: margen sin sentido
  })
  const cur = (rows: FundRecord[]) => rows.map((r) => (r.currency ? String(r.currency) : null))

  const inc = asc('income_statement')
  const bal = asc('balance_sheet')
  const cf = asc('cash_flow')
  // Acciones: las del balance (commonStockSharesOutstanding) y las de la sección outstandingShares de EODHD,
  // que en muchas chilenas se quedó atrás (p. ej. CHILE.SN llega a 2023-T2 y el balance a 2026-T3).
  const shareSec = new Map(detail.shares
    .filter((s) => s.period_type === (ptype === 'yearly' ? 'annual' : 'quarterly') && !s.removed_at)
    .map((s) => [String(s.period_end), num(s.shares)]))
  const shareBal = new Map((all.balance_sheet?.rows ?? []).map((r) => [String(r.period_end), num(r.shares_outstanding)]))
  const shareDates = [...new Set([...shareSec.keys(), ...shareBal.keys()])]
    .filter((k) => shareSec.get(k) != null || shareBal.get(k) != null).sort().slice(-nCols)
  const shares = shareDates.map((k) => ({ period_end: k }) as FundRecord)
  const mShares = (m: Map<string, number | null>) => shareDates.map((k) => { const v = m.get(k); return v == null ? null : v / 1e6 })
  const eps = detail.earnings
    .filter((e) => e.kind === (ptype === 'yearly' ? 'annual' : 'history') && !e.removed_at
      && (num(e.eps_actual) !== null || num(e.eps_estimate) !== null))
    .slice(0, nCols).reverse()

  if (!all.income_statement && !all.balance_sheet) return <p className="muted">Cargando…</p>
  const charts: { title: string; note?: string; rows: FundRecord[]; series: FundSeries[]; unit?: 'pct' | 'num'; currency?: boolean; periods?: string[] }[] = [
    {
      title: 'Resultados', note: unitName, rows: inc, currency: true, series: [
        { label: 'Ingresos', values: M(inc, 'total_revenue'), kind: 'bar', slot: 1 },
        { label: 'EBITDA', values: M(inc, 'ebitda'), kind: 'bar', slot: 2 },
        { label: 'Utilidad neta', values: M(inc, 'net_income'), kind: 'bar', slot: 3 },
      ],
    },
    {
      title: 'Márgenes', note: '% de los ingresos', rows: inc, unit: 'pct', series: [
        { label: 'Bruto', values: pct(inc, 'gross_profit'), kind: 'line', slot: 1 },
        { label: 'Operacional', values: pct(inc, 'operating_income'), kind: 'line', slot: 2 },
        { label: 'Neto', values: pct(inc, 'net_income'), kind: 'line', slot: 3 },
      ],
    },
    {
      title: 'Balance', note: unitName, rows: bal, currency: true, series: [
        { label: 'Activos', values: M(bal, 'total_assets'), kind: 'bar', slot: 1 },
        { label: 'Pasivos', values: M(bal, 'total_liab'), kind: 'bar', slot: 2 },
        { label: 'Patrimonio', values: M(bal, 'total_equity'), kind: 'bar', slot: 3 },
      ],
    },
    {
      title: 'Caja y deuda', note: unitName, rows: bal, currency: true, series: [
        { label: 'Caja', values: M(bal, 'cash_and_equivalents'), kind: 'bar', slot: 1 },
        { label: 'Deuda total', values: M(bal, 'total_debt'), kind: 'bar', slot: 2 },
        { label: 'Deuda neta', values: M(bal, 'net_debt'), kind: 'line', slot: 3 },
      ],
    },
    {
      title: 'Flujo de caja', note: unitName, rows: cf, currency: true, series: [
        { label: 'Operacional', values: M(cf, 'operating_cash_flow'), kind: 'bar', slot: 1 },
        { label: 'Capex', values: M(cf, 'capex'), kind: 'bar', slot: 2 },
        { label: 'Flujo libre', values: M(cf, 'free_cash_flow'), kind: 'bar', slot: 3 },
        { label: 'Dividendos pagados', values: M(cf, 'dividends_paid'), kind: 'bar', slot: 4 },
      ],
    },
    {
      title: 'Acciones en circulación', note: 'millones de acciones', rows: shares,
      periods: shares.map((s) => label(s.period_end)),
      series: [
        { label: 'Según balance', values: mShares(shareBal), kind: 'line', slot: 1 },
        { label: 'Sección acciones de EODHD', values: mShares(shareSec), kind: 'line', slot: 2 },
      ],
    },
    {
      title: 'Utilidad por acción (UPA)', note: ptype === 'yearly' ? 'anual' : 'por trimestre', rows: eps,
      periods: eps.map((e) => label(e.period_end)),
      series: [
        { label: 'Real', values: eps.map((e) => num(e.eps_actual)), kind: 'bar', slot: 1 },
        ...(ptype === 'quarterly' ? [{ label: 'Estimado', values: eps.map((e) => num(e.eps_estimate)), kind: 'line' as const, slot: 2 as const }] : []),
      ],
    },
  ]
  return (
    <div className="fund-charts">
      {charts.map((c) => (
        <FundChart key={c.title} title={c.title} unitNote={c.note} unit={c.unit}
          periods={c.periods ?? c.rows.map((r) => label(r.period_end))}
          currencies={c.currency ? cur(c.rows) : undefined} series={c.series} />
      ))}
    </div>
  )
}
