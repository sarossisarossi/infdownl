import { useEffect, useState } from 'react'
import { api, type Job } from './api'
import { StatusBadge } from './StatusBadge'

/** Polls a single job until it finishes. Used inline on the Run page right
 * after triggering a pipeline, so the user sees progress without switching
 * to the Jobs tab. */
export function JobWatcher({ jobId }: { jobId: string }) {
  const [job, setJob] = useState<Job | null>(null)

  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout>

    async function poll() {
      try {
        const j = await api.getJob(jobId)
        if (cancelled) return
        setJob(j)
        if (j.status === 'pending' || j.status === 'running') {
          timer = setTimeout(poll, 1000)
        }
      } catch {
        if (!cancelled) timer = setTimeout(poll, 2000)
      }
    }
    poll()

    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [jobId])

  if (!job) return <div className="job-inline muted">starting job {jobId}…</div>

  return (
    <div className="job-inline">
      <div>
        <strong>{job.type}</strong> <StatusBadge status={job.status} />{' '}
        {job.progress_total > 0 && (
          <span className="muted">
            {job.progress_current}/{job.progress_total}
          </span>
        )}
      </div>
      {job.log && <pre className="log">{job.log}</pre>}
    </div>
  )
}
