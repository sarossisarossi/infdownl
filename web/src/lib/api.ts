export type DocumentSource = 'bolsa_bulletin' | 'safp_agg' | 'safp_desag' | 'manual_upload'
export type DocumentStatus = 'downloaded' | 'extracted' | 'loaded' | 'error'
export type JobType = 'download_range' | 'process_pending' | 'daily_pipeline' | 'backfill_filesbb'
export type JobStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface Document {
  id: string
  source: DocumentSource
  source_url: string | null
  file_path: string
  business_date: string | null
  status: DocumentStatus
  error_detail: string | null
  created_at: string
  updated_at: string
}

export interface Job {
  id: string
  type: JobType
  params: Record<string, unknown>
  status: JobStatus
  progress_current: number
  progress_total: number
  log: string
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface Schedule {
  enabled: boolean
  cron: string
}

export interface RegressionResult {
  ticker: string
  window: number
  final_pnl: number
  points: import('./RegressionChart').RegressionPoint[]
  trades: import('./RegressionChart').Trade[]
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    headers: init?.body instanceof FormData ? undefined : { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!res.ok) {
    const detail = await res.text()
    throw new Error(`${res.status} ${res.statusText}: ${detail}`)
  }
  return res.json() as Promise<T>
}

export const api = {
  listDocuments(params: { status?: DocumentStatus; source?: DocumentSource } = {}) {
    const qs = new URLSearchParams(params as Record<string, string>).toString()
    return request<Document[]>(`/documents${qs ? `?${qs}` : ''}`)
  },
  reprocessDocument(id: string) {
    return request<Document>(`/documents/${id}/reprocess`, { method: 'POST' })
  },
  uploadDocument(file: File, businessDate?: string) {
    const form = new FormData()
    form.append('file', file)
    if (businessDate) form.append('business_date', businessDate)
    return request<Document>('/documents/upload', { method: 'POST', body: form })
  },

  listJobs(params: { status?: JobStatus; type?: JobType } = {}) {
    const qs = new URLSearchParams(params as Record<string, string>).toString()
    return request<Job[]>(`/jobs${qs ? `?${qs}` : ''}`)
  },
  getJob(id: string) {
    return request<Job>(`/jobs/${id}`)
  },

  triggerDownload(startDate: string, endDate: string) {
    return request<{ job_id: string }>('/pipelines/download', {
      method: 'POST',
      body: JSON.stringify({ start_date: startDate, end_date: endDate }),
    })
  },
  triggerProcess() {
    return request<{ job_id: string }>('/pipelines/process', { method: 'POST' })
  },
  triggerDaily() {
    return request<{ job_id: string }>('/pipelines/daily', { method: 'POST' })
  },
  triggerBackfill() {
    return request<{ job_id: string }>('/pipelines/backfill', { method: 'POST' })
  },

  getSchedule() {
    return request<Schedule>('/schedules')
  },
  updateSchedule(schedule: Schedule) {
    return request<Schedule>('/schedules', { method: 'PUT', body: JSON.stringify(schedule) })
  },

  listTickers() {
    return request<string[]>('/analysis/tickers')
  },
  getRegression(ticker: string, window = 20) {
    const qs = new URLSearchParams({ ticker, window: String(window) }).toString()
    return request<RegressionResult>(`/analysis/regression?${qs}`)
  },
}
