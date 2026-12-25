import { useEffect, useState } from 'react'
import { OpcionesProbPage } from './OpcionesProbPage'
import { api, optChainExportUrl, type OptChain, type OptExpiration, type OptQuote, type OptStatus, type OptSummary } from '../lib/api'

/** Opciones: resumen por símbolo (SPY y sectores) y cadena por vencimiento, comparando dos fechas guardadas. */

const CSS = `
.opc { --call: #257de0; --put: #f47230; }
@media (prefers-color-scheme: dark) { .opc { --call: #338ced; --put: #e76624; } }
.opc td.n, .opc th.n { text-align: right; font-variant-numeric: tabular-nums; }
.opc .strike { text-align: center; font-weight: 600; }
.opc .stale { color: var(--muted); }
.opc .spot td { border-top: 2px solid currentColor; }
`
const num = (v: number | null | undefined, d = 0) =>
  v == null ? '—' : v.toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })
const pct = (v: number | null | undefined) => (v == null ? '—' : `${num(v * 100, 1)}%`)
const delta = (a: number | null | undefined, b: number | null | undefined) =>
  a == null || b == null || !b ? '' : ` (${a >= b ? '+' : ''}${num((a / b - 1) * 100, 1)}%)`
const ratio = (p: number | null, c: number | null) => (p == null || !c ? null : p / c)
const addDays = (d: string, n: number) => new Date(new Date(`${d}T12:00:00Z`).getTime() + n * 864e5).toISOString().slice(0, 10)
const addMonths = (d: string, n: number) => { const x = new Date(`${d}T12:00:00Z`); x.setUTCMonth(x.getUTCMonth() + n); return x.toISOString().slice(0, 10) }
/** la fecha guardada más cercana sin pasarse del objetivo; si no hay, la más antigua que no sea la actual */
const nearest = (dates: string[], target: string, not: string) =>
  dates.filter((d) => d <= target).sort().pop() ?? dates.filter((d) => d !== not).sort()[0] ?? ''
const fecha = (d: string) => `${d.slice(8, 10)}-${d.slice(5, 7)}-${d.slice(0, 4)}`

type Metric = 'open_interest' | 'volume' | 'last' | 'iv'
const METRICS: [Metric, string][] = [['open_interest', 'Open interest'], ['volume', 'Volumen'], ['last', 'Último precio'], ['iv', 'Volatilidad implícita']]
const value = (q: OptQuote | undefined, m: Metric) => {
  if (!q) return null
  if (m === 'iv') return q.ask && q.iv && q.iv > 0.01 ? q.iv : null  // sin bid/ask la IV de Yahoo no sirve
  return q[m]
}

export function OpcionesPage({ view, symbol, onOpen }: { view: 'resumen' | 'cadena' | 'prob'; symbol: string; onOpen: (s: string) => void }) {
  const [status, setStatus] = useState<OptStatus | null>(null)
  const [day, setDay] = useState('')
  const [cmp, setCmp] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState('')

  const reload = () => api.optStatus().then((s) => {
    setStatus(s)
    setDay((d) => d || s.dates[0]?.date || '')
    setCmp((c) => c || s.dates[1]?.date || '')
  }).catch((e) => setError((e as Error).message))
  useEffect(() => { reload() }, [])

  const capture = () => api.optCapture()
    .then(() => setMsg('Captura en marcha (unos minutos). Avance en la pestaña Jobs; luego pulsa Actualizar.'))
    .catch((e) => setMsg((e as Error).message))

  const dates = status?.dates ?? []
  const select = (label: string, v: string, set: (s: string) => void, empty?: string) => (
    <label>{label}{' '}
      <select value={v} onChange={(e) => set(e.target.value)}>
        {empty && <option value="">{empty}</option>}
        {dates.map((d) => <option key={d.date} value={d.date}>{fecha(d.date)}{d.complete ? '' : ' (parcial)'}</option>)}
      </select>
    </label>
  )
  const partial = dates.filter((d) => (d.date === day || d.date === cmp) && !d.complete)

  return (
    <div className="opc">
      <style>{CSS}</style>
      <h2>Opciones — {view === 'resumen' ? 'resumen de SPY y sectores' : view === 'cadena' ? 'cadena por vencimiento' : 'probabilidad implícita'}</h2>
      <p className="muted">
        Foto diaria de las cadenas (Yahoo). {status && (status.auto
          ? 'Se toma sola a las 15:45 de Nueva York, con la app encendida.'
          : 'La captura automática está apagada.')}
      </p>
      {error && <p className="error-text">{error}</p>}
      <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.75rem' }}>
        {view !== 'prob' && select('Fecha', day, setDay)}
        {view !== 'prob' && select('Comparar con', cmp, setCmp, 'ninguna')}
        {view !== 'prob' && day && (
          <>
            <button onClick={() => setCmp(nearest(dates.map((d) => d.date), addDays(day, -7), day))}>hace 1 semana</button>
            <button onClick={() => setCmp(nearest(dates.map((d) => d.date), addMonths(day, -1), day))}>hace 1 mes</button>
          </>
        )}
        <button onClick={reload}>Actualizar</button>
        <button onClick={capture}>Tomar foto ahora</button>
        {msg && <span className="muted">{msg}</span>}
      </div>
      {view !== 'prob' && partial.length > 0 && (
        <p className="muted">
          ⚠ {partial.map((d) => fecha(d.date)).join(' y ')}: reconstruida, solo contratos transados ese día y aún listados.
          No tiene open interest, bid/ask ni IV, y su volumen total queda por debajo del real.
        </p>
      )}
      {status && !dates.length && <p>No hay fotos guardadas todavía.</p>}
      {status && dates.length > 0 && view === 'prob' && <OpcionesProbPage status={status} symbol={symbol} />}
      {day && view === 'resumen' && <Resumen day={day} cmp={cmp} onOpen={onOpen} />}
      {day && status && view === 'cadena' && <Cadena symbols={status.symbols} initial={symbol} day={day} cmp={cmp} />}
    </div>
  )
}

function Resumen({ day, cmp, onOpen }: { day: string; cmp: string; onOpen: (s: string) => void }) {
  const [rows, setRows] = useState<OptSummary[]>([])
  const [prev, setPrev] = useState<OptSummary[]>([])
  useEffect(() => { api.optSummary(day).then(setRows) }, [day])
  useEffect(() => { if (cmp) api.optSummary(cmp).then(setPrev); else setPrev([]) }, [cmp])
  const heads = ['Precio', 'Contratos', 'Vol. calls', 'Vol. puts', 'Put/Call vol.', 'OI calls', 'OI puts', 'Put/Call OI', 'IV en el dinero', 'Con bid/ask']
  return (
    <>
      <table>
        <thead><tr><th>Símbolo</th>{heads.map((h) => <th key={h} className="n">{h}</th>)}</tr></thead>
        <tbody>
          {rows.map((r) => {
            const p = prev.find((x) => x.symbol === r.symbol)
            return (
              <tr key={r.symbol} style={{ cursor: 'pointer' }} onClick={() => onOpen(r.symbol)}>
                <td><b>{r.symbol}</b> <span className="muted">{r.name}</span></td>
                <td className="n">{num(r.underlying_price, 2)}{delta(r.underlying_price, p?.underlying_price)}</td>
                <td className="n">{num(r.n_contracts)}</td>
                <td className="n">{num(r.call_vol)}</td>
                <td className="n">{num(r.put_vol)}</td>
                <td className="n">{num(ratio(r.put_vol, r.call_vol), 2)}</td>
                <td className="n">{num(r.call_oi)}{delta(r.call_oi, p?.call_oi)}</td>
                <td className="n">{num(r.put_oi)}{delta(r.put_oi, p?.put_oi)}</td>
                <td className="n">{num(ratio(r.put_oi, r.call_oi), 2)}</td>
                <td className="n">{pct(r.atm_iv)}</td>
                <td className="n">{pct(r.bidask_share)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p className="muted">
        Clic en un símbolo abre su cadena. Entre paréntesis, cambio contra la fecha comparada. La IV es la del primer
        vencimiento a 20 días o más, y se omite si menos de la mitad de los contratos tiene bid/ask.
      </p>
    </>
  )
}

function Cadena({ symbols, initial, day, cmp }: { symbols: { symbol: string; name: string }[]; initial: string; day: string; cmp: string }) {
  const [sym, setSym] = useState(initial)
  const [exps, setExps] = useState<OptExpiration[]>([])
  const [exp, setExp] = useState('')
  const [chain, setChain] = useState<OptChain | null>(null)
  const [prev, setPrev] = useState<OptChain | null>(null)
  const [metric, setMetric] = useState<Metric>('open_interest')
  const [range, setRange] = useState(10)

  useEffect(() => {
    api.optExpirations(sym, day).then((e) => {
      setExps(e)
      // por omisión, el vencimiento con más open interest (o volumen)
      const best = [...e].sort((a, b) => (b.open_interest ?? b.volume ?? 0) - (a.open_interest ?? a.volume ?? 0))[0]
      setExp((cur) => (e.some((x) => x.expiration === cur) ? cur : best?.expiration ?? ''))
    })
  }, [sym, day])
  useEffect(() => {
    let stale = false
    if (!exp) { setChain(null); setPrev(null); return }
    api.optChain(sym, day, exp).then((c) => { if (!stale) setChain(c) })
    if (cmp) api.optChain(sym, cmp, exp).then((c) => { if (!stale) setPrev(c) })
    else setPrev(null)
    return () => { stale = true }
  }, [sym, day, cmp, exp])

  const price = chain?.price ?? null
  const index = (c: OptChain | null) => new Map((c?.rows ?? []).map((q) => [`${q.type}${q.strike}`, q]))
  const now = index(chain), old = index(prev)
  const strikes = [...new Set((chain?.rows ?? []).map((q) => q.strike))].sort((a, b) => a - b)
    .filter((k) => price == null || range === 0 || Math.abs(k / price - 1) <= range / 100)
  const spot = price == null ? undefined : strikes.find((k) => k >= price)

  const cell = (q: OptQuote | undefined, f: keyof OptQuote, d = 0) => (
    <td className={`n${f === 'last' && q?.last_trade_at && q.last_trade_at.slice(0, 10) !== day ? ' stale' : ''}`}>
      {f === 'iv' ? pct(value(q, 'iv')) : num(q?.[f] as number | null | undefined, d)}
    </td>
  )
  return (
    <>
      <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label>Símbolo{' '}
          <select value={sym} onChange={(e) => setSym(e.target.value)}>
            {symbols.map((s) => <option key={s.symbol} value={s.symbol}>{s.symbol} — {s.name}</option>)}
          </select>
        </label>
        <label>Vencimiento{' '}
          <select value={exp} onChange={(e) => setExp(e.target.value)}>
            {exps.map((e) => <option key={e.expiration} value={e.expiration}>{fecha(e.expiration)} ({e.contracts})</option>)}
          </select>
        </label>
        <label>Dato{' '}
          <select value={metric} onChange={(e) => setMetric(e.target.value as Metric)}>
            {METRICS.map(([m, l]) => <option key={m} value={m}>{l}</option>)}
          </select>
        </label>
        <label>Strikes{' '}
          <select value={range} onChange={(e) => setRange(Number(e.target.value))}>
            {[5, 10, 20, 40].map((r) => <option key={r} value={r}>±{r}% del precio</option>)}
            <option value={0}>todos</option>
          </select>
        </label>
        <span className="muted">Precio {sym}: {num(price, 2)}{delta(price, prev?.price)}</span>
        {exp && chain?.rows.length ? (
          <a href={optChainExportUrl(sym, day, exp, prev?.rows.length ? cmp : undefined)} download>Exportar CSV</a>
        ) : null}
      </div>
      <StrikeChart strikes={strikes} metric={metric} price={price}
        at={(type, k) => value(now.get(`${type}${k}`), metric)}
        before={prev?.rows.length ? (type, k) => value(old.get(`${type}${k}`), metric) : null}
        dayLabel={fecha(day)} cmpLabel={cmp ? fecha(cmp) : ''} />
      <table>
        <thead>
          <tr><th colSpan={6} style={{ textAlign: 'center' }}>Calls</th><th /><th colSpan={6} style={{ textAlign: 'center' }}>Puts</th></tr>
          <tr>
            {['OI', 'Volumen', 'IV', 'Bid', 'Ask', 'Último'].map((h) => <th key={h} className="n">{h}</th>)}
            <th className="strike">Strike</th>
            {['Último', 'Bid', 'Ask', 'IV', 'Volumen', 'OI'].map((h) => <th key={h} className="n">{h}</th>)}
          </tr>
        </thead>
        <tbody>
          {strikes.map((k) => {
            const c = now.get(`C${k}`), p = now.get(`P${k}`)
            return (
              <tr key={k} className={k === spot ? 'spot' : ''}>
                {cell(c, 'open_interest')}{cell(c, 'volume')}{cell(c, 'iv')}{cell(c, 'bid', 2)}{cell(c, 'ask', 2)}{cell(c, 'last', 2)}
                <td className="strike">{num(k, 2)}</td>
                {cell(p, 'last', 2)}{cell(p, 'bid', 2)}{cell(p, 'ask', 2)}{cell(p, 'iv')}{cell(p, 'volume')}{cell(p, 'open_interest')}
              </tr>
            )
          })}
        </tbody>
      </table>
      <p className="muted">La línea gruesa marca dónde está el precio. El CSV trae todos los strikes del vencimiento (no solo los del rango elegido), con las columnas de la fecha comparada si hay una. En gris, último precio transado en un día anterior.</p>
    </>
  )
}

type At = (type: 'C' | 'P', strike: number) => number | null

/** OI y volumen: barras con calls hacia arriba y puts hacia abajo; la fecha comparada es una marca horizontal.
 * Precio e IV: una línea por tipo; la fecha comparada va punteada. */
function StrikeChart({ strikes, metric, price, at, before, dayLabel, cmpLabel }: {
  strikes: number[]; metric: Metric; price: number | null; at: At; before: At | null; dayLabel: string; cmpLabel: string
}) {
  const [hi, setHi] = useState<number | null>(null)
  if (!strikes.length) return <p className="muted">No hay contratos para este vencimiento en esa fecha.</p>
  const W = 1000, H = 320, L = 64, R = 8, T = 10, B = 24
  const bars = metric === 'open_interest' || metric === 'volume'
  const fmt = (v: number | null) => (metric === 'iv' ? pct(v) : num(v, metric === 'last' ? 2 : 0))
  const all = strikes.flatMap((k) => (['C', 'P'] as const).flatMap((t) => [at(t, k), before?.(t, k) ?? null]))
  const max = Math.max(1e-9, ...all.map((v) => v ?? 0))
  const step = (W - L - R) / strikes.length
  const x = (i: number) => L + step * (i + 0.5)
  const zero = bars ? T + (H - T - B) / 2 : H - B
  const scale = (bars ? (H - T - B) / 2 : H - T - B) / max
  const y = (t: 'C' | 'P', v: number) => (bars && t === 'P' ? zero + v * scale : zero - v * scale)
  const path = (t: 'C' | 'P', f: At) => {
    let d = '', pen = false
    strikes.forEach((k, i) => {
      const v = f(t, k)
      if (v == null) { pen = false; return }
      d += `${pen ? 'L' : 'M'}${x(i)},${y(t, v)}`
      pen = true
    })
    return d
  }
  const every = Math.ceil(strikes.length / 12)
  const at_ = price == null ? -1 : strikes.findIndex((k) => k >= price)
  const color = { C: 'var(--call)', P: 'var(--put)' }
  const k = hi == null ? null : strikes[hi]
  return (
    <div>
      <div style={{ display: 'flex', gap: '1rem', fontSize: '0.85rem', minHeight: '1.4em', flexWrap: 'wrap' }}>
        <span><span style={{ color: 'var(--call)' }}>■</span> Calls{bars ? ' (arriba)' : ''}</span>
        <span><span style={{ color: 'var(--put)' }}>■</span> Puts{bars ? ' (abajo)' : ''}</span>
        {before && <span className="muted">{bars ? '— marca' : '┄ punteada'}: {cmpLabel}</span>}
        {k != null && (
          <span>
            <b>Strike {num(k, 2)}</b> · {dayLabel}: C {fmt(at('C', k))} / P {fmt(at('P', k))}
            {before && <> · {cmpLabel}: C {fmt(before('C', k))} / P {fmt(before('P', k))}</>}
          </span>
        )}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }} onMouseLeave={() => setHi(null)}
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          const i = Math.floor((((e.clientX - r.left) / r.width) * W - L) / step)
          setHi(i >= 0 && i < strikes.length ? i : null)
        }}>
        {(bars ? [max, max / 2, 0, -max / 2, -max] : [max, max * 0.75, max / 2, max / 4, 0]).map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={zero - v * scale} y2={zero - v * scale} stroke="var(--border)" />
            <text x={L - 6} y={zero - v * scale + 4} textAnchor="end" fontSize="11" fill="var(--muted)">{fmt(Math.abs(v))}</text>
          </g>
        ))}
        {hi != null && <rect x={L + step * hi} y={T} width={step} height={H - T - B} fill="currentColor" opacity="0.08" />}
        {bars && strikes.map((s, i) => (['C', 'P'] as const).map((t) => {
          const v = at(t, s), o = before?.(t, s)
          const w = Math.max(1, Math.min(24, step - 2))
          return (
            <g key={`${t}${s}`}>
              {v != null && <rect x={x(i) - w / 2} width={w} y={t === 'C' ? y(t, v) : zero} height={v * scale} fill={color[t]} />}
              {o != null && <line x1={x(i) - w / 2} x2={x(i) + w / 2} y1={y(t, o)} y2={y(t, o)} stroke="currentColor" strokeWidth="2" />}
            </g>
          )
        }))}
        {!bars && (['C', 'P'] as const).map((t) => (
          <g key={t} fill="none" stroke={color[t]} strokeWidth="2">
            <path d={path(t, at)} />
            {before && <path d={path(t, before)} strokeDasharray="4 4" />}
            {strikes.map((s, i) => { const v = at(t, s); return v != null && <circle key={s} cx={x(i)} cy={y(t, v)} r="2" fill={color[t]} /> })}
          </g>
        ))}
        {at_ >= 0 && <line x1={x(at_) - step / 2} x2={x(at_) - step / 2} y1={T} y2={H - B} stroke="currentColor" strokeDasharray="2 3" />}
        {strikes.map((s, i) => i % every === 0 && (
          <text key={s} x={x(i)} y={H - 6} textAnchor="middle" fontSize="11" fill="var(--muted)">{num(s)}</text>
        ))}
      </svg>
    </div>
  )
}
