import { useEffect, useMemo, useState } from 'react'
import { api, type OptDensity, type OptExpiration, type OptStatus } from '../lib/api'

/** Opciones › Probabilidad: la distribución del precio al vencimiento que descuentan las opciones, en varias fechas. */

const COLORS = ['var(--s1)', 'var(--s2)', 'var(--s3)', 'var(--s4)', 'var(--s5)', 'var(--s6)']
const CSS = `
.prob { --s1: #257de0; --s2: #f47230; --s3: #00b894; --s4: #f2a600; --s5: #ee7fac; --s6: #008a17; }
@media (prefers-color-scheme: dark) { .prob { --s1: #338ced; --s2: #e76624; --s3: #00a888; --s4: #d28e05; --s5: #e24d8b; --s6: #0aac23; } }
.prob td.n, .prob th.n { text-align: right; font-variant-numeric: tabular-nums; }
`
const num = (v: number | null | undefined, d = 0) =>
  v == null ? '—' : v.toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })
const pc = (v: number | null | undefined, d = 1) => (v == null ? '—' : `${num(v * 100, d)}%`)
const pp = (a: number, b: number) => `${a >= b ? '+' : '−'}${num(Math.abs(a - b) * 100, 1)} pp`
const fecha = (d: string) => `${d.slice(8, 10)}-${d.slice(5, 7)}`
const fechaL = (d: string) => `${fecha(d)}-${d.slice(0, 4)}`
const addDays = (d: string, n: number) => new Date(new Date(`${d}T12:00:00Z`).getTime() + n * 864e5).toISOString().slice(0, 10)
const addMonths = (d: string, n: number) => { const x = new Date(`${d}T12:00:00Z`); x.setUTCMonth(x.getUTCMonth() + n); return x.toISOString().slice(0, 10) }
/** la fecha guardada más cercana sin pasarse del objetivo (si no hay, la más antigua) */
const pick = (dates: string[], target: string) => dates.filter((d) => d <= target).sort().pop() ?? [...dates].sort()[0]

interface Curve { d: OptDensity; cdf: number[] }
const cumulative = (x: number[], pdf: number[]) => {
  const c = [0]
  for (let i = 1; i < x.length; i++) c.push(c[i - 1] + 0.5 * (pdf[i] + pdf[i - 1]) * (x[i] - x[i - 1]))
  const t = c[c.length - 1] || 1
  return c.map((v) => v / t)
}
const interp = (x: number[], y: number[], v: number) => {
  if (v <= x[0]) return y[0]
  if (v >= x[x.length - 1]) return y[y.length - 1]
  let lo = 0, hi = x.length - 1
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (x[m] <= v) lo = m; else hi = m }
  return y[lo] + ((y[hi] - y[lo]) * (v - x[lo])) / (x[hi] - x[lo])
}

export function OpcionesProbPage({ status, symbol }: { status: OptStatus; symbol: string }) {
  const stored = status.dates.map((d) => d.date)
  const partial = new Set(status.dates.filter((d) => !d.complete).map((d) => d.date))
  const latest = stored[0]
  const [sym, setSym] = useState(symbol)
  const [exps, setExps] = useState<OptExpiration[]>([])
  const [exp, setExp] = useState('')
  const [sel, setSel] = useState<string[]>(() =>
    [...new Set([latest, pick(stored, addDays(latest, -7)), pick(stored, addMonths(latest, -1))])].filter(Boolean))
  const [mode, setMode] = useState<'precio' | 'pct'>('precio')
  const [data, setData] = useState<OptDensity[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.optExpirations(sym, latest).then((e) => {
      setExps(e)
      const min = addDays(latest, 20)
      const best = [...e].filter((x) => x.expiration >= min).sort((a, b) => (b.open_interest ?? 0) - (a.open_interest ?? 0))[0]
      setExp((cur) => (e.some((x) => x.expiration === cur) ? cur : best?.expiration ?? e[0]?.expiration ?? ''))
    })
  }, [sym, latest])
  useEffect(() => {
    if (!exp || !sel.length) { setData([]); return }
    let stale = false
    api.optDensity(sym, exp, [...sel].sort()).then((r) => { if (!stale) { setData(r); setError(null) } })
      .catch((e) => { if (!stale) setError((e as Error).message) })
    return () => { stale = true }
  }, [sym, exp, sel])

  const colorOf = (d: string) => COLORS[stored.indexOf(d) % COLORS.length]
  const role = (d: string) => (d === latest ? 'hoy' : `hace ${Math.round((Date.parse(latest) - Date.parse(d)) / 864e5)} días`)
  const ok = data.filter((r) => !r.error)
  const ref = ok.find((r) => r.date === latest) ?? ok[ok.length - 1]
  const toggle = (d: string) => setSel((s) => (s.includes(d) ? s.filter((x) => x !== d) : [...s, d]))

  return (
    <div className="prob">
      <style>{CSS}</style>
      <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label>Símbolo{' '}
          <select value={sym} onChange={(e) => setSym(e.target.value)}>
            {status.symbols.map((s) => <option key={s.symbol} value={s.symbol}>{s.symbol} — {s.name}</option>)}
          </select>
        </label>
        <label>Vencimiento{' '}
          <select value={exp} onChange={(e) => setExp(e.target.value)}>
            {exps.map((e) => <option key={e.expiration} value={e.expiration}>{fechaL(e.expiration)}</option>)}
          </select>
        </label>
        <label>Eje{' '}
          <select value={mode} onChange={(e) => setMode(e.target.value as 'precio' | 'pct')}>
            <option value="precio">precio</option>
            <option value="pct">% sobre el precio de cada fecha</option>
          </select>
        </label>
        <button onClick={() => setSel([...new Set([latest, pick(stored, addDays(latest, -7)), pick(stored, addMonths(latest, -1))])])}>
          Hoy · 1 semana · 1 mes
        </button>
      </div>
      <div style={{ display: 'flex', gap: '0.9rem', flexWrap: 'wrap', marginBottom: '0.5rem', fontSize: '0.9rem' }}>
        {stored.map((d) => (
          <label key={d}>
            <input type="checkbox" checked={sel.includes(d)} onChange={() => toggle(d)} />{' '}
            <span style={{ color: colorOf(d) }}>■</span> {fecha(d)}{partial.has(d) ? ' (reconstruida)' : ''}
          </label>
        ))}
      </div>
      {error && <p className="error-text">{error}</p>}
      {data.filter((r) => r.error).map((r) => <p key={r.date} className="muted">⚠ {fechaL(r.date)}: {r.error}</p>)}
      {ok.length > 0 && (
        <>
          <DensityChart curves={ok.map((d) => ({ d, cdf: cumulative(d.x, d.pdf) }))} mode={mode} color={colorOf} role={role} sym={sym} />
          <table>
            <thead>
              <tr>
                <th>Fecha</th>
                {['Precio', 'IV en el dinero', 'Movimiento ±1σ', 'Percentil 5', 'Mediana', 'Percentil 95', 'Baja >10%', 'Baja >5%', 'Sube >5%', 'Strikes'].map((h) => <th key={h} className="n">{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {ok.map((r) => {
                const d = (k: 'prob_below' | 'prob_above', key: string) => r[k][key]
                const vs = (v: number, k: 'prob_below' | 'prob_above', key: string) =>
                  ref && r !== ref ? <span className="muted"> ({pp(ref[k][key], v)} hoy)</span> : null
                return (
                  <tr key={r.date}>
                    <td><span style={{ color: colorOf(r.date) }}>■</span> <b>{fechaL(r.date)}</b> <span className="muted">{role(r.date)}{r.source === 'yahoo_hist' ? ' · reconstruida' : ''}</span></td>
                    <td className="n">{num(r.spot, 2)}</td>
                    <td className="n">{pc(r.atm_iv)}</td>
                    <td className="n">±{pc(r.move_1sd)}</td>
                    <td className="n">{num(r.p5)}</td>
                    <td className="n">{num(r.p50)}</td>
                    <td className="n">{num(r.p95)}</td>
                    <td className="n">{pc(d('prob_below', '-0.1'))}{vs(d('prob_below', '-0.1'), 'prob_below', '-0.1')}</td>
                    <td className="n">{pc(d('prob_below', '-0.05'))}{vs(d('prob_below', '-0.05'), 'prob_below', '-0.05')}</td>
                    <td className="n">{pc(d('prob_above', '0.05'))}{vs(d('prob_above', '0.05'), 'prob_above', '0.05')}</td>
                    <td className="n">{r.n_strikes}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <p className="muted">
            Es la distribución que descuentan los precios de las opciones (neutral al riesgo: incluye el premio por
            riesgo), no una predicción. «Baja &gt;10%» es la probabilidad de terminar el vencimiento más de 10% bajo el
            precio de ese día. Entre paréntesis, la diferencia con hoy. Las fechas reconstruidas usan solo contratos
            transados ese día y quedan más ruidosas.
          </p>
        </>
      )}
    </div>
  )
}

function DensityChart({ curves, mode, color, role, sym }: {
  curves: Curve[]; mode: 'precio' | 'pct'; color: (d: string) => string; role: (d: string) => string; sym: string
}) {
  const [hx, setHx] = useState<number | null>(null)
  const W = 1000, H = 340, L = 12, R = 12, T = 12, B = 28
  // en modo % cada curva se re-expresa respecto de su propio precio: x → x/spot − 1, densidad × spot
  const pts = useMemo(() => curves.map(({ d, cdf }) => ({
    d, cdf,
    x: mode === 'pct' ? d.x.map((v) => v / d.spot - 1) : d.x,
    y: mode === 'pct' ? d.pdf.map((v) => v * d.spot) : d.pdf,
    at: mode === 'pct' ? 0 : d.spot,
  })), [curves, mode])
  const q = (p: number, c: (typeof pts)[number]) => interp(c.cdf, c.x, p)
  const lo = Math.min(...pts.map((c) => q(0.003, c))), hi = Math.max(...pts.map((c) => q(0.997, c)))
  const ymax = Math.max(...pts.flatMap((c) => c.y.filter((_, i) => c.x[i] >= lo && c.x[i] <= hi)))
  const sx = (v: number) => L + ((v - lo) / (hi - lo)) * (W - L - R)
  const sy = (v: number) => H - B - (v / ymax) * (H - B - T)
  const fmt = (v: number) => (mode === 'pct' ? `${v >= 0 ? '+' : ''}${num(v * 100, 0)}%` : num(v, 0))
  const ticks = Array.from({ length: 9 }, (_, i) => lo + ((hi - lo) * i) / 8)
  return (
    <div>
      <div style={{ minHeight: '1.5em', fontSize: '0.85rem', display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
        {hx == null ? <span className="muted">Pasa el mouse por el gráfico: muestra la probabilidad de terminar por debajo de ese nivel.</span>
          : <>
            <b>{mode === 'pct' ? fmt(hx) : `${sym} ${fmt(hx)}`}</b>
            {pts.map((c) => (
              <span key={c.d.date}><span style={{ color: color(c.d.date) }}>■</span> {role(c.d.date)}: <b>{num(interp(c.x, c.cdf, hx) * 100, 1)}%</b> por debajo</span>
            ))}
          </>}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }} onMouseLeave={() => setHx(null)}
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          const v = lo + ((((e.clientX - r.left) / r.width) * W - L) / (W - L - R)) * (hi - lo)
          setHx(v >= lo && v <= hi ? v : null)
        }}>
        <line x1={L} x2={W - R} y1={H - B} y2={H - B} stroke="var(--border)" />
        {ticks.map((t) => (
          <text key={t} x={sx(t)} y={H - 8} textAnchor="middle" fontSize="11" fill="var(--muted)">{fmt(t)}</text>
        ))}
        {pts.map((c) => {
          const idx = c.x.map((v, i) => (v >= lo && v <= hi ? i : -1)).filter((i) => i >= 0)
          const line = idx.map((i, k) => `${k ? 'L' : 'M'}${sx(c.x[i])},${sy(c.y[i])}`).join('')
          const col = color(c.d.date)
          return (
            <g key={c.d.date}>
              <path d={`${line}L${sx(c.x[idx[idx.length - 1]])},${H - B}L${sx(c.x[idx[0]])},${H - B}Z`} fill={col} opacity="0.1" />
              <path d={line} fill="none" stroke={col} strokeWidth="2" />
              {c.at >= lo && c.at <= hi && <line x1={sx(c.at)} x2={sx(c.at)} y1={T} y2={H - B} stroke={col} strokeDasharray="3 4" opacity="0.7" />}
            </g>
          )
        })}
        {pts[0].at === 0 && <line x1={sx(0)} x2={sx(0)} y1={T} y2={H - B} stroke="currentColor" strokeDasharray="3 4" opacity="0.5" />}
        {hx != null && <line x1={sx(hx)} x2={sx(hx)} y1={T} y2={H - B} stroke="currentColor" opacity="0.5" />}
      </svg>
      <p className="muted" style={{ marginTop: 0 }}>
        El área bajo cada curva es 100%. Las líneas punteadas marcan el precio de {sym} en cada fecha. Una curva más
        angosta es un mercado más tranquilo; una cola izquierda más larga, más temor a caídas.
      </p>
    </div>
  )
}
