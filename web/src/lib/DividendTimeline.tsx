import { useMemo, useRef, useState } from 'react'
import type { DividendRow } from './api'
import { formatNumber, niceTicks } from './niceTicks'

const WIDTH = 900
const HEIGHT = 300
const MARGIN = { top: 16, right: 16, bottom: 32, left: 64 }
const PLOT_W = WIDTH - MARGIN.left - MARGIN.right
const PLOT_H = HEIGHT - MARGIN.top - MARGIN.bottom

const MS_PER_DAY = 86_400_000

/** One column per dividend event (paid_amount at fec_lim) on a real time
 * axis, since payments are irregular events rather than a sampled series.
 * Single series, so no legend — the section heading names it. */
export function DividendTimeline({ rows }: { rows: DividendRow[] }) {
  const svgRef = useRef<SVGSVGElement>(null)
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const events = useMemo(
    () =>
      rows
        .filter((r) => r.paid_amount != null && r.paid_amount > 0)
        .map((r) => ({ ...r, t: Date.parse(r.fec_lim) }))
        .sort((a, b) => a.t - b.t),
    [rows],
  )

  const { xScale, yScale, yTicks, yearTicks, barW } = useMemo(() => {
    const times = events.map((e) => e.t)
    const tMin = Math.min(...times)
    const tMax = Math.max(...times)
    const pad = Math.max((tMax - tMin) * 0.02, 15 * MS_PER_DAY)
    const x0 = tMin - pad
    const x1 = tMax + pad

    const yTicks = niceTicks(0, Math.max(...events.map((e) => e.paid_amount as number)), 5)
    const yMax = yTicks[yTicks.length - 1]

    const xScale = (t: number) => ((t - x0) / (x1 - x0)) * PLOT_W
    const yScale = (v: number) => PLOT_H - (v / yMax) * PLOT_H

    const firstYear = new Date(x0).getUTCFullYear() + 1
    const lastYear = new Date(x1).getUTCFullYear()
    const span = Math.max(1, lastYear - firstYear + 1)
    const step = Math.ceil(span / 8)
    const yearTicks: number[] = []
    for (let y = firstYear; y <= lastYear; y += step) yearTicks.push(y)

    const barW = Math.max(2, Math.min(10, PLOT_W / Math.max(1, events.length) / 2))

    return { xScale, yScale, yTicks, yearTicks, barW }
  }, [events])

  function handleMove(e: React.MouseEvent<SVGSVGElement>) {
    const svg = svgRef.current
    if (!svg || events.length === 0) return
    const rect = svg.getBoundingClientRect()
    const localX = ((e.clientX - rect.left) * WIDTH) / rect.width - MARGIN.left
    let best = 0
    let bestDist = Infinity
    events.forEach((ev, i) => {
      const d = Math.abs(xScale(ev.t) - localX)
      if (d < bestDist) {
        bestDist = d
        best = i
      }
    })
    setHoverIdx(best)
  }

  if (events.length === 0) {
    return <p className="muted">No dividend amounts to plot for this selection.</p>
  }

  const hovered = hoverIdx != null ? events[hoverIdx] : null
  const hoverX = hovered != null ? xScale(hovered.t) : null
  const tooltipOnRight = hoverX != null && hoverX > PLOT_W * 0.6

  function barPath(cx: number, value: number): string {
    const x = cx - barW / 2
    const top = yScale(value)
    const h = PLOT_H - top
    const r = Math.min(4, barW / 2, h)
    // rounded data-end at the top, square at the baseline
    return [
      `M ${x} ${PLOT_H}`,
      `L ${x} ${top + r}`,
      `Q ${x} ${top} ${x + r} ${top}`,
      `L ${x + barW - r} ${top}`,
      `Q ${x + barW} ${top} ${x + barW} ${top + r}`,
      `L ${x + barW} ${PLOT_H}`,
      'Z',
    ].join(' ')
  }

  return (
    <div className="chart-root">
      <svg
        ref={svgRef}
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        style={{ width: '100%', height: 'auto', background: 'var(--chart-surface)' }}
        onMouseMove={handleMove}
        onMouseLeave={() => setHoverIdx(null)}
      >
        <g transform={`translate(${MARGIN.left},${MARGIN.top})`}>
          {yTicks.map((v) => (
            <g key={v}>
              <line x1={0} x2={PLOT_W} y1={yScale(v)} y2={yScale(v)} stroke="var(--chart-gridline)" strokeWidth={1} />
              <text x={-8} y={yScale(v)} dy="0.32em" textAnchor="end" fontSize={11} fill="var(--chart-text-muted)">
                {formatNumber(v)}
              </text>
            </g>
          ))}

          {yearTicks.map((y) => (
            <text
              key={y}
              x={xScale(Date.UTC(y, 0, 1))}
              y={PLOT_H + 20}
              textAnchor="middle"
              fontSize={11}
              fill="var(--chart-text-muted)"
            >
              {y}
            </text>
          ))}

          {events.map((ev, i) => (
            <path
              key={ev.id}
              d={barPath(xScale(ev.t), ev.paid_amount as number)}
              fill="var(--chart-series-price)"
              opacity={hoverIdx == null || hoverIdx === i ? 1 : 0.45}
            />
          ))}

          {hoverX != null && (
            <line x1={hoverX} x2={hoverX} y1={0} y2={PLOT_H} stroke="var(--chart-axis)" strokeWidth={1} />
          )}
        </g>
      </svg>

      {hovered && (
        <div className="chart-tooltip" style={{ [tooltipOnRight ? 'right' : 'left']: '1rem' } as React.CSSProperties}>
          <div className="chart-tooltip-date">
            <strong>{formatNumber(hovered.paid_amount as number)} CLP</strong> per share (pagado)
          </div>
          {hovered.declared_amount != null && (
            <div className="muted">
              {formatNumber(hovered.declared_amount)} {hovered.declared_currency ?? ''} per share (declarado)
            </div>
          )}
          <div>{hovered.fec_lim}</div>
          <div className="muted">
            {hovered.tipo} — {hovered.descrip_vc}
          </div>
        </div>
      )}
    </div>
  )
}
