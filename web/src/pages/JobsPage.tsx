import { useEffect, useState } from 'react'
import { api, type Job } from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'

export function JobsPage() {
  const [jobs, setJobs] = useState<Job[]>([])
  const [error, setError] = useState<string | null>(null)

  async function load() {
    try {
      const result = await api.listJobs()
      setJobs(result)
      setError(null)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  useEffect(() => {
    load()
    const hasActive = () => jobs.some((j) => j.status === 'pending' || j.status === 'running')
    const timer = setInterval(() => {
      if (hasActive()) load()
    }, 1500)
    return () => clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobs.length])

  return (
    <section>
      <h2>Jobs</h2>
      {error && <p className="error-text">{error}</p>}
      <table>
        <thead>
          <tr>
            <th>Type</th>
            <th>Status</th>
            <th>Progress</th>
            <th>Created</th>
            <th>Log</th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((j) => (
            <tr key={j.id}>
              <td>{j.type}</td>
              <td>
                <StatusBadge status={j.status} />
              </td>
              <td>{j.progress_total > 0 ? `${j.progress_current}/${j.progress_total}` : <span className="muted">—</span>}</td>
              <td className="muted">{new Date(j.created_at).toLocaleString()}</td>
              <td>
                {j.log && (
                  <details>
                    <summary>view</summary>
                    <pre className="log">{j.log}</pre>
                  </details>
                )}
              </td>
            </tr>
          ))}
          {jobs.length === 0 && (
            <tr>
              <td colSpan={5} className="muted">
                no jobs yet
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  )
}
