import { useEffect, useMemo, useState } from 'react'
import { api, type IntradaySeries } from '../lib/api'

const nf = (n: number) => n.toLocaleString('es-CL')
const iso = (d: Date) => d.toISOString().slice(0, 10)
const W = 1000, H = 360, HV = 90, PADL = 56, PADR = 8, PADT = 8

// Intradía › Ver: velas guardadas de un ticker (horas en UTC; sesión regular de EE. UU. = 13:30 a 20:00 UTC en invierno).
export function IntradayViewPage({ initial }: { initial: { code: string; interval: string } | null }) {
  const [code, setCode] = useState(initial?.code ?? 'SPY')
  const [interval, setIv] = useState(initial?.interval ?? '1m')
  const [end, setEnd] = useState(iso(new Date()))
  const [start, setStart] = useState(iso(new Date(Date.now() - 4 * 86400000)))
  const [rule, setRule] = useState('auto')
  const [adjust, setAdjust] = useState(true)
  const [s, setS] = useState<IntradaySeries | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [hover, setHover] = useState<number | null>(null)

  const load = () => {
    setError(null)
    api.intradaySeries({ code: code.trim(), interval, start, end, rule, adjust })
      .then(setS).catch((e) => { setS(null); setError((e as Error).message) })
  }
  useEffect(() => { if (initial) { setCode(initial.code); setIv(initial.interval) } }, [initial])
  useEffect(() => { load() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const geo = useMemo(() => {
    if (!s || s.n === 0) return null
    const lo = Math.min(...s.l), hi = Math.max(...s.h), vmax = Math.max(...s.v, 1)
    const pw = W - PADL - PADR, step = pw / s.n, bw = Math.max(1, Math.min(10, step * 0.7))
    const y = (p: number) => PADT + (H - PADT - 18) * (1 - (p - lo) / (hi - lo || 1))
    const x = (i: number) => PADL + step * (i + 0.5)
    return { lo, hi, vmax, step, bw, y, x }
  }, [s])
  const fmtT = (t: number) => new Date(t * 1000).toISOString().replace('T', ' ').slice(0, s?.shown === '1d' ? 10 : 16)
  const hv = s && hover !== null ? hover : null

  return (
    <div>
      <h2>Intradía › Ver</h2>
      {error && <p className="error-text">{error}</p>}
      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label>Ticker <input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} style={{ width: '6rem' }} /></label>
        <label>Guardado <select value={interval} onChange={(e) => setIv(e.target.value)}>
          <option value="1m">1 min</option><option value="5m">5 min</option><option value="1h">1 hora</option></select></label>
        <label>Mostrar <select value={rule} onChange={(e) => setRule(e.target.value)}>
          <option value="auto">automático</option><option value="1m">1 min</option><option value="5m">5 min</option>
          <option value="15m">15 min</option><option value="1h">1 hora</option><option value="1d">1 día</option></select></label>
        <label>Desde <input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <label>Hasta <input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
        <label><input type="checkbox" checked={adjust} onChange={(e) => setAdjust(e.target.checked)} /> ajustar por splits</label>
        <button onClick={load}>Ver</button>
      </div>
      {s && (
        <p className="muted" style={{ margin: '0 0 0.25rem' }}>
          {s.code}: {nf(s.n)} velas de {s.shown} (guardado en {s.intervals.join(', ')}){s.adjusted ? ', ajustadas por splits' : ', sin ajustar'}.
          {hv !== null && ` ${fmtT(s.t[hv])} UTC · O ${s.o[hv]} H ${s.h[hv]} L ${s.l[hv]} C ${s.c[hv]} · vol ${nf(s.v[hv])}`}
        </p>
      )}
      {s && s.n === 0 && <p className="muted">Sin velas en ese rango.</p>}
      {s && geo && (
        <svg viewBox={`0 0 ${W} ${H + HV}`} style={{ width: '100%', maxWidth: 1100, background: 'var(--panel, transparent)' }}
          onMouseLeave={() => setHover(null)}
          onMouseMove={(e) => {
            const r = e.currentTarget.getBoundingClientRect()
            const i = Math.floor(((e.clientX - r.left) / r.width * W - PADL) / geo.step)
            setHover(i >= 0 && i < s.n ? i : null)
          }}>
          {[0, 0.25, 0.5, 0.75, 1].map((f) => {
            const p = geo.lo + (geo.hi - geo.lo) * f
            return <g key={f}><line x1={PADL} x2={W - PADR} y1={geo.y(p)} y2={geo.y(p)} stroke="currentColor" opacity={0.12} />
              <text x={PADL - 4} y={geo.y(p) + 4} textAnchor="end" fontSize={11} fill="currentColor">{p.toFixed(p < 10 ? 3 : 2)}</text></g>
          })}
          {s.t.map((_, i) => {
            const up = s.c[i] >= s.o[i]
            const col = up ? '#2e9d57' : '#d64545'
            const top = geo.y(Math.max(s.o[i], s.c[i])), bot = geo.y(Math.min(s.o[i], s.c[i]))
            return (
              <g key={i} opacity={hover === i ? 1 : 0.9}>
                <line x1={geo.x(i)} x2={geo.x(i)} y1={geo.y(s.h[i])} y2={geo.y(s.l[i])} stroke={col} />
                <rect x={geo.x(i) - geo.bw / 2} y={top} width={geo.bw} height={Math.max(1, bot - top)} fill={col} />
                <rect x={geo.x(i) - geo.bw / 2} y={H + HV - 2 - (HV - 8) * (s.v[i] / geo.vmax)} width={geo.bw}
                  height={(HV - 8) * (s.v[i] / geo.vmax)} fill={col} opacity={0.5} />
              </g>
            )
          })}
          <text x={PADL} y={H + 2} fontSize={11} fill="currentColor">{fmtT(s.t[0])}</text>
          <text x={W - PADR} y={H + 2} fontSize={11} textAnchor="end" fill="currentColor">{fmtT(s.t[s.n - 1])} (UTC)</text>
        </svg>
      )}
    </div>
  )
}
