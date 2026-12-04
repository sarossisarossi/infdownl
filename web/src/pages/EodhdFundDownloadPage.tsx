import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  api,
  type EodhdExchange,
  type FundCompany,
  type FundCounts,
  type FundDownloadBody,
  type FundGaps,
  type FundProblem,
  type FundReported,
  type FundScope,
  type FundStatus,
  type Job,
} from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'
import { CompanyCard, STATUS_LABEL, big, fmtTs, nf } from './EodhdFundPage'

// EODHD › Descarga fundamentales: igual que Descarga dividendos (bolsa → compañías → descargar), más el
// avance de toda la carga y las vistas de problemas. 10 llamadas por compañía.

const COST = 10
const PAGE = 200
const LIST_LIMIT = 2000
const SCOPE_LABEL: Record<FundScope, string> = { chile: 'Chile (SN)', listed: 'US vigentes', delisted: 'US deslistadas' }
const PROBLEM_LABEL: Record<FundProblem, string> = {
  error: 'con error',
  no_data: 'sin datos (404)',
  empty: 'ficha sin estados financieros',
  unloaded: 'descargadas sin cargar',
  short: 'grandes con menos de 3 años',
  unbalanced: 'balance descuadrado (>5 %)',
  reused: 'posible símbolo reutilizado',
  gaps: 'trimestres faltantes',
}
const PROBLEM_HELP: Record<FundProblem, string> = {
  error: 'La descarga falló (HTTP 5xx, red, etc.). Se reintenta sola hasta 5 veces.',
  no_data: 'EODHD respondió 404 o vacío. Se reintenta hasta 3 veces, una por día.',
  empty: 'La ficha llegó pero sin balance, resultados ni flujo (típico de deslistadas antiguas y fondos).',
  unloaded: 'El archivo raw está, pero falta cargarlo a las tablas: `scripts/eodhd_fund.py load`.',
  short: 'Capitalización mayor a 1.000 millones de USD (10^12 CLP en Chile) y menos de 3 años de resultados anuales.',
  unbalanced: 'Algún balance donde activos ≠ pasivos + patrimonio por más de 5 % (a veces es el interés minoritario).',
  reused: 'Deslistada más de un año antes de su primer período: los estados pueden ser de otra empresa con el mismo símbolo.',
  gaps: 'Resultados o balance sin algún trimestre de los últimos 3 años (salta uno, o el flujo de caja lo trae y ellos no). '
    + 'No cuenta a las que reportan cada seis meses. Viene así de EODHD: abajo está el texto para reportárselo.',
}
const STMT_SHORT: Record<string, string> = { income_statement: 'resultados', balance_sheet: 'balance' }

export function EodhdFundDownloadPage() {
  const [exchanges, setExchanges] = useState<EodhdExchange[]>([])
  const [ex, setEx] = useState('US')
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [status, setStatus] = useState<FundStatus | null>(null)
  const [counts, setCounts] = useState<FundCounts | null>(null)
  // elegir
  const [q, setQ] = useState('')
  const [listStatus, setListStatus] = useState<'' | 'active' | 'delisted'>('')
  const [list, setList] = useState<Awaited<ReturnType<typeof api.fundSymbols>> | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  const [skipDone, setSkipDone] = useState(true)
  const [cap, setCap] = useState('') // tope de compañías para "Descargar todas" (vacío = todas)
  // job
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  // descargadas
  const [stQ, setStQ] = useState('')
  const [stStatus, setStStatus] = useState('done')
  const [problem, setProblem] = useState<FundProblem | ''>('')
  const [stOffset, setStOffset] = useState(0)
  const [st, setSt] = useState<{ total: number; rows: FundCompany[] } | null>(null)
  const [view, setView] = useState<{ ex: string; code: string } | null>(null)
  const [gaps, setGaps] = useState<FundGaps | null>(null)
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    api.eodhdExchanges().then((all) => setExchanges(all.filter((e) => !e.removed_at && e.n_symbols > 0)))
      .catch((e) => setError((e as Error).message))
    api.fundCurrentJob().then((r) => setJobId(r.job_id)).catch(() => {})
  }, [])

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

  useEffect(() => {
    const t = setTimeout(() => {
      api.fundSymbols({ exchange: ex, q: q.trim(), status: listStatus, limit: LIST_LIMIT })
        .then(setList).catch((e) => setError((e as Error).message))
    }, 250)
    return () => clearTimeout(t)
  }, [ex, q, listStatus])

  const loadAll = useCallback((quiet = false) => {
    api.fundStatus(quiet).then(setStatus).catch((e) => setError((e as Error).message))
    api.fundCounts(ex, quiet).then(setCounts).catch((e) => setError((e as Error).message))
    api.fundCompanies({ exchange: ex, q: stQ.trim(), status: problem ? '' : stStatus, problem, limit: PAGE, offset: stOffset }, quiet)
      .then(setSt).catch((e) => setError((e as Error).message))
  }, [ex, stQ, stStatus, problem, stOffset])
  useEffect(() => {
    setGaps(null); setCopied(false)
    if (problem !== 'gaps') return
    api.fundGaps(ex).then(setGaps).catch((e) => setError((e as Error).message))
  }, [problem, ex])
  const gapOf = useMemo(() => new Map((gaps?.rows ?? []).map((r) => [r.code, r.missing])), [gaps])
  const copyGaps = () => {
    if (!gaps) return
    navigator.clipboard.writeText(gaps.text).then(() => setCopied(true)).catch(() => setError('No se pudo copiar: selecciona el texto y copia a mano.'))
  }

  useEffect(() => {
    const t = setTimeout(loadAll, 250)
    return () => clearTimeout(t)
  }, [loadAll])
  useEffect(() => {
    if (!job) return
    if (running) {
      const t = setInterval(() => loadAll(true), 10000)
      return () => clearInterval(t)
    }
    loadAll(true)
  }, [job?.status, running, loadAll]) // eslint-disable-line react-hooks/exhaustive-deps

  const changeEx = (code: string) => {
    setEx(code); setSelected([]); setQ(''); setStQ(''); setStOffset(0); setView(null); setCounts(null); setProblem('')
  }
  const visible = useMemo(() => new Set((list?.rows ?? []).map((r) => r.code)), [list])
  const onSelect = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const picked = Array.from(e.target.selectedOptions).map((o) => o.value)
    setSelected((prev) => [...prev.filter((c) => !visible.has(c)), ...picked])
  }

  const start = (body: FundDownloadBody, what: string, n: number) => {
    const quota = status?.quota?.remaining
    const over = quota !== undefined && n * COST > quota - 10000
    if ((n > 5 || over) && !window.confirm(
      `${what}: hasta ${nf(n)} compañías = ${nf(n * COST)} llamadas a EODHD.` +
      (quota !== undefined ? ` Quedan ${nf(quota)} hoy.` : '') +
      (over ? '\n\nNo alcanza hoy: deja 10.000 libres, espera la renovación (medianoche GMT) y sigue solo.' : '') +
      '\n\n¿Seguir?')) return
    setError(null); setMsg(null)
    api.fundDownload(body)
      .then((r) => { setJobId(r.job_id); setJob(null); setMsg(`${what}: ${nf(r.n_companies)} compañías en cola (${nf(r.calls)} llamadas)`) })
      .catch((e) => setError((e as Error).message))
  }
  const cancel = () => {
    if (!jobId || !window.confirm('¿Detener la descarga? Termina las fichas en curso; lo ya bajado queda guardado.')) return
    api.fundCancel(jobId).catch((e) => setError((e as Error).message))
  }

  const pct = job && job.progress_total > 0 ? (100 * job.progress_current) / job.progress_total : 0
  const logTail = job?.log ? job.log.trimEnd().split('\n').slice(-10).join('\n') : ''
  const quota = status?.quota

  return (
    <section className="fund">
      <h2>EODHD › Descarga fundamentales</h2>
      <p className="muted">
        Balance, resultados, flujo de caja, acciones, UPA y datos generales. <b>10 llamadas por compañía</b>, traiga datos
        o no. No repite lo ya descargado, deja 10.000 llamadas diarias libres para el resto y, si se acaba la cuota,
        espera la renovación y sigue. Para la carga completa de varios días conviene el servicio Docker (ver
        USER_README); esta pestaña sirve igual y retoma donde quedó.
      </p>
      {error && <p className="error-text">{error}</p>}
      {msg && <p>{msg}</p>}

      {status && (
        <>
          <h3>Avance de toda la carga</h3>
          <div className="scroll-box">
            <table>
              <thead>
                <tr>
                  <th>Alcance</th><th style={{ textAlign: 'right' }}>Compañías</th><th style={{ textAlign: 'right' }}>Descargadas</th>
                  <th style={{ textAlign: 'right' }}>Con estados</th><th style={{ textAlign: 'right' }}>Sin datos</th>
                  <th style={{ textAlign: 'right' }}>Error</th><th style={{ textAlign: 'right' }}>Pendientes</th>
                  <th style={{ textAlign: 'right' }}>Llamadas</th><th style={{ textAlign: 'right' }}>Días de cuota</th><th>Última descarga</th>
                </tr>
              </thead>
              <tbody>
                {status.scopes.map((s) => {
                  const p = s.total ? ((s.done + s.no_data) / s.total) * 100 : 0
                  return (
                    <tr key={s.scope}>
                      <td className="nowrap">
                        {SCOPE_LABEL[s.scope]}
                        <div style={{ height: 4, background: 'var(--border)', marginTop: 3 }}>
                          <div style={{ width: `${p}%`, height: '100%', background: 'currentColor', opacity: 0.6 }} />
                        </div>
                      </td>
                      <td style={{ textAlign: 'right' }}>{nf(s.total)}</td>
                      <td style={{ textAlign: 'right' }}>{nf(s.done)}</td>
                      <td style={{ textAlign: 'right' }}>{nf(s.with_data)}</td>
                      <td style={{ textAlign: 'right' }}>{nf(s.no_data)}</td>
                      <td style={{ textAlign: 'right' }} className={s.error ? 'error-text' : undefined}>{nf(s.error)}</td>
                      <td style={{ textAlign: 'right' }}>{nf(s.pending)}</td>
                      <td style={{ textAlign: 'right' }}>{nf(s.calls)}</td>
                      <td style={{ textAlign: 'right' }}>{s.days.toLocaleString('es-CL', { maximumFractionDigits: 1 })}</td>
                      <td className="nowrap">{fmtTs(s.last_fetch)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p className="muted" style={{ margin: '0.25rem 0 1rem' }}>
            {quota ? (
              <>
                Cuota EODHD hoy: {nf(quota.used)} usadas de {nf(quota.daily_limit)}; quedan <b>{nf(quota.remaining)}</b>
                {' '}(≈ {nf(Math.max(0, Math.floor((quota.remaining - 10000) / COST)))} compañías dejando 10.000 libres).{' '}
                {quota.renewed && <>Renovada a medianoche GMT (EODHD aún muestra el contador anterior). </>}
                Próxima renovación: {new Date(quota.next_reset).toLocaleString('es-CL', { dateStyle: 'short', timeStyle: 'short' })}
              </>
            ) : <>Cuota EODHD: no se pudo consultar{status.quota_error ? ` (${status.quota_error})` : ''}</>}
          </p>
        </>
      )}

      <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', marginBottom: '1rem' }}>
        <label>Bolsa{' '}
          <select value={ex} onChange={(e) => changeEx(e.target.value)}>
            {exchanges.length === 0 && <option value={ex}>{ex}</option>}
            {exchanges.map((e) => <option key={e.code} value={e.code}>{e.code} — {e.name}</option>)}
          </select>
        </label>
        <span className="muted">Solo acciones comunes (Common Stock).</span>
      </div>

      {job && (
        <div className="job-inline" style={{ marginBottom: '1rem' }}>
          <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center', flexWrap: 'wrap' }}>
            {running && <span className="spinner" title="Descarga en curso" />}
            <strong>Descarga de fundamentales {String(job.params?.exchange_code ?? '')}</strong> <StatusBadge status={job.status} />
            {job.progress_total > 0 && <span className="muted">{nf(job.progress_current)} / {nf(job.progress_total)} ({pct.toFixed(1)} %)</span>}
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

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1.5rem' }}>
        <div>
          <h3>Elegir compañías</h3>
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
            <input placeholder="Filtrar (código, nombre, ISIN)" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1, minWidth: '10rem' }} />
            <select value={listStatus} onChange={(e) => setListStatus(e.target.value as typeof listStatus)}>
              <option value="">Vigentes y deslistadas</option>
              <option value="active">Solo vigentes</option>
              <option value="delisted">Solo deslistadas</option>
            </select>
          </div>
          <select multiple size={16} value={selected.filter((c) => visible.has(c))} onChange={onSelect}
            style={{ width: '100%', fontFamily: 'monospace', fontSize: '0.85rem' }}>
            {(list?.rows ?? []).map((r) => (
              <option key={r.code} value={r.code}>
                {r.status === 'done' ? '✓ ' : r.status ? '! ' : '  '}{r.code.padEnd(12, ' ')} {r.delisted ? '[desl.] ' : ''}{r.name ?? ''}
              </option>
            ))}
          </select>
          <p className="muted" style={{ margin: '0.25rem 0' }}>
            ✓ ya descargada · ! sin datos o con error. Ctrl + clic para elegir varias, Shift + clic para un rango.{' '}
            {list && list.total > list.rows.length && `Se muestran ${nf(list.rows.length)} de ${nf(list.total)}: filtra para ver el resto.`}
          </p>
          <p style={{ margin: '0.5rem 0' }}>
            <b>{selected.length}</b> elegidas{selected.length > 0 && `: ${selected.slice(0, 12).join(', ')}${selected.length > 12 ? '…' : ''}`}{' '}
            {selected.length > 0 && <button onClick={() => setSelected([])}>Limpiar</button>}
          </p>
          <label style={{ display: 'block', marginBottom: '0.5rem' }}>
            <input type="checkbox" checked={skipDone} onChange={(e) => setSkipDone(e.target.checked)} /> saltar las ya descargadas
            {!skipDone && <span className="error-text"> (se vuelven a bajar: 10 llamadas cada una)</span>}
          </label>
          <button disabled={!selected.length || running}
            onClick={() => start({ exchange_code: ex, codes: selected, skip_downloaded: skipDone }, `${selected.length} elegidas de ${ex}`, selected.length)}>
            Descargar elegidas ({nf(selected.length * COST)} llamadas como máximo)
          </button>
        </div>
        <div>
          <h3>Descargar todas</h3>
          {counts && (() => {
            const lim = Math.max(0, Math.floor(Number(cap.replace(/[.\s]/g, '').replace(',', '.')) || 0))
            const capped = (n: number) => (lim ? Math.min(lim, n) : n)
            const act = capped(counts.active_pending)
            const del = capped(counts.delisted_pending)
            const lb = lim ? { limit: lim } : {}
            return (
            <>
              <p className="muted">
                {ex}: {nf(counts.active)} vigentes, {nf(counts.delisted)} deslistadas; {nf(counts.downloaded)} ya descargadas
                ({nf(counts.with_data)} con estados financieros), {nf(counts.no_data)} sin datos, {nf(counts.errors)} con error.
              </p>
              <label style={{ display: 'block', marginBottom: '0.5rem' }}>
                Cuántas como máximo{' '}
                <input inputMode="numeric" placeholder="todas" value={cap} onChange={(e) => setCap(e.target.value)} style={{ width: '7rem' }} />
                {lim > 0 && <button style={{ marginLeft: '0.5rem' }} onClick={() => setCap('')}>Quitar tope</button>}
              </label>
              <p style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                <button disabled={running || act === 0}
                  onClick={() => start({ exchange_code: ex, scope: 'active', ...lb }, `Vigentes de ${ex}${lim ? ` (las ${nf(act)} más transadas)` : ''}`, act)}>
                  Vigentes de {ex}: {lim ? `${nf(act)} de ${nf(counts.active_pending)} que faltan` : `faltan ${nf(act)}`} ({nf(act * COST)} llamadas)
                </button>
                <button disabled={running || del === 0}
                  onClick={() => start({ exchange_code: ex, scope: 'delisted', ...lb }, `Deslistadas de ${ex}${lim ? ` (${nf(del)})` : ''}`, del)}>
                  Deslistadas de {ex}: {lim ? `${nf(del)} de ${nf(counts.delisted_pending)} que faltan` : `faltan ${nf(del)}`} ({nf(del * COST)} llamadas)
                </button>
              </p>
              <p className="muted">
                Siempre salta las ya descargadas, así que repetir con el mismo tope sigue con las siguientes. Orden: vigentes
                de mayor a menor monto transado (últimos 45 días; las sin precios al final); deslistadas por su último
                dividendo, la más reciente primero. Las deslistadas se bajan una sola vez; ~27 % de las de US vienen sin
                estados financieros (cobran igual).
              </p>
            </>
            )
          })()}
        </div>
      </div>

      <Reported running={running} quotaLeft={quota?.remaining} view={view} onView={setView} onError={setError}
        onStarted={(id, m) => { setJobId(id); setJob(null); setMsg(m); setError(null) }} />

      <h3 style={{ marginTop: '1.5rem' }}>Descargadas de {ex} {st ? `(${nf(st.total)})` : ''}</h3>
      {status && (
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.5rem', alignItems: 'center' }}>
          <span className="muted">Para revisar (todas las bolsas):</span>
          {(Object.keys(PROBLEM_LABEL) as FundProblem[]).map((p) => (
            <button key={p} title={PROBLEM_HELP[p]} disabled={!status.problems[p]} className={problem === p ? 'active' : undefined}
              onClick={() => { setProblem(problem === p ? '' : p); setStOffset(0) }}>
              {PROBLEM_LABEL[p]}: <b>{nf(status.problems[p] ?? 0)}</b>
            </button>
          ))}
        </div>
      )}
      {problem && <p className="muted" style={{ margin: '0 0 0.5rem' }}>{PROBLEM_HELP[problem]} (solo {ex} en la tabla)</p>}
      {problem === 'gaps' && gaps && gaps.rows.length > 0 && (
        <div style={{ marginBottom: '0.75rem' }}>
          <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
            <b>Texto para EODHD ({ex}, {nf(gaps.rows.length)} empresas)</b>
            <button onClick={copyGaps}>{copied ? 'Copiado ✓' : 'Copiar'}</button>
            <span className="muted">Pégalo en un correo a support@eodhistoricaldata.com pidiendo completar esos trimestres
              del endpoint fundamentals. Cuando lo corrijan, vuelve a bajar esas empresas (10 llamadas cada una).</span>
          </div>
          <textarea readOnly value={gaps.text} rows={Math.min(10, gaps.rows.length + 1)}
            style={{ width: '100%', fontFamily: 'monospace', fontSize: '0.8rem', marginTop: '0.25rem' }} />
        </div>
      )}
      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.5rem', alignItems: 'center' }}>
        <input placeholder="Filtrar (código, nombre)" value={stQ} onChange={(e) => { setStQ(e.target.value); setStOffset(0) }} />
        <select value={stStatus} disabled={!!problem} onChange={(e) => { setStStatus(e.target.value); setStOffset(0) }}>
          <option value="done">Descargadas</option>
          <option value="with_data">Con estados financieros</option>
          <option value="no_data">Sin datos</option>
          <option value="error">Con error</option>
          <option value="pending">Pendientes</option>
          <option value="">Todas</option>
        </select>
        <button onClick={() => loadAll()}>Refrescar</button>
      </div>
      {st && st.rows.length > 0 && (
        <div className="scroll-box" style={{ maxHeight: '26rem' }}>
          <table>
            <thead>
              <tr>
                <th>Código</th><th>Nombre</th><th>Situación</th><th>Estado</th><th style={{ textAlign: 'right' }}>Períodos</th>
                <th>Desde</th><th>Hasta</th><th style={{ textAlign: 'right' }}>Capitalización</th><th>Descargada</th>
                <th>{problem === 'gaps' ? 'Trimestres que faltan' : 'Error'}</th>
              </tr>
            </thead>
            <tbody>
              {st.rows.map((r) => (
                <tr key={r.code} className={view?.ex === ex && view.code === r.code ? 'selected' : undefined}>
                  <td className="nowrap">
                    <a href="#" onClick={(e) => { e.preventDefault(); setView({ ex, code: r.code }) }}><b>{r.code}</b></a>
                  </td>
                  <td>{r.name}</td>
                  <td className="nowrap">{r.delisted == null ? '—' : r.delisted ? 'deslistada' : 'vigente'}</td>
                  <td className="nowrap">{STATUS_LABEL[r.status ?? 'pending'] ?? r.status}{r.http_code && r.http_code !== 200 ? ` (HTTP ${r.http_code})` : ''}</td>
                  <td style={{ textAlign: 'right' }}>{r.n_periods == null ? '' : nf(r.n_periods)}</td>
                  <td className="nowrap">{r.first_period ?? ''}</td>
                  <td className="nowrap">{r.last_period ?? ''}</td>
                  <td style={{ textAlign: 'right' }} className="nowrap">{r.market_cap ? `${big(r.market_cap)} ${r.currency ?? ''}` : ''}</td>
                  <td className="nowrap">{fmtTs(r.fetched_at)}</td>
                  {problem === 'gaps'
                    ? <td>{Object.entries(gapOf.get(r.code) ?? {}).map(([st, ds]) => `${STMT_SHORT[st] ?? st}: ${ds.join(', ')}`).join(' · ')}</td>
                    : <td className="error-text">{r.error}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {st && st.rows.length === 0 && <p className="muted">Ninguna con estos filtros.</p>}
      {st && st.total > PAGE && (
        <p>
          <button disabled={stOffset === 0} onClick={() => setStOffset(Math.max(0, stOffset - PAGE))}>← Anterior</button>{' '}
          {stOffset + 1}–{Math.min(stOffset + PAGE, st.total)} de {nf(st.total)}{' '}
          <button disabled={stOffset + PAGE >= st.total} onClick={() => setStOffset(stOffset + PAGE)}>Siguiente →</button>
        </p>
      )}
      {view && <CompanyCard key={`${view.ex}.${view.code}`} ex={view.ex} code={view.code} onClose={() => setView(null)} />}
    </section>
  )
}

// Refresco semanal: quiénes presentaron resultados entre dos fechas (calendario de earnings de EODHD, 1 llamada por
// cada 7 días) y volver a bajar solo esas. Solo empresas vigentes de US y SN.
const isoDay = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const BAM: Record<string, string> = { BeforeMarket: 'antes de apertura', AfterMarket: 'después del cierre' }

function Reported({ running, quotaLeft, view, onView, onError, onStarted }: {
  running: boolean
  quotaLeft?: number
  view: { ex: string; code: string } | null
  onView: (v: { ex: string; code: string }) => void
  onError: (m: string | null) => void
  onStarted: (jobId: string, msg: string) => void
}) {
  const today = new Date()
  const [from, setFrom] = useState(isoDay(new Date(today.getFullYear(), today.getMonth(), today.getDate() - 7)))
  const [to, setTo] = useState(isoDay(today))
  const [onlyStale, setOnlyStale] = useState(true)
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState<FundReported | null>(null)
  const [mkt, setMkt] = useState<'' | 'US' | 'SN'>('')

  const days = Math.round((Date.parse(to) - Date.parse(from)) / 86400000) + 1
  const calls = days > 0 ? Math.floor((days - 1) / 7) + 1 : 0
  const search = () => {
    onError(null); setBusy(true)
    api.fundReported(from, to)
      .then((r) => setRes(r))
      .catch((e) => onError((e as Error).message))
      .finally(() => setBusy(false))
  }
  const rows = (res?.rows ?? []).filter((r) => (!mkt || r.exchange_code === mkt))
  const todo = rows.filter((r) => !onlyStale || !r.up_to_date)
  const nUp = rows.filter((r) => r.up_to_date).length
  const refresh = () => {
    const n = todo.length
    const over = quotaLeft !== undefined && n * COST > quotaLeft - 10000
    if (!window.confirm(
      `Refrescar ${nf(n)} compañías que reportaron entre ${from} y ${to} = ${nf(n * COST)} llamadas a EODHD.` +
      (quotaLeft !== undefined ? ` Quedan ${nf(quotaLeft)} hoy.` : '') +
      (over ? '\n\nNo alcanza hoy: deja 10.000 libres, espera la renovación (medianoche GMT) y sigue solo.' : '') +
      '\n\n¿Seguir?')) return
    api.fundRefresh(todo.map((r) => `${r.code}.${r.exchange_code}`))
      .then((r) => onStarted(r.job_id, `Refresco de las que reportaron ${from} a ${to}: ${nf(r.n_companies)} compañías en cola (${nf(r.calls)} llamadas)`))
      .catch((e) => onError((e as Error).message))
  }
  const situation = (r: FundReported['rows'][number]) =>
    r.up_to_date ? 'al día' : !r.ok_at ? (r.status ? STATUS_LABEL[r.status] ?? r.status : 'nunca descargada') : 'por refrescar'

  return (
    <div style={{ marginTop: '1.5rem' }}>
      <h3>Actualizar las que reportaron entre fechas</h3>
      <p className="muted" style={{ marginTop: 0 }}>
        Busca en el calendario de resultados de EODHD quiénes presentaron estados en el rango (cuesta 1 llamada por cada
        7 días) y deja volver a bajar solo esas: vigentes de US y Chile. Conviene esperar un par de días después del
        reporte para que EODHD lo tenga cargado.
      </p>
      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label>Desde <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>Hasta <input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        <button disabled={busy || days <= 0 || days > 92} onClick={search}>
          {busy ? 'Buscando…' : `Buscar (${calls} llamada${calls === 1 ? '' : 's'})`}
        </button>
        {days > 92 && <span className="error-text">Máximo 92 días.</span>}
      </div>
      {res && (
        <>
          <p style={{ margin: '0.25rem 0' }}>
            {nf(res.reported)} reportes de US y SN en el calendario; <b>{nf(res.rows.length)}</b> son compañías vigentes
            del universo (el resto son fondos, preferentes o deslistadas). {nf(nUp)} ya están al día.
          </p>
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
            <select value={mkt} onChange={(e) => setMkt(e.target.value as typeof mkt)}>
              <option value="">US y SN</option>
              <option value="US">Solo US</option>
              <option value="SN">Solo SN</option>
            </select>
            <label>
              <input type="checkbox" checked={onlyStale} onChange={(e) => setOnlyStale(e.target.checked)} /> saltar las ya al día
              (bajadas después de su reporte)
            </label>
            <button disabled={running || todo.length === 0} onClick={refresh}>
              Refrescar estas: {nf(todo.length)} ({nf(todo.length * COST)} llamadas)
            </button>
          </div>
          {rows.length > 0 && (
            <div className="scroll-box" style={{ maxHeight: '22rem' }}>
              <table>
                <thead>
                  <tr>
                    <th>Código</th><th>Bolsa</th><th>Nombre</th><th>Reportó</th><th>Momento</th><th>Período</th>
                    <th>Último período bajado</th><th>Última descarga</th><th>Situación</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={`${r.exchange_code}.${r.code}`}
                      className={view?.ex === r.exchange_code && view.code === r.code ? 'selected' : undefined}>
                      <td className="nowrap">
                        <a href="#" onClick={(e) => { e.preventDefault(); onView({ ex: r.exchange_code, code: r.code }) }}><b>{r.code}</b></a>
                      </td>
                      <td>{r.exchange_code}</td>
                      <td>{r.name}</td>
                      <td className="nowrap">{r.report_date ?? ''}</td>
                      <td className="nowrap">{r.before_after_market ? BAM[r.before_after_market] ?? r.before_after_market : ''}</td>
                      <td className="nowrap">{r.period_end ?? ''}</td>
                      <td className="nowrap">{r.last_period ?? ''}</td>
                      <td className="nowrap">{fmtTs(r.ok_at)}</td>
                      <td className="nowrap">{situation(r)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {rows.length === 0 && <p className="muted">Ninguna compañía vigente de US o SN reportó en el rango.</p>}
        </>
      )}
    </div>
  )
}
