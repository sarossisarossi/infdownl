import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { AfpLinesChart, afpColor } from '../components/AfpLinesChart'
import {
  afpRentabilidadExportUrl, api, FUENTE_COD_LABEL, FUENTE_TITULO, type AfpRent, type AfpRentPanel, type AfpRentRow,
  type AfpRentSerie, type FuenteCod, type FuentePrecio,
} from '../lib/api'
import { afpName, fmtMM, mesLargo } from '../lib/afpRanking'
import { drawRentFrame, escalaRetorno, grabarVideo, ordenFijoRent, rentCanvasSize, type RentChart } from '../lib/afpRentVideo'

type Orden = 'peso' | 'mejor' | 'peor' | 'aporte_mas' | 'aporte_menos'
const ORDEN_LABEL: Record<Orden, string> = {
  peso: 'peso a inicio de mes', mejor: 'mejor retorno', peor: 'peor retorno',
  aporte_mas: 'mayor aporte (peso × retorno)', aporte_menos: 'menor aporte (peso × retorno)',
}

const num = (v: number | null | undefined, d = 2) =>
  v === null || v === undefined ? '' : v.toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })
const pct = (v: number | null | undefined, d = 2) =>
  v === null || v === undefined ? '—' : `${v > 0 ? '+' : ''}${(v * 100).toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })}%`
const nominales = (v: number | null | undefined) =>
  v === null || v === undefined ? '' : Math.round(v).toLocaleString('es-CL')
// dividendos por acción: hasta 4 decimales (hay montos chicos)
const divps = (v: number) => (v ? v.toLocaleString('es-CL', { maximumFractionDigits: 4 }) : '')
const tone = (v: number | null | undefined) => (v === null || v === undefined || Math.abs(v) < 5e-5 ? undefined : v > 0 ? '#008a17' : '#c0392b')

function sortRows(rows: AfpRentRow[], orden: Orden): AfpRentRow[] {
  const key = (r: AfpRentRow): number => {
    switch (orden) {
      case 'peso': return -(r.peso ?? 0)
      case 'mejor': return r.retorno === null ? Infinity : -r.retorno
      case 'peor': return r.retorno === null ? Infinity : r.retorno
      case 'aporte_mas': return r.aporte === null ? Infinity : -r.aporte
      case 'aporte_menos': return r.aporte === null ? Infinity : r.aporte
    }
  }
  return [...rows].sort((a, b) => key(a) - key(b))
}

const GRID = '1.7em 6.6em 3.9em 7.6em 5.4em 5.4em 4.4em 5em'
// IPSA en el gráfico: tinta neutra oscura, sólida (las AFP usan la paleta categórica; el total, punteado)
const IPSA_COLOR = '#5f5f5f'
const IPSA = 'ipsa'
// fuente del precio final (solo precios de cierre): marca corta junto a la acción cuando no es el boletín del día
const FUENTE_MARCA: Record<string, string> = { eodhd: 'E', boletin_pegado: 'A', safp: 'S', cartera: 'C' }
const fuentesTexto = (f: Record<FuenteCod, number | null>) => (Object.keys(FUENTE_COD_LABEL) as FuenteCod[])
  .filter((k) => (f[k] ?? 0) >= 0.0005).map((k) => `${FUENTE_COD_LABEL[k]} ${num((f[k] ?? 0) * 100, 1)}%`).join(' · ')
const pp = (v: number) => `${v > 0 ? '+' : ''}${(v * 100).toLocaleString('es-CL', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} pp`

function Panel({ p, orden, n, hover, setHover, ipsa }: {
  p: AfpRentPanel; orden: Orden; n: number | null; hover: string | null; setHover: (v: string | null) => void
  ipsa: number | null
}) {
  const all = sortRows(p.rows, orden)
  const rows = n === null ? all : all.slice(0, n)
  const isTotal = p.afp === 'total'
  const sinPrecio = p.rows.filter((r) => r.sin_precio)
  return (
    <div style={{
      flex: '0 0 auto', border: '1px solid var(--border, #ccc)', borderRadius: 6, padding: '0.5rem',
      background: isTotal ? 'rgba(127,127,127,0.08)' : undefined,
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 }}>
        <span style={{ fontWeight: 600 }}>{afpName(p.afp)}</span>
        <span style={{ fontSize: '1.15rem', fontWeight: 600, color: tone(p.retorno) }}>{pct(p.retorno)}</span>
      </div>
      {ipsa !== null && p.retorno !== null && (
        <div style={{ fontSize: '0.75rem', textAlign: 'right' }} title="Retorno de la cartera menos el del IPSA (de precio, sin dividendos) en las mismas fechas">
          <span className="muted">vs IPSA </span><span style={{ color: tone(p.retorno - ipsa) }}>{pp(p.retorno - ipsa)}</span>
        </div>
      )}
      <div className="muted" style={{ fontSize: '0.75rem' }}>
        Cartera ACC al {p.fecha_ini}: {fmtMM(p.valor_ini)} MM$ · {p.rows.length} acciones
      </div>
      <div className="muted" style={{ fontSize: '0.75rem' }}>
        Dividendos {fmtMM(p.dividendos)} MM$ · otros eventos {fmtMM(p.eventos)} MM$
      </div>
      {p.fuentes && (
        <div className="muted" style={{ fontSize: '0.72rem' }} title="Fracción del valor final según de dónde salió el precio final">
          Precio final: {fuentesTexto(p.fuentes)}
        </div>
      )}
      <div style={{ fontSize: '0.75rem', minHeight: '1.1em', marginBottom: '0.3rem', color: sinPrecio.length ? '#b35c00' : undefined }}
        title={sinPrecio.map((r) => r.nemo).join(', ')}>
        {sinPrecio.length > 0 &&
          `⚠ ${sinPrecio.length} sin precio final (${pct(1 - (p.cobertura ?? 1), 1).replace('+', '')} de la cartera), fuera del cálculo`}
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: GRID, gap: 4, fontSize: '0.7rem', borderBottom: '1px solid #bbb' }}
        className="muted">
        <span style={{ textAlign: 'right' }}>#</span><span>Acción</span>
        <span style={{ textAlign: 'right' }}>Peso</span><span style={{ textAlign: 'right' }}>Nominales ini</span>
        <span style={{ textAlign: 'right' }}>Px ini</span><span style={{ textAlign: 'right' }}>Px fin</span>
        <span style={{ textAlign: 'right' }}>Div $/acc</span><span style={{ textAlign: 'right' }}>Retorno</span>
      </div>
      {rows.map((r) => {
        const dim = hover && hover !== r.nemo ? 0.35 : 1
        const title = [
          `${r.nemo} · ${r.emisor ?? ''}`,
          `Valor inicial ${fmtMM(r.v0)} MM$ → final ${r.v1 === null ? '—' : fmtMM(r.v1)} MM$`,
          r.dividendos ? `Dividendos ${fmtMM(r.dividendos)} MM$` : '',
          r.derechos ? `Derechos de suscripción ${fmtMM(r.derechos)} MM$` : '',
          r.n1 !== r.n0 ? `Nominales al cierre (después de eventos): ${nominales(r.n1)}` : '',
          `Aporte a la rentabilidad: ${pct(r.aporte, 3)}`,
          r.nota ?? '',
          p.fuentes && r.fuente_ini ? `Precio inicial: ${FUENTE_COD_LABEL[r.fuente_ini as FuenteCod] ?? r.fuente_ini} · final: ${FUENTE_COD_LABEL[r.fuente_fin as FuenteCod] ?? r.fuente_fin ?? '—'}` : '',
        ].filter(Boolean).join('\n')
        return (
          <Fragment key={r.nemo}>
            <div title={title} onMouseEnter={() => setHover(r.nemo)} onMouseLeave={() => setHover(null)}
              style={{
                display: 'grid', gridTemplateColumns: GRID, gap: 4, fontSize: '0.75rem', lineHeight: '1.25rem',
                opacity: dim, fontWeight: hover === r.nemo ? 600 : undefined, fontVariantNumeric: 'tabular-nums',
              }}>
              <span className="muted" style={{ textAlign: 'right' }}>{all.indexOf(r) + 1}</span>
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {r.nemo}{(r.nota || r.sin_precio) && <span style={{ color: '#b35c00' }}> ⚠</span>}
                {r.fuente_fin && FUENTE_MARCA[r.fuente_fin] && p.fuentes && (
                  <sup className="muted" title={`Precio final: ${FUENTE_COD_LABEL[r.fuente_fin as FuenteCod] ?? r.fuente_fin}`}> {FUENTE_MARCA[r.fuente_fin]}</sup>
                )}
              </span>
              <span style={{ textAlign: 'right' }}>{num((r.peso ?? 0) * 100, 1)}%</span>
              <span style={{ textAlign: 'right' }}>{nominales(r.n0)}</span>
              <span style={{ textAlign: 'right' }}>{num(r.p0)}</span>
              <span style={{ textAlign: 'right' }}>{num(r.p1)}</span>
              <span style={{ textAlign: 'right' }}>{divps(r.div_ps)}</span>
              <span style={{ textAlign: 'right', color: tone(r.retorno) }}>{pct(r.retorno, 1)}</span>
            </div>
            {r.subs.map((s, i) => (
              <div key={i} title={[s.tipo_label, s.descrip, s.fec_lim ? `fecha límite ${s.fec_lim}` : '', s.nota]
                .filter(Boolean).join('\n')}
                style={{
                  display: 'grid', gridTemplateColumns: GRID, gap: 4, fontSize: '0.7rem', lineHeight: '1.15rem',
                  opacity: dim, fontVariantNumeric: 'tabular-nums',
                }} className="muted">
                <span />
                <span style={{ gridColumn: 'span 2', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  └ {s.nota && /revés|ojo|no valorado|no calculado|sin cálculo/.test(s.nota) && <span style={{ color: '#b35c00' }}>⚠ </span>}
                  {s.nemo !== r.nemo ? `${s.nemo} · ` : ''}{s.tipo_label}
                </span>
                <span style={{ textAlign: 'right' }}>{nominales(s.nominales)}</span>
                <span />
                <span style={{ textAlign: 'right' }}>{num(s.px_fin)}</span>
                <span />
                <span style={{ textAlign: 'right' }}>{s.valor !== null && r.v0 ? pct(s.valor / r.v0, 1) : ''}</span>
              </div>
            ))}
          </Fragment>
        )
      })}
    </div>
  )
}

/** AFP → Rentabilidad: cartera de acciones a inicio de mes, valorizada a fin de mes con dividendos y eventos. */
export function AfpRentabilidadPage({ fuente = 'safp' }: { fuente?: FuentePrecio }) {
  const [fondo, setFondo] = useState('A')
  const [mes, setMes] = useState<string | undefined>(undefined)
  const [data, setData] = useState<AfpRent | null>(null)
  const [serie, setSerie] = useState<AfpRentSerie | null>(null)
  const [orden, setOrden] = useState<Orden>('peso')
  const [n, setN] = useState(20)
  const [todas, setTodas] = useState(false)
  const [hover, setHover] = useState<string | null>(null)
  const [vista, setVista] = useState<'acumulada' | 'mensual'>('acumulada')
  const [desde, setDesde] = useState('')
  const [conIpsa, setConIpsa] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [exp, setExp] = useState({ desde: '', hasta: '', seg: 0.8 })
  const [exporting, setExporting] = useState<string | null>(null)
  const cancelExport = useRef(false)
  const cache = useRef(new Map<string, AfpRent>())

  const load = (f: string, m?: string) => {
    const hit = cache.current.get(`${f}|${m ?? ''}`)
    if (hit) return Promise.resolve(hit)
    return api.afpRentabilidad(f, m, fuente).then((r) => {
      cache.current.set(`${f}|${r.mes}`, r)
      if (!m) cache.current.set(`${f}|`, r)
      return r
    })
  }

  useEffect(() => {
    setError(null)
    setLoading(true)
    load(fondo, mes).then((r) => {
      setData(r)
      const i = r.meses.indexOf(r.mes)
      if (i > 0) load(fondo, r.meses[i - 1]).catch(() => {})
    }).catch((e) => setError((e as Error).message)).finally(() => setLoading(false))
  }, [fondo, mes])

  useEffect(() => {
    setSerie(null)
    api.afpRentabilidadSerie(fondo, fuente).then((s) => {
      setSerie(s)
      setDesde((d) => (d && s.meses.includes(d) ? d : s.meses[Math.max(0, s.meses.length - 36)]))
    }).catch((e) => setError((e as Error).message))
  }, [fondo])

  const meses = useMemo(() => data?.meses ?? [], [data])
  const idx = data ? meses.indexOf(data.mes) : -1

  // rango del video por defecto: los últimos 24 meses
  useEffect(() => {
    if (meses.length) setExp((e) => ({
      ...e, desde: e.desde && meses.includes(e.desde) ? e.desde : meses[Math.max(0, meses.length - 24)],
      hasta: e.hasta && meses.includes(e.hasta) ? e.hasta : meses[meses.length - 1],
    }))
  }, [meses])

  const download = (blob: Blob, name: string) => {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = name
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 5000)
  }

  /** Video: un cuadro por mes con los paneles de todas las AFP (filtros de la pantalla) y abajo el acumulado. */
  const exportVideo = async () => {
    const lo = meses.indexOf(exp.desde), hi = meses.indexOf(exp.hasta)
    if (lo < 0 || hi < lo || !serie) { setError('Rango del video no válido'); return }
    cancelExport.current = false
    setError(null)
    try {
      const ms = meses.slice(lo, hi + 1)
      const frames: AfpRent[] = new Array(ms.length)
      let done = 0
      const queue = ms.map((m, i) => [m, i] as const)
      const worker = async () => {
        for (let job = queue.shift(); job; job = queue.shift()) {
          if (cancelExport.current) return
          frames[job[1]] = await load(fondo, job[0])
          setExporting(`Preparando ${++done}/${ms.length} meses…`)
        }
      }
      await Promise.all([worker(), worker(), worker(), worker()])
      if (cancelExport.current) return
      // acumulado desde el primer mes del video (cada AFP parte en 0 al entrar)
      const ch: RentChart = { meses: ms, series: {} }
      const fuentes: Record<string, (number | null)[]> = conIpsa && serie.ipsa ? { ...serie.afps, ipsa: serie.ipsa } : serie.afps
      for (const [k, vals] of Object.entries(fuentes)) {
        let acc: number | null = null
        ch.series[k] = ms.map((m) => {
          const x = vals[serie.meses.indexOf(m)]
          if (x === null || x === undefined) return null
          acc = (acc ?? 1) * (1 + x)
          return (acc - 1) * 100
        })
      }
      const rowsOf = (p: AfpRentPanel) => { const r = sortRows(p.rows, orden); return todas ? r : r.slice(0, n) }
      const orden_ = ordenFijoRent(frames)
      const nRows = Math.max(1, ...frames.flatMap((d) => [...d.afps, d.total].map((p) => rowsOf(p).length)))
      const c = document.createElement('canvas')
      Object.assign(c, rentCanvasSize(orden_.length + 1, nRows))
      c.style.cssText = 'position:fixed;left:-100000px;top:0'
      document.body.appendChild(c)
      const ctx = c.getContext('2d')!
      const opts = {
        orden: orden_, rowsOf, escala: escalaRetorno(frames, rowsOf), chart: ch, conIpsa,
        subtitulo: `Rentabilidad de la cartera de acciones nacionales (ACC) a inicio de mes, mismos nominales, con dividendos y eventos, ${FUENTE_TITULO[fuente]} · `
          + `${todas ? 'todas las acciones' : `las primeras ${n}`} por ${ORDEN_LABEL[orden]}`
          + (conIpsa ? ' · IPSA de precio (sin dividendos)' : ''),
      }
      const out = await grabarVideo(c, frames.length, (i) => drawRentFrame(ctx, frames[i], opts), exp.seg,
        (i) => setExporting(`Grabando ${mesLargo(frames[i].mes)} (${i + 1}/${frames.length})…`), () => cancelExport.current)
      c.remove()
      if (out) download(out.blob, `rentabilidad_${fuente}_fondo${fondo}_${exp.desde}_${exp.hasta}.${out.ext}`)
    } catch (e) {
      setError(`No se pudo exportar: ${(e as Error).message}`)
    } finally {
      setExporting(null)
    }
  }

  // serie del gráfico: mensual, o acumulada desde `desde` (las AFP que entran después parten en 0 al entrar)
  const chart = useMemo(() => {
    if (!serie) return null
    const lo = Math.max(0, serie.meses.indexOf(desde))
    const ms = serie.meses.slice(lo)
    const series: Record<string, (number | null)[]> = {}
    const all: Record<string, (number | null)[]> = conIpsa && serie.ipsa ? { ...serie.afps, [IPSA]: serie.ipsa } : serie.afps
    for (const [a, vals] of Object.entries(all)) {
      const v = vals.slice(lo)
      if (vista === 'mensual') { series[a] = v.map((x) => (x === null ? null : x * 100)); continue }
      let acc: number | null = null
      series[a] = v.map((x) => {
        if (x === null) return null
        acc = (acc ?? 1) * (1 + x)
        return (acc - 1) * 100
      })
    }
    return { meses: ms, series }
  }, [serie, vista, desde, conIpsa])
  // acumulado del período elegido: total AFP vs IPSA
  const resumen = useMemo(() => {
    if (!chart || vista !== 'acumulada') return null
    const last = (k: string) => { const v = chart.series[k]; if (!v) return null; for (let i = v.length - 1; i >= 0; i--) if (v[i] !== null) return v[i] as number; return null }
    return { total: last('total'), ipsa: last(IPSA) }
  }, [chart, vista])

  const panels = data ? [...data.afps, data.total] : []
  const btn = { marginRight: 4 }
  return (
    <div className="afp">
      <h2>AFP · Rentabilidad de la cartera de acciones ({FUENTE_TITULO[fuente]})</h2>
      <p className="muted">
        Para cada AFP y fondo: la cartera de acciones nacionales (ACC) al cierre del mes anterior, valorizada al cierre
        del mes con <strong>los mismos nominales</strong> (no considera compras ni ventas del mes), más los dividendos y
        lo recibido por acciones corporativas (divisiones, canjes, derechos de suscripción), que van debajo de cada acción.
      </p>
      <p className="muted" style={{ fontSize: '0.85rem' }}>
        {fuente === 'safp'
          ? <>Precios: los de valorización SAFP, los mismos de las carteras (el precio SAFP de un día es el del mercado del
            día hábil anterior).</>
          : <>Precios de cierre, en este orden: cierre del <b>boletín bursátil</b> del día → cierre de <b>EODHD</b> del día →
            último cierre del boletín (<b>boletín anterior</b>, aunque sea viejo: acciones ilíquidas) → precio <b>SAFP</b> del
            día hábil siguiente. Los boletines empiezan en enero 2016; antes, EODHD y SAFP. Junto a la acción, la letra dice
            de dónde salió el precio final cuando no es el boletín del día: E = EODHD, A = boletín anterior, S = SAFP,
            C = cartera.</>}
      </p>
      {error && <p className="error-text">{error}</p>}
      <p>
        <strong>Fondo:</strong>{' '}
        {(data?.fondos ?? ['A', 'B', 'C', 'D', 'E']).map((f) => (
          <button key={f} className={f === fondo ? 'active' : ''} style={btn} onClick={() => setFondo(f)}>{f}</button>
        ))}{' '}
        <strong style={{ marginLeft: '1em' }}>Ordenar por:</strong>{' '}
        <select value={orden} onChange={(e) => setOrden(e.target.value as Orden)}>
          {(Object.keys(ORDEN_LABEL) as Orden[]).map((k) => <option key={k} value={k}>{ORDEN_LABEL[k]}</option>)}
        </select>{' '}
        <strong style={{ marginLeft: '1em' }}>Mostrar:</strong>{' '}
        <label><input type="checkbox" checked={todas} onChange={(e) => setTodas(e.target.checked)} /> todas</label>{' '}
        {!todas && (
          <>las primeras <input type="number" min={1} max={300} value={n} style={{ width: '4em' }}
            onChange={(e) => setN(Math.max(1, Number(e.target.value) || 1))} /></>
        )}
      </p>
      {data && (
        <p style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <strong>Mes:</strong>
          <button onClick={() => setMes(meses[idx - 1])} disabled={idx <= 0}>◀</button>
          <select value={data.mes} onChange={(e) => setMes(e.target.value)}>
            {[...meses].reverse().map((m) => <option key={m} value={m}>{mesLargo(m)}</option>)}
          </select>
          <button onClick={() => setMes(meses[idx + 1])} disabled={idx >= meses.length - 1}>▶</button>
          <input type="range" min={0} max={meses.length - 1} value={idx} style={{ width: '22em' }}
            onChange={(e) => setMes(meses[Number(e.target.value)])} />
          <span className="muted">{mesLargo(meses[0])} – {mesLargo(meses[meses.length - 1])}</span>
          {loading && <span className="muted">cargando…</span>}
        </p>
      )}
      {data && (
        <p style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <strong>Video:</strong>
          <span>desde</span>
          <select value={exp.desde} onChange={(e) => setExp({ ...exp, desde: e.target.value })} disabled={!!exporting}>
            {meses.map((m) => <option key={m} value={m}>{mesLargo(m)}</option>)}
          </select>
          <span>hasta</span>
          <select value={exp.hasta} onChange={(e) => setExp({ ...exp, hasta: e.target.value })} disabled={!!exporting}>
            {meses.map((m) => <option key={m} value={m}>{mesLargo(m)}</option>)}
          </select>
          <span>segundos por mes</span>
          <input type="number" min={0.2} max={5} step={0.1} value={exp.seg} style={{ width: '4em' }} disabled={!!exporting}
            onChange={(e) => setExp({ ...exp, seg: Math.max(0.2, Number(e.target.value) || 0.8) })} />
          {exporting
            ? <><span className="muted">{exporting}</span><button onClick={() => { cancelExport.current = true }}>Cancelar</button></>
            : <button onClick={exportVideo} disabled={!serie}>Generar video</button>}
          <span className="muted">
            ({Math.max(0, meses.indexOf(exp.hasta) - meses.indexOf(exp.desde) + 1)} meses ≈{' '}
            {Math.round(Math.max(0, meses.indexOf(exp.hasta) - meses.indexOf(exp.desde) + 2) * exp.seg)} s; la grabación
            dura lo mismo · usa el orden, las acciones mostradas y la casilla IPSA de la pantalla)
          </span>
        </p>
      )}
      {!data && !error && <p className="muted">Calculando (la primera vez, o si cambiaron los datos, tarda ~30 s)…</p>}
      {data && (
        <>
          <h3>Fondo {data.fondo} · {mesLargo(data.mes)} <span className="muted" style={{ fontWeight: 400, fontSize: '0.85rem' }}>
            (cartera al {data.total.fecha_ini}, precios al {data.total.fecha_fin})</span></h3>
          <p style={{ marginTop: 0 }}>
            <strong>IPSA mismo período:</strong>{' '}
            {data.ipsa
              ? <><span style={{ color: tone(data.ipsa.retorno), fontWeight: 600 }}>{pct(data.ipsa.retorno)}</span>{' '}
                <span className="muted">({num(data.ipsa.valor_ini)} el {data.ipsa.fecha_ini} → {num(data.ipsa.valor_fin)} el {data.ipsa.fecha_fin})
                  {data.total.retorno !== null && <> · Total AFP {pp(data.total.retorno - data.ipsa.retorno)} vs IPSA</>}</span></>
              : <span className="muted">sin datos del IPSA para esas fechas (bájelo en Monedas e índices › EODHD)</span>}
            <br /><span className="muted" style={{ fontSize: '0.8rem' }}>
              El IPSA de EODHD es de <b>precio</b> (sin dividendos) y la rentabilidad de las carteras incluye dividendos:
              la comparación favorece a las carteras en el rendimiento por dividendo (unos 2 % a 4 % al año).</span>
          </p>
          <div style={{ display: 'flex', gap: '0.6rem', overflowX: 'auto', alignItems: 'flex-start', paddingBottom: '0.5rem' }}>
            {panels.map((p) => (
              <Panel key={p.afp} p={p} orden={orden} n={todas ? null : n} hover={hover} setHover={setHover}
                ipsa={data.ipsa?.retorno ?? null} />
            ))}
          </div>
          <p className="muted" style={{ fontSize: '0.8rem' }}>
            Retorno de la acción = (nominales × precio final + dividendos + lo recibido) / (nominales × precio inicial) − 1.
            Debajo de cada acción, sus eventos del mes; en la columna Retorno, lo que aporta cada uno sobre el valor inicial
            de la acción. Split y liberadas multiplican los nominales. Emisión de pago: valor teórico del derecho
            (ratio × (precio ex teórico − suscripción)); si la suscripción es en US$ o UF no se valoriza. ⚠ = hay una nota:
            pasa el mouse para verla. Montos en millones de pesos.
          </p>
        </>
      )}

      <h3 style={{ marginTop: '1.5rem' }}>Rentabilidad por AFP · Fondo {fondo}</h3>
      <p style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <button className={vista === 'acumulada' ? 'active' : ''} onClick={() => setVista('acumulada')}>Acumulada</button>
        <button className={vista === 'mensual' ? 'active' : ''} onClick={() => setVista('mensual')}>Mensual</button>
        <span>desde</span>
        <select value={desde} onChange={(e) => setDesde(e.target.value)}>
          {(serie?.meses ?? []).map((m) => <option key={m} value={m}>{mesLargo(m)}</option>)}
        </select>
        <label><input type="checkbox" checked={conIpsa} onChange={(e) => setConIpsa(e.target.checked)} /> IPSA</label>
        <span className="muted">Total AFP: todas las AFP sumadas (ponderado por monto), en línea punteada. IPSA: de precio, sin dividendos, en gris.</span>
      </p>
      {!serie && <p className="muted">Calculando…</p>}
      {chart && (
        <>
          {resumen && resumen.total !== null && resumen.ipsa !== null && (
            <p style={{ marginBottom: 4 }}>
              Acumulado desde {mesLargo(chart.meses[0])}: <b>Total AFP {resumen.total > 0 ? '+' : ''}{num(resumen.total, 1)}%</b>
              {' '}· <b>IPSA {resumen.ipsa > 0 ? '+' : ''}{num(resumen.ipsa, 1)}%</b>
              <span className="muted"> (diferencia {resumen.total - resumen.ipsa > 0 ? '+' : ''}{num(resumen.total - resumen.ipsa, 1)} puntos)</span>
            </p>
          )}
          <AfpLinesChart meses={chart.meses} series={chart.series} mes={data?.mes} decimals={vista === 'mensual' ? 2 : 1}
            onPick={(m) => setMes(m)} colorOf={(k) => (k === IPSA ? IPSA_COLOR : afpColor(k))}
            nameOf={(k) => (k === IPSA ? 'IPSA' : afpName(k))} />
        </>
      )}
      <p>
        <strong>Descargar CSV:</strong>{' '}
        <a href={afpRentabilidadExportUrl('resumen', fondo, ';', fuente)}>rentabilidad del fondo {fondo}</a>{' · '}
        <a href={afpRentabilidadExportUrl('detalle', fondo, ';', fuente)}>detalle por acción del fondo {fondo}</a>{' · '}
        <a href={afpRentabilidadExportUrl('resumen', undefined, ';', fuente)}>rentabilidad, todos los fondos</a>
        <span className="muted"> (todos los meses; retornos como fracción; se rearma al consolidar CarterasAFP o si
          cambian dividendos o eventos)</span>
      </p>
    </div>
  )
}
