import { useEffect, useMemo, useRef, useState } from 'react'
import { api, mercadoExportUrl, type MercadoDiaria, type MercadoRow } from '../lib/api'

/** Monedas e índices › Visualización: una serie (moneda o índice) en un gráfico diario entre una fecha de inicio y
 * una de fin, con sus estadísticas del tramo. Las series y su descarga están en la pestaña EODHD. */

const LS_KEY = 'mdhub.mercado.ver'
const LS_EXTRA = 'mdhub.mercado.extra'
const LINE = '#257de0'

const fmtNum = (v: number | null | undefined, ref?: number) => {
  if (v === null || v === undefined) return '—'
  const a = Math.abs(ref ?? v)
  const dec = a >= 1000 ? 2 : a >= 10 ? 3 : a >= 0.1 ? 4 : 6
  return v.toLocaleString('es-CL', { minimumFractionDigits: dec, maximumFractionDigits: dec })
}
const fmtPct = (v: number | null | undefined, d = 2) =>
  v === null || v === undefined ? '—' : `${v > 0 ? '+' : ''}${v.toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })}%`
const iso = (d: Date) => d.toISOString().slice(0, 10)
const shift = (end: string, months: number) => {
  const d = new Date(`${end}T12:00:00Z`)
  d.setUTCMonth(d.getUTCMonth() - months)
  return iso(d)
}
const loadExtra = (): string[] => { try { return JSON.parse(localStorage.getItem(LS_EXTRA) ?? '[]') } catch { return [] } }

const RANGOS: [string, (end: string) => string][] = [
  ['1 mes', (e) => shift(e, 1)], ['3 meses', (e) => shift(e, 3)], ['6 meses', (e) => shift(e, 6)],
  ['Año actual', (e) => `${e.slice(0, 4)}-01-01`], ['1 año', (e) => shift(e, 12)], ['3 años', (e) => shift(e, 36)],
  ['5 años', (e) => shift(e, 60)], ['10 años', (e) => shift(e, 120)], ['Todo', () => ''],
]

export function MercadoVerPage() {
  const [rows, setRows] = useState<MercadoRow[]>([])
  const [key, setKey] = useState(() => localStorage.getItem(LS_KEY) ?? 'FOREX:USDCLP')
  const [inicio, setInicio] = useState('')
  const [fin, setFin] = useState('')
  const [rango, setRango] = useState('1 año')
  const [modo, setModo] = useState<'nivel' | 'var'>('nivel')
  const [data, setData] = useState<MercadoDiaria | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.mercado(loadExtra()).then((r) => setRows(r.rows)).catch((e) => setError((e as Error).message))
  }, [])
  useEffect(() => { localStorage.setItem(LS_KEY, key) }, [key])

  const row = rows.find((r) => r.key === key)
  const last = row?.last_date ?? iso(new Date())

  // rango rápido: se recalcula contra la última fecha de la serie elegida
  useEffect(() => {
    const r = RANGOS.find(([n]) => n === rango)
    if (!r || !row) return
    setInicio(r[1](last)); setFin('')
  }, [rango, key, row?.last_date]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!row) return
    if (!row.last_date) { setData(null); return }
    let stale = false  // si cambian las fechas antes de que llegue la respuesta, esa respuesta se descarta
    api.mercadoDiaria(key, inicio || undefined, fin || undefined)
      .then((d) => { if (!stale) { setData(d); setError(null) } })
      .catch((e) => { if (!stale) setError((e as Error).message) })
    return () => { stale = true }
  }, [key, inicio, fin, row?.last_date]) // eslint-disable-line react-hooks/exhaustive-deps

  const groups = [...new Set(rows.map((r) => r.group))]
  const st = data?.stats
  const name = row?.name ?? key

  return (
    <div>
      <h2>Monedas e índices — visualización</h2>
      <p className="muted">
        Cierre diario de una moneda o índice entre las fechas elegidas. Las series se descargan y actualizan en la
        pestaña <b>EODHD</b> de esta sección. Las monedas calculadas (BRL/CLP, MXN/CLP) cruzan el dólar en los días
        en que existen ambas.
      </p>
      {error && <p className="error-text">{error}</p>}

      <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label>Serie{' '}
          <select value={key} onChange={(e) => setKey(e.target.value)}>
            {groups.map((g) => (
              <optgroup key={g} label={g}>
                {rows.filter((r) => r.group === g).map((r) => (
                  <option key={r.key} value={r.key} disabled={!r.last_date}>
                    {r.name} ({r.key.split(':')[1]}){r.last_date ? '' : ' — sin descargar'}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
        <label>Inicio <input type="date" value={inicio} max={fin || last}
          onChange={(e) => { setInicio(e.target.value); setRango('') }} /></label>
        <label>Fin <input type="date" value={fin} min={inicio || undefined} max={last}
          onChange={(e) => { setFin(e.target.value); setRango('') }} /></label>
        <label><input type="radio" checked={modo === 'nivel'} onChange={() => setModo('nivel')} /> Nivel</label>
        <label><input type="radio" checked={modo === 'var'} onChange={() => setModo('var')} /> Variación desde el inicio (%)</label>
      </div>
      <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap', marginBottom: '0.75rem' }}>
        {RANGOS.map(([n]) => (
          <button key={n} className={rango === n ? 'active' : ''} onClick={() => setRango(n)}
            style={rango === n ? { fontWeight: 600, outline: '2px solid #257de0' } : undefined}>{n}</button>
        ))}
      </div>

      {row && !row.last_date && <p className="error-text">Esta serie no está descargada: bájela en la pestaña EODHD.</p>}

      {data && st && (
        <>
          <h3 style={{ marginBottom: 4 }}>{name} <span className="muted" style={{ fontSize: '0.8rem', fontWeight: 400 }}>{key}</span></h3>
          <div style={{ display: 'flex', gap: '1.5rem', flexWrap: 'wrap', fontSize: '0.9rem', marginBottom: '0.5rem' }}>
            <Stat label={`Inicio · ${st.inicio}`} value={fmtNum(st.valor_inicio)} />
            <Stat label={`Fin · ${st.fin}`} value={fmtNum(st.valor_fin)} />
            <Stat label="Variación" value={fmtPct(st.variacion)} />
            {st.anual !== null && <Stat label="Anualizada" value={fmtPct(st.anual)} />}
            <Stat label={`Máximo · ${st.fecha_max}`} value={fmtNum(st.max)} />
            <Stat label={`Mínimo · ${st.fecha_min}`} value={fmtNum(st.min)} />
            {st.vol_anual !== null && <Stat label="Volatilidad anual" value={fmtPct(st.vol_anual, 1).replace('+', '')} />}
            <Stat label="Días con dato" value={String(st.n)} />
          </div>
          <SerieChart data={data} modo={modo} />
          <p style={{ marginTop: '0.75rem' }}>
            <a href={mercadoExportUrl([key], 'diaria', st.inicio, ';', st.fin)}>CSV diario de este tramo</a>
            {' · '}<a href={mercadoExportUrl([key], 'mensual', st.inicio, ';', st.fin)}>fin de mes</a>
          </p>
        </>
      )}
      {data && !st && row?.last_date && <p className="muted">No hay datos entre esas fechas.</p>}
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="muted" style={{ fontSize: '0.75rem' }}>{label}</div>
      <div style={{ fontWeight: 600, fontVariantNumeric: 'tabular-nums' }}>{value}</div>
    </div>
  )
}

/** Línea diaria con eje de fechas real (los fines de semana no ocupan espacio de más), cruz y tooltip al pasar
 * el mouse. En modo variación muestra el % respecto del primer día del tramo, con una línea de referencia en 0. */
function SerieChart({ data, modo }: { data: MercadoDiaria; modo: 'nivel' | 'var' }) {
  const ref = useRef<SVGSVGElement>(null)
  const [hi, setHi] = useState<number | null>(null)
  const W = 1100, H = 380, L = 72, R = 16, T = 12, B = 28
  const base = data.valores[0]
  const ys = useMemo(() => (modo === 'var' ? data.valores.map((v) => (v / base - 1) * 100) : data.valores), [data, modo, base])
  const ts = useMemo(() => data.fechas.map((f) => Date.parse(`${f}T00:00:00Z`)), [data])
  const n = ys.length
  const t0 = ts[0], t1 = ts[n - 1] === t0 ? t0 + 86400000 : ts[n - 1]
  let lo = Math.min(...ys), up = Math.max(...ys)
  if (modo === 'var') { lo = Math.min(lo, 0); up = Math.max(up, 0) }
  const pad = (up - lo) * 0.06 || Math.abs(up) * 0.01 || 1
  lo -= pad; up += pad
  const x = (t: number) => L + ((t - t0) / (t1 - t0)) * (W - L - R)
  const y = (v: number) => T + (1 - (v - lo) / (up - lo)) * (H - T - B)

  // marcas del eje y: paso 1, 2 o 5 × 10^k, unas 6
  const raw = (up - lo) / 6
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw
  const yt: number[] = []
  for (let i = Math.ceil(lo / step); i * step <= up; i++) yt.push(i === 0 ? 0 : i * step)  // sin «-0»
  const ydec = step >= 1 ? 0 : Math.min(6, Math.ceil(-Math.log10(step)))
  const fy = (v: number) => (modo === 'var' ? `${v.toLocaleString('es-CL', { maximumFractionDigits: ydec })}%` : v.toLocaleString('es-CL', { minimumFractionDigits: ydec, maximumFractionDigits: ydec }))

  // marcas del eje x: inicios de mes (cada 1, 2, 3 o 6) o de año (cada 1, 2, 5 o 10), unas 10 como máximo
  const xt = useMemo(() => {
    const days = (t1 - t0) / 86400000
    const out: { t: number; label: string }[] = []
    const a = new Date(t0), b = new Date(t1)
    if (days <= 70) {
      const d = new Date(Date.UTC(a.getUTCFullYear(), a.getUTCMonth(), a.getUTCDate()))
      const every = days <= 14 ? 1 : 7
      while (d.getTime() <= t1) {
        if (every === 1 || d.getUTCDay() === 1) out.push({ t: d.getTime(), label: iso(d).slice(5) })
        d.setUTCDate(d.getUTCDate() + 1)
      }
      return out.filter((_, i) => every === 1 ? i % Math.ceil(out.length / 10 || 1) === 0 : true)
    }
    if (days <= 3 * 365) {
      const months = days / 30.4
      const every = [1, 2, 3, 6].find((m) => months / m <= 10) ?? 6
      const d = new Date(Date.UTC(a.getUTCFullYear(), a.getUTCMonth() + 1, 1))
      while (d <= b) {
        if (d.getUTCMonth() % every === 0) out.push({ t: d.getTime(), label: d.getUTCMonth() === 0 ? String(d.getUTCFullYear()) : iso(d).slice(0, 7) })
        d.setUTCMonth(d.getUTCMonth() + 1)
      }
      return out
    }
    const years = days / 365.25
    const every = [1, 2, 5, 10].find((m) => years / m <= 10) ?? 10
    for (let yr = a.getUTCFullYear() + 1; yr <= b.getUTCFullYear(); yr++) {
      if (yr % every === 0) out.push({ t: Date.UTC(yr, 0, 1), label: String(yr) })
    }
    return out
  }, [t0, t1])

  const path = useMemo(() => ys.map((v, i) => `${i ? 'L' : 'M'}${x(ts[i]).toFixed(1)},${y(v).toFixed(1)}`).join(''),
    [ys, ts, lo, up]) // eslint-disable-line react-hooks/exhaustive-deps

  const onMove = (e: React.MouseEvent) => {
    const svg = ref.current
    if (!svg) return
    const r = svg.getBoundingClientRect()
    const px = ((e.clientX - r.left) / r.width) * W
    const t = t0 + ((px - L) / (W - L - R)) * (t1 - t0)
    let a = 0, b = n - 1
    while (b - a > 1) { const m = (a + b) >> 1; if (ts[m] < t) a = m; else b = m }
    setHi(Math.abs(ts[a] - t) <= Math.abs(ts[b] - t) ? a : b)
  }

  const hx = hi !== null ? x(ts[hi]) : 0
  return (
    <div style={{ maxWidth: W, position: 'relative' }}>
      <svg ref={ref} viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto', display: 'block' }}
        onMouseMove={onMove} onMouseLeave={() => setHi(null)}>
        {yt.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="currentColor" strokeOpacity={0.1} />
            <text x={L - 8} y={y(v)} textAnchor="end" dominantBaseline="middle" fontSize={11} fill="currentColor" opacity={0.6}>{fy(v)}</text>
          </g>
        ))}
        {xt.map((m) => (
          <g key={m.t}>
            <line x1={x(m.t)} x2={x(m.t)} y1={H - B} y2={H - B + 4} stroke="currentColor" strokeOpacity={0.4} />
            <text x={x(m.t)} y={H - 8} textAnchor="middle" fontSize={11} fill="currentColor" opacity={0.6}>{m.label}</text>
          </g>
        ))}
        <line x1={L} x2={W - R} y1={H - B} y2={H - B} stroke="currentColor" strokeOpacity={0.35} />
        {modo === 'var' && <line x1={L} x2={W - R} y1={y(0)} y2={y(0)} stroke="currentColor" strokeOpacity={0.45} strokeDasharray="4 3" />}
        <path d={path} fill="none" stroke={LINE} strokeWidth={2} strokeLinejoin="round" />
        {hi !== null && (
          <g pointerEvents="none">
            <line x1={hx} x2={hx} y1={T} y2={H - B} stroke="currentColor" strokeOpacity={0.35} />
            <circle cx={hx} cy={y(ys[hi])} r={4.5} fill={LINE} stroke="var(--bg, #fff)" strokeWidth={2} />
          </g>
        )}
        <rect x={L} y={T} width={W - L - R} height={H - T - B} fill="transparent" />
      </svg>
      {hi !== null && (
        <div style={{ position: 'absolute', top: 16, left: `${(hx / W) * 100}%`, transform: hi > n / 2 ? 'translateX(calc(-100% - 12px))' : 'translateX(12px)',
          background: 'var(--surface, #fff)', border: '1px solid #ccc', borderRadius: 4, padding: '4px 8px', fontSize: '0.8rem',
          pointerEvents: 'none', whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>
          <strong>{data.fechas[hi]}</strong><br />
          {fmtNum(data.valores[hi])}<br />
          <span className="muted">{fmtPct((data.valores[hi] / base - 1) * 100)} desde el inicio</span>
        </div>
      )}
    </div>
  )
}
