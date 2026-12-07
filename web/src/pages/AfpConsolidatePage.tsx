import { useEffect, useState } from 'react'
import { api, type AfpStatus } from '../lib/api'
import { JobWatcher } from '../lib/JobWatcher'
import { StatusBadge } from '../lib/StatusBadge'

const STATUS_LABEL = { new: 'nuevo', changed: 'modificado', unchanged: 'al día' } as const
const fmtInt = (n: number | null | undefined) => (n === null || n === undefined ? '—' : n.toLocaleString('es-CL'))
const fmtTs = (s: string | null | undefined) => (s ? s.slice(0, 16).replace('T', ' ') : '—')

/** AFP → Consolidar: qué archivos de chistAFP* faltan por procesar y botón para rearmar consolidado_afp.parquet. */
export function AfpConsolidatePage() {
  const [st, setSt] = useState<AfpStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [rebuild, setRebuild] = useState(false)
  const [allowOverlap, setAllowOverlap] = useState(false)

  const load = () => {
    setError(null)
    api.afpStatus().then((s) => {
      setSt(s)
      if (s.running && s.last_job) setJobId(s.last_job.id)
    }).catch((e) => setError((e as Error).message))
  }
  useEffect(load, [])

  // al terminar el job, refresca el estado
  useEffect(() => {
    if (!jobId) return
    let stop = false
    const tick = () => api.getJob(jobId).then((j) => {
      if (stop) return
      if (j.status === 'pending' || j.status === 'running') setTimeout(tick, 3000)
      else load()
    }).catch(() => {})
    tick()
    return () => { stop = true }
  }, [jobId])

  const run = () => {
    setError(null)
    api.afpConsolidate(rebuild, allowOverlap).then((r) => setJobId(r.job_id)).catch((e) => setError((e as Error).message))
  }

  const pending = st?.files.filter((f) => f.status !== 'unchanged') ?? []
  const running = st?.running || false

  return (
    <div>
      <h2>AFP · CarterasAFP</h2>
      <p className="muted">
        Junta los archivos de cartera de las carpetas <code>chistAFP*</code> en un solo parquet. Solo procesa los archivos
        nuevos o modificados; los de origen no se tocan. Para cargar un mes nuevo: copia el archivo a la carpeta
        <code> chistAFP_*</code> que corresponda y presiona <strong>Consolidar</strong>.
      </p>
      {error && <p className="error-text">{error}</p>}
      {st && !st.root_exists && <p className="error-text">No existe la carpeta de origen {st.root}.</p>}

      {st && (
        <>
          <div className="stat-tiles">
            <div className="stat-tile">
              <div className="stat-value">{pending.length}</div>
              <div className="stat-label muted">archivos por procesar</div>
            </div>
            <div className="stat-tile">
              <div className="stat-value">{fmtInt(st.parquet?.rows)}</div>
              <div className="stat-label muted">filas en el parquet</div>
            </div>
            <div className="stat-tile">
              <div className="stat-value">{st.parquet?.last_date?.slice(0, 7) ?? '—'}</div>
              <div className="stat-label muted">última fecha ({st.parquet?.first_date?.slice(0, 4) ?? '—'} en adelante)</div>
            </div>
            <div className="stat-tile">
              <div className="stat-value">{st.parquet ? `${st.parquet.size_mb} MB` : '—'}</div>
              <div className="stat-label muted">
                actualizado {st.parquet ? new Date(st.parquet.modified * 1000).toLocaleString('es-CL') : '—'}
              </div>
            </div>
          </div>

          <p>
            <button onClick={run} disabled={running || !st.root_exists}>
              {running ? 'Consolidando…' : 'Consolidar'}
            </button>{' '}
            <label>
              <input type="checkbox" checked={rebuild} onChange={(e) => setRebuild(e.target.checked)} /> reconstruir todo
            </label>{' '}
            <span className="muted">(reprocesa los {st.files.length} archivos; tarda varios minutos)</span>{' '}
            <label>
              <input type="checkbox" checked={allowOverlap} onChange={(e) => setAllowOverlap(e.target.checked)} /> aceptar
              fechas repetidas
            </label>{' '}
            <button onClick={load}>Revisar de nuevo</button>
          </p>
          {pending.length === 0 && !running && <p className="muted">Todo al día: no hay archivos nuevos ni modificados.</p>}
          {jobId && <JobWatcher jobId={jobId} />}
          {!jobId && st.last_job && (
            <p className="muted">
              Última consolidación: <StatusBadge status={st.last_job.status} /> {fmtTs(st.last_job.finished_at ?? st.last_job.created_at)}{' '}
              (log en Jobs)
            </p>
          )}

          {st.missing.length > 0 && (
            <p className="error-text">
              Archivos que ya no están en el origen (sus datos se mantienen en el parquet): {st.missing.join(', ')}
            </p>
          )}

          <h3>Archivos ({st.files.length}) · {st.folders.join(', ')}</h3>
          <div className="scroll-box">
            <table>
              <thead>
                <tr><th>Archivo</th><th>Estado</th><th style={{ textAlign: 'right' }}>MB</th><th style={{ textAlign: 'right' }}>Filas</th><th>Procesado</th></tr>
              </thead>
              <tbody>
                {[...pending, ...st.files.filter((f) => f.status === 'unchanged')].map((f) => (
                  <tr key={f.key}>
                    <td>{f.key}</td>
                    <td>{f.status === 'unchanged' ? <span className="muted">{STATUS_LABEL[f.status]}</span> : <strong>{STATUS_LABEL[f.status]}</strong>}</td>
                    <td style={{ textAlign: 'right' }}>{f.size_mb}</td>
                    <td style={{ textAlign: 'right' }}>{fmtInt(f.rows)}</td>
                    <td className="nowrap">{fmtTs(f.processed_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {st.history.length > 0 && (
            <>
              <h3>Actualizaciones anteriores</h3>
              <table>
                <thead>
                  <tr><th>Fecha</th><th>Nuevos</th><th>Reemplazados</th><th style={{ textAlign: 'right' }}>Filas agregadas</th><th style={{ textAlign: 'right' }}>Total</th></tr>
                </thead>
                <tbody>
                  {st.history.map((h) => (
                    <tr key={h.timestamp}>
                      <td className="nowrap">{fmtTs(h.timestamp)}</td>
                      <td>{h.new.length > 3 ? `${h.new.length} archivos` : h.new.join(', ') || '—'}</td>
                      <td>{h.replaced.join(', ') || '—'}</td>
                      <td style={{ textAlign: 'right' }}>{fmtInt(h.rows_added)}</td>
                      <td style={{ textAlign: 'right' }}>{fmtInt(h.total_rows)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          <p className="muted">Salida: {st.output}</p>
        </>
      )}
    </div>
  )
}
