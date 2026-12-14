import { useRef, useState } from 'react'
import { afpName, mesLargo } from '../lib/afpRanking'

// Colores fijos por AFP (paleta categórica validada, en orden fijo; las AFP que ya no existen van en gris y el total
// en tinta de texto, punteado).
export const AFP_COLOR: Record<string, string> = {
  cap: '#257de0', cup: '#f47230', hab: '#00b894', mod: '#f2a600', pli: '#ee7fac', prv: '#008a17', uno: '#6a4ce2',
}
export const afpColor = (a: string) => (a === 'total' ? 'currentColor' : AFP_COLOR[a] ?? '#9c9c9c')

const niceStep = (span: number) => {
  const raw = span / 4
  const p = 10 ** Math.floor(Math.log10(raw))
  return [1, 2, 2.5, 5, 10].map((k) => k * p).find((s) => s >= raw) ?? raw
}

/** Una línea por AFP (meses en el eje x, % en el eje y), con cursor y tooltip; clic = ir a ese mes. */
export function AfpLinesChart({ meses, series, mes, onPick, decimals = 1, colorOf = afpColor, nameOf = afpName, suffix = '%' }: {
  meses: string[]; series: Record<string, (number | null)[]>; mes?: string; onPick?: (m: string) => void
  decimals?: number; colorOf?: (k: string) => string; nameOf?: (k: string) => string; suffix?: string
}) {
  const [hi, setHi] = useState<number | null>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const W = 1100, H = 300, L = 48, R = 90, T = 12, B = 28
  const afps = Object.keys(series).filter((a) => series[a].some((v) => v !== null))
  const ms = meses
  const vals = afps.flatMap((a) => series[a].filter((v): v is number => v !== null))
  const lo0 = suffix === '%' ? Math.min(0, ...vals) : Math.min(...vals), hi0 = suffix === '%' ? Math.max(0, ...vals, 1e-9) : Math.max(...vals)
  const step = niceStep(hi0 - lo0 || 1)
  const yMin = Math.floor(lo0 / step) * step, yMax = Math.ceil(hi0 / step) * step
  const ticks: number[] = []
  for (let v = yMin; v <= yMax + step / 2; v += step) ticks.push(v)
  const x = (i: number) => L + (i / Math.max(1, ms.length - 1)) * (W - L - R)
  const y = (v: number) => T + (1 - (v - yMin) / (yMax - yMin || 1)) * (H - T - B)
  const current = mes ? ms.indexOf(mes) : -1
  const last = (a: string) => { for (let i = ms.length - 1; i >= 0; i--) if (series[a][i] !== null) return i; return -1 }
  const vigentes = afps.filter((a) => series[a][ms.length - 1] !== null)
  // etiquetas al final de cada línea, separadas al menos 13 px para que no se monten
  const endLabels = vigentes.map((a) => ({ a, ly: y(series[a][ms.length - 1] as number) })).sort((p, q) => p.ly - q.ly)
  for (let i = 1; i < endLabels.length; i++) endLabels[i].ly = Math.max(endLabels[i].ly, endLabels[i - 1].ly + 13)
  const overflow = endLabels.length ? endLabels[endLabels.length - 1].ly - (H - B) : 0
  if (overflow > 0) endLabels.forEach((l) => { l.ly -= overflow })
  const years = new Set(ms.map((m) => m.slice(0, 4)))
  const every = years.size > 30 ? 5 : years.size > 14 ? 2 : 1
  // períodos anuales (AAAA), mensuales (AAAA-MM) o diarios (AAAA-MM-DD): marca en cada cambio de año; en un
  // rango diario corto, en cada cambio de mes
  const porMes = ms.length > 0 && ms[0].length === 10 && years.size <= 2
  const yearTicks = ms.map((m, i) => [m, i] as const).filter(([m, i]) => {
    if (porMes) return i > 0 && m.slice(0, 7) !== ms[i - 1].slice(0, 7)
    const nuevo = i === 0 ? m.length === 4 || m.slice(5, 7) === '01' : m.slice(0, 4) !== ms[i - 1].slice(0, 4)
    return nuevo && Number(m.slice(0, 4)) % every === 0
  })
  const tickLabel = (m: string) => (porMes ? mesLargo(m.slice(0, 7)) : m.slice(0, 4))
  const perLabel = (m: string) => (m.length === 4 ? m : m.length === 10 ? m.split('-').reverse().join('-') : mesLargo(m))
  const pick = (e: React.MouseEvent<SVGSVGElement>) => {
    const r = svgRef.current!.getBoundingClientRect()
    const px = ((e.clientX - r.left) / r.width) * W
    return Math.max(0, Math.min(ms.length - 1, Math.round(((px - L) / (W - L - R)) * (ms.length - 1))))
  }
  const fmt = (v: number) => `${v.toLocaleString('es-CL', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}${suffix}`
  const tip = hi !== null ? afps.map((a) => [a, series[a][hi]] as const).filter(([, v]) => v !== null)
    .sort((a, b) => (b[1] as number) - (a[1] as number)) : []
  return (
    <div style={{ position: 'relative', maxWidth: W }}>
      <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto', cursor: onPick ? 'crosshair' : 'default' }}
        onMouseMove={(e) => setHi(pick(e))} onMouseLeave={() => setHi(null)} onClick={(e) => onPick?.(ms[pick(e)])}>
        {ticks.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="currentColor" strokeOpacity={Math.abs(v) < 1e-9 ? 0.45 : 0.12} />
            <text x={L - 6} y={y(v)} textAnchor="end" dominantBaseline="middle" fontSize={11} fill="currentColor" opacity={0.6}>
              {Number(v.toFixed(6)).toLocaleString('es-CL')}{suffix}
            </text>
          </g>
        ))}
        {yearTicks.map(([m, i]) => (
          <text key={m} x={x(i)} y={H - 8} textAnchor="middle" fontSize={11} fill="currentColor" opacity={0.6}>{tickLabel(m)}</text>
        ))}
        {current >= 0 && <line x1={x(current)} x2={x(current)} y1={T} y2={H - B} stroke="currentColor" strokeOpacity={0.35} strokeDasharray="3 3" />}
        {afps.map((a) => {
          let d = '', pen = false
          series[a].forEach((v, i) => {
            if (v === null) { pen = false; return }
            d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`
            pen = true
          })
          return <path key={a} d={d} fill="none" stroke={colorOf(a)} strokeWidth={2}
            strokeDasharray={a === 'total' ? '5 3' : undefined} strokeOpacity={colorOf(a) === '#9c9c9c' ? 0.6 : 1} />
        })}
        {endLabels.map(({ a, ly }) => (
          <text key={a} x={W - R + 6} y={ly} dominantBaseline="middle" fontSize={11} fill="currentColor">{nameOf(a)}</text>
        ))}
        {hi !== null && (
          <>
            <line x1={x(hi)} x2={x(hi)} y1={T} y2={H - B} stroke="currentColor" strokeOpacity={0.5} />
            {tip.map(([a, v]) => <circle key={a} cx={x(hi)} cy={y(v as number)} r={4} fill={a === 'total' ? '#191919' : colorOf(a)} stroke="var(--surface, #fff)" strokeWidth={2} />)}
          </>
        )}
      </svg>
      {hi !== null && (
        <div style={{
          position: 'absolute', top: 8, left: `${(x(hi) / W) * 100}%`, transform: x(hi) > W / 2 ? 'translateX(-105%)' : 'translateX(5%)',
          background: 'var(--surface, #fff)', border: '1px solid #ccc', borderRadius: 4, padding: '4px 8px', fontSize: '0.78rem',
          pointerEvents: 'none', whiteSpace: 'nowrap',
        }}>
          <strong>{perLabel(ms[hi])}</strong>
          {tip.map(([a, v]) => (
            <div key={a}><span style={{ display: 'inline-block', width: 8, height: 8, background: a === 'total' ? '#191919' : colorOf(a), marginRight: 4 }} />
              {nameOf(a)}: {fmt(v as number)}</div>
          ))}
          {onPick && <div className="muted">clic: ver este mes</div>}
        </div>
      )}
      <div style={{ fontSize: '0.78rem', marginTop: 4 }}>
        {afps.map((a) => (
          <span key={a} style={{ marginRight: 12, whiteSpace: 'nowrap' }}>
            <span style={{
              display: 'inline-block', width: 14, height: 0, borderTop: `3px ${a === 'total' ? 'dashed' : 'solid'} ${colorOf(a)}`,
              verticalAlign: 'middle', marginRight: 4,
            }} />
            {nameOf(a)}{last(a) < ms.length - 1 && last(a) >= 0 ? <span className="muted"> (hasta {ms[last(a)]})</span> : null}
          </span>
        ))}
      </div>
    </div>
  )
}
