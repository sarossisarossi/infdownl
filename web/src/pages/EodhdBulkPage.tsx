import { useCallback, useEffect, useState } from 'react'
import {
  api,
  type EodhdBulkBody,
  type EodhdBulkKind,
  type EodhdBulkPlan,
  type EodhdBulkStatus,
  type EodhdExchange,
  type EodhdQuota,
  type EodhdSplit,
  type Job,
} from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'

const PAGE = 200
const pad = (n: number) => String(n).padStart(2, '0')
const fmtTs = (s: string | null | undefined) => {
  if (!s) return '—'
  const d = new Date(s)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}
const nf = (n: number) => n.toLocaleString('es-CL')
const KIND_LABEL: Record<EodhdBulkKind, string> = { eod: 'precios', dividends: 'dividendos', splits: 'splits' }
const KINDS: EodhdBulkKind[] = ['eod', 'dividends', 'splits']

// último día hábil (lunes a viernes) antes de hoy, como valor inicial
const lastWeekday = () => {
  const d = new Date()
  do d.setDate(d.getDate() - 1)
  while (d.getDay() === 0 || d.getDay() === 6)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

export function EodhdBulkPage() {
  const [exchanges, setExchanges] = useState<EodhdExchange[]>([])
  const [ex, setEx] = useState('US')
  const [mode, setMode] = useState<'day' | 'range'>('day')
  const [start, setStart] = useState(lastWeekday())
  const [end, setEnd] = useState(lastWeekday())
  const [kinds, setKinds] = useState<EodhdBulkKind[]>(KINDS)
  const [skipDone, setSkipDone] = useState(true)
  const [useCal, setUseCal] = useState(true)
  const [plan, setPlan] = useState<EodhdBulkPlan | null>(null)
  const [planErr, setPlanErr] = useState<string | null>(null)
  const [quota, setQuota] = useState<EodhdQuota | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  // estado
  const [stKind, setStKind] = useState('')
  const [onlyErr, setOnlyErr] = useState(false)
  const [stOffset, setStOffset] = useState(0)
  const [st, setSt] = useState<Awaited<ReturnType<typeof api.eodhdBulkStatus>> | null>(null)
  // splits
  const [spQ, setSpQ] = useState('')
  const [splits, setSplits] = useState<{ total: number; rows: EodhdSplit[] } | null>(null)

  useEffect(() => {
    api.eodhdExchanges().then((all) => setExchanges(all.filter((e) => !e.removed_at))).catch((e) => setError((e as Error).message))
    api.eodhdBulkCurrentJob().then((r) => setJobId(r.job_id)).catch(() => {})
  }, [])
  const loadQuota = useCallback((quiet = false) => {
    api.eodhdQuota(quiet).then(setQuota).catch(() => setQuota(null))
  }, [])
  useEffect(() => loadQuota(), [loadQuota])

  const running = job?.status === 'pending' || job?.status === 'running'

  useEffect(() => {
    if (!jobId) return
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    const poll = () =>
      api.getJob(jobId)
        .then((j) => {
          if (stop) return
          setJob(j)
          if (j.status === 'pending' || j.status === 'running') timer = setTimeout(poll, 2000)
        })
        .catch(() => { if (!stop) timer = setTimeout(poll, 4000) })
    poll()
    return () => { stop = true; clearTimeout(timer) }
  }, [jobId])

  const body = (): EodhdBulkBody => ({
    exchange_code: ex, start, end: mode === 'range' ? end : null, kinds, skip_downloaded: skipDone, use_calendar: useCal,
  })

  // costo estimado (no llama a EODHD)
  useEffect(() => {
    if (!ex || !start || (mode === 'range' && !end) || !kinds.length) { setPlan(null); return }
    const t = setTimeout(() => {
      api.eodhdBulkPlan(body(), true)
        .then((p) => { setPlan(p); setPlanErr(null) })
        .catch((e) => { setPlan(null); setPlanErr((e as Error).message) })
    }, 250)
    return () => clearTimeout(t)
  }, [ex, start, end, mode, kinds, skipDone, useCal, job?.status]) // eslint-disable-line react-hooks/exhaustive-deps

  const loadStatus = useCallback((quiet = false) => {
    if (!ex) return
    api.eodhdBulkStatus({ exchange: ex, kind: stKind, only_errors: onlyErr, limit: PAGE, offset: stOffset }, quiet)
      .then(setSt).catch((e) => setError((e as Error).message))
  }, [ex, stKind, onlyErr, stOffset])
  useEffect(() => {
    const t = setTimeout(loadStatus, 250)
    return () => clearTimeout(t)
  }, [loadStatus])
  const loadSplits = useCallback(() => {
    if (!ex) return
    api.eodhdSplits({ exchange: ex, q: spQ.trim(), limit: PAGE }).then(setSplits).catch((e) => setError((e as Error).message))
  }, [ex, spQ])
  useEffect(() => {
    const t = setTimeout(loadSplits, 250)
    return () => clearTimeout(t)
  }, [loadSplits])
  useEffect(() => {
    if (!job) return
    if (running) {
      const t = setInterval(() => { loadStatus(true); loadQuota(true) }, 10000)
      return () => clearInterval(t)
    }
    loadStatus(); loadSplits(); loadQuota(true)
  }, [job?.status, running]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggleKind = (k: EodhdBulkKind) =>
    setKinds((prev) => (prev.includes(k) ? prev.filter((x) => x !== k) : KINDS.filter((x) => x === k || prev.includes(x))))

  const overQuota = !!(plan && quota && plan.n_calls > quota.remaining)
  const startDownload = () => {
    if (!plan) return
    const txt = `${plan.n_requests} consultas = ${nf(plan.n_calls)} llamadas de la cuota diaria` +
      (quota ? ` (quedan ${nf(quota.remaining)} hoy)` : '') +
      (overQuota ? '.\n\nNO ALCANZA la cuota de hoy: se detendrá al agotarse; lo bajado queda guardado y mañana se retoma con "saltar los ya descargados".' : '') +
      '\n\n¿Seguir?'
    if (!window.confirm(txt)) return
    setError(null); setMsg(null)
    api.eodhdBulkDownload(body())
      .then((r) => { setJobId(r.job_id); setJob(null); setMsg(`${r.n_requests} consultas en cola`) })
      .catch((e) => setError((e as Error).message))
  }
  const cancel = () => {
    if (!jobId || !window.confirm('¿Detener la descarga? Lo ya bajado queda guardado.')) return
    api.eodhdBulkCancel(jobId).catch((e) => setError((e as Error).message))
  }

  const pct = job && job.progress_total > 0 ? (100 * job.progress_current) / job.progress_total : 0
  const logTail = job?.log ? job.log.trimEnd().split('\n').slice(-12).join('\n') : ''

  return (
    <div>
      <h2>EODHD — descarga bulk por día</h2>
      <p className="muted">
        Una consulta (<code>/api/eod-bulk-last-day/BOLSA?date=…</code>) trae <b>todos los tickers</b> de la bolsa para un día.
        Los precios se suman a <code>eodhd.eod_price</code> y los dividendos a <code>eodhd.dividend</code> (las mismas tablas de
        la descarga por ticker); los splits van a <code>eodhd.split</code>. <b>Cada consulta cobra 100 llamadas</b> de la cuota
        diaria, haya datos o no: por eso solo se piden los días con sesión según el calendario de la bolsa. Si un dividendo ya
        estaba (bajado por ticker), se conserva su valor ajustado y se completan las fechas que falten.
      </p>
      {error && <p className="error-text">{error}</p>}
      {msg && <p>{msg}</p>}

      <div className="job-inline" style={{ marginBottom: '1rem' }}>
        <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'center' }}>
          <label>Bolsa{' '}
            <select value={ex} onChange={(e) => { setEx(e.target.value); setStOffset(0) }}>
              {exchanges.length === 0 && <option value="US">US</option>}
              {exchanges.map((e) => <option key={e.code} value={e.code}>{e.code} — {e.name}</option>)}
            </select>
          </label>
          <label><input type="radio" checked={mode === 'day'} onChange={() => setMode('day')} /> Un día</label>
          <label><input type="radio" checked={mode === 'range'} onChange={() => setMode('range')} /> Desde – hasta</label>
          <label>{mode === 'range' ? 'Desde' : 'Día'} <input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
          {mode === 'range' && <label>Hasta <input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>}
        </div>
        <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'center', marginTop: '0.5rem' }}>
          <span>Tipos:</span>
          {KINDS.map((k) => (
            <label key={k}><input type="checkbox" checked={kinds.includes(k)} onChange={() => toggleKind(k)} /> {KIND_LABEL[k]}</label>
          ))}
          <label><input type="checkbox" checked={skipDone} onChange={(e) => setSkipDone(e.target.checked)} /> saltar días ya descargados</label>
          <label title="Sin calendario se piden todos los lunes a viernes, incluidos feriados (cada uno cobra 100 llamadas)">
            <input type="checkbox" checked={useCal} onChange={(e) => setUseCal(e.target.checked)} /> usar calendario de feriados
          </label>
        </div>
        <div style={{ marginTop: '0.75rem' }}>
          {planErr && <span className="error-text">{planErr}</span>}
          {plan && (
            <p style={{ margin: 0 }}>
              <b>{nf(plan.n_days)}</b> días con sesión
              {plan.first_day && plan.n_days > 1 ? ` (${plan.first_day} a ${plan.last_day})` : plan.first_day ? ` (${plan.first_day})` : ''}
              {' '}× {plan.kinds.length} tipos{plan.n_skipped ? `, ${nf(plan.n_skipped)} ya descargados se saltan` : ''} ={' '}
              <b>{nf(plan.n_requests)}</b> consultas = <b className={overQuota ? 'error-text' : undefined}>{nf(plan.n_calls)}</b> llamadas
              {plan.n_requests > 0 && <> · ~{plan.minutes < 1 ? '<1' : nf(Math.ceil(plan.minutes))} min</>}
              <br />
              <span className="muted">Calendario: {plan.calendar}</span>
            </p>
          )}
          {quota && (
            <p className="muted" style={{ margin: '0.25rem 0' }}>
              Cuota EODHD hoy ({quota.date}): {nf(quota.used)} usadas de {nf(quota.daily_limit)}
              {quota.extra_limit ? ` + ${nf(quota.extra_limit)} extra` : ''}; quedan <b>{nf(quota.remaining)}</b>{' '}
              (≈ {nf(Math.floor(quota.remaining / 100))} consultas bulk).{' '}
              {quota.renewed && <>Renovada a medianoche GMT (EODHD aún muestra el contador del {quota.counter_date} hasta el primer pedido). </>}
              Próxima renovación: {new Date(quota.next_reset).toLocaleString('es-CL', { dateStyle: 'short', timeStyle: 'short' })}.{' '}
              <a href="#" onClick={(e) => { e.preventDefault(); loadQuota() }}>actualizar</a>
              {overQuota && <span className="error-text"> No alcanza para todo: se detendrá al agotarse.</span>}
            </p>
          )}
          <button disabled={!plan || !plan.n_requests || running} onClick={startDownload} style={{ marginTop: '0.5rem' }}>
            Descargar ({plan ? nf(plan.n_requests) : 0} consultas)
          </button>
        </div>
      </div>

      {job && (
        <div className="job-inline" style={{ marginBottom: '1rem' }}>
          <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center', flexWrap: 'wrap' }}>
            {running && <span className="spinner" title="Descarga en curso" />}
            <strong>Descarga bulk {String(job.params?.exchange_code ?? '')} {String(job.params?.start ?? '')}
              {job.params?.end !== job.params?.start ? ` a ${String(job.params?.end ?? '')}` : ''}</strong>
            <StatusBadge status={job.status} />
            {job.progress_total > 0 && (
              <span className="muted">{nf(job.progress_current)} / {nf(job.progress_total)} consultas ({pct.toFixed(1)} %)</span>
            )}
            <span className="muted">inicio {fmtTs(job.started_at ?? job.created_at)}{job.finished_at ? ` · fin ${fmtTs(job.finished_at)}` : ''}</span>
            {running && <button onClick={cancel}>Detener</button>}
          </div>
          {job.progress_total > 0 && (
            <div style={{ height: 6, background: 'var(--border)', marginTop: 6 }}>
              <div style={{ width: `${pct}%`, height: '100%', background: 'currentColor', opacity: 0.6 }} />
            </div>
          )}
          {logTail && <pre className="log">{logTail}</pre>}
        </div>
      )}

      <h3>Días descargados de {ex}</h3>
      {st && st.summary.length > 0 && (
        <p className="muted" style={{ marginTop: 0 }}>
          {st.summary.map((s) => `${KIND_LABEL[s.kind]}: ${nf(s.n_days)} días (${s.first} a ${s.last})`).join(' · ')}
        </p>
      )}
      <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
        <select value={stKind} onChange={(e) => { setStKind(e.target.value); setStOffset(0) }}>
          <option value="">Todos los tipos</option>
          {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
        </select>
        <label><input type="checkbox" checked={onlyErr} onChange={(e) => { setOnlyErr(e.target.checked); setStOffset(0) }} /> solo con error</label>
        <button onClick={() => loadStatus()}>Refrescar</button>
      </div>
      {st && st.rows.length > 0 && (
        <div className="scroll-box" style={{ maxHeight: '22rem' }}>
          <table>
            <thead>
              <tr>
                <th>Día</th><th>Tipo</th><th style={{ textAlign: 'right' }}>Filas</th><th style={{ textAlign: 'right' }}>Nuevas</th>
                <th>Descargado</th><th>Error</th>
              </tr>
            </thead>
            <tbody>
              {st.rows.map((r) => (
                <tr key={`${r.date}-${r.kind}`}>
                  <td className="nowrap">{r.date}</td><td>{KIND_LABEL[r.kind]}</td>
                  <td style={{ textAlign: 'right' }}>{nf(r.n_rows)}</td><td style={{ textAlign: 'right' }}>{nf(r.n_new)}</td>
                  <td className="nowrap">{fmtTs(r.ok_at)}</td><td className="error-text">{r.error}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {st && st.total > PAGE && (
        <p>
          <button disabled={stOffset === 0} onClick={() => setStOffset(Math.max(0, stOffset - PAGE))}>← Anterior</button>{' '}
          {stOffset + 1}–{Math.min(stOffset + PAGE, st.total)} de {nf(st.total)}{' '}
          <button disabled={stOffset + PAGE >= st.total} onClick={() => setStOffset(stOffset + PAGE)}>Siguiente →</button>
        </p>
      )}
      {st && st.total === 0 && <p className="muted">Nada descargado por bulk todavía{stKind || onlyErr ? ' con ese filtro' : ''}.</p>}

      <h3>Splits de {ex} ({splits ? nf(splits.total) : '…'})</h3>
      <input placeholder="Filtrar por código" value={spQ} onChange={(e) => setSpQ(e.target.value)} style={{ marginBottom: '0.5rem' }} />
      {splits && splits.rows.length > 0 && (
        <div className="scroll-box" style={{ maxHeight: '22rem' }}>
          <table>
            <thead>
              <tr><th>Fecha</th><th>Código</th><th>Split (EODHD)</th><th>Efecto</th><th>Visto por 1ª vez</th></tr>
            </thead>
            <tbody>
              {splits.rows.map((s) => (
                <tr key={`${s.code}-${s.date}`}>
                  <td className="nowrap">{s.date}</td><td><b>{s.code}</b></td><td className="nowrap"><code>{s.split}</code></td>
                  <td className="nowrap">
                    {s.ratio_new && s.ratio_old
                      ? `${nf(s.ratio_new)} nueva${s.ratio_new === 1 ? '' : 's'} por ${nf(s.ratio_old)} antigua${s.ratio_old === 1 ? '' : 's'}${s.ratio_new < s.ratio_old ? ' (contrasplit)' : ''}`
                      : '—'}
                  </td>
                  <td className="nowrap">{fmtTs(s.first_seen_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
