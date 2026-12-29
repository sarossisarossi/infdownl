import { useEffect, useMemo, useRef, useState } from 'react'
import { fmt } from './macroApi'

export interface LSeries { id: string; label: string; color: string; points: { date: string; value: number }[]; dash?: string }
interface Props {
  series: LSeries[]
  height?: number
  shade?: { from: string; to: string }[] // bandas (p. ej. recesiones NBER)
  yDigits?: number
  hlines?: { value: number; label: string }[]
  title?: string
}

const M = { l: 54, r: 14, t: 10, b: 24 }
const ms = (d: string) => Date.parse(d + 'T00:00:00Z')

function niceTicks(lo: number, hi: number, n = 5): number[] {
  if (!(hi > lo)) return [lo]
  const raw = (hi - lo) / n
  const p = Math.pow(10, Math.floor(Math.log10(raw)))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * p).find((s) => s >= raw) ?? raw
  const out: number[] = []
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10))
  return out
}

export default function LineChart({ series, height = 300, shade, yDigits, hlines, title }: Props) {
  const ref = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(800)
  const [hover, setHover] = useState<number | null>(null) // tiempo en ms
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(() => setW(Math.max(320, el.clientWidth)))
    ro.observe(el)
    setW(Math.max(320, el.clientWidth))
    return () => ro.disconnect()
  }, [])

  const prepared = useMemo(() => series.map((s) => ({ ...s, pts: s.points.map((p) => ({ t: ms(p.date), v: p.value })) })), [series])
  const all = prepared.flatMap((s) => s.pts)
  const tmin = all.length ? Math.min(...all.map((p) => p.t)) : 0
  const tmax = all.length ? Math.max(...all.map((p) => p.t)) : 1
  let vmin = all.length ? Math.min(...all.map((p) => p.v)) : 0
  let vmax = all.length ? Math.max(...all.map((p) => p.v)) : 1
  for (const h of hlines ?? []) { vmin = Math.min(vmin, h.value); vmax = Math.max(vmax, h.value) }
  if (vmax === vmin) { vmax += 1; vmin -= 1 }
  const pad = (vmax - vmin) * 0.05
  vmin -= pad; vmax += pad
  const iw = w - M.l - M.r, ih = height - M.t - M.b
  const x = (t: number) => M.l + ((t - tmin) / Math.max(1, tmax - tmin)) * iw
  const y = (v: number) => M.t + (1 - (v - vmin) / (vmax - vmin)) * ih
  const yt = niceTicks(vmin, vmax)
  const years = (tmax - tmin) / (365.25 * 864e5)
  const stepY = years > 40 ? 10 : years > 18 ? 5 : years > 8 ? 2 : 1
  const xt: number[] = []
  if (all.length) {
    const y0 = new Date(tmin).getUTCFullYear()
    const y1 = new Date(tmax).getUTCFullYear()
    for (let yr = Math.ceil(y0 / stepY) * stepY; yr <= y1; yr += stepY) xt.push(Date.UTC(yr, 0, 1))
    if (years < 1.5) xt.splice(0, xt.length, ...[0, 1, 2, 3, 4].map((i) => tmin + ((tmax - tmin) * i) / 4))
  }
  const fmtX = (t: number) => (years < 1.5 ? new Date(t).toISOString().slice(0, 10) : String(new Date(t).getUTCFullYear()))

  const near = (pts: { t: number; v: number }[], t: number) => {
    let lo = 0, hi = pts.length - 1
    if (hi < 0) return null
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (pts[m].t <= t) lo = m; else hi = m - 1 }
    return pts[lo].t <= t ? pts[lo] : null
  }
  const onMove = (e: React.MouseEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    const px = e.clientX - r.left
    if (px < M.l || px > w - M.r) { setHover(null); return }
    setHover(tmin + ((px - M.l) / iw) * (tmax - tmin))
  }
  const hv = hover !== null ? prepared.map((s) => ({ s, p: near(s.pts, hover) })) : []
  const hx = hover !== null ? x(hover) : 0

  return (
    <div ref={ref} style={{ position: 'relative', width: '100%' }}>
      {title && <div className="mc-note" style={{ margin: 0 }}>{title}</div>}
      {all.length === 0 ? <p className="muted">Sin datos para el período elegido.</p> : (
        <svg width={w} height={height} role="img" aria-label={title ?? 'gráfico de series'} onMouseMove={onMove} onMouseLeave={() => setHover(null)}
          style={{ background: 'var(--chart-surface)', borderRadius: 6, display: 'block' }}>
          {(shade ?? []).map((b, i) => {
            const a = Math.max(ms(b.from), tmin), c = Math.min(ms(b.to), tmax)
            return c > a ? <rect key={i} x={x(a)} y={M.t} width={Math.max(1, x(c) - x(a))} height={ih} fill="var(--chart-gridline)" opacity={0.8} /> : null
          })}
          {yt.map((v) => (
            <g key={v}>
              <line x1={M.l} x2={w - M.r} y1={y(v)} y2={y(v)} stroke="var(--chart-gridline)" strokeWidth={1} />
              <text x={M.l - 6} y={y(v) + 4} textAnchor="end" fontSize={11} fill="var(--chart-text-muted)">{fmt(v, yDigits ?? (Math.abs(vmax - vmin) < 5 ? 2 : Math.abs(vmax - vmin) < 50 ? 1 : 0))}</text>
            </g>
          ))}
          {xt.map((t) => <text key={t} x={x(t)} y={height - 6} textAnchor="middle" fontSize={11} fill="var(--chart-text-muted)">{fmtX(t)}</text>)}
          {(hlines ?? []).map((h) => (
            <g key={h.label}>
              <line x1={M.l} x2={w - M.r} y1={y(h.value)} y2={y(h.value)} stroke="var(--chart-axis)" strokeDasharray="4 3" />
              <text x={w - M.r - 2} y={y(h.value) - 3} textAnchor="end" fontSize={10} fill="var(--chart-text-muted)">{h.label}</text>
            </g>
          ))}
          {prepared.map((s) => s.pts.length > 0 && (
            <path key={s.id} d={s.pts.map((p, i) => `${i ? 'L' : 'M'}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join('')}
              fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeDasharray={s.dash} />
          ))}
          {prepared.length > 1 && prepared.map((s) => {
            const l = s.pts[s.pts.length - 1]
            return l ? <text key={s.id} x={Math.min(x(l.t) + 3, w - 4)} y={y(l.v) + 4} fontSize={10} textAnchor={x(l.t) > w - 60 ? 'end' : 'start'} fill="var(--chart-text-secondary)"
              dy={x(l.t) > w - 60 ? -8 : 0}>{s.label.length > 18 ? s.label.slice(0, 17) + '…' : s.label}</text> : null
          })}
          {hover !== null && (
            <g>
              <line x1={hx} x2={hx} y1={M.t} y2={M.t + ih} stroke="var(--chart-axis)" />
              {hv.map(({ s, p }) => p && <circle key={s.id} cx={x(p.t)} cy={y(p.v)} r={4} fill={s.color} stroke="var(--chart-surface)" strokeWidth={2} />)}
            </g>
          )}
        </svg>
      )}
      {hover !== null && hv.some((h) => h.p) && (
        <div style={{ position: 'absolute', top: 8, left: hx > w / 2 ? hx - 210 : hx + 12, width: 198, pointerEvents: 'none', fontSize: 12, padding: '.3rem .5rem',
          background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 6, boxShadow: '0 2px 8px rgba(0,0,0,.15)' }}>
          <div style={{ fontWeight: 600 }}>{new Date(hover).toISOString().slice(0, 10)}</div>
          {hv.map(({ s, p }) => p && (
            <div key={s.id} style={{ display: 'flex', justifyContent: 'space-between', gap: 6 }}>
              <span style={{ color: 'var(--chart-text-secondary)' }}><i style={{ display: 'inline-block', width: 10, height: 3, background: s.color, marginRight: 4, verticalAlign: 'middle' }} />{s.label.slice(0, 20)}</span>
              <span style={{ fontVariantNumeric: 'tabular-nums' }}>{fmt(p.v, yDigits)}</span>
            </div>
          ))}
        </div>
      )}
      {prepared.length > 1 && (
        <div style={{ marginTop: 4 }}>
          {prepared.map((s) => <span key={s.id} className="mc-chip"><i style={{ background: s.color }} />{s.label}</span>)}
        </div>
      )}
    </div>
  )
}

export function Spark({ points, color = 'var(--chart-series-price)', w = 90, h = 26 }: { points: { value: number }[]; color?: string; w?: number; h?: number }) {
  if (points.length < 2) return null
  const v = points.map((p) => p.value)
  const lo = Math.min(...v), hi = Math.max(...v), r = hi - lo || 1
  const d = v.map((a, i) => `${i ? 'L' : 'M'}${((i / (v.length - 1)) * (w - 4) + 2).toFixed(1)},${(h - 3 - ((a - lo) / r) * (h - 6)).toFixed(1)}`).join('')
  return <svg width={w} height={h} aria-hidden="true"><path d={d} fill="none" stroke={color} strokeWidth={1.6} strokeLinejoin="round" /></svg>
}
