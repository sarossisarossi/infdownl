import { useCallback, useEffect, useState } from 'react'
import { api, type IntradayInterval, type IntradayPlan, type IntradayStatus, type Job } from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'

// Intradía › Descarga: velas de EODHD (EE. UU.) a Parquet en un disco aparte. Cada consulta cuesta 5 llamadas y trae
// una ventana fija (1m: 120 días, 5m: 600, 1h: 7.200): se pide la más larga y no se repite lo ya bajado.

const nf = (n: number) => n.toLocaleString('es-CL')
const fmtTs = (s: string | null | undefined) => (s ? new Date(s).toLocaleString('es-CL', { dateStyle: 'short', timeStyle: 'short' }) : '')
const PRESETS: Record<string, { label: string; interval: IntradayInterval; min: number; max: number | null; help: string }> = {
  liquidas: { label: 'Líquidas, 1 min (más de US$ 1 M/día)', interval: '1m', min: 1e6, max: null, help: 'Acciones y ETF de EE. UU. con más de US$ 1 millón diario transado.' },
  poco: { label: 'Poco transadas, 5 min (menos de US$ 1 M/día)', interval: '5m', min: 0, max: 1e6, help: 'Lo que se transa menos: velas de 5 minutos, desde octubre de 2020 (cuesta mucho menos).' },
  todas_1h: { label: 'Todas, 1 hora', interval: '1h', min: 0, max: null, help: 'Velas de 1 hora desde octubre de 2020 para todo el universo.' },
  custom: { label: 'Elegir tickers…', interval: '1m', min: 0, max: null, help: 'Escribe los tickers (separados por coma) y el intervalo.' },
}

export function IntradayDownloadPage() {
  const [st, setSt] = useState<IntradayStatus | null>(null)
  const [preset, setPreset] = useState('liquidas')
  const [interval, setIv] = useState<IntradayInterval>('1m')
  const today = new Date()
  const [start, setStart] = useState(`${today.getFullYear() - 5}-${String(today.getMonth() + 1).padStart(2, '0')}-01`)
  const [end, setEnd] = useState(today.toISOString().slice(0, 10))
  const [codes, setCodes] = useState('')
  const [limit, setLimit] = useState('')
  const [minM, setMinM] = useState(String(PRESETS.liquidas.min / 1e6)) // liquidez mínima, US$ millones/día
  const [maxM, setMaxM] = useState('')
  const [cap, setCap] = useState<string | null>(null) // null = el de la configuración
  const [plan, setPlan] = useState<IntradayPlan | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const running = job?.status === 'pending' || job?.status === 'running'

  const body = useCallback(() => {
    const pr = PRESETS[preset]
    const list = codes.split(/[,\s]+/).map((c) => c.trim().toUpperCase()).filter(Boolean)
    return {
      interval: preset === 'custom' ? interval : pr.interval, start: start || null, end: end || null,
      min_liq: (Number(minM) || 0) * 1e6, max_liq: maxM === '' ? null : Number(maxM) * 1e6, codes: preset === 'custom' && list.length ? list : null,
      limit_tickers: limit ? Number(limit) : null, daily_cap: cap === null || cap === '' ? null : Number(cap),
    }
  }, [preset, interval, start, end, codes, limit, cap, minM, maxM])

  const loadStatus = useCallback(() => { api.intradayStatus().then(setSt).catch((e) => setError((e as Error).message)) }, [])
  useEffect(() => { loadStatus(); api.intradayCurrentJob().then((r) => setJobId(r.job_id)).catch(() => {}) }, [loadStatus])
  useEffect(() => {
    if (!jobId) return
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    const poll = () => api.getJob(jobId).then((j) => {
      if (stop) return
      setJob(j)
      if (j.status === 'pending' || j.status === 'running') timer = setTimeout(poll, 2000)
      else loadStatus()
    }).catch(() => { if (!stop) timer = setTimeout(poll, 4000) })
    poll()
    return () => { stop = true; clearTimeout(timer) }
  }, [jobId, loadStatus])
  useEffect(() => { setPlan(null) }, [preset, interval, start, end, codes, limit, cap, minM, maxM])
  useEffect(() => {
    if (!running) return
    const t = setInterval(loadStatus, 15000)
    return () => clearInterval(t)
  }, [running, loadStatus])

  const calc = () => {
    setBusy(true); setError(null); setMsg(null)
    api.intradayPlan(body()).then(setPlan).catch((e) => setError((e as Error).message)).finally(() => setBusy(false))
  }
  const go = () => {
    if (!plan) return
    const quota = st?.quota?.remaining
    if (!window.confirm(
      `Descargar ${nf(plan.windows)} ventanas de ${plan.tickers} tickers = ${nf(plan.calls)} llamadas a EODHD (unos ` +
      `${plan.days_of_quota ?? '?'} días de cuota) y ~${plan.est_gb} GB en ${st?.dir}.` +
      (quota !== undefined ? ` Quedan ${nf(quota)} hoy.` : '') +
      '\n\nDeja 10.000 libres cada día y, si se acaba la cuota, espera la renovación (medianoche GMT) y sigue solo. Se puede detener.' +
      '\n\n¿Seguir?')) return
    api.intradayDownload(body())
      .then((r) => { setJobId(r.job_id); setJob(null); setMsg(`Descarga en cola: ${nf(r.windows)} ventanas, ${nf(r.tickers)} tickers (${nf(r.calls)} llamadas)`) })
      .catch((e) => setError((e as Error).message))
  }
  const pct = job && job.progress_total > 0 ? (100 * job.progress_current) / job.progress_total : 0
  const logTail = job?.log ? job.log.trimEnd().split('\n').slice(-8).join('\n') : ''
  const pr = PRESETS[preset]

  return (
    <div>
      <h2>Intradía › Descarga</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Velas de EODHD de EE. UU. guardadas en <b>{st?.dir ?? '…'}</b> (disco aparte; {st ? `${st.disk_free_gb} GB libres de ${st.disk_total_gb}` : ''}).
        Cada consulta cuesta <b>{st?.cost ?? 5} llamadas</b>, traiga datos o no, y es de un solo ticker: por eso se pide siempre la ventana más larga
        (1 min: 120 días · 5 min: 600 · 1 h: 7.200) y no se repite lo ya bajado. Las velas de 5 min y 1 h también se arman desde las de 1 min sin gastar.
      </p>
      {error && <p className="error-text">{error}</p>}
      {msg && <p className="ok-text">{msg}</p>}
      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label>Qué bajar{' '}
          <select value={preset} onChange={(e) => { const k = e.target.value; setPreset(k); setMinM(String(PRESETS[k].min / 1e6)); setMaxM(PRESETS[k].max === null ? '' : String(PRESETS[k].max! / 1e6)) }}>
            {Object.entries(PRESETS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        </label>
        {preset === 'custom' && (
          <>
            <label>Intervalo <select value={interval} onChange={(e) => setIv(e.target.value as IntradayInterval)}>
              <option value="1m">1 min</option><option value="5m">5 min</option><option value="1h">1 hora</option></select></label>
            <label>Tickers <input value={codes} onChange={(e) => setCodes(e.target.value)} placeholder="AAPL, MSFT, SPY" style={{ width: '16rem' }} /></label>
          </>
        )}
        {preset !== 'custom' && (
          <>
            <label title="Liquidez = precio × volumen diario promedio de los últimos ~60 días">Transado mín. (US$ M/día){' '}
              <input type="number" min={0} step={1} value={minM} onChange={(e) => setMinM(e.target.value)} style={{ width: '5rem' }} /></label>
            <label>máx.{' '}
              <input type="number" min={0} step={1} value={maxM} placeholder="sin tope" onChange={(e) => setMaxM(e.target.value)} style={{ width: '5rem' }} /></label>
          </>
        )}
        <label>Desde <input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <label>Hasta <input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
        <label title="Solo los N tickers más transados que falten (para pruebas o por etapas)">Tope de tickers{' '}
          <input type="number" min={1} value={limit} onChange={(e) => setLimit(e.target.value)} style={{ width: '5rem' }} /></label>
        <label title="Máximo de llamadas intradía por día GMT (se cuenta lo ya gastado hoy). 0 = sin tope. Por omisión se usa INTRADAY_DAILY_CAP.">Tope de llamadas por día{' '}
          <input type="number" min={0} step={1000} value={cap ?? st?.daily_cap ?? ''} onChange={(e) => setCap(e.target.value)} style={{ width: '6rem' }} /></label>
        <button disabled={busy} onClick={calc}>{busy ? 'Calculando…' : '1. Calcular costo'}</button>
        <button disabled={!plan || running || plan.windows === 0} onClick={go}>2. Descargar</button>
      </div>
      <p className="muted" style={{ margin: '0 0 0.5rem' }}>{pr.help} Antes de que exista el ticker (según sus precios diarios) o del inicio del intervalo no se pide.</p>

      {plan && (
        <p>
          <b>{nf(plan.tickers)}</b> tickers · <b>{nf(plan.windows)}</b> ventanas por pedir · <b>{nf(plan.calls)}</b> llamadas
          ({plan.days_of_quota ?? '?'} días con tope de {nf(plan.daily_cap ?? 0)} por día, dejando 10.000 libres) · ~<b>{plan.est_gb} GB</b> · último día cerrado {plan.last_closed}
          {plan.skipped_windows > 0 && <> · <b>no se repiten {nf(plan.skipped_windows)} ventanas ya bajadas</b> (ahorra {nf(plan.saved_calls)} llamadas)</>}
          {plan.windows === 0 && ' · nada por pedir: todo ese rango ya está descargado'}
        </p>
      )}

      {job && (
        <div className="job-inline" style={{ marginBottom: '1rem' }}>
          <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center', flexWrap: 'wrap' }}>
            {running && <span className="spinner" title="Descarga en curso" />}
            <strong>Descarga intradía {String(job.params?.interval ?? '')}</strong> <StatusBadge status={job.status} />
            {job.progress_total > 0 && <span className="muted">{nf(job.progress_current)} / {nf(job.progress_total)} ({pct.toFixed(1)} %)</span>}
            <span className="muted">inicio {fmtTs(job.started_at ?? job.created_at)}{job.finished_at ? ` · fin ${fmtTs(job.finished_at)}` : ''}</span>
            {running && <button onClick={() => api.intradayCancel(job.id).catch((e) => setError((e as Error).message))}>Detener</button>}
          </div>
          {job.progress_total > 0 && (
            <div style={{ height: 6, background: 'var(--border)', marginTop: 6 }}>
              <div style={{ width: `${pct}%`, height: '100%', background: 'currentColor', opacity: 0.6 }} />
            </div>
          )}
          {logTail && <pre className="log">{logTail}</pre>}
        </div>
      )}

      <h3>Lo descargado</h3>
      {st && st.windows.length === 0 && <p className="muted">Todavía nada.</p>}
      {st && st.windows.length > 0 && (
        <table>
          <thead><tr><th>Intervalo</th><th>Estado</th><th>Ventanas</th><th>Tickers</th><th>Velas</th><th>Llamadas</th><th>Última</th></tr></thead>
          <tbody>
            {st.windows.map((w) => (
              <tr key={`${w.interval}${w.status}`}>
                <td>{w.interval}</td><td>{w.status === 'done' ? 'con datos' : w.status === 'empty' ? 'vacías' : 'con error'}</td>
                <td>{nf(w.windows)}</td><td>{nf(w.tickers)}</td><td>{nf(w.rows)}</td><td>{nf(w.calls)}</td><td className="nowrap">{fmtTs(w.last)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {st?.quota && st.quota.remaining !== undefined && (
        <p className="muted">Cuota EODHD de hoy: quedan {nf(st.quota.remaining)} de {nf(st.quota.daily_limit ?? 0)} llamadas.{st.used_today !== undefined && <> Intradía gastado hoy: {nf(st.used_today)} (tope {st.daily_cap ? nf(st.daily_cap) : 'sin tope'}).</>}</p>
      )}
    </div>
  )
}
