import { useEffect, useMemo, useRef, useState } from 'react'
import { AfpLinesChart } from '../components/AfpLinesChart'
import { afpActivoExportUrl, api, type AfpActivoSerie, type AfpRanking, type AfpRankingPanel } from '../lib/api'
import {
  activoText, afpName, canvasSize, ordenFijo, commonScale, drawFrame, fmtValue, isActivo, MEDIDA_LABEL, mesLargo, panelRows,
  panelSubtitle, stockColor, type Medida, type Modo,
} from '../lib/afpRanking'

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
        <AfpLinesChart meses={serie.meses} mes={data.mes} onPick={(m) => { setPlaying(false); setMes(m) }}
          series={Object.fromEntries(Object.entries(serie.afps).filter(([a]) => a !== 'total').map(([a, v]) => [a, v[bench]]))} />
      )}
    </div>
  )
}
