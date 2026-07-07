import { useEffect, useState } from 'react'
import { api, type Schedule } from '../lib/api'
import { JobWatcher } from '../lib/JobWatcher'

function todayIso() {
  return new Date().toISOString().slice(0, 10)
}

export function RunPage() {
  const [startDate, setStartDate] = useState(todayIso())
  const [endDate, setEndDate] = useState(todayIso())
  const [downloadJobId, setDownloadJobId] = useState<string | null>(null)
  const [processJobId, setProcessJobId] = useState<string | null>(null)
  const [dailyJobId, setDailyJobId] = useState<string | null>(null)
  const [backfillJobId, setBackfillJobId] = useState<string | null>(null)

  const [uploadFile, setUploadFile] = useState<File | null>(null)
  const [uploadDate, setUploadDate] = useState('')
  const [uploadResult, setUploadResult] = useState<string | null>(null)

  const [schedule, setSchedule] = useState<Schedule | null>(null)
  const [savingSchedule, setSavingSchedule] = useState(false)

  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.getSchedule().then(setSchedule).catch((e) => setError((e as Error).message))
  }, [])

  async function handleDownload(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    try {
      const { job_id } = await api.triggerDownload(startDate, endDate)
      setDownloadJobId(job_id)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  async function handleProcess() {
    setError(null)
    try {
      const { job_id } = await api.triggerProcess()
      setProcessJobId(job_id)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  async function handleDaily() {
    setError(null)
    try {
      const { job_id } = await api.triggerDaily()
      setDailyJobId(job_id)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  async function handleBackfill() {
    setError(null)
    try {
      const { job_id } = await api.triggerBackfill()
      setBackfillJobId(job_id)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  async function handleUpload(e: React.FormEvent) {
    e.preventDefault()
    if (!uploadFile) return
    setError(null)
    setUploadResult(null)
    try {
      const doc = await api.uploadDocument(uploadFile, uploadDate || undefined)
      setUploadResult(`uploaded as document ${doc.id} (status: ${doc.status})`)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  async function handleScheduleSave() {
    if (!schedule) return
    setSavingSchedule(true)
    setError(null)
    try {
      const updated = await api.updateSchedule(schedule)
      setSchedule(updated)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSavingSchedule(false)
    }
  }

  return (
    <section>
      <h2>Run</h2>
      {error && <p className="error-text">{error}</p>}

      <h3>Daily automation</h3>
      {schedule ? (
        <form className="inline" onSubmit={(e) => e.preventDefault()}>
          <label>
            Enabled
            <input
              type="checkbox"
              checked={schedule.enabled}
              onChange={(e) => setSchedule({ ...schedule, enabled: e.target.checked })}
            />
          </label>
          <label>
            Cron (min hour day month day-of-week)
            <input
              type="text"
              value={schedule.cron}
              onChange={(e) => setSchedule({ ...schedule, cron: e.target.value })}
              size={20}
            />
          </label>
          <button className="primary" type="button" onClick={handleScheduleSave} disabled={savingSchedule}>
            {savingSchedule ? 'saving…' : 'Save'}
          </button>
        </form>
      ) : (
        <p className="muted">loading schedule…</p>
      )}

      <h3>Download a date range</h3>
      <form className="inline" onSubmit={handleDownload}>
        <label>
          Start date
          <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
        </label>
        <label>
          End date
          <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
        </label>
        <button className="primary" type="submit">
          Download
        </button>
      </form>
      {downloadJobId && <JobWatcher jobId={downloadJobId} />}

      <h3>Process pending documents</h3>
      <form className="inline" onSubmit={(e) => e.preventDefault()}>
        <button className="primary" type="button" onClick={handleProcess}>
          Extract + load all pending
        </button>
      </form>
      {processJobId && <JobWatcher jobId={processJobId} />}

      <h3>Daily pipeline</h3>
      <form className="inline" onSubmit={(e) => e.preventDefault()}>
        <button className="primary" type="button" onClick={handleDaily}>
          Download today &amp; process
        </button>
      </form>
      {dailyJobId && <JobWatcher jobId={dailyJobId} />}

      <h3>Backfill existing archive</h3>
      <form className="inline" onSubmit={(e) => e.preventDefault()}>
        <button className="secondary" type="button" onClick={handleBackfill}>
          Rescan filesbb for unregistered files
        </button>
      </form>
      {backfillJobId && <JobWatcher jobId={backfillJobId} />}

      <h3>Upload a bulletin manually</h3>
      <form className="inline" onSubmit={handleUpload}>
        <label>
          PDF file
          <input type="file" accept="application/pdf" onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)} />
        </label>
        <label>
          Business date
          <input type="date" value={uploadDate} onChange={(e) => setUploadDate(e.target.value)} />
        </label>
        <button className="primary" type="submit" disabled={!uploadFile}>
          Upload
        </button>
      </form>
      {uploadResult && <p className="muted">{uploadResult}</p>}
    </section>
  )
}
