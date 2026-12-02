import { useCallback, useEffect, useState } from 'react'
import { api, type Job, type SafpState, type SafpStatus } from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'

const STATE_LABEL: Record<SafpState, string> = {
  al_dia: 'Al día',
  descargando: 'Descargando…',
  pendiente: 'Pendiente',
  error: 'Con error',
}
const DAY_LABEL = { ok: 'descargado', sin_dato: 'sin dato (feriado)', pendiente: 'pendiente' } as const
const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString() : '—')

export function SafpPage() {
  const [status, setStatus] = useState<SafpStatus | null>(null)
  const [jobs, setJobs] = useState<Job[]>([])
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)

  const load = useCallback(async () => {
    try {
      const [st, js] = await Promise.all([api.safpStatus(), api.listJobs({ type: 'safp_download' })])
      setStatus(st)
      setJobs(js.slice(0, 15))
      setError(null)
    } catch (e) {
      setError((e as Error).message)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const running = status?.state === 'descargando'
  useEffect(() => {
    if (!running) return
    const timer = setInterval(load, 2000)
    return () => clearInterval(timer)
  }, [running, load])

  async function runNow() {
    setStarting(true)
    try {
      await api.safpRun()
      await load()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setStarting(false)
    }
  }

  return (
    <section>
      <h2>Precios SAFP</h2>
      <p className="muted">
        Descarga diaria desde spensiones.cl de los precios del día hábil anterior (se publican a medianoche; el
        proceso corre a las 06:00 y recupera días pendientes). Se guarda solo el .txt de cada día.
      </p>
      {error && <p className="error-text">{error}</p>}

      {status && (
        <>
          <p>
            <strong>Estado:</strong>{' '}
            <span className={`badge ${status.state === 'al_dia' ? 'badge-succeeded' : status.state === 'error' ? 'badge-failed' : 'badge-running'}`}>
              {STATE_LABEL[status.state]}
            </span>{' '}
            {status.message}
          </p>
          <table>
            <tbody>
              <tr>
                <th>Último archivo</th>
                <td>{status.last_file ?? '—'}</td>
              </tr>
              <tr>
                <th>Archivos guardados</th>
                <td>
                  {status.files}
                  {status.first_file && <span className="muted"> (desde {status.first_file})</span>}
                </td>
              </tr>
              <tr>
                <th>Parquet consolidado</th>
                <td>
                  {status.parquet.exists ? (
                    <>
                      <span className={`badge ${status.parquet.up_to_date ? 'badge-succeeded' : 'badge-failed'}`}>
                        {status.parquet.up_to_date ? 'al día' : 'atrasado'}
                      </span>{' '}
                      hasta {status.parquet.last_date ?? '—'} · {status.parquet.rows.toLocaleString()} filas · {status.parquet.size_mb} MB
                      <span className="muted"> (tipos: {status.parquet.tipos.join(', ')})</span>
                    </>
                  ) : (
                    <span className="badge badge-failed">no existe</span>
                  )}
                </td>
              </tr>
              <tr>
                <th>Última descarga exitosa</th>
                <td>{when(status.last_success_at)}</td>
              </tr>
              <tr>
                <th>Última ejecución</th>
                <td>
                  {status.last_job ? (
                    <>
                      <StatusBadge status={status.last_job.status} /> {when(status.last_job.finished_at ?? status.last_job.started_at ?? status.last_job.created_at)}
                    </>
                  ) : (
                    'aún no se ha ejecutado'
                  )}
                </td>
              </tr>
              <tr>
                <th>Próxima ejecución</th>
                <td>
                  {when(status.next_run)} <span className="muted">(cron: {status.cron}, hora del servidor)</span>
                </td>
              </tr>
              <tr>
                <th>Carpeta</th>
                <td>
                  <code>{status.folder}</code>
                </td>
              </tr>
            </tbody>
          </table>

          <p>
            <button className="primary" onClick={runNow} disabled={starting || running}>
              {running ? 'descargando…' : 'Ejecutar ahora'}
            </button>
          </p>

          <h3>Últimos días hábiles</h3>
          <table>
            <thead>
              <tr>
                <th>Fecha</th>
                <th>Estado</th>
              </tr>
            </thead>
            <tbody>
              {[...status.recent].reverse().map((d) => (
                <tr key={d.date}>
                  <td>{d.date}</td>
                  <td className={d.state === 'pendiente' ? 'error-text' : undefined}>{DAY_LABEL[d.state]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      <h3>Historial de ejecuciones</h3>
      <table>
        <thead>
          <tr>
            <th>Inicio</th>
            <th>Estado</th>
            <th>Fin</th>
            <th>Log</th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((j) => (
            <tr key={j.id}>
              <td className="muted">{when(j.started_at ?? j.created_at)}</td>
              <td>
                <StatusBadge status={j.status} />
              </td>
              <td className="muted">{when(j.finished_at)}</td>
              <td>
                {j.log && (
                  <details>
                    <summary>ver</summary>
                    <pre className="log">{j.log}</pre>
                  </details>
                )}
              </td>
            </tr>
          ))}
          {jobs.length === 0 && (
            <tr>
              <td colSpan={4} className="muted">
                sin ejecuciones todavía
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  )
}
