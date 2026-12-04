import { useMemo, useState } from 'react'
import { niceTicks } from './niceTicks'

// Gráfico de barras agrupadas y/o líneas sobre un solo eje (nunca dos escalas). Colores por rol en index.css
// (--viz-1..4: paleta categórica validada, orden fijo). Hover: columna resaltada + tooltip con todos los valores.

export interface FundSeries {
  label: string
  values: (number | null)[]
  kind: 'bar' | 'line'
  slot: 1 | 2 | 3 | 4 // color fijo por serie (la serie conserva su color aunque otra no tenga datos)
}

const W = 560
const H = 230
const M = { top: 8, right: 10, bottom: 26, left: 66 }
const PW = W - M.left - M.right
const PH = H - M.top - M.bottom

const tickFmt = (v: number, unit: 'pct' | 'num') =>
  unit === 'pct'
    ? `${v.toLocaleString('es-CL', { maximumFractionDigits: 0 })} %`
    : v.toLocaleString('es-CL', { maximumFractionDigits: Math.abs(v) < 10 ? 2 : 0 })
const valFmt = (v: number | null, unit: 'pct' | 'num') =>
  v === null
    ? '—'
    : unit === 'pct'
      ? `${v.toLocaleString('es-CL', { maximumFractionDigits: 1 })} %`
      : v.toLocaleString('es-CL', { maximumFractionDigits: Math.abs(v) < 10 ? 2 : 1 })

export function FundChart({ title, unitNote, periods, series, unit = 'num', currencies }: {
  title: string
  unitNote?: string
  periods: string[] // ascendente
  series: FundSeries[]
  unit?: 'pct' | 'num'
  currencies?: (string | null)[]
}) {
  const [hover, setHover] = useState<number | null>(null)
  const n = periods.length
  const has = series.filter((s) => s.values.some((v) => v !== null))
  const mixed = useMemo(() => [...new Set((currencies ?? []).filter(Boolean))], [currencies])

  const geo = useMemo(() => {
    const vals = has.flatMap((s) => s.values.filter((v): v is number => v !== null))
    const min = Math.min(0, ...vals)
    const max = Math.max(0, ...vals)
    const ticks = niceTicks(min, max === min ? min + 1 : max, 4)
    const lo = ticks[0]
    const hi = ticks[ticks.length - 1]
    const y = (v: number) => PH - ((v - lo) / (hi - lo || 1)) * PH
    const band = PW / Math.max(n, 1)
    const bars = has.filter((s) => s.kind === 'bar')
    const inner = band * 0.78
    const bw = bars.length ? Math.max(1, (inner - 2 * (bars.length - 1)) / bars.length) : 0
    return { ticks, y, band, bars, inner, bw }
  }, [has, n])

  if (!n || !has.length) {
    return (
      <div className="fund-chart">
        <div className="fund-chart-title">{title}</div>
        <p className="muted">Sin datos para graficar.</p>
      </div>
    )
  }
  const { ticks, y, band, bars, inner, bw } = geo
  const cx = (i: number) => band * i + band / 2
  const every = Math.ceil(n / 10) // etiquetas del eje x sin chocar, contadas desde el último período
  const short = (p: string) => (n > 12 ? p.slice(2) : p)

  return (
    <div className="fund-chart" onMouseLeave={() => setHover(null)}>
      <div className="fund-chart-title">
        {title} {unitNote && <span className="muted">({unitNote})</span>}
      </div>
      {has.length > 1 && (
        <div className="fund-chart-legend">
          {has.map((s) => (
            <span key={s.label}>
              <i className={s.kind === 'line' ? 'line' : undefined} style={{ background: `var(--viz-${s.slot})` }} />
              {s.label}
            </span>
          ))}
        </div>
      )}
      {mixed.length > 1 && <div className="error-text" style={{ fontSize: '0.8rem' }}>Ojo: los períodos mezclan monedas ({mixed.join(', ')}).</div>}
      <div style={{ position: 'relative' }}>
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={title}>
          <g transform={`translate(${M.left},${M.top})`}>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={0} x2={PW} y1={y(t)} y2={y(t)} stroke="var(--border)" strokeWidth={t === 0 ? 1.5 : 0.75}
                  strokeDasharray={t === 0 ? undefined : '2 3'} />
                <text x={-6} y={y(t)} dy="0.32em" textAnchor="end" fontSize={10} fill="var(--muted)">{tickFmt(t, unit)}</text>
              </g>
            ))}
            {hover !== null && <rect x={band * hover} y={0} width={band} height={PH} fill="var(--bg-alt)" />}
            {bars.map((s, k) =>
              s.values.map((v, i) => {
                if (v === null) return null
                const x = cx(i) - inner / 2 + k * (bw + 2)
                const y0 = y(0)
                const y1 = y(v)
                return <rect key={`${s.label}${i}`} x={x} y={Math.min(y0, y1)} width={bw} height={Math.max(1, Math.abs(y1 - y0))}
                  rx={Math.min(2, bw / 2)} fill={`var(--viz-${s.slot})`} />
              }),
            )}
            {has.filter((s) => s.kind === 'line').map((s) => {
              const pts = s.values.map((v, i) => (v === null ? null : `${cx(i)},${y(v)}`))
              const segs: string[][] = [[]] // cortes donde falta el dato
              pts.forEach((p) => (p ? segs[segs.length - 1].push(p) : segs.push([])))
              return (
                <g key={s.label}>
                  {segs.filter((g) => g.length > 1).map((g, j) => (
                    <polyline key={j} points={g.join(' ')} fill="none" stroke={`var(--viz-${s.slot})`} strokeWidth={2} strokeLinejoin="round" />
                  ))}
                  {s.values.map((v, i) => v !== null && (n <= 24 || hover === i) && (
                    <circle key={i} cx={cx(i)} cy={y(v)} r={hover === i ? 4.5 : 3} fill={`var(--viz-${s.slot})`} stroke="var(--surface, #fff)" strokeWidth={1.5} />
                  ))}
                </g>
              )
            })}
            {periods.map((p, i) => (n - 1 - i) % every === 0 && (
              <text key={p} x={cx(i)} y={PH + 16} textAnchor="middle" fontSize={10} fill="var(--muted)">{short(p)}</text>
            ))}
            {periods.map((p, i) => (
              <rect key={`h${p}`} x={band * i} y={0} width={band} height={PH} fill="transparent" onMouseEnter={() => setHover(i)} />
            ))}
          </g>
        </svg>
        {hover !== null && (
          <div className="fund-tooltip" style={{
            left: `${((M.left + cx(hover)) / W) * 100}%`,
            transform: `translateX(${hover > n / 2 ? '-105%' : '5%'})`,
          }}>
            <b>{periods[hover]}</b>{currencies?.[hover] ? ` · ${currencies[hover]}` : ''}
            {has.map((s) => (
              <div key={s.label}>
                <i style={{ background: `var(--viz-${s.slot})` }} /> {s.label}: {valFmt(s.values[hover], unit)}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
