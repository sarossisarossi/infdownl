import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, type FundNews, type FundUpdateRow, type FundUpdates, type Job } from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'
import { CompanyCard, fmtTs, nf } from './EodhdFundPage'

// EODHD › Estados nuevos: quién reportó estados financieros en los últimos días y si su ficha ya trae el trimestre.
// «Al día» = el resultado y el balance de la ficha ya traen el trimestre (no solo que se bajó después del reporte).

const COST = 10
const BAM: Record<string, string> = { BeforeMarket: 'antes de apertura', AfterMarket: 'después del cierre' }
const HELP: Record<string, string> = {
  por_bajar: 'Reportó después de la última descarga de su ficha.',
  falta: 'La ficha se bajó después del reporte pero aún no trae el trimestre (EODHD tarda en cargarlo). Se reintenta.',
  espera: 'Falta el trimestre, pero el último intento fue hace pocos días.',
  sin_respuesta: 'Ya se intentó varias veces sin éxito (p. ej. reporta cada seis meses o EODHD no lo tiene).',
  sin_datos: 'La ficha no trae estados financieros: reintentar no sirve.',
  sin_ficha: 'Nunca se descargó; la baja la descarga normal.',
  al_dia: 'El resultado y el balance de la ficha ya traen el trimestre.',
}
const ORDER = ['por_bajar', 'falta', 'espera', 'sin_respuesta', 'sin_datos', 'sin_ficha', 'al_dia']

export function EodhdFundUpdatesPage() {
  const [days, setDays] = useState(7)
  const [ex, setEx] = useState('')
  const [sit, setSit] = useState('')
  const [res, setRes] = useState<FundUpdates | null>(null)
  const [news, setNews] = useState<FundNews[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const [quota, setQuota] = useState<number | undefined>()
  const [view, setView] = useState<{ ex: string; code: string } | null>(null)

  const running = job?.status === 'pending' || job?.status === 'running'

  const search = useCallback(() => {
    setBusy(true); setError(null)
    api.fundUpdates(days, ex).then(setRes).catch((e) => setError((e as Error).message)).finally(() => setBusy(false))
    api.fundUpdatesNews(days).then(setNews).catch(() => setNews(null))
    api.fundStatus(true).then((s) => setQuota(s.quota?.remaining)).catch(() => {})
  }, [days, ex])

  useEffect(() => { api.fundCurrentJob().then((r) => setJobId(r.job_id)).catch(() => {}); search() }, []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!jobId) return
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    const poll = () => api.getJob(jobId).then((j) => {
      if (stop) return
      setJob(j)
      if (j.status === 'pending' || j.status === 'running') timer = setTimeout(poll, 2000)
      else search()
    }).catch(() => { if (!stop) timer = setTimeout(poll, 4000) })
    poll()
    return () => { stop = true; clearTimeout(timer) }
  }, [jobId]) // eslint-disable-line react-hooks/exhaustive-deps

  const rows = useMemo(() => (res?.rows ?? []).filter((r) => !sit || r.situation === sit), [res, sit])
  const label = (r: FundUpdateRow) => res?.label[r.situation] ?? r.situation

  const refresh = () => {
    if (!res) return
    const n = res.to_refresh
    const over = quota !== undefined && n * COST > quota - 10000
    if (!window.confirm(
      `Actualizar ${nf(n)} fichas (por bajar + falta el trimestre) = ${nf(n * COST)} llamadas a EODHD.` +
      (quota !== undefined ? ` Quedan ${nf(quota)} hoy.` : '') +
      (over ? '\n\nNo alcanza hoy: deja 10.000 libres, espera la renovación (medianoche GMT) y sigue solo.' : '') +
      '\n\nSe guarda una copia con fecha de cada ficha. ¿Seguir?')) return
    api.fundUpdatesRefresh(days, ex, ['por_bajar', 'falta'])
      .then((r) => { setJobId(r.job_id); setJob(null); setMsg(`Actualización en cola: ${nf(r.n_companies)} fichas (${nf(r.calls)} llamadas)`); setError(null) })
      .catch((e) => setError((e as Error).message))
  }
  const pct = job && job.progress_total > 0 ? (100 * job.progress_current) / job.progress_total : 0
  const logTail = job?.log ? job.log.trimEnd().split('\n').slice(-6).join('\n') : ''
  const summary = job?.status === 'succeeded' ? (job.log.match(/trimestre nuevo:.*/)?.[0] ?? null) : null

  return (
    <div>
      <h2>EODHD › Estados nuevos</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Busca en el calendario de resultados de EODHD quiénes presentaron estados en los últimos días (1 llamada por cada
        7 días) y revisa si la ficha que tenemos <b>ya trae el trimestre</b> (resultado y balance). En Chile, que el
        calendario cubre a medias, se revisan todas las empresas contra el último trimestre vencido
        {res ? ` (${res.expected_sn})` : ''}. <b>Cómo usarla:</b> (1) elige los días y pulsa Buscar; (2) pulsa Actualizar para bajar de nuevo solo las fichas «por bajar» y «falta el trimestre» (10 llamadas cada una, copia con fecha incluida). Las demás se dejan: «espera» vuelve a ofrecerse pasados 3 días, cuando pulses Actualizar otra vez y «al día» no necesita nada. Después de actualizar, lo normal es que varias sigan sin el trimestre: EODHD tarda en cargarlo.
      </p>
      {error && <p className="error-text">{error}</p>}
      {msg && <p className="ok-text">{msg}</p>}
      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label>Últimos <input type="number" min={1} max={92} value={days} style={{ width: '4.5rem' }}
          onChange={(e) => setDays(Math.max(1, Math.min(92, Number(e.target.value) || 1)))} /> días</label>
        <select value={ex} onChange={(e) => setEx(e.target.value)}>
          <option value="">US y SN</option><option value="US">Solo US</option><option value="SN">Solo Chile (SN)</option>
        </select>
        <button disabled={busy} onClick={search}>
          1. {busy ? 'Buscando…' : `Buscar (${Math.floor((days - 1) / 7) + 1} llamada${days > 7 ? 's' : ''})`}
        </button>
        <button disabled={busy || running || !res || res.to_refresh === 0} onClick={refresh}
          title="Baja de nuevo las fichas «por bajar» y «falta el trimestre» de la lista de abajo">
          2. Actualizar{res ? `: ${nf(res.to_refresh)} fichas (${nf(res.calls)} llamadas)` : ''}
        </button>
        {res && res.to_refresh === 0 && <span className="muted">No hay nada que actualizar ahora.</span>}
      </div>

      {job && (
        <div className="job-inline" style={{ marginBottom: '1rem' }}>
          <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center', flexWrap: 'wrap' }}>
            {running && <span className="spinner" title="En curso" />}
            <strong>Fundamentales</strong> <StatusBadge status={job.status} />
            {job.progress_total > 0 && <span className="muted">{nf(job.progress_current)} / {nf(job.progress_total)} ({pct.toFixed(1)} %)</span>}
            <span className="muted">inicio {fmtTs(job.started_at ?? job.created_at)}{job.finished_at ? ` · fin ${fmtTs(job.finished_at)}` : ''}</span>
            {running && <button onClick={() => api.fundCancel(job.id).catch((e) => setError((e as Error).message))}>Detener</button>}
          </div>
          {summary && <p style={{ margin: '0.5rem 0 0' }}><b>Resultado:</b> {summary}. La lista de abajo ya está actualizada.</p>}
          {logTail && <pre className="log">{logTail}</pre>}
        </div>
      )}

      {res && (
        <>
          <p style={{ margin: '0.25rem 0' }}>
            {res.start} a {res.end}: {nf(res.reported)} reportes en el calendario (US y SN). Filtrar por situación:{' '}
            <button className={!sit ? 'active' : undefined} onClick={() => setSit('')}>todas ({nf(res.rows.length)})</button>{' '}
            {ORDER.filter((k) => res.counts[k]).map((k) => (
              <span key={k}>
                <button title={HELP[k]} className={sit === k ? 'active' : undefined} onClick={() => setSit(sit === k ? '' : k)}>
                  {res.label[k]} ({nf(res.counts[k])})
                </button>{' '}
              </span>
            ))}
          </p>
          <p className="muted" style={{ margin: '0.25rem 0' }}>
            Reintentos: cada {res.retry_days} días, hasta {res.max_attempts} intentos por trimestre.
          </p>
          <div className="scroll-box" style={{ maxHeight: '26rem' }}>
            <table>
              <thead>
                <tr>
                  <th>Código</th><th>Bolsa</th><th>Nombre</th><th>Reportó</th><th>Trimestre</th><th>Resultados hasta</th>
                  <th>Balance hasta</th><th>Última descarga</th><th>Situación</th><th>Intentos</th><th>Origen</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={`${r.exchange_code}.${r.code}`} className={view?.ex === r.exchange_code && view.code === r.code ? 'selected' : undefined}>
                    <td className="nowrap"><a href="#" onClick={(e) => { e.preventDefault(); setView({ ex: r.exchange_code, code: r.code }) }}><b>{r.code}</b></a></td>
                    <td>{r.exchange_code}</td>
                    <td>{r.name}</td>
                    <td className="nowrap">{r.report_date ?? ''}{r.before_after_market ? ` · ${BAM[r.before_after_market] ?? r.before_after_market}` : ''}</td>
                    <td className="nowrap">{r.target_period}</td>
                    <td className="nowrap">{r.last_income ?? ''}</td>
                    <td className="nowrap">{r.last_balance ?? ''}</td>
                    <td className="nowrap">{fmtTs(r.ok_at)}</td>
                    <td className="nowrap" title={HELP[r.situation]}>{label(r)}{r.next_try ? ` (desde ${fmtTs(r.next_try)})` : ''}</td>
                    <td>{r.attempts || ''}</td>
                    <td className="nowrap">{r.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {rows.length === 0 && <p className="muted">Nada con esa situación.</p>}
        </>
      )}

      <h3 style={{ marginTop: '1.5rem' }}>Novedades: períodos nuevos recibidos en los últimos {days} días</h3>
      <p className="muted" style={{ marginTop: 0 }}>
        Empresas cuya ficha, al volver a bajarla, trajo períodos que antes no teníamos (sin contar la primera carga).
      </p>
      {news && news.length === 0 && <p className="muted">Todavía ninguna: aparecen después de actualizar fichas.</p>}
      {news && news.length > 0 && (
        <div className="scroll-box" style={{ maxHeight: '16rem' }}>
          <table>
            <thead><tr><th>Código</th><th>Bolsa</th><th>Nombre</th><th>Períodos nuevos</th><th>Último período</th><th>Visto</th><th>Estados</th></tr></thead>
            <tbody>
              {news.map((n) => (
                <tr key={`${n.exchange_code}.${n.code}`}>
                  <td className="nowrap"><a href="#" onClick={(e) => { e.preventDefault(); setView({ ex: n.exchange_code, code: n.code }) }}><b>{n.code}</b></a></td>
                  <td>{n.exchange_code}</td><td>{n.name}</td><td>{n.n_periods}</td><td className="nowrap">{n.last_period}</td>
                  <td className="nowrap">{fmtTs(n.seen_at)}</td><td>{n.statements.join(', ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {view && <CompanyCard ex={view.ex} code={view.code} onClose={() => setView(null)} />}
    </div>
  )
}
