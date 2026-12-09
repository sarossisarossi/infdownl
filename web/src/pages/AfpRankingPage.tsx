import { useEffect, useMemo, useRef, useState } from 'react'
import { afpActivoExportUrl, api, type AfpActivoSerie, type AfpRanking, type AfpRankingPanel } from '../lib/api'
import {
  activoText, afpName, canvasSize, ordenFijo, commonScale, drawFrame, fmtValue, isActivo, MEDIDA_LABEL, mesLargo, panelRows,
  panelSubtitle, stockColor, type Medida, type Modo,
} from '../lib/afpRanking'

// Colores fijos por AFP (paleta categórica validada, en orden fijo; las AFP que ya no existen van en gris).
const AFP_COLOR: Record<string, string> = {
  cap: '#257de0', cup: '#f47230', hab: '#00b894', mod: '#f2a600', pli: '#ee7fac', prv: '#008a17', uno: '#6a4ce2',
}
const afpColor = (a: string) => AFP_COLOR[a] ?? '#9c9c9c'

function Panel({ p, medida, modo, n, escala, hover, setHover }: {
  p: AfpRankingPanel; medida: Medida; modo: Modo; n: number; escala: number | null
  hover: string | null; setHover: (v: string | null) => void
}) {
  const rows = panelRows(p, medida, modo, n)
  const max = escala ?? Math.max(1e-9, ...rows.map((r) => Math.abs(r.v)))
  const activo = isActivo(medida)
  const isTotal = p.afp === 'total'
  const act = activoText(p)
  return (
    <div style={{
      minWidth: 260, flex: '0 0 260px', border: '1px solid var(--border, #ccc)', borderRadius: 6, padding: '0.5rem',
      background: isTotal ? 'rgba(127,127,127,0.08)' : undefined,
    }}>
      <div style={{ fontWeight: 600 }}>{afpName(p.afp)}</div>
      <div className="muted" style={{ fontSize: '0.75rem' }}>{panelSubtitle(p)} · {p.items.length} acciones</div>
      <div className="muted" style={{ fontSize: '0.75rem', marginBottom: '0.4rem', minHeight: '1em' }}>
        {act && <>Inversión activa <strong>{act}</strong></>}
      </div>
      {rows.length === 0 && <div className="muted" style={{ fontSize: '0.8rem' }}>No aplica (el total es la industria).</div>}
      {rows.map((x) => {
        const w = Math.min(100, (Math.abs(x.v) / max) * 100)
        const bar = <span style={{ display: 'inline-block', height: '0.8rem', background: stockColor(x.nemo), borderRadius: 2, width: `${w}%` }} />
        return (
          <div key={x.nemo} title={`${x.nemo} · ${x.emisor ?? ''}\n${fmtValue(x.inversion, 'monto')} MM$`}
            onMouseEnter={() => setHover(x.nemo)} onMouseLeave={() => setHover(null)}
            style={{
              display: 'grid', gridTemplateColumns: '1.8em 6.2em 1fr 4.2em', alignItems: 'center', gap: 4,
              fontSize: '0.78rem', lineHeight: '1.25rem', opacity: hover && hover !== x.nemo ? 0.35 : 1,
              fontWeight: hover === x.nemo ? 600 : undefined,
            }}>
            <span className="muted" style={{ textAlign: 'right' }}>{x.rank}</span>
            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{x.nemo}</span>
            {activo ? (
              <span style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', borderLeft: 0 }}>
                <span style={{ display: 'flex', justifyContent: 'flex-end', borderRight: '1px solid #bbb' }}>{x.v < 0 && bar}</span>
                <span style={{ display: 'flex' }}>{x.v >= 0 && bar}</span>
              </span>
            ) : <span>{bar}</span>}
            <span className="nowrap" style={{ textAlign: 'right' }}>{fmtValue(x.v, medida)}</span>
          </div>
        )
      })}
    </div>
  )
}

/** Inversión activa de cada AFP en el tiempo (líneas), con cursor y tooltip; clic = ir a ese mes. */
function ActivoChart({ serie, bench, mes, onPick }: {
  serie: AfpActivoSerie; bench: 'ind' | 'prom'; mes: string; onPick: (m: string) => void
}) {
  const [hi, setHi] = useState<number | null>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const W = 1100, H = 300, L = 44, R = 90, T = 12, B = 28
  const afps = Object.keys(serie.afps).filter((a) => a !== 'total' && serie.afps[a][bench].some((v) => v !== null))
  const ms = serie.meses
  const ymax = Math.max(1, ...afps.flatMap((a) => serie.afps[a][bench].filter((v): v is number => v !== null)))
  const yTop = Math.ceil(ymax / 5) * 5
  const x = (i: number) => L + (i / Math.max(1, ms.length - 1)) * (W - L - R)
  const y = (v: number) => T + (1 - v / yTop) * (H - T - B)
  const current = ms.indexOf(mes)
  const vigentes = afps.filter((a) => serie.afps[a][bench][ms.length - 1] !== null)
  // etiquetas al final de cada línea, separadas al menos 13 px para que no se monten
  const endLabels = vigentes.map((a) => ({ a, ly: y(serie.afps[a][bench][ms.length - 1] as number) }))
    .sort((p, q) => p.ly - q.ly)
  for (let i = 1; i < endLabels.length; i++) endLabels[i].ly = Math.max(endLabels[i].ly, endLabels[i - 1].ly + 13)
  const overflow = endLabels.length ? endLabels[endLabels.length - 1].ly - (H - B) : 0
  if (overflow > 0) endLabels.forEach((l) => { l.ly -= overflow })
  const years = ms.map((m, i) => [m, i] as const).filter(([m]) => m.endsWith('-01') && Number(m.slice(0, 4)) % 2 === 0)
  const pick = (e: React.MouseEvent<SVGSVGElement>) => {
    const r = svgRef.current!.getBoundingClientRect()
    const px = ((e.clientX - r.left) / r.width) * W
    return Math.max(0, Math.min(ms.length - 1, Math.round(((px - L) / (W - L - R)) * (ms.length - 1))))
  }
  const tip = hi !== null ? afps.map((a) => [a, serie.afps[a][bench][hi]] as const).filter(([, v]) => v !== null)
    .sort((a, b) => (b[1] as number) - (a[1] as number)) : []
  return (
    <div style={{ position: 'relative', maxWidth: W }}>
      <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto', cursor: 'crosshair' }}
        onMouseMove={(e) => setHi(pick(e))} onMouseLeave={() => setHi(null)} onClick={(e) => onPick(ms[pick(e)])}>
        {[0, 0.25, 0.5, 0.75, 1].map((f) => (
          <g key={f}>
            <line x1={L} x2={W - R} y1={y(yTop * f)} y2={y(yTop * f)} stroke="currentColor" strokeOpacity={0.12} />
            <text x={L - 6} y={y(yTop * f)} textAnchor="end" dominantBaseline="middle" fontSize={11} fill="currentColor" opacity={0.6}>
              {Math.round(yTop * f)}%
            </text>
          </g>
        ))}
        {years.map(([m, i]) => (
          <text key={m} x={x(i)} y={H - 8} textAnchor="middle" fontSize={11} fill="currentColor" opacity={0.6}>{m.slice(0, 4)}</text>
        ))}
        {current >= 0 && <line x1={x(current)} x2={x(current)} y1={T} y2={H - B} stroke="currentColor" strokeOpacity={0.35} strokeDasharray="3 3" />}
        {afps.map((a) => {
          const vals = serie.afps[a][bench]
          let d = '', pen = false
          vals.forEach((v, i) => {
            if (v === null) { pen = false; return }
            d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`
            pen = true
          })
          return <path key={a} d={d} fill="none" stroke={afpColor(a)} strokeWidth={2} strokeOpacity={AFP_COLOR[a] ? 1 : 0.6} />
        })}
        {endLabels.map(({ a, ly }) => (
          <text key={a} x={W - R + 6} y={ly} dominantBaseline="middle" fontSize={11} fill="currentColor">{afpName(a)}</text>
        ))}
        {hi !== null && (
          <>
            <line x1={x(hi)} x2={x(hi)} y1={T} y2={H - B} stroke="currentColor" strokeOpacity={0.5} />
            {tip.map(([a, v]) => <circle key={a} cx={x(hi)} cy={y(v as number)} r={4} fill={afpColor(a)} stroke="var(--surface, #fff)" strokeWidth={2} />)}
          </>
        )}
      </svg>
      {hi !== null && (
        <div style={{
          position: 'absolute', top: 8, left: `${(x(hi) / W) * 100}%`, transform: x(hi) > W / 2 ? 'translateX(-105%)' : 'translateX(5%)',
          background: 'var(--surface, #fff)', border: '1px solid #ccc', borderRadius: 4, padding: '4px 8px', fontSize: '0.78rem',
          pointerEvents: 'none', whiteSpace: 'nowrap',
        }}>
          <strong>{mesLargo(ms[hi])}</strong>
          {tip.map(([a, v]) => (
            <div key={a}><span style={{ display: 'inline-block', width: 8, height: 8, background: afpColor(a), marginRight: 4 }} />
              {afpName(a)}: {(v as number).toLocaleString('es-CL', { maximumFractionDigits: 1 })}%</div>
          ))}
          <div className="muted">clic: ver este mes</div>
        </div>
      )}
      <div style={{ fontSize: '0.78rem', marginTop: 4 }}>
        {afps.map((a) => (
          <span key={a} style={{ marginRight: 12, whiteSpace: 'nowrap' }}>
            <span style={{ display: 'inline-block', width: 14, height: 3, background: afpColor(a), verticalAlign: 'middle', marginRight: 4 }} />
            {afpName(a)}
          </span>
        ))}
      </div>
    </div>
  )
}

/** AFP → Ranking acciones: para un fondo y un mes, un ranking de acciones por AFP, uno al lado del otro, y el total. */
export function AfpRankingPage() {
  const [fondo, setFondo] = useState('A')
  const [mes, setMes] = useState<string | undefined>(undefined)
  const [data, setData] = useState<AfpRanking | null>(null)
  const [medida, setMedida] = useState<Medida>('pct_fondo')
  const [modo, setModo] = useState<Modo>('mayores')
  const [n, setN] = useState(15)
  const [mismaEscala, setMismaEscala] = useState(true)
  const [hover, setHover] = useState<string | null>(null)
  const [playing, setPlaying] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [serie, setSerie] = useState<AfpActivoSerie | null>(null)
  const [bench, setBench] = useState<'ind' | 'prom'>('ind')
  const [exp, setExp] = useState({ desde: '', hasta: '', seg: 0.8 })
  const [exporting, setExporting] = useState<string | null>(null)
  const cancelExport = useRef(false)
  const cache = useRef(new Map<string, AfpRanking>())

  const load = (f: string, m?: string) => {
    const hit = cache.current.get(`${f}|${m ?? ''}`)
    if (hit) return Promise.resolve(hit)
    return api.afpRanking(f, m).then((r) => {
      cache.current.set(`${f}|${r.mes}`, r)
      if (!m) cache.current.set(`${f}|`, r)
      return r
    })
  }

  useEffect(() => {
    setError(null)
    load(fondo, mes).then((r) => {
      setData(r)
      const i = r.meses.indexOf(r.mes)
      if (i >= 0 && i < r.meses.length - 1) load(fondo, r.meses[i + 1]).catch(() => {})
    }).catch((e) => { setError((e as Error).message); setPlaying(false) })
  }, [fondo, mes])

  useEffect(() => {
    setSerie(null)
    api.afpActivo(fondo).then(setSerie).catch((e) => setError((e as Error).message))
  }, [fondo])

  const meses = useMemo(() => data?.meses ?? [], [data])
  const idx = data ? meses.indexOf(data.mes) : -1

  // rango de exportación por defecto: los últimos 24 meses
  useEffect(() => {
    if (meses.length) setExp((e) => ({
      ...e, desde: e.desde && meses.includes(e.desde) ? e.desde : meses[Math.max(0, meses.length - 24)],
      hasta: e.hasta && meses.includes(e.hasta) ? e.hasta : meses[meses.length - 1],
    }))
  }, [meses])

  useEffect(() => {
    if (!playing || !data) return
    if (idx >= meses.length - 1) { setPlaying(false); return }
    const t = setTimeout(() => setMes(meses[idx + 1]), 900)
    return () => clearTimeout(t)
  }, [playing, data, idx, meses])

  const panels = data ? [...data.afps, data.total] : []
  const escala = data && mismaEscala ? commonScale(data, medida, modo, n) : null
  const title = `${MEDIDA_LABEL[medida]}${modo !== 'todas' ? ` · las ${n} ${modo}` : ''} · acciones nacionales (ACC)`

  const download = (blob: Blob, name: string) => {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = name
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 5000)
  }

  const exportPng = () => {
    if (!data) return
    const c = document.createElement('canvas')
    Object.assign(c, canvasSize([data], medida, modo, n))
    drawFrame(c.getContext('2d')!, data, medida, modo, n, escala, title)
    c.toBlob((b) => b && download(b, `ranking_fondo${data.fondo}_${data.mes}.png`))
  }

  const exportVideo = async () => {
    const lo = meses.indexOf(exp.desde), hi = meses.indexOf(exp.hasta)
    if (lo < 0 || hi < lo) { setError('Rango de exportación no válido'); return }
    cancelExport.current = false
    setPlaying(false)
    setError(null)
    try {
      // 1) baja todos los meses del rango (4 a la vez)
      const ms = meses.slice(lo, hi + 1)
      const frames: AfpRanking[] = new Array(ms.length)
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
      // 2) lienzo del tamaño necesario para que todo quepa en todos los meses
      const c = document.createElement('canvas')
      const orden = ordenFijo(frames)
      Object.assign(c, canvasSize(frames, medida, modo, n, orden))
      c.style.cssText = 'position:fixed;left:-100000px;top:0'
      document.body.appendChild(c)
      const ctx = c.getContext('2d')!
      const sc = mismaEscala ? Math.max(...frames.map((f) => commonScale(f, medida, modo, n))) : null
      drawFrame(ctx, frames[0], medida, modo, n, sc, title, orden)
      const mime = ['video/mp4;codecs=avc1.640033', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm']
        .find((t) => MediaRecorder.isTypeSupported(t)) ?? 'video/webm'
      const rec = new MediaRecorder(c.captureStream(30), { mimeType: mime, videoBitsPerSecond: 8_000_000 })
      const chunks: Blob[] = []
      rec.ondataavailable = (e) => e.data.size && chunks.push(e.data)
      const stopped = new Promise((res) => { rec.onstop = res })
      rec.start(1000)
      // 3) dibuja cada mes y lo deja visible el tiempo elegido (el último, el doble)
      for (let i = 0; i < frames.length && !cancelExport.current; i++) {
        drawFrame(ctx, frames[i], medida, modo, n, sc, title, orden)
        setExporting(`Grabando ${mesLargo(frames[i].mes)} (${i + 1}/${frames.length})…`)
        const hold = exp.seg * 1000 * (i === frames.length - 1 ? 2 : 1)
        const t0 = performance.now()
        // redibuja durante la espera para que el stream tenga cuadros aunque la imagen no cambie
        while (performance.now() - t0 < hold) {
          await new Promise((r) => setTimeout(r, 100))
          drawFrame(ctx, frames[i], medida, modo, n, sc, title, orden)
        }
      }
      rec.stop()
      await stopped
      c.remove()
      if (!cancelExport.current) {
        const ext = mime.startsWith('video/mp4') ? 'mp4' : 'webm'
        download(new Blob(chunks, { type: mime.split(';')[0] }), `ranking_fondo${fondo}_${exp.desde}_${exp.hasta}.${ext}`)
      }
    } catch (e) {
      setError(`No se pudo exportar: ${(e as Error).message}`)
    } finally {
      setExporting(null)
    }
  }

  const btn = { marginRight: 4 }
  return (
    <div className="afp">
      <h2>AFP · Ranking de acciones por AFP</h2>
      <p className="muted">
        Acciones nacionales (ACC) en la cartera de cada AFP para un fondo y un mes, de mayor a menor, y el total de todas
        las AFP a la derecha. Pasa el mouse sobre una acción para verla en todos los gráficos.
      </p>
      {error && <p className="error-text">{error}</p>}
      <p>
        <strong>Fondo:</strong>{' '}
        {(data?.fondos ?? ['A', 'B', 'C', 'D', 'E']).map((f) => (
          <button key={f} className={f === fondo ? 'active' : ''} style={btn}
            onClick={() => { setFondo(f); setPlaying(false) }}>{f}</button>
        ))}{' '}
        <strong style={{ marginLeft: '1em' }}>Valor:</strong>{' '}
        <select value={medida} onChange={(e) => setMedida(e.target.value as Medida)}>
          {(Object.keys(MEDIDA_LABEL) as Medida[]).map((k) => <option key={k} value={k}>{MEDIDA_LABEL[k]}</option>)}
        </select>{' '}
        <strong style={{ marginLeft: '1em' }}>Mostrar:</strong>{' '}
        <select value={modo} onChange={(e) => setModo(e.target.value as Modo)}>
          <option value="todas">todas</option>
          <option value="mayores">{isActivo(medida) ? 'las más sobreponderadas' : 'las mayores'}</option>
          <option value="menores">{isActivo(medida) ? 'las más subponderadas' : 'las menores'}</option>
        </select>{' '}
        {modo !== 'todas' && (
          <input type="number" min={1} max={200} value={n} style={{ width: '4em' }}
            onChange={(e) => setN(Math.max(1, Number(e.target.value) || 1))} />
        )}{' '}
        <label style={{ marginLeft: '1em' }}>
          <input type="checkbox" checked={mismaEscala} onChange={(e) => setMismaEscala(e.target.checked)} /> misma escala
        </label>
      </p>
      {data && (
        <p style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <strong>Mes:</strong>
          <button onClick={() => { setPlaying(false); setMes(meses[idx - 1]) }} disabled={idx <= 0}>◀</button>
          <select value={data.mes} onChange={(e) => { setPlaying(false); setMes(e.target.value) }}>
            {[...meses].reverse().map((m) => <option key={m} value={m}>{mesLargo(m)}</option>)}
          </select>
          <button onClick={() => { setPlaying(false); setMes(meses[idx + 1]) }} disabled={idx >= meses.length - 1}>▶</button>
          <input type="range" min={0} max={meses.length - 1} value={idx} style={{ width: '22em' }}
            onChange={(e) => { setPlaying(false); setMes(meses[Number(e.target.value)]) }} />
          <button onClick={() => {
            if (!playing && idx >= meses.length - 1) setMes(meses[Math.max(0, meses.length - 25)])
            setPlaying(!playing)
          }}>{playing ? '⏸ Pausa' : '▶ Animar'}</button>
          <span className="muted">{mesLargo(meses[0])} – {mesLargo(meses[meses.length - 1])}</span>
        </p>
      )}
      {data && (
        <p style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <strong>Exportar:</strong>
          <button onClick={exportPng} disabled={!!exporting}>Imagen de este mes (PNG)</button>
          <span>· animación desde</span>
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
            : <button onClick={exportVideo}>Exportar animación (video)</button>}
          <span className="muted">
            ({Math.max(0, meses.indexOf(exp.hasta) - meses.indexOf(exp.desde) + 1)} meses ≈{' '}
            {Math.round(Math.max(0, meses.indexOf(exp.hasta) - meses.indexOf(exp.desde) + 2) * exp.seg)} s; la grabación
            dura lo mismo · usa los filtros de arriba y dibuja todos los gráficos completos)
          </span>
        </p>
      )}
      {data && (
        <>
          <h3>Fondo {data.fondo} · {mesLargo(data.mes)} · {title}</h3>
          <div style={{ display: 'flex', gap: '0.6rem', overflowX: 'auto', alignItems: 'flex-start', paddingBottom: '0.5rem' }}>
            {panels.map((p) => (
              <Panel key={p.afp} p={p} medida={medida} modo={modo} n={n}
                escala={p.afp === 'total' && medida === 'monto' ? null : escala} hover={hover} setHover={setHover} />
            ))}
          </div>
          <p className="muted">
            % del fondo: inversión en la acción / toda la cartera del fondo de esa AFP. % de la cartera en acciones: sobre lo
            invertido en ACC. Peso activo: peso de la acción en la AFP menos su peso en el benchmark, en puntos
            porcentuales (incluye las acciones del benchmark que la AFP no tiene). Montos en millones de pesos, saldo a fin de mes.
          </p>
        </>
      )}

      <h3 style={{ marginTop: '1.5rem' }}>Inversión activa por AFP · Fondo {fondo}</h3>
      <p>
        <strong>Benchmark:</strong>{' '}
        <button className={bench === 'ind' ? 'active' : ''} style={btn} onClick={() => setBench('ind')}>Industria sin la AFP</button>
        <button className={bench === 'prom' ? 'active' : ''} style={btn} onClick={() => setBench('prom')}>Promedio de las AFP del mes</button>
      </p>
      <p>
        <strong>Descargar CSV:</strong>{' '}
        <a href={afpActivoExportUrl('resumen', fondo)}>inversión activa del fondo {fondo}</a>{' · '}
        <a href={afpActivoExportUrl('acciones', fondo)}>peso activo por acción del fondo {fondo}</a>{' · '}
        <a href={afpActivoExportUrl('resumen')}>inversión activa, todos los fondos</a>
        <span className="muted"> (todos los meses; % y puntos porcentuales; se rearma al consolidar CarterasAFP)</span>
      </p>
      <p className="muted">
        Inversión activa = ½ Σ |peso de la acción en la AFP − peso en el benchmark|, sobre la cartera de acciones (ACC).
        0% = igual al benchmark; 100% = nada en común. Industria sin la AFP: las demás AFP sumadas (ponderadas por
        monto). Promedio: promedio simple de los pesos de todas las AFP del mes (cada una pesa igual, ella incluida).
      </p>
      {!serie && <p className="muted">Calculando…</p>}
      {serie && data && (
        <ActivoChart serie={serie} bench={bench} mes={data.mes} onPick={(m) => { setPlaying(false); setMes(m) }} />
      )}
    </div>
  )
}
