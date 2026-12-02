import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ColorType, LineSeries, createChart, createSeriesMarkers, type SeriesMarker, type UTCTimestamp } from 'lightweight-charts'
import { api, type SafpCanje, type SafpPricePoint } from './api'

export interface PriceLine<R> {
  label: string
  color: string
  value: (r: R) => number | null
  width?: 1 | 2 | 3
}
export interface PriceColumn<R> {
  header: string
  cell: (r: R) => ReactNode
  right?: boolean
}
export interface PriceMarker {
  date: string // se ajusta al primer dato con fecha >= date
  text: string
  color?: string
}
export interface PriceData<R, X> {
  rows: R[]
  extra: X
}

/** Configuración de un panel de precios. Un "decorador" es una función `config -> config` que agrega
 *  líneas, columnas, marcadores o secciones sin tocar el panel (ver `withCorporateActions`). */
export interface PricePanelConfig<R extends SafpPricePoint = SafpPricePoint, X = unknown> {
  title: string
  subtitle?: string
  load: (nemo: string) => Promise<PriceData<R, X>>
  lines: PriceLine<R>[]
  columns: PriceColumn<R>[]
  markers?: (data: PriceData<R, X>) => PriceMarker[]
  sections?: (data: PriceData<R, X>) => ReactNode
}

const toTime = (d: string) => (Date.parse(d) / 1000) as UTCTimestamp

export function PricePanel<R extends SafpPricePoint, X>({ config, initialNemo }: { config: PricePanelConfig<R, X>; initialNemo?: string }) {
  const [nemos, setNemos] = useState<string[]>([])
  const [nemo, setNemo] = useState('')
  const [canjes, setCanjes] = useState<SafpCanje[]>([])
  const [data, setData] = useState<PriceData<R, X> | null>(null)
  const [error, setError] = useState<string | null>(null)
  const boxRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    api.safpAccNemos().then((n) => {
      setNemos(n)
      if (n.length) setNemo(initialNemo && n.includes(initialNemo) ? initialNemo : n.includes('AESANDES') ? 'AESANDES' : n[0])
    }).catch((e) => setError((e as Error).message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    api.safpAccCanjes().then(setCanjes).catch(() => setCanjes([]))
  }, [])

  const norm = (n: string) => n.trim().toUpperCase().replace(/[\s_]+/g, '_')
  const label = (n: string) => {
    const k = norm(n)
    const sale = canjes.find((c) => norm(c.pred) === k)
    const entra = canjes.filter((c) => norm(c.succ) === k)
    return sale ? `${n} → ${sale.succ} (canjeada)` : entra.some((c) => c.renombre) ? `${n} ← ${entra.filter((c) => c.renombre).map((c) => c.pred).join(', ')}` : n
  }
  const aqui = canjes.filter((c) => nemo && (norm(c.pred) === norm(nemo) || norm(c.succ) === norm(nemo)))

  useEffect(() => {
    if (!nemo) return
    setError(null)
    setData(null)
    config.load(nemo).then(setData).catch((e) => setError((e as Error).message))
  }, [nemo, config])

  useEffect(() => {
    const el = boxRef.current
    if (!el || !data) return
    const dark = window.matchMedia('(prefers-color-scheme: dark)').matches
    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: dark ? '#1e1e1e' : '#ffffff' },
        textColor: dark ? '#d0d0d0' : '#222222',
      },
      grid: { vertLines: { color: dark ? '#2e2e2e' : '#eeeeee' }, horzLines: { color: dark ? '#2e2e2e' : '#eeeeee' } },
      // Por defecto la librería exige >= 0.5 px por barra: con ~6000 días y un ancho normal solo cabían los
      // últimos ~7 años aunque fitContent() pidiera toda la historia.
      timeScale: { borderVisible: false, minBarSpacing: 0.01 },
    })
    let first: ReturnType<typeof chart.addSeries<'Line'>> | null = null
    for (const line of config.lines) {
      // Un punto por fecha (gana el último); sin valores vacíos.
      const m = new Map<string, number>()
      for (const r of data.rows) {
        const v = line.value(r)
        if (v !== null) m.set(r.fecha, v)
      }
      const series = chart.addSeries(LineSeries, { color: line.color, lineWidth: line.width ?? 2, title: line.label })
      series.setData([...m.entries()].map(([t, value]) => ({ time: toTime(t), value })))
      first ??= series
    }
    const marks = config.markers?.(data) ?? []
    if (first && marks.length) {
      const dates = data.rows.map((r) => r.fecha)
      const out: SeriesMarker<UTCTimestamp>[] = []
      for (const mk of marks) {
        const d = dates.find((x) => x >= mk.date)
        if (d) out.push({ time: toTime(d), position: 'aboveBar', shape: 'arrowDown', color: mk.color ?? '#f59e0b', text: mk.text })
      }
      out.sort((a, b) => a.time - b.time)
      createSeriesMarkers(first, out)
    }
    chart.timeScale().fitContent()
    return () => chart.remove()
  }, [data, config])

  const table = useMemo(() => [...(data?.rows ?? [])].reverse(), [data])
  const rows = data?.rows

  return (
    <div>
      <h2>{config.title}</h2>
      {config.subtitle && <p className="muted">{config.subtitle}</p>}
      {error && <p className="error-text">{error}</p>}
      <p>
        <label>
          Nemotécnico{' '}
          <select value={nemo} onChange={(e) => setNemo(e.target.value)}>
            {nemos.map((n) => (
              <option key={n} value={n}>{label(n)}</option>
            ))}
          </select>
        </label>{' '}
        {rows && (
          <span className="muted">
            {rows.length.toLocaleString()} registros · {rows[0]?.fecha} → {rows[rows.length - 1]?.fecha}
          </span>
        )}
      </p>

      {aqui.map((c) => {
        const esPred = norm(c.pred) === norm(nemo)
        const conv = c.ratio_new === c.ratio_old ? '1 por 1' : `${c.ratio_new} nuevas por ${c.ratio_old} antiguas`
        let txt: string
        if (esPred) {
          txt = (c.alias ? `${c.pred} terminó: cambió de nombre a ${c.succ} (alias, ${c.fec_lim}). ` : `${c.pred} terminó: se canjeó por ${c.succ} (${conv}) el ${c.fec_lim}. `) +
            (c.succ_en_parquet ? `Price + CA continúa la serie con ${c.succ}.` : `${c.succ} no tiene precios ACC en el parquet.`)
        } else if (c.renombre) {
          txt = `${c.succ} es la continuación de ${c.pred} (cambio de nombre${c.alias ? ' registrado' : `, canje ${conv}`}, ${c.fec_lim}); ${c.succ} cotiza desde ${c.succ_primero}. ` +
            (c.pred_en_parquet ? `Price + CA incluye el historial de ${c.pred}.` : `${c.pred} no tiene precios ACC en el parquet: no se puede empalmar.`)
        } else {
          txt = `${c.pred} se canjeó por ${c.succ} el ${c.fec_lim} (${conv}), pero ${c.succ} ya cotizaba antes (desde ${c.succ_primero}): es una fusión, no un cambio de nombre. El historial de ${c.pred} no se incluye en ${c.succ}.`
        }
        return (
          <p key={`${c.pred}-${c.fec_lim}`} className="muted" style={{ borderLeft: `3px solid ${esPred || c.renombre ? '#10b981' : '#f59e0b'}`, paddingLeft: 8 }}>
            {txt}
          </p>
        )
      })}

      <div ref={boxRef} style={{ width: '100%', height: 420 }} />

      {data && config.sections?.(data)}

      <h3>Precios</h3>
      <div style={{ maxHeight: 480, overflow: 'auto' }}>
        <table>
          <thead>
            <tr>
              {config.columns.map((c) => (
                <th key={c.header} style={c.right ? { textAlign: 'right' } : undefined}>{c.header}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.map((r, i) => (
              <tr key={`${r.fecha}-${i}`}>
                {config.columns.map((c) => (
                  <td key={c.header} style={c.right ? { textAlign: 'right' } : undefined}>{c.cell(r)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
