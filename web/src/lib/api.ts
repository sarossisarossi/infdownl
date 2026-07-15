export type DocumentSource = 'bolsa_bulletin' | 'safp_agg' | 'safp_desag' | 'manual_upload'
export type DocumentStatus = 'downloaded' | 'extracted' | 'loaded' | 'error'
export type JobType =
  | 'download_range'
  | 'process_pending'
  | 'daily_pipeline'
  | 'backfill_filesbb'
  | 'load_dividendos'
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

export interface TypeCount {
  code: string
  count: number
}

export interface DividendsSummary {
  dividends: number
  corporate_actions: number
  manual_review_pending: number
  fx_pending: number
  unresolved_counterparties: number
  dividend_overrides: number
  corporate_action_overrides: number
  by_dividend_type: TypeCount[]
  by_action_type: TypeCount[]
}

export interface DividendRow {
  id: number
  nemo: string
  tipo: string
  descrip_vc: string
  fec_lim: string
  fec_pago: string | null
  declared_currency: string | null
  declared_amount: number | null
  paid_amount: number | null
  fx_pending: boolean
  num_acc_ant: number
  num_acc_der: number
  num_acc_nue: number
  pre_ant_vc: number
  pre_ex_vc: number
  dedup_seq: number
  source_file: string
  classification_source: string
}

export interface DividendList {
  total: number
  rows: DividendRow[]
}

export interface DividendCreate {
  nemo: string
  tipo: string
  descrip_vc: string
  fec_lim: string
  fec_pago?: string
  declared_currency?: string
  declared_amount?: number
  paid_amount?: number
}

export interface DividendFilters {
  nemo?: string
  tipo?: string
  date_from?: string
  date_to?: string
  fx_pending?: boolean
  source?: string
  limit?: number
  offset?: number
}

export interface CorporateActionRow {
  id: number
  nemo: string
  action_type: string
  descrip_vc: string
  fec_lim: string
  fec_pago: string | null
  ratio_new: number | null
  ratio_old: number | null
  counterparty_nemo: string | null
  counterparty_resolved: boolean
  classification_source: string
  reviewed_at: string | null
  source_file: string
}

export interface CorporateActionList {
  total: number
  rows: CorporateActionRow[]
}

export interface CorporateActionReviewRequest {
  action_type?: string
  ratio_new?: number
  ratio_old?: number
  counterparty_nemo?: string
}

export interface DividendOverride {
  descrip_norm: string
  tipo_code: string
  declared_currency: string | null
  declared_amount: number | null
  note: string | null
  created_at: string
}

export interface CorporateActionOverride {
  descrip_norm: string
  action_type_code: string
  ratio_new: number | null
  ratio_old: number | null
  counterparty_nemo: string | null
  note: string | null
  created_at: string
}

export interface DividendTypeCodes {
  dividend_types: string[]
  corporate_action_types: string[]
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

  triggerLoadDividendos() {
    return request<{ job_id: string }>('/pipelines/load_dividendos', { method: 'POST' })
  },

  getDividendsSummary() {
    return request<DividendsSummary>('/dividends/summary')
  },
  listDividendNemos() {
    return request<string[]>('/dividends/nemos')
  },
  getDividendTypes() {
    return request<DividendTypeCodes>('/dividends/types')
  },
  listDividends(filters: DividendFilters = {}) {
    const params = Object.fromEntries(
      Object.entries(filters).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]),
    )
    const qs = new URLSearchParams(params).toString()
    return request<DividendList>(`/dividends${qs ? `?${qs}` : ''}`)
  },
  createDividend(body: DividendCreate) {
    return request<DividendRow>('/dividends', { method: 'POST', body: JSON.stringify(body) })
  },
  listCorporateActions(params: { nemo?: string; action_type?: string; pending_only?: boolean; limit?: number; offset?: number } = {}) {
    const entries = Object.entries(params).filter(([, v]) => v !== undefined && v !== '')
    const qs = new URLSearchParams(Object.fromEntries(entries.map(([k, v]) => [k, String(v)]))).toString()
    return request<CorporateActionList>(`/dividends/corporate-actions${qs ? `?${qs}` : ''}`)
  },
  reviewCorporateAction(id: number, body: CorporateActionReviewRequest) {
    return request<CorporateActionRow>(`/dividends/corporate-actions/${id}/review`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    })
  },
  listDividendOverrides() {
    return request<DividendOverride[]>('/dividends/overrides')
  },
  createDividendOverride(body: { descrip: string; tipo_code: string; declared_currency?: string; declared_amount?: number; note?: string }) {
    return request<DividendOverride>('/dividends/overrides', { method: 'POST', body: JSON.stringify(body) })
  },
  deleteDividendOverride(descripNorm: string) {
    const qs = new URLSearchParams({ descrip_norm: descripNorm }).toString()
    return fetch(`/api/dividends/overrides?${qs}`, { method: 'DELETE' }).then((res) => {
      if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
    })
  },
  listCorporateActionOverrides() {
    return request<CorporateActionOverride[]>('/dividends/corporate-actions/overrides')
  },
  createCorporateActionOverride(body: {
    descrip: string
    action_type_code: string
    ratio_new?: number
    ratio_old?: number
    counterparty_nemo?: string
    note?: string
  }) {
    return request<CorporateActionOverride>('/dividends/corporate-actions/overrides', {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },
  deleteCorporateActionOverride(descripNorm: string) {
    const qs = new URLSearchParams({ descrip_norm: descripNorm }).toString()
    return fetch(`/api/dividends/corporate-actions/overrides?${qs}`, { method: 'DELETE' }).then((res) => {
      if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
    })
  },

  listTickers() {
    return request<string[]>('/analysis/tickers')
  },
  getRegression(ticker: string, window = 20) {
    const qs = new URLSearchParams({ ticker, window: String(window) }).toString()
    return request<RegressionResult>(`/analysis/regression?${qs}`)
  },
}
