import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  api,
  type EodhdDividend,
  type EodhdEodCounts,
  type EodhdEodPrice,
  type EodhdEodStatus,
  type EodhdExchange,
  type EodhdKind,
  type EodhdSymbol,
  type Job,
} from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'

const LIST_LIMIT = 2000
const PAGE = 200
const pad = (n: number) => String(n).padStart(2, '0')
const fmtTs = (s: string | null | undefined) => {
  if (!s) return '—'
  const d = new Date(s)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}
const fmtN = (v: number | null | undefined, dec = 4) =>
  v == null ? '—' : v.toLocaleString('es-CL', { maximumFractionDigits: dec })
const nf = (n: number) => n.toLocaleString('es-CL')

const TEXT = {
  eod: { what: 'precios', unit: 'Días', jobWhat: 'precios' },
  div: { what: 'dividendos', unit: 'Dividendos', jobWhat: 'dividendos' },
}

const Invalid = () => (
  <span className="error-text" title="EODHD informó 99999.99999 (relleno: no tiene el monto). Queda guardado tal cual; se trata como sin dato.">
    inválido
  </span>
)

export function EodhdDownloadPage({ kind }: { kind: EodhdKind }) {
  const T = TEXT[kind]
  const [exchanges, setExchanges] = useState<EodhdExchange[]>([])
  const [ex, setEx] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  // selector de tickers
  const [q, setQ] = useState('')
  const [status, setStatus] = useState<'' | 'active' | 'delisted'>('')
  const [list, setList] = useState<{ total: number; rows: EodhdSymbol[] } | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  // descarga masiva
  const [counts, setCounts] = useState<EodhdEodCounts | null>(null)
  const [skipDone, setSkipDone] = useState(true)
  // job
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  // descargados
  const [stQ, setStQ] = useState('')
  const [onlyErr, setOnlyErr] = useState(false)
  const [stOffset, setStOffset] = useState(0)
  const [st, setSt] = useState<{ total: number; rows: EodhdEodStatus[] } | null>(null)
  const [withData, setWithData] = useState(false)
  const [onlyInvalid, setOnlyInvalid] = useState(false)
  const [view, setView] = useState<{ code: string; prices: EodhdEodPrice[] } | null>(null)
  const [divView, setDivView] = useState<{ code: string; rows: EodhdDividend[] } | null>(null)

  useEffect(() => {
    api.eodhdExchanges()
      .then((all) => {
        const withSym = all.filter((e) => e.n_symbols > 0)
        setExchanges(withSym)
        setEx((cur) => cur || (withSym.find((e) => e.code === 'SN') ?? withSym[0])?.code || '')
      })
      .catch((e) => setError((e as Error).message))
    api.eodhdCurrentJob(kind).then((r) => setJobId(r.job_id)).catch(() => {})
  }, [kind])

  const running = job?.status === 'pending' || job?.status === 'running'

  // seguimiento del job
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

  const loadList = useCallback(() => {
    if (!ex) return
    api.eodhdSymbols({ exchange: ex, q: q.trim(), status, limit: LIST_LIMIT })
      .then(setList)
      .catch((e) => setError((e as Error).message))
  }, [ex, q, status])
  useEffect(() => {
    const t = setTimeout(loadList, 250)
    return () => clearTimeout(t)
  }, [loadList])

  const loadStatus = useCallback((quiet = false) => {
    if (!ex) return
    api.eodhdCounts(kind, ex, quiet).then(setCounts).catch((e) => setError((e as Error).message))
    api.eodhdStatus(kind, { exchange: ex, q: stQ.trim(), only_errors: onlyErr, with_data: withData, only_invalid: onlyInvalid, limit: PAGE, offset: stOffset }, quiet)
      .then(setSt)
      .catch((e) => setError((e as Error).message))
  }, [kind, ex, stQ, onlyErr, withData, onlyInvalid, stOffset])
  useEffect(() => {
    const t = setTimeout(loadStatus, 250)
    return () => clearTimeout(t)
  }, [loadStatus])
  // refrescar el estado mientras corre la descarga y al terminar
  useEffect(() => {
    if (!job) return
    if (running) {
      const t = setInterval(() => loadStatus(true), 10000) // refresco automático: sin cursor de espera
      return () => clearInterval(t)
    }
    loadStatus()
  }, [job?.status, running, loadStatus]) // eslint-disable-line react-hooks/exhaustive-deps

  const changeEx = (code: string) => {
    setEx(code); setSelected([]); setQ(''); setStQ(''); setStOffset(0); setView(null); setDivView(null); setCounts(null)
  }

  // selección múltiple (Ctrl / Shift): lo elegido que no está visible por el filtro se conserva
  const visible = useMemo(() => new Set((list?.rows ?? []).map((r) => r.code)), [list])
  const onSelect = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const picked = Array.from(e.target.selectedOptions).map((o) => o.value)
    setSelected((prev) => [...prev.filter((c) => !visible.has(c)), ...picked])
  }

  const start = (body: Parameters<typeof api.eodhdDownload>[1], what: string, n: number) => {
    if (n > 20 && !window.confirm(`${what}: ${nf(n)} tickers = ${nf(n)} llamadas a la API de EODHD. ¿Seguir?`)) return
    setError(null); setMsg(null)
    api.eodhdDownload(kind, body)
      .then((r) => { setJobId(r.job_id); setJob(null); setMsg(`${what}: ${nf(r.n_tickers)} tickers en cola`) })
      .catch((e) => setError((e as Error).message))
  }
  const cancel = () => {
    if (!jobId || !window.confirm('¿Detener la descarga? Lo ya bajado queda guardado.')) return
    api.eodhdCancel(kind, jobId).catch((e) => setError((e as Error).message))
  }
  const openRow = (code: string) => {
    if (kind === 'div') {
      api.eodhdDividends(ex, code).then((rows) => setDivView({ code, rows })).catch((e) => setError((e as Error).message))
    } else {
      api.eodhdEodPrices(ex, code, 30).then((prices) => setView({ code, prices })).catch((e) => setError((e as Error).message))
    }
  }

  const pct = job && job.progress_total > 0 ? (100 * job.progress_current) / job.progress_total : 0
  const logTail = job?.log ? job.log.trimEnd().split('\n').slice(-12).join('\n') : ''

  return (
    <div>
      <h2>EODHD — descarga de {T.what}</h2>
      {kind === 'eod' ? (
        <p className="muted">
          Historia completa de precios diarios (<code>/api/eod/TICKER.BOLSA</code>, sin fecha desde/hasta) guardada en{' '}
          <code>eodhd.eod_price</code>. Cada ticker es una llamada a la API. Volver a descargar actualiza los días que vuelven a
          venir (EODHD recalcula <i>adjusted_close</i> con cada dividendo o split); no se borra nada. También por consola:{' '}
          <code>scripts/eodhd_eod.py</code>.
        </p>
      ) : (
        <p className="muted">
          Historia completa de dividendos (<code>/api/div/TICKER.BOLSA</code>) guardada en <code>eodhd.dividend</code>, en la
          moneda que informa EODHD. Cada ticker es una llamada a la API. Volver a descargar actualiza lo que vuelve a venir; un
          dividendo que EODHD ya no informa se marca con fecha de eliminación (no se borra). Un ticker sin dividendos queda
          descargado con 0. También por consola: <code>scripts/eodhd_eod.py SN --div …</code>.
        </p>
      )}
      {error && <p className="error-text">{error}</p>}
      {msg && <p>{msg}</p>}

      <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', marginBottom: '1rem' }}>
        <label>Bolsa{' '}
          <select value={ex} onChange={(e) => changeEx(e.target.value)}>
            {exchanges.length === 0 && <option value="">(baja primero los tickers en EODHD › Listas)</option>}
            {exchanges.map((e) => (
              <option key={e.code} value={e.code}>{e.code} — {e.name} ({nf(e.n_symbols)} tickers)</option>
            ))}
          </select>
        </label>
      </div>

      {job && (
        <div className="job-inline" style={{ marginBottom: '1rem' }}>
          <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center', flexWrap: 'wrap' }}>
            {running && <span className="spinner" title="Descarga en curso" />}
            <strong>Descarga de {T.jobWhat} {String(job.params?.exchange_code ?? '')}</strong> <StatusBadge status={job.status} />
            {job.progress_total > 0 && (
              <span className="muted">{nf(job.progress_current)} / {nf(job.progress_total)} ({pct.toFixed(1)} %)</span>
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

      {ex && (
        <div className="split-2" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1.5rem' }}>
          <div>
            <h3>Elegir tickers</h3>
            <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
              <input placeholder="Filtrar (código, nombre, ISIN)" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1, minWidth: '10rem' }} />
              <select value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
                <option value="">Vigentes y deslistados</option>
                <option value="active">Solo vigentes</option>
                <option value="delisted">Solo deslistados</option>
              </select>
            </div>
            <select multiple size={16} value={selected.filter((c) => visible.has(c))} onChange={onSelect}
              style={{ width: '100%', fontFamily: 'monospace', fontSize: '0.85rem' }}>
              {(list?.rows ?? []).map((r) => (
                <option key={r.code} value={r.code}>
                  {r.code.padEnd(12, ' ')} {r.delisted ? '[desl.] ' : ''}{r.name ?? ''}
                </option>
              ))}
            </select>
            <p className="muted" style={{ margin: '0.25rem 0' }}>
              Ctrl + clic para elegir varios, Shift + clic para un rango.{' '}
              {list && list.total > list.rows.length && `Se muestran ${nf(list.rows.length)} de ${nf(list.total)}: filtra para ver el resto.`}
            </p>
            <p style={{ margin: '0.5rem 0' }}>
              <b>{selected.length}</b> elegidos{selected.length > 0 && `: ${selected.slice(0, 12).join(', ')}${selected.length > 12 ? '…' : ''}`}{' '}
              {selected.length > 0 && <button onClick={() => setSelected([])}>Limpiar</button>}
            </p>
            <button disabled={!selected.length || running}
              onClick={() => start({ exchange_code: ex, codes: selected }, 'Tickers elegidos', selected.length)}>
              Descargar historia de los elegidos ({selected.length})
            </button>
          </div>

          <div>
            <h3>Descargar todo</h3>
            {counts ? (
              <>
                <p className="muted" style={{ marginTop: 0 }}>
                  {ex}: {nf(counts.active)} vigentes, {nf(counts.delisted)} deslistados; {nf(counts.downloaded)} ya descargados{kind === 'div' && counts.downloaded > 0 ? ` (${nf(counts.with_data)} con dividendos${counts.with_invalid ? `, ${nf(counts.with_invalid)} con montos inválidos` : ''})` : ''}.
                </p>
                <label style={{ display: 'block', marginBottom: '0.75rem' }}>
                  <input type="checkbox" checked={skipDone} onChange={(e) => setSkipDone(e.target.checked)} /> saltar los ya descargados
                  (sirve para retomar una descarga detenida)
                </label>
                {(() => {
                  const nA = skipDone ? counts.active_pending : counts.active
                  const nD = skipDone ? counts.delisted_pending : counts.delisted
                  return (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', alignItems: 'flex-start' }}>
                      <button disabled={!nA || running}
                        onClick={() => start({ exchange_code: ex, scope: 'active', skip_downloaded: skipDone }, `Vigentes de ${ex}`, nA)}>
                        Historia completa de los vigentes ({nf(nA)})
                      </button>
                      <button disabled={!nD || running}
                        onClick={() => start({ exchange_code: ex, scope: 'delisted', skip_downloaded: skipDone }, `Deslistados de ${ex}`, nD)}>
                        Historia completa de los deslistados ({nf(nD)})
                      </button>
                    </div>
                  )
                })()}
                <p className="muted">Una descarga a la vez. Se puede detener; lo bajado queda guardado.</p>
              </>
            ) : (
              <p className="muted">Cargando…</p>
            )}
          </div>
        </div>
      )}

      {ex && (
        <>
          <h3>Descargados de {ex} ({st ? nf(st.total) : '…'})</h3>
          <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
            <input placeholder="Filtrar (código, nombre)" value={stQ} onChange={(e) => { setStQ(e.target.value); setStOffset(0) }} />
            <label><input type="checkbox" checked={onlyErr} onChange={(e) => { setOnlyErr(e.target.checked); setStOffset(0) }} /> solo con error</label>
            <label><input type="checkbox" checked={withData} onChange={(e) => { setWithData(e.target.checked); setStOffset(0) }} /> solo con {kind === 'div' ? 'dividendos' : 'datos'}</label>
            {kind === 'div' && (
              <label title="EODHD pone 99999.99999 cuando no tiene el monto; se muestra como inválido y los cálculos lo tratan como sin dato">
                <input type="checkbox" checked={onlyInvalid} onChange={(e) => { setOnlyInvalid(e.target.checked); setStOffset(0) }} /> solo con montos inválidos
                {counts?.with_invalid ? ` (${nf(counts.with_invalid)})` : ''}
              </label>
            )}
            <button onClick={() => loadStatus()}>Refrescar</button>
          </div>
          {st && st.rows.length > 0 && (
            <div className="scroll-box" style={{ maxHeight: '26rem' }}>
              <table>
                <thead>
                  <tr>
                    <th>Código</th><th>Nombre</th><th>Estado</th><th style={{ textAlign: 'right' }}>{T.unit}</th>{kind === 'div' && <th style={{ textAlign: 'right' }}>Inválidos</th>}
                    <th>Desde</th><th>Hasta</th><th>Descargado</th><th>Error</th>
                  </tr>
                </thead>
                <tbody>
                  {st.rows.map((r) => (
                    <tr key={r.code}>
                      <td className="nowrap">
                        <a href="#" onClick={(e) => { e.preventDefault(); openRow(r.code) }}><b>{r.code}</b></a>
                      </td>
                      <td>{r.name}</td>
                      <td className="nowrap">{r.delisted == null ? '—' : r.delisted ? 'deslistado' : 'vigente'}</td>
                      <td style={{ textAlign: 'right' }}>{nf(r.n_rows)}</td>
                      {kind === 'div' && <td style={{ textAlign: 'right' }} className={r.n_invalid ? 'error-text' : undefined}>{r.n_invalid ? nf(r.n_invalid) : ''}</td>}
                      <td className="nowrap">{r.first_date ?? '—'}</td><td className="nowrap">{r.last_date ?? '—'}</td>
                      <td className="nowrap">{fmtTs(r.ok_at)}</td>
                      <td className="error-text">{r.error}</td>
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
          {st && st.total === 0 && <p className="muted">Nada descargado todavía{stQ || onlyErr || withData || onlyInvalid ? ' con ese filtro' : ''}.</p>}
        </>
      )}

      {view && (
        <>
          <h3>
            {view.code}.{ex}: últimos {view.prices.length} días guardados{' '}
            <button onClick={() => setView(null)}>Cerrar</button>
          </h3>
          <table>
            <thead>
              <tr>
                <th>Fecha</th><th style={{ textAlign: 'right' }}>Open</th><th style={{ textAlign: 'right' }}>High</th>
                <th style={{ textAlign: 'right' }}>Low</th><th style={{ textAlign: 'right' }}>Close</th>
                <th style={{ textAlign: 'right' }}>Adjusted close</th><th style={{ textAlign: 'right' }}>Volumen</th>
              </tr>
            </thead>
            <tbody>
              {view.prices.map((p) => (
                <tr key={p.date}>
                  <td className="nowrap">{p.date}</td>
                  <td style={{ textAlign: 'right' }}>{fmtN(p.open)}</td><td style={{ textAlign: 'right' }}>{fmtN(p.high)}</td>
                  <td style={{ textAlign: 'right' }}>{fmtN(p.low)}</td><td style={{ textAlign: 'right' }}>{fmtN(p.close)}</td>
                  <td style={{ textAlign: 'right' }}>{fmtN(p.adjusted_close)}</td><td style={{ textAlign: 'right' }}>{fmtN(p.volume, 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {divView && (
        <>
          <h3>
            {divView.code}.{ex}: {divView.rows.length} dividendos guardados
            {divView.rows.some((d) => d.invalid.length) && `, ${divView.rows.filter((d) => d.invalid.length).length} con montos inválidos`}{' '}
            <button onClick={() => setDivView(null)}>Cerrar</button>
          </h3>
          {divView.rows.length === 0 ? (
            <p className="muted">EODHD no informa dividendos para este ticker.</p>
          ) : (
            <div className="scroll-box" style={{ maxHeight: '30rem' }}>
              <table>
                <thead>
                  <tr>
                    <th>Fecha ex</th><th style={{ textAlign: 'right' }}>Valor</th><th style={{ textAlign: 'right' }}>Sin ajustar</th>
                    <th>Moneda</th><th>Declarado</th><th>Registro</th><th>Pago</th><th>Período</th><th>Visto por 1ª vez</th><th>Eliminado</th>
                  </tr>
                </thead>
                <tbody>
                  {divView.rows.map((d) => (
                    <tr key={`${d.date}-${d.seq}`} className={d.removed_at ? 'muted' : undefined}>
                      <td className="nowrap">{d.date}{d.seq > 0 ? ` (#${d.seq + 1})` : ''}</td>
                      <td style={{ textAlign: 'right' }}>{d.invalid.includes('value') ? <Invalid /> : fmtN(d.value, 6)}</td>
                      <td style={{ textAlign: 'right' }}>{d.invalid.includes('unadjusted_value') ? <Invalid /> : fmtN(d.unadjusted_value, 6)}</td>
                      <td>{d.currency ?? '—'}</td>
                      <td className="nowrap">{d.declaration_date ?? '—'}</td><td className="nowrap">{d.record_date ?? '—'}</td>
                      <td className="nowrap">{d.payment_date ?? '—'}</td><td>{d.period ?? '—'}</td>
                      <td className="nowrap">{fmtTs(d.first_seen_at)}</td>
                      <td className="nowrap">{d.removed_at ? fmtTs(d.removed_at) : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  )
}
