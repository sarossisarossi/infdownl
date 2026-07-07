import { useMemo, useRef, useState } from 'react'
import { formatNumber, niceTicks } from './niceTicks'

export interface RegressionPoint {
  business_date: string
  cierre: number
  fitted: number | null
  upper_band: number | null
  lower_band: number | null
  return_annual: number | null
}

export interface Trade {
  business_date: string
  action: 'buy' | 'sell'
  price: number
  shares: number
}

const WIDTH = 900
const HEIGHT = 380
const MARGIN = { top: 16, right: 16, bottom: 32, left: 64 }
const PLOT_W = WIDTH - MARGIN.left - MARGIN.right
const PLOT_H = HEIGHT - MARGIN.top - MARGIN.bottom

export function RegressionChart({ points, trades }: { points: RegressionPoint[]; trades: Trade[] }) {
  const svgRef = useRef<SVGSVGElement>(null)
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const { xScale, yScale, yTicks, xTickIdx } = useMemo(() => {
    const n = points.length
    const values = points.flatMap((p) => [p.cierre, p.fitted, p.upper_band, p.lower_band].filter((v): v is number => v != null))
    const min = Math.min(...values)
    const max = Math.max(...values)
    const pad = (max - min) * 0.05 || 1
    const yTicks = niceTicks(min - pad, max + pad, 5)
    const yMin = yTicks[0]
    const yMax = yTicks[yTicks.length - 1]

    const xScale = (i: number) => (n <= 1 ? 0 : (i / (n - 1)) * PLOT_W)
    const yScale = (v: number) => PLOT_H - ((v - yMin) / (yMax - yMin)) * PLOT_H

    const tickCount = Math.min(6, n)
    const xTickIdx = Array.from({ length: tickCount }, (_, i) => Math.round((i / (tickCount - 1 || 1)) * (n - 1)))

    return { xScale, yScale, yTicks, xTickIdx }
  }, [points])

  const priceLine = useMemo(() => points.map((p, i) => `${xScale(i)},${yScale(p.cierre)}`).join(' '), [points, xScale, yScale])

  const fittedLine = useMemo(
    () =>
      points
        .map((p, i) => (p.fitted != null ? `${xScale(i)},${yScale(p.fitted)}` : null))
        .filter((s): s is string => s != null)
        .join(' '),
    [points, xScale, yScale],
  )

  const bandPath = useMemo(() => {
    const withBands = points.map((p, i) => ({ i, upper: p.upper_band, lower: p.lower_band })).filter((p) => p.upper != null && p.lower != null)
    if (withBands.length === 0) return ''
    const top = withBands.map((p) => `${xScale(p.i)},${yScale(p.upper as number)}`).join(' L ')
    const bottomReversed = [...withBands].reverse().map((p) => `${xScale(p.i)},${yScale(p.lower as number)}`).join(' L ')
    return `M ${top} L ${bottomReversed} Z`
  }, [points, xScale, yScale])

  const tradeMarkers = useMemo(() => {
    const byDate = new Map(points.map((p, i) => [p.business_date, i]))
    return trades
      .map((t) => {
        const i = byDate.get(t.business_date)
        return i == null ? null : { ...t, i }
      })
      .filter((t): t is Trade & { i: number } => t != null)
  }, [points, trades])

  function handleMove(e: React.MouseEvent<SVGSVGElement>) {
    const svg = svgRef.current
    if (!svg) return
    const rect = svg.getBoundingClientRect()
    const scaleX = WIDTH / rect.width
    const localX = (e.clientX - rect.left) * scaleX - MARGIN.left
    const n = points.length
    const idx = Math.round((localX / PLOT_W) * (n - 1))
    setHoverIdx(Math.max(0, Math.min(n - 1, idx)))
  }

  if (points.length === 0) {
    return <p className="muted">No data.</p>
  }

  const hovered = hoverIdx != null ? points[hoverIdx] : null
  const hoverX = hoverIdx != null ? xScale(hoverIdx) : null
  const tooltipOnRight = hoverX != null && hoverX > PLOT_W * 0.6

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

          {xTickIdx.map((i, tickPos) => (
            <text
              key={i}
              x={xScale(i)}
              y={PLOT_H + 20}
              textAnchor={tickPos === 0 ? 'start' : tickPos === xTickIdx.length - 1 ? 'end' : 'middle'}
              fontSize={11}
              fill="var(--chart-text-muted)"
            >
              {points[i].business_date}
            </text>
          ))}

          {bandPath && <path d={bandPath} fill="var(--chart-band-fill)" stroke="none" />}
          {fittedLine && (
            <polyline points={fittedLine} fill="none" stroke="var(--chart-text-secondary)" strokeWidth={2} strokeDasharray="4 3" />
          )}
          <polyline points={priceLine} fill="none" stroke="var(--chart-series-price)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />

          {tradeMarkers.map((t, idx) => {
            const cx = xScale(t.i)
            const cy = yScale(t.price)
            const color = t.action === 'buy' ? 'var(--chart-good)' : 'var(--chart-critical)'
            const points_ = t.action === 'buy' ? `${cx},${cy - 6} ${cx - 6},${cy + 5} ${cx + 6},${cy + 5}` : `${cx},${cy + 6} ${cx - 6},${cy - 5} ${cx + 6},${cy - 5}`
            return (
              <polygon
                key={`${t.business_date}-${idx}`}
                points={points_}
                fill={color}
                stroke="var(--chart-surface)"
                strokeWidth={2}
              />
            )
          })}

          {hoverX != null && <line x1={hoverX} x2={hoverX} y1={0} y2={PLOT_H} stroke="var(--chart-axis)" strokeWidth={1} />}
        </g>
      </svg>

      {hovered && (
        <div className="chart-tooltip" style={{ [tooltipOnRight ? 'right' : 'left']: '1rem' } as React.CSSProperties}>
          <div className="chart-tooltip-date">{hovered.business_date}</div>
          <div>
            <span className="chart-key" style={{ background: 'var(--chart-series-price)' }} /> Close: <strong>{formatNumber(hovered.cierre)}</strong>
          </div>
          {hovered.fitted != null && (
            <>
              <div>
                <span className="chart-key chart-key-dashed" /> Fitted: <strong>{formatNumber(hovered.fitted)}</strong>
              </div>
              <div className="muted">
                Band: {formatNumber(hovered.lower_band!)} – {formatNumber(hovered.upper_band!)}
              </div>
            </>
          )}
        </div>
      )}

      <div className="chart-legend">
        <span>
          <span className="chart-key" style={{ background: 'var(--chart-series-price)' }} /> Close price
        </span>
        <span>
          <span className="chart-key chart-key-dashed" /> Regression channel
        </span>
        <span>
          <span className="chart-marker" style={{ background: 'var(--chart-good)' }} /> Buy
        </span>
        <span>
          <span className="chart-marker" style={{ background: 'var(--chart-critical)' }} /> Sell
        </span>
      </div>
    </div>
  )
}
