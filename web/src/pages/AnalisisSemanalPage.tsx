import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  api, semanalExportUrl, type Job, type MontoExchange, type MontoSub, type SemActual, type SemDir, type SemQ,
  type SemSenal, type SemStat, type SemTop,
} from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'

// Mapa de calor divergente del puntaje z: azul = participación bajo lo normal, naranja = sobre lo normal,
// gris neutro en 0; satura en ±3.
const DIV_NEG = '#1f6fd1', DIV_MID = '#ececec', DIV_POS = '#e8590c'
const hex = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16))
const mix = (a: string, b: string, t: number) => {
  const A = hex(a), B = hex(b)
  return `rgb(${A.map((v, i) => Math.round(v + (B[i] - v) * Math.max(0, Math.min(1, t)))).join(',')})`
}
const ink = (bg: string) => {
  const [r, g, b] = bg.match(/\d+/g)!.map(Number)
  return 0.299 * r + 0.587 * g + 0.114 * b < 140 ? '#fff' : '#191919'
}
const zColor = (z: number | null) => (z === null ? '#fafafa' : z >= 0 ? mix(DIV_MID, DIV_POS, z / 3) : mix(DIV_MID, DIV_NEG, -z / 3))
const nf = (v: number, d = 1) => v.toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })
const pct = (v: number | null | undefined, d = 0) => (v === null || v === undefined ? '—' : `${nf(v * 100, d)}%`)
const sg = (v: number | null | undefined, d = 2, suf = '%') => (v === null || v === undefined ? '—' : `${v > 0 ? '+' : ''}${nf(v, d)}${suf}`)
const money = (v: number, cur: string | null) => {
  const a = Math.abs(v)
  const s = a >= 1e12 ? `${nf(v / 1e12, 2)} billones` : a >= 1e9 ? `${nf(v / 1e9, 1)} mil millones` : `${nf(v / 1e6, 1)} millones`
  return `${s}${cur ? ` ${cur}` : ''}`
}
const DIR_ES: Record<SemDir, string> = { alto: 'Alto', bajo: 'Bajo' }
const viernes = (lunes: string) => {
  const d = new Date(`${lunes}T12:00:00`)
  d.setDate(d.getDate() + 4)
  return d.toISOString().slice(0, 10)
}

/** Probabilidad con su intervalo de 95 % y el número de casos; en gris si hay menos de 20 casos. */
function Prob({ s, base }: { s?: SemStat; base?: boolean }) {
  if (!s || s.n === 0 || s.p === null) return <span className="muted">—</span>
  const few = s.n < 20
  return (
    <span title={`${s.k} de ${s.n} semanas · intervalo 95 %: ${pct(s.lo)} a ${pct(s.hi)}${s.base !== null ? ` · sin condición: ${pct(s.base)}` : ''}`}
      style={few ? { color: '#9c9c9c' } : undefined}>
      <b>{pct(s.p)}</b>
      {base && s.base !== null && <span className="muted" style={{ fontSize: '0.78rem' }}> vs {pct(s.base)}</span>}
      <span className="muted" style={{ fontSize: '0.72rem' }}> n={s.n}</span>
    </span>
  )
}

/** Retorno en exceso medio de la semana siguiente, con su t; en negrita si |t| ≥ 2. */
function Ret({ s }: { s?: { ret: number | null; t: number | null; hit: number | null; n_ret: number } }) {
  if (!s || s.ret === null) return <span className="muted">—</span>
  const strong = s.t !== null && Math.abs(s.t) >= 2
  return (
    <span title={`${s.n_ret} semanas · ${pct(s.hit)} de ellas con exceso positivo · t = ${s.t ?? '—'}`}>
      <span style={strong ? { fontWeight: 600 } : undefined}>{sg(s.ret)}</span>{' '}
      <span className="muted" style={{ fontSize: '0.78rem' }}>t={s.t === null ? '—' : nf(s.t, 1)}</span>
    </span>
  )
}

export function AnalisisSemanalPage() {
  const [exs, setExs] = useState<MontoExchange[]>([])
  const [ex, setEx] = useState<string>(() => localStorage.getItem('mdhub.monto.ex') ?? 'SN')
  const [subs, setSubs] = useState<MontoSub[]>([])
  const [sel, setSel] = useState<string[] | null>(null)
  const [limpio, setLimpio] = useState(true)
  const [umbral, setUmbral] = useState('1')
  const [ventana, setVentana] = useState('52')
  const [ver, setVer] = useState('104')
  const [desde, setDesde] = useState('')
  const [corte, setCorte] = useState('')
  const [res, setRes] = useState<SemSenal | null>(null)
  const [dirTab, setDirTab] = useState<SemDir>('alto')
  const [periodo, setPeriodo] = useState<'est' | 'prueba'>('est')
  const [hover, setHover] = useState<{ s: string; i: number } | null>(null)
  const [drill, setDrill] = useState<{ semana: string; sector: string | null } | null>(null)
  const [top, setTop] = useState<SemTop | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)

  const loadExs = useCallback(() => {
    api.montoExchanges(true).then(setExs).catch((e) => setError((e as Error).message))
  }, [])
  useEffect(loadExs, [loadExs])
  useEffect(() => { localStorage.setItem('mdhub.monto.ex', ex) }, [ex])
  useEffect(() => { api.montoCurrentJob().then((r) => r.job_id && setJobId(r.job_id)).catch(() => {}) }, [])

  const cur = exs.find((e) => e.code === ex)
  const ready = !!cur?.built && !!cur?.semanal
  const running = job?.status === 'pending' || job?.status === 'running'

  useEffect(() => {
    if (!jobId) return
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    const poll = () => api.getJob(jobId).then((j) => {
      if (stop) return
      setJob(j)
      if (j.status === 'pending' || j.status === 'running') timer = setTimeout(poll, 2000)
      else loadExs()
    }).catch(() => { if (!stop) timer = setTimeout(poll, 4000) })
    poll()
    return () => { stop = true; clearTimeout(timer) }
  }, [jobId, loadExs])

  useEffect(() => {
    setSubs([]); setSel(null); setRes(null); setDrill(null); setDesde(''); setCorte('')
    if (!ready) return
    api.montoSub(ex).then((s) => { setSubs(s); setSel(s.filter((b) => b.principal).map((b) => b.bolsa)) })
      .catch((e) => setError((e as Error).message))
  }, [ex, ready, cur?.built_at]) // eslint-disable-line react-hooks/exhaustive-deps

  const allSel = sel !== null && sel.length === subs.length
  const q: SemQ = useMemo(() => ({ bolsas: allSel ? undefined : sel ?? undefined, limpio: limpio ? 'true' : 'false',
    desde: desde || undefined, corte: corte || undefined, ventana, umbral, ver }), [sel, allSel, limpio, desde, corte, ventana, umbral, ver])

  useEffect(() => {
    if (!ready || sel === null) return
    if (!sel.length) { setRes(null); return }
    api.semanalSenal(ex, q).then((r) => { setRes(r); setError(null) }).catch((e) => setError((e as Error).message))
  }, [ex, q, ready, cur?.built_at]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!drill) { setTop(null); return }
    api.semanalTop(ex, drill.semana, drill.sector, q.bolsas, q.limpio).then(setTop).catch((e) => setError((e as Error).message))
  }, [drill, ex, q.bolsas, q.limpio])

  const build = () => api.montoBuild(ex).then((r) => setJobId(r.job_id)).catch((e) => setError((e as Error).message))
  const cur$ = cur?.currency ?? null
  const pctBar = job && job.progress_total > 0 ? (100 * job.progress_current) / job.progress_total : 0
  const u = Number(umbral)

  const nW = res?.vista.semanas.length ?? 0
  const cw = Math.max(3, Math.min(14, Math.floor(820 / Math.max(1, nW))) - 2)

  return (
    <div>
      <h2>Análisis — señal semanal por sector</h2>
      <p className="muted">
        Participación semanal (lunes a viernes) de cada sector en el monto transado de la bolsa, y su <b>puntaje z</b>:
        cuántas desviaciones estándar está sobre o bajo su promedio de las {ventana} semanas <i>anteriores</i> (no mira el
        futuro). <b>Alto</b> = z &gt; {nf(u, 1)}, <b>bajo</b> = z &lt; −{nf(u, 1)}. La <b>probabilidad de que siga</b> es
        histórica: de las semanas en que el sector estuvo alto (o bajo), en qué fracción lo siguió estando la semana
        siguiente. El <b>retorno en exceso</b> es el retorno del sector menos el del mercado la semana siguiente (viernes a
        viernes, con dividendos), con las acciones ponderadas por su monto de la semana en que se ve la señal. Mismo
        cálculo de monto que la pestaña «Monto transado por sector».
      </p>
      {error && <p className="error-text">{error}</p>}

      <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label>Bolsa{' '}
          <select value={ex} onChange={(e) => setEx(e.target.value)}>
            {exs.map((e) => <option key={e.code} value={e.code}>{e.code} — {e.name} ({e.n_codes} acciones)</option>)}
          </select>
        </label>
        {cur && (ready
          ? cur.stale && <span className="error-text">hay precios más nuevos o un cálculo más nuevo: recalcular</span>
          : <span className="error-text">{cur.built ? 'falta el cálculo semanal: recalcular' : 'sin calcular'}</span>)}
        <button disabled={running || !cur} onClick={build}>{cur?.built ? 'Recalcular' : 'Calcular'} {ex}</button>
        {ex === 'US' && <span className="muted">(US: unos 15 minutos)</span>}
      </div>

      {job && (running || job.status === 'failed') && (
        <div className="job-inline" style={{ marginBottom: '1rem' }}>
          <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center', flexWrap: 'wrap' }}>
            {running && <span className="spinner" />}
            <strong>Cálculo {String(job.params?.exchange_code ?? '')}</strong>
            <StatusBadge status={job.status} />
            {job.progress_total > 0 && <span className="muted">{job.progress_current} / {job.progress_total} acciones ({pctBar.toFixed(0)} %)</span>}
            {running && <button onClick={() => api.montoCancel(job.id).catch((e) => setError((e as Error).message))}>Detener</button>}
          </div>
          {job.log && <pre className="log">{job.log.trimEnd().split('\n').slice(-5).join('\n')}</pre>}
        </div>
      )}

      {subs.length > 1 && (
        <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem', fontSize: '0.9rem' }}>
          <span>Mercados:</span>
          {subs.map((b) => (
            <label key={b.bolsa} title={`${b.n_codes} acciones`}>
              <input type="checkbox" checked={sel?.includes(b.bolsa) ?? false}
                onChange={() => setSel((s) => (s?.includes(b.bolsa) ? s.filter((x) => x !== b.bolsa) : [...(s ?? []), b.bolsa]))} />
              {' '}{b.bolsa} <span className="muted">{nf(b.share * 100, 1)}%</span>
            </label>
          ))}
          <button onClick={() => setSel(subs.filter((b) => b.principal).map((b) => b.bolsa))}>Principales</button>
          <button onClick={() => setSel(subs.map((b) => b.bolsa))}>Todos</button>
        </div>
      )}

      {ready && (
        <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '1rem' }}>
          <label title="Desde cuántas desviaciones estándar cuenta como alto o bajo">Umbral{' '}
            <select value={umbral} onChange={(e) => setUmbral(e.target.value)}>
              {['1', '1.5', '2'].map((v) => <option key={v} value={v}>{nf(Number(v), 1)} σ</option>)}
            </select>
          </label>
          <label title="Semanas anteriores con que se calcula lo normal">Ventana{' '}
            <select value={ventana} onChange={(e) => setVentana(e.target.value)}>
              {['26', '52', '104'].map((v) => <option key={v} value={v}>{v} semanas</option>)}
            </select>
          </label>
          <label title="Primera semana que entra a las estadísticas (por omisión, cuando ya transa al menos 30 % del máximo de acciones)">Desde{' '}
            <input type="date" value={desde || res?.desde || ''} onChange={(e) => setDesde(e.target.value)} />
          </label>
          <label title="Las semanas desde esta fecha quedan fuera de la estimación y sirven de prueba">Prueba desde{' '}
            <input type="date" value={corte || res?.corte || ''} onChange={(e) => setCorte(e.target.value)} />
          </label>
          {(desde || corte) && <button onClick={() => { setDesde(''); setCorte('') }}>Por omisión</button>}
          <label title="Día atípico: más de 100 veces el monto normal de esa acción">
            <input type="checkbox" checked={limpio} onChange={(e) => setLimpio(e.target.checked)} /> Sin días atípicos
          </label>
        </div>
      )}

      {res && res.ultima && (
        <>
          <h3>Señal de la semana del {res.ultima} al {viernes(res.ultima)}</h3>
          {res.parcial && (
            <p className="muted" style={{ fontSize: '0.85rem' }}>
              La semana del {res.parcial} está en curso (datos hasta el {res.parcial_ult}): su z va en la última columna,
              solo como referencia; las probabilidades son para la última semana completa.
            </p>
          )}
          <div style={{ overflowX: 'auto' }}>
            <table style={{ fontSize: '0.85rem' }}>
              <thead>
                <tr>
                  <th>Sector</th><th className="num">Particip.</th><th className="num" title={`Promedio de las ${ventana} semanas anteriores`}>Normal</th>
                  <th className="num">z</th><th>Estado</th><th className="num" title="Semanas seguidas en ese estado, contando esta">Seguidas</th>
                  <th title="De las semanas en que este sector estuvo en este estado, en qué fracción siguió así la siguiente (toda la historia desde «Desde»). Entre paréntesis, intervalo de 95 % y casos.">P(sigue) · el sector</th>
                  <th title="Lo mismo, con todos los sectores, en semanas con un z en el mismo rango">P(sigue) · mismo z</th>
                  <th title="Lo mismo, con todos los sectores, con las mismas semanas seguidas (4 = 4 o más)">P(sigue) · misma racha</th>
                  <th title="Retorno del sector menos el del mercado la semana siguiente, promedio histórico de este sector en este estado">Exceso sem. sig. (hist.)</th>
                  <th className="num" title="Retorno en exceso del sector en la semana de la señal">Exceso esta sem.</th>
                  {res.parcial && <th className="num">z en curso</th>}
                </tr>
              </thead>
              <tbody>
                {res.actual.map((a: SemActual) => {
                  const bg = zColor(a.z)
                  return (
                    <tr key={a.sector} style={a.poco_peso ? { color: '#9c9c9c' } : undefined}>
                      <td className="nowrap">{a.sector} <span className="muted" style={{ fontSize: '0.75rem' }}>{a.n_acc} acc.</span></td>
                      <td className="num">{a.share === null ? '—' : `${nf(a.share, 1)}%`}</td>
                      <td className="num">{a.normal === null ? '—' : `${nf(a.normal, 1)}%`}</td>
                      <td className="num" style={{ background: bg, color: ink(bg) }}>{a.z === null ? '—' : sg(a.z, 1, '')}</td>
                      <td>{a.dir ? <b style={{ color: a.dir === 'alto' ? '#b94a0b' : '#1a5db0' }}>{DIR_ES[a.dir]}</b>
                        : a.poco_peso ? <span className="muted" title={`Participación promedio ${a.peso === null || a.peso === undefined ? '—' : nf(a.peso, 2)}% (< ${nf(res.min_peso ?? 1, 0)}%): fuera de la señal y de las estadísticas`}>poco peso</span>
                        : <span className="muted">normal</span>}</td>
                      <td className="num">{a.dir ? a.racha : ''}</td>
                      <td className="nowrap">{a.dir ? <Prob s={a.p_sector} base /> : ''}</td>
                      <td className="nowrap">{a.dir ? <Prob s={a.p_bucket} /> : ''}</td>
                      <td className="nowrap">{a.dir ? <Prob s={a.p_racha} /> : ''}</td>
                      <td className="nowrap">{a.dir ? <Ret s={a.p_sector} /> : ''}</td>
                      <td className="num">{sg(a.exceso)}</td>
                      {res.parcial && <td className="num" style={{ background: zColor(a.z_parcial), color: ink(zColor(a.z_parcial)) }}>{a.z_parcial === null ? '—' : sg(a.z_parcial, 1, '')}</td>}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p className="muted" style={{ fontSize: '0.8rem' }}>
            «Poco peso»: sectores con participación promedio menor a {nf(res.min_peso ?? 1, 0)}% desde «Desde»; quedan fuera de la señal y de las estadísticas. Pase el mouse sobre una probabilidad para ver su intervalo de 95 %. «vs» = probabilidad de que el sector esté en ese estado una semana cualquiera (sin la señal): la señal sirve si
            la primera es claramente mayor. En gris, menos de 20 casos. Exceso en negrita si |t| ≥ 2 (t sin corregir por
            la correlación entre sectores de una misma semana: tómelo como orientación).
          </p>

          <h3>Puntaje z semana a semana</h3>
          <div style={{ display: 'flex', gap: '1rem', alignItems: 'center', marginBottom: '0.4rem', flexWrap: 'wrap', fontSize: '0.85rem' }}>
            <label>Ver{' '}
              <select value={ver} onChange={(e) => setVer(e.target.value)}>
                {[['52', '1 año'], ['104', '2 años'], ['260', '5 años']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
            <span className="muted">naranja = el sector pesó <b>más</b> que lo normal; azul = menos; satura en ±3. Clic: acciones de esa semana.</span>
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table style={{ borderCollapse: 'separate', borderSpacing: 1, fontSize: '0.78rem', tableLayout: 'fixed', width: 220 + nW * (cw + 1) }}>
              <colgroup><col style={{ width: 220 }} />{res.vista.semanas.map((w) => <col key={w} style={{ width: cw }} />)}</colgroup>
              <thead>
                <tr>
                  <th style={{ textAlign: 'left' }}>Sector</th>
                  {res.vista.semanas.map((w, i) => (
                    <th key={w} style={{ fontWeight: 400, padding: 0, overflow: 'visible', whiteSpace: 'nowrap', textAlign: 'left' }}>
                      {i > 0 && w.slice(0, 7) !== res.vista.semanas[i - 1].slice(0, 7) && (nW > 150 ? w.slice(5, 7) === '01' : ['01', '04', '07', '10'].includes(w.slice(5, 7)))
                        ? (nW > 150 ? w.slice(0, 4) : w.slice(0, 7)) : ''}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {res.sectores.map((s) => (
                  <tr key={s}>
                    <td className="nowrap" style={{ paddingRight: 8, color: res.poco_peso?.includes(s) ? '#9c9c9c' : undefined }}>{s}</td>
                    {res.vista.semanas.map((w, i) => {
                      const z = res.vista.z[s][i]
                      const bg = zColor(z)
                      const on = drill?.semana === w && drill.sector === s
                      return (
                        <td key={w} onClick={() => setDrill({ semana: w, sector: s })}
                          onMouseEnter={() => setHover({ s, i })} onMouseLeave={() => setHover(null)}
                          style={{ background: bg, height: 18, padding: 0, cursor: 'pointer',
                            outline: on ? '2px solid #191919' : hover?.s === s && hover.i === i ? '1px solid #191919' : undefined,
                            opacity: w === res.parcial ? 0.6 : 1 }} />
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="muted" style={{ fontSize: '0.82rem', marginTop: 4, minHeight: '1.2em' }}>
              {hover && (() => {
                const { s, i } = hover
                const w = res.vista.semanas[i], v = res.vista
                return <><b>{s}</b> · semana del {w}{w === res.parcial ? ' (en curso)' : ''}: {v.share[s][i] === null ? '—' : `${nf(v.share[s][i] as number, 2)}%`} del monto
                  (normal {v.normal[s][i] === null ? '—' : `${nf(v.normal[s][i] as number, 1)}%`}) · z {sg(v.z[s][i], 2, '')}
                  {' '}· exceso esa semana {sg(v.exceso[s][i])} (mercado {sg(v.mercado[i])})</>
              })()}
            </div>
          </div>

          {drill && top && (
            <div className="job-inline" style={{ margin: '1rem 0' }}>
              <div style={{ display: 'flex', gap: '1rem', alignItems: 'center', flexWrap: 'wrap' }}>
                <strong>{drill.sector ?? 'Todo el mercado'} · semana del {drill.semana}</strong>
                <span className="muted">
                  {money(top.total_sector, cur$)}{drill.sector && <> = {nf(top.total ? top.total_sector / top.total * 100 : 0, 1)}% del mercado</>}
                  {' '}· {top.n_codes} acciones
                </span>
                {drill.sector && <button onClick={() => setDrill({ semana: drill.semana, sector: null })}>Todo el mercado</button>}
                <button onClick={() => setDrill(null)}>Cerrar</button>
              </div>
              <table style={{ marginTop: 6, fontSize: '0.85rem' }}>
                <thead>
                  <tr><th>#</th><th>Código</th><th>Nombre</th>{!drill.sector && <th>Sector</th>}{subs.length > 1 && <th>Mercado</th>}
                    <th className="num">Monto</th><th className="num">% del {drill.sector ? 'sector' : 'mercado'}</th>
                    {drill.sector && <th className="num">% del mercado</th>}<th className="num">Días</th>
                    <th className="num" title="Retorno de la acción en la semana (con dividendos)">Retorno sem.</th>
                    <th className="num" title="Días con más de 100 veces el monto normal de la acción">Días atípicos</th></tr>
                </thead>
                <tbody>
                  {top.rows.map((r, i) => (
                    <tr key={r.code}>
                      <td>{i + 1}</td><td className="nowrap"><code>{r.code}</code></td><td>{r.nombre}</td>
                      {!drill.sector && <td className="nowrap">{r.sector}</td>}{subs.length > 1 && <td>{r.bolsa}</td>}
                      <td className="num nowrap">{money(r.monto, cur$)}</td>
                      <td className="num">{r.share_sector !== null ? `${nf(r.share_sector, 1)}%` : '—'}</td>
                      {drill.sector && <td className="num">{r.share_total !== null ? `${nf(r.share_total, 2)}%` : '—'}</td>}
                      <td className="num">{r.dias}</td>
                      <td className="num">{sg(r.ret)}</td>
                      <td className="num" title={r.n_atipicos ? `con ellos: ${money(r.monto_total, cur$)}` : undefined}>
                        {r.n_atipicos ? <span style={{ color: '#c92a2a' }}>{r.n_atipicos}{limpio ? ' (fuera)' : ''}</span> : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <h3>¿Se sostiene? Persistencia y retorno, por sector</h3>
          <div style={{ display: 'flex', gap: '1rem', alignItems: 'center', marginBottom: '0.4rem', flexWrap: 'wrap', fontSize: '0.9rem' }}>
            <label><input type="radio" checked={dirTab === 'alto'} onChange={() => setDirTab('alto')} /> Semanas altas (z &gt; {nf(u, 1)})</label>
            <label><input type="radio" checked={dirTab === 'bajo'} onChange={() => setDirTab('bajo')} /> Semanas bajas (z &lt; −{nf(u, 1)})</label>
            <span className="muted">
              Estimación: {res.desde} a {res.corte} ({res.n_semanas.est} semanas) · Prueba: desde {res.corte} ({res.n_semanas.prueba} semanas)
            </span>
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table style={{ fontSize: '0.85rem' }}>
              <thead>
                <tr>
                  <th rowSpan={2}>Sector</th>
                  <th colSpan={3} style={{ textAlign: 'center' }}>Estimación</th>
                  <th colSpan={3} style={{ textAlign: 'center' }}>Prueba (fuera de muestra)</th>
                </tr>
                <tr>
                  <th title="Probabilidad de seguir en el mismo estado la semana siguiente, vs la de estar en ese estado una semana cualquiera">P(sigue) vs sin señal</th>
                  <th title={`Probabilidad de que la semana siguiente siga ${dirTab === 'alto' ? 'sobre' : 'bajo'} lo normal (z ${dirTab === 'alto' ? '> 0' : '< 0'}), aunque sea menos`}>P(sigue {dirTab === 'alto' ? 'sobre' : 'bajo'} lo normal)</th>
                  <th>Exceso sem. sig.</th>
                  <th>P(sigue) vs sin señal</th>
                  <th>P(sigue {dirTab === 'alto' ? 'sobre' : 'bajo'} lo normal)</th>
                  <th>Exceso sem. sig.</th>
                </tr>
              </thead>
              <tbody>
                {res.persistencia.map((p) => {
                  const e = p[dirTab].est, t = p[dirTab].prueba
                  const all = p.sector === 'Todos los sectores'
                  return (
                    <tr key={p.sector} style={all ? { borderTop: '2px solid #999', fontWeight: 600 } : undefined}>
                      <td className="nowrap">{p.sector}</td>
                      <td className="nowrap"><Prob s={e} base /></td>
                      <td className="num">{pct(e.p_lado)}</td>
                      <td className="nowrap"><Ret s={e} /></td>
                      <td className="nowrap"><Prob s={t} base /></td>
                      <td className="num">{pct(t.p_lado)}</td>
                      <td className="nowrap"><Ret s={t} /></td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          <h3>Todos los sectores juntos: según la intensidad y las semanas seguidas</h3>
          <div style={{ marginBottom: '0.4rem', fontSize: '0.9rem' }}>
            <label><input type="radio" checked={periodo === 'est'} onChange={() => setPeriodo('est')} /> Estimación</label>{' '}
            <label><input type="radio" checked={periodo === 'prueba'} onChange={() => setPeriodo('prueba')} /> Prueba</label>
          </div>
          <div style={{ display: 'flex', gap: '2rem', flexWrap: 'wrap', alignItems: 'flex-start' }}>
            <table style={{ fontSize: '0.85rem' }}>
              <thead>
                <tr><th>z esta semana</th><th className="num">Casos</th><th className="num">P(alto sig.)</th><th className="num">P(bajo sig.)</th>
                  <th className="num" title="z promedio de la semana siguiente">z sig.</th><th>Exceso sem. sig.</th></tr>
              </thead>
              <tbody>
                {res.buckets[periodo].map((b) => (
                  <tr key={b.bucket}>
                    <td className="nowrap">{b.bucket}</td><td className="num">{b.n}</td>
                    <td className="num">{pct(b.p_alto)}</td><td className="num">{pct(b.p_bajo)}</td>
                    <td className="num">{sg(b.z_sig, 2, '')}</td><td className="nowrap"><Ret s={b} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <table style={{ fontSize: '0.85rem' }}>
              <thead>
                <tr><th>Estado</th><th className="num">Semanas seguidas</th><th>P(sigue)</th><th>Exceso sem. sig.</th></tr>
              </thead>
              <tbody>
                {res.rachas[periodo].map((r) => (
                  <tr key={`${r.dir}${r.racha}`}>
                    <td>{DIR_ES[r.dir]}</td><td className="num">{r.racha === 4 ? '4 o más' : r.racha}</td>
                    <td className="nowrap"><Prob s={{ ...r, k: Math.round((r.p ?? 0) * r.n), p_lado: null, base: null, ret_base: null }} /></td>
                    <td className="nowrap"><Ret s={r} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h3>Exportar CSV</h3>
          <p>
            <a href={semanalExportUrl(ex, q)}>panel semana × sector</a>
            <span className="muted"> (participación, normal, z, retorno del sector, del mercado y en exceso; con los filtros de arriba)</span>
          </p>
        </>
      )}
      {ready && sel !== null && sel.length === 0 && <p className="muted">Marque al menos un mercado.</p>}
    </div>
  )
}
