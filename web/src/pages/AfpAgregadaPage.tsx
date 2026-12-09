import { useEffect, useState } from 'react'
import { api, type AfpAgregadaStatus } from '../lib/api'
import { JobWatcher } from '../lib/JobWatcher'
import { StatusBadge } from '../lib/StatusBadge'

const MESES = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
const mes = (p: string) => `${MESES[Number(p.slice(4, 6)) - 1]} ${p.slice(0, 4)}`
const fmtInt = (n: number | null | undefined) => (n === null || n === undefined ? '—' : n.toLocaleString('es-CL'))

/** Resume una lista de AAAAMM en tramos: «Sep 2008 – Dic 2010, Mar 2012». */
function tramos(ps: string[]): string {
  if (ps.length === 0) return '—'
  const idx = (p: string) => Number(p.slice(0, 4)) * 12 + Number(p.slice(4, 6))
  const out: string[] = []
  let ini = ps[0], prev = ps[0]
  for (const p of [...ps.slice(1), '']) {
    if (p && idx(p) === idx(prev) + 1) { prev = p; continue }
    out.push(ini === prev ? mes(ini) : `${mes(ini)} – ${mes(prev)}`)
    ini = prev = p
  }
  return out.join(', ')
}

/** AFP → ConsolidaAfp: descarga de la cartera agregada (spensiones.cl) por mes y consolidación a un parquet. */
export function AfpAgregadaPage() {
  const [st, setSt] = useState<AfpAgregadaStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [desde, setDesde] = useState('')
  const [hasta, setHasta] = useState('')
  const [redownload, setRedownload] = useState(false)

  const load = (refresh = false) => {
    setError(null)
    api.afpAgregadaStatus(refresh).then((s) => {
      setSt(s)
      if (s.running && s.last_job) setJobId(s.last_job.id)
      if (s.site?.length) {
        setDesde((d) => d || s.site![0])
        setHasta((h) => h || s.site![s.site!.length - 1])
      }
    }).catch((e) => setError((e as Error).message))
  }
  useEffect(() => load(), [])

  useEffect(() => {
    if (!jobId) return
    let stop = false
    const tick = () => api.getJob(jobId).then((j) => {
      if (stop) return
      if (j.status === 'pending' || j.status === 'running') setTimeout(tick, 4000)
      else load()
    }).catch(() => {})
    tick()
    return () => { stop = true }
  }, [jobId])

  const run = (download: boolean) => {
    setError(null)
    api.afpAgregadaRun({ desde: desde || null, hasta: hasta || null, download, redownload, consolidate: true, rebuild: false })
      .then((r) => setJobId(r.job_id)).catch((e) => setError((e as Error).message))
  }

  const site = st?.site ?? []
  const inRange = site.filter((p) => p >= desde && p <= hasta)
  const local = new Set(st?.local ?? [])
  const toGet = redownload ? inRange.length : inRange.filter((p) => !local.has(p)).length
  const running = st?.running || false

  return (
    <div>
      <h2>AFP · ConsolidaAfp</h2>
      <p className="muted">
        Cartera <strong>agregada</strong> de los Fondos de Pensiones que publica la Superintendencia de Pensiones
        (Centro de Estadísticas › Estadísticas financieras › «2. Cartera de inversiones agregada»): un zip por mes con
        ~30 cuadros (por fondo, por AFP, por instrumento, sector, zona, moneda, emisor…), en millones de dólares, pesos y
        porcentaje. Se baja mes a mes desde el sitio y se junta en un parquet.
      </p>
      {error && <p className="error-text">{error}</p>}
      {st?.site_error && <p className="error-text">{st.site_error}</p>}

      {st && (
        <>
          <div className="stat-tiles">
            <div className="stat-tile">
              <div className="stat-value">{site.length ? `${local.size} / ${site.length}` : local.size}</div>
              <div className="stat-label muted">meses descargados{site.length ? ' / disponibles en el sitio' : ''}</div>
            </div>
            <div className="stat-tile">
              <div className="stat-value">{site.length ? mes(site[site.length - 1]) : '—'}</div>
              <div className="stat-label muted">último mes publicado</div>
            </div>
            <div className="stat-tile">
              <div className="stat-value">{fmtInt(st.parquet?.rows)}</div>
              <div className="stat-label muted">valores en el parquet {st.parquet ? `(${st.parquet.size_mb} MB)` : ''}</div>
            </div>
            <div className="stat-tile">
              <div className="stat-value">{st.pending_consolidation.length}</div>
              <div className="stat-label muted">meses bajados sin consolidar</div>
            </div>
          </div>

          {site.length > 0 && (
            <p>
              <strong>Desde:</strong>{' '}
              <select value={desde} onChange={(e) => setDesde(e.target.value)}>
                {site.map((p) => <option key={p} value={p}>{p.slice(0, 4)}/{p.slice(4)}</option>)}
              </select>{' '}
              <strong>Hasta:</strong>{' '}
              <select value={hasta} onChange={(e) => setHasta(e.target.value)}>
                {[...site].reverse().map((p) => <option key={p} value={p}>{p.slice(0, 4)}/{p.slice(4)}</option>)}
              </select>{' '}
              <label>
                <input type="checkbox" checked={redownload} onChange={(e) => setRedownload(e.target.checked)} /> volver a
                bajar los que ya están
              </label>
            </p>
          )}
          <p>
            <button onClick={() => run(true)} disabled={running || !site.length || desde > hasta}>
              {running ? 'En curso…' : `Descargar ${toGet} ${toGet === 1 ? 'mes' : 'meses'} y consolidar`}
            </button>{' '}
            <button onClick={() => run(false)} disabled={running || local.size === 0}>Solo consolidar</button>{' '}
            <button onClick={() => load(true)}>Revisar el sitio de nuevo</button>{' '}
            {toGet > 0 && <span className="muted">≈ {Math.ceil((toGet * 6) / 60)} min (pausa de 3 s entre pedidos)</span>}
          </p>
          {desde > hasta && <p className="error-text">«Desde» es posterior a «Hasta».</p>}
          {jobId && <JobWatcher jobId={jobId} />}
          {!jobId && st.last_job && (
            <p className="muted">
              Última ejecución: <StatusBadge status={st.last_job.status} />{' '}
              {(st.last_job.finished_at ?? st.last_job.created_at).slice(0, 16).replace('T', ' ')} (log en Jobs)
            </p>
          )}

          <h3>Meses</h3>
          <table>
            <tbody>
              <tr><th>Descargados</th><td>{tramos(st.local)}</td></tr>
              <tr><th>Faltan (están en el sitio)</th><td>{tramos(st.missing)}</td></tr>
              {st.pending_consolidation.length > 0 && <tr><th>Sin consolidar</th><td>{tramos(st.pending_consolidation)}</td></tr>}
            </tbody>
          </table>
          <p className="muted">Zips: {st.folder} · Parquet: {st.output}</p>
        </>
      )}
    </div>
  )
}
