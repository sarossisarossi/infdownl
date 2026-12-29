export type DocumentSource = 'bolsa_bulletin' | 'safp_agg' | 'safp_desag' | 'manual_upload'
export type DocumentStatus = 'downloaded' | 'extracted' | 'loaded' | 'error'
export type JobType =
  | 'download_range'
  | 'process_pending'
  | 'daily_pipeline'
  | 'backfill_filesbb'
  | 'load_dividendos'
  | 'safp_download'
  | 'monthly_returns' | 'eodhd_eod' | 'eodhd_div' | 'eodhd_bulk' | 'options_snapshot' | 'automation' | 'eodhd_fund' | 'afp_consolidate' | 'afp_agregada' | 'analisis_monto'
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

export type SafpState = 'al_dia' | 'descargando' | 'pendiente' | 'error'
export interface SafpStatus {
  state: SafpState
  message: string
  cron: string
  next_run: string | null
  folder: string
  files: number
  first_file: string | null
  last_file: string | null
  recent: { date: string; state: 'ok' | 'sin_dato' | 'pendiente' }[]
  last_job: Job | null
  last_success_at: string | null
  parquet: { exists: boolean; rows: number; last_date: string | null; size_mb: number; tipos: string[]; up_to_date: boolean }
}

export interface SafpPricePoint {
  fecha: string
  moneda: string
  precio: number | null
  c5: number | null
  c6: number | null
  c7: number | null
  c8: string | null
  precio_safp?: number | null // lo publicado por SAFP si el precio fue corregido a mano
  corregido?: boolean
}

export interface SafpAdjustedPoint extends SafpPricePoint {
  factor: number
  precio_ajustado: number | null
  factor_div: number
  precio_ajustado_div: number | null
  origen: string
  precio_origen: number | null
}
export interface SafpAdjustingEvent {
  fec_lim: string
  action_type: string
  descrip: string
  ratio_new: number | null
  ratio_old: number | null
  multiplier: number | null
  applied: boolean
  reason: string | null
  effective_from: string | null
  nemo: string
  categoria: 'accion' | 'dividendo' | 'emision'
  monto: number | null
  precio_cum: number | null
  heredado_de: string | null
}
export interface SafpSplice {
  pred: string
  succ: string
  fec_lim: string
  ratio_new: number
  ratio_old: number
  descrip: string
  empalmado: boolean
  reason: string | null
  razon_empalme: number | null
}
export interface SafpAdjusted {
  prices: SafpAdjustedPoint[]
  events: SafpAdjustingEvent[]
  splices: SafpSplice[]
}

export interface SafpCanje {
  pred: string
  succ: string
  fec_lim: string
  ratio_new: number
  ratio_old: number
  descrip: string
  pred_en_parquet: boolean
  succ_en_parquet: boolean
  pred_ultimo: string | null
  succ_primero: string | null
  alias: boolean
  renombre: boolean
}

export interface SafpAlias {
  id: number
  old_nemo: string
  new_nemo: string
  last_date: string
  note: string | null
  created_at: string
  revoked_at: string | null
}
export interface SafpPriceSpike {
  nemo: string
  fecha: string
  dias: number
  precio_safp: number
  precio_anterior: number
  fecha_anterior: string
  precio_siguiente: number
  fecha_siguiente: string
  salto: number
  sugerido: number | null
  motivo: string
}
export interface SafpPriceOverride {
  id: number
  nemo: string
  fecha: string
  action: 'replace' | 'exclude'
  precio: number | null
  precio_original: number | null
  note: string | null
  created_at: string
  revoked_at: string | null
}
export interface SafpEndDateCandidate {
  nemo: string
  end_date: string
  precio: number
  dias_congelado: number
  primer_dia: string
}
export interface SafpEndDate {
  nemo: string
  end_date: string
  origin: string
}
export interface MonthlyReturn {
  nemo: string
  mes: string
  retorno_total: number
  fecha_ini: string
  fecha_fin: string
  precio_ini: number
  precio_fin: number
  n_dias: number
  n_cambios: number
  origen: string | null
}
export type ReturnsSource = 'eodhd' | 'consolidada' | 'boletin' | 'afp'
export interface SourceSide { px_ini: number; px_fin: number; factor: number }
export interface SourcesCompare {
  comparados: number
  difieren: number
  nemos: string[]
  filas: { nemo: string; mes: string; eodhd: SourceSide; boletin: SourceSide; diferencia: number; n_cambios_boletin: number }[]
}
export interface SourceNemo {
  nemo: string
  fechas: string[]
  boletin: number[]
  eodhd: number[]
  dias: {
    fecha: string; fecha_ant: string; bol_ant: number; bol: number; eod_ant: number | null; eod: number | null
    factor_bol: number; factor_eod: number; diferencia: number; explicacion: string
    ref_bol: number; ref_eod: number | null
    eventos: { tipo: string; descrip: string; aplicado: boolean; motivo: string | null }[]
    derechos: { nemo: string; ratio: number; desde: string; hasta: string; primero: number; ultimo: number; medio: number | null } | null
  }[]
}
export interface RightsSide { estado: 'aplicado' | 'a mano' | 'revisar' | 'no aplicado'; valor: number | null; precio: number | null; detalle: string | null }
export interface RightsIssue {
  nemo: string; fec_lim: string; fec_pago: string | null; descrip: string; n: number | null; strike: number | null
  valor_manual: number | null; nota: string | null; boletin: RightsSide | null; afp: RightsSide | null
}
export interface ReturnsSummary {
  nemos: string[]
  meses: string[]
  filas: number
  computed_at: string | null
  next_run: string | null
}
export interface SafpRenameCandidate {
  old_nemo: string
  new_nemo: string
  last_date: string
  first_new: string
  price_old: number
  price_new: number
  diff: number
  confidence: 'alta' | 'media' | 'baja'
  frozen_rows: number
}

export type QualityState = 'bien' | 'revisar' | 'detalle' | 'inactiva'
export interface SafpQualityRow {
  nemo: string
  estado: QualityState
  puntaje: number
  registros: number
  desde: string | null
  hasta: string | null
  razones: string[]
  saltos_25: number
  saltos_50: number
  max_ret_dia: number | null
  max_ret_5d: number | null
  max_ret_5d_fecha: string | null
  max_gap_dias: number | null
  racha_repetida: number
  repetido_al_final: number
  eventos_aplicados: number
  eventos_sin_aplicar: number
  empalmes: number
  top_saltos: { fecha: string; ret: number; antes: number; despues: number; tipo: 'pico' | 'escalon' }[]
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
  excluded?: boolean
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
  allow_duplicate?: boolean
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
  num_acc_ant?: number
  num_acc_der?: number
  num_acc_nue?: number
  dedup_seq?: number
  captured_at?: string | null
  excluded?: boolean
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

export interface EvolutionLot {
  key: string
  ticker: string
  osa_name: string
  qty: number
  fec_lim: string
  fec_pago: string
  descrip: string
  ratio_new: number
  ratio_old: number
  ratio_source: string
  strike: number | null
  currency: string | null
  strike_source: string | null
  exercised: boolean
  nemo: string
  target?: string
  itm?: boolean | null
  price?: number | null
  price_date?: string | null
  auto_note?: string | null
}

export interface EvolutionRow {
  date: string
  ticker: string
  kind: string
  label: string
  description: string
  calculated: boolean
  unavailable: boolean
  delta_shares: Record<string, number>
  delta_osa: number
  delta_cash: Record<string, number>
  holdings: Record<string, number>
  osa: number
  cash: Record<string, number>
  notes: string[]
  lot: EvolutionLot | null
}

export interface InvestmentEvolution {
  ticker: string
  start_date: string
  initial_shares: number
  tickers: string[]
  currencies: string[]
  rows: EvolutionRow[]
  lots: EvolutionLot[]
  final: { holdings: Record<string, number>; osa: number; cash: Record<string, number> }
}

export interface ManualRegistry {
  version: number
  generated_at: string
  stocks: { nemo: string; start_date: string }[]
  dividends: { nemo: string; fec_lim: string; descrip_vc: string; created: boolean; declared_currency: string | null; declared_amount: number | null; paid_amount: number | null }[]
  corporate_actions: { nemo: string; fec_lim: string; descrip_vc: string; created: boolean; action_type: string; ratio_new: number | null; ratio_old: number | null; counterparty_nemo: string | null }[]
  [section: string]: unknown
}

export interface ManualEntries {
  stocks: { id: number; nemo: string; dividends: number; corporate_actions: number; prices: number }[]
  dividends: { id: number; nemo: string; fec_lim: string; descrip_vc: string; declared_amount: number | null; declared_currency: string | null; paid_amount: number | null }[]
  corporate_actions: { id: number; nemo: string; fec_lim: string; descrip_vc: string; action_type: string; counterparty_nemo: string | null; ratio_new: number | null; ratio_old: number | null }[]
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

export interface EodhdExchange {
  code: string
  name: string | null
  operating_mic: string | null
  country: string | null
  currency: string | null
  country_iso2: string | null
  country_iso3: string | null
  first_seen_at: string
  last_seen_at: string
  removed_at: string | null
  n_symbols: number
  n_delisted: number
  symbols_fetched_at: string | null
}

export interface EodhdSymbol {
  exchange_code: string
  code: string
  name: string | null
  country: string | null
  exchange: string | null
  currency: string | null
  type: string | null
  isin: string | null
  delisted: boolean | null
  first_seen_at: string
  last_seen_at: string
  removed_at: string | null
}

export interface EodhdRefreshResult {
  fetched_at: string
  exchange_code?: string
  n_total: number
  n_new: number
  n_updated: number
  n_removed: number
  n_reappeared: number
  n_delisted?: number | null
}

export interface EodhdEodCounts {
  active: number
  delisted: number
  downloaded: number
  with_data: number
  with_invalid: number
  active_pending: number
  delisted_pending: number
}

export interface EodhdEodStatus {
  exchange_code: string
  code: string
  name: string | null
  delisted: boolean | null
  fetched_at: string
  ok_at: string | null
  n_rows: number
  first_date: string | null
  last_date: string | null
  error: string | null
  n_invalid?: number | null
}

export type EodhdKind = 'eod' | 'div'

export interface EodhdDividend {
  date: string
  seq: number
  value: number | null
  unadjusted_value: number | null
  currency: string | null
  declaration_date: string | null
  record_date: string | null
  payment_date: string | null
  period: string | null
  invalid: string[]
  first_seen_at: string
  last_seen_at: string
  removed_at: string | null
}

export interface EodhdEodPrice {
  date: string
  open: number | null
  high: number | null
  low: number | null
  close: number | null
  adjusted_close: number | null
  volume: number | null
}

export type EodhdBulkKind = 'eod' | 'dividends' | 'splits'

export interface EodhdBulkBody {
  exchange_code: string
  start: string
  end?: string | null
  kinds: EodhdBulkKind[]
  skip_downloaded: boolean
  use_calendar: boolean
}

export interface EodhdBulkPlan {
  calendar: string
  n_days: number
  first_day: string | null
  last_day: string | null
  kinds: EodhdBulkKind[]
  n_requests: number
  n_skipped: number
  n_calls: number
  minutes: number
}

export interface EodhdBulkStatus {
  exchange_code: string
  kind: EodhdBulkKind
  date: string
  fetched_at: string
  ok_at: string | null
  n_rows: number
  n_new: number
  error: string | null
}

export interface EodhdQuota {
  used: number
  daily_limit: number
  extra_limit: number
  remaining: number
  date: string | null
  renewed: boolean // ya pasó la medianoche GMT y EODHD aún muestra el contador del día anterior
  counter_date: string | null
  next_reset: string // ISO, próxima medianoche GMT
}

// --- Fundamentales EODHD (pestaña EODHD › Fundamentales, solo lectura) ---
export type FundScope = 'chile' | 'listed' | 'delisted'
export type FundProblem = 'error' | 'no_data' | 'empty' | 'unloaded' | 'short' | 'unbalanced' | 'reused' | 'gaps'
export interface FundGaps {
  rows: { exchange_code: string; code: string; name: string | null; missing: Partial<Record<'income_statement' | 'balance_sheet', string[]>> }[]
  text: string // una línea por empresa, para mandar a EODHD
}
export type FundStatement = 'income_statement' | 'balance_sheet' | 'cash_flow'

export interface FundScopeStatus {
  scope: FundScope
  total: number
  done: number
  with_data: number
  no_data: number
  error: number
  pending: number
  calls: number
  unloaded: number
  last_fetch: string | null
  days: number
}

export interface FundStatus {
  scopes: FundScopeStatus[]
  quota: EodhdQuota | null
  quota_error: string | null
  problems: Record<FundProblem, number>
  raw_dir: string
}

export interface FundCompany {
  exchange_code: string
  code: string
  name: string | null
  type: string | null
  delisted: boolean | null
  sector: string | null
  industry: string | null
  status: string | null
  http_code: number | null
  attempts: number | null
  n_periods: number | null
  first_period: string | null
  last_period: string | null
  fetched_at: string | null
  error: string | null
  market_cap: number | null
  currency: string | null
}

export type FundRecord = Record<string, unknown>

export interface FundCompanyDetail {
  symbol: FundRecord | null
  download: FundRecord | null
  general: FundRecord | null
  snapshot: FundRecord | null
  shares: FundRecord[]
  earnings: FundRecord[]
  statements: { statement: FundStatement; period_type: 'yearly' | 'quarterly'; n: number; first: string; last: string }[]
}

export interface FundCounts {
  active: number
  delisted: number
  downloaded: number
  with_data: number
  no_data: number
  errors: number
  active_pending: number
  delisted_pending: number
}

export interface FundReportedRow {
  exchange_code: string
  code: string
  name: string | null
  report_date: string | null
  period_end: string | null
  before_after_market: string | null
  status: string | null
  ok_at: string | null
  last_period: string | null
  up_to_date: boolean
}
export interface FundReported {
  calendar_calls: number
  reported: number // reportes US/SN en el calendario (incluye fondos, deslistadas, etc.)
  rows: FundReportedRow[] // solo empresas vigentes del universo
}

export interface FundUpdateRow {
  exchange_code: string
  code: string
  name: string | null
  report_date: string | null
  before_after_market: string | null
  target_period: string
  source: string
  ok_at: string | null
  last_income: string | null
  last_balance: string | null
  attempts: number
  last_attempt: string | null
  situation: 'por_bajar' | 'falta' | 'espera' | 'sin_respuesta' | 'sin_datos' | 'sin_ficha' | 'al_dia'
  next_try: string | null
}
export interface FundUpdates {
  start: string
  end: string
  expected_sn: string
  calendar_calls: number
  reported: number
  counts: Record<string, number>
  rows: FundUpdateRow[]
  label: Record<string, string>
  to_refresh: number
  calls: number
  retry_days: number
  max_attempts: number
}
export interface FundNews {
  exchange_code: string
  code: string
  name: string | null
  n_periods: number
  last_period: string
  seen_at: string
  statements: string[]
}

export interface IntradayAnomaly {
  code: string; interval: string; ts: number; day: string; kind: 'fuera_de_escala' | 'pico' | 'salto_nivel'
  session: 'pre' | 'regular' | 'post'; ret: number; price_prev: number; price: number; eod_close: number | null
  volume: number; status: 'nuevo' | 'reportado' | 'descartado'; note: string | null
}
export interface IntradayQualitySummary { total: number; tickers: number; rows: { kind: string; session: string; status: string; n: number }[] }
export interface IntradayQualityDay {
  day: string; role: 'anterior' | 'salto' | 'siguiente'; n: number; t: number[]; minute: number[]; c: number[]; h: number[]; l: number[]; v: number[]
  eod_close: number | null; eod_volume: number | null; volume_1m: number
  anomalies: { ts: number; kind: string; ret: number; status: string }[]
}
export interface IntradayQualityContext { code: string; interval: string; ts: number; day: string; days: IntradayQualityDay[] }
export type IntradayInterval = '1m' | '5m' | '1h'
export interface IntradayStatus {
  dir: string
  disk_free_gb: number
  disk_total_gb: number
  windows: { interval: string; status: string; windows: number; rows: number; tickers: number; calls: number; last: string | null }[]
  quota: { remaining?: number; daily_limit?: number; used?: number; next_reset?: string; error?: string } | null
  groups: Record<string, { interval: IntradayInterval; min_liq: number; max_liq: number | null }>
  cost: number
  spans: Record<string, number>
  daily_cap: number
  used_today: number
}
export interface IntradayPlanBody {
  interval: IntradayInterval
  start?: string | null
  end?: string | null
  min_liq: number
  max_liq?: number | null
  codes?: string[] | null
  limit_tickers?: number | null
  daily_cap?: number | null
}
export interface IntradayPlan {
  interval: string
  start: string
  end: string
  tickers: number
  windows: number
  calls: number
  est_gb: number
  universe: number
  last_closed: string
  days_of_quota: number | null
  daily_cap?: number
  skipped_windows: number
  saved_calls: number
  remaining: number | null
}
export interface IntradayCoverageRow {
  code: string
  done: number
  empty: number
  error: number
  rows: number
  first: string | null
  last: string | null
  fetched_at: string | null
  error_text: string | null
}
export interface IntradaySeries {
  code: string
  interval: string
  shown: string
  adjusted: boolean
  intervals: string[]
  n: number
  t: number[]
  o: number[]
  h: number[]
  l: number[]
  c: number[]
  v: number[]
}

export interface FundDownloadBody {
  exchange_code: string
  codes?: string[]
  scope?: 'active' | 'delisted' | 'all'
  skip_downloaded?: boolean
  limit?: number // con scope: solo las N primeras pendientes (vigentes: más transadas primero)
}

export interface FundStatementRows {
  key_columns: string[]
  rows: FundRecord[]
}

export interface EodhdSplit {
  exchange_code: string
  code: string
  date: string
  split: string | null
  ratio_new: number | null
  ratio_old: number | null
  first_seen_at: string
}

export interface EodhdFetch extends EodhdRefreshResult {
  id: number
  kind: 'exchanges' | 'symbols'
  exchange_code: string | null
}

// Peticiones en curso (para el cursor de espera y la ruedita). Las consultas periódicas de progreso se piden
// con `quiet` y no cuentan, para que el cursor no parpadee durante una descarga larga.
let inflight = 0
const busyListeners = new Set<(n: number) => void>()
export function onBusyChange(fn: (n: number) => void): () => void {
  busyListeners.add(fn)
  return () => { busyListeners.delete(fn) }
}
const setInflight = (d: number) => {
  inflight += d
  busyListeners.forEach((fn) => fn(inflight))
}

// ---- AFP (carteras): pestañas Consolidar y Consultar
export interface AfpFile { key: string; status: 'new' | 'changed' | 'unchanged'; size_mb: number; rows: number | null; processed_at: string | null }
export interface AfpHistory { timestamp: string; new: string[]; replaced: string[]; rows_added: number; total_rows: number }
export interface AfpStatus {
  root: string
  output: string
  root_exists: boolean
  folders: string[]
  files: AfpFile[]
  missing: string[]
  pending: number
  parquet: { rows: number; size_mb: number; modified: number; first_date: string | null; last_date: string | null; manifest: string } | null
  history: AfpHistory[]
  last_job: Job | null
  running: boolean
}
export interface AfpValues { afp: string[]; fondo: string[]; instrumento: string[]; fechas: string[] }
export interface AfpFilters { afp: string[]; fondo: string[]; instrumento: string[]; fecha: string; texto: string }
export interface AfpRow {
  fecha: string; afp: string; tipo_de_fondo: string; tipo_de_instrumento: string; nemotecnico_del_instrumento: string | null
  nombre_del_emisor: string | null; nacionalidad_del_emisor: string | null; unidad_de_reajuste_de_moneda: string | null
  unidades: number | null; precio: number | null; inversion: number | null; grupo_economico: string | null
}
export interface AfpQueryResult {
  filters: Record<string, string[]>
  rows: number
  months: string[] // meses del período con datos ('YYYY-MM')
  // la inversión es un saldo a fin de mes en pesos: último mes, primer mes y promedio de los totales mensuales
  inversion_last: number | null
  inversion_first: number | null
  inversion_avg: number | null
  by_afp: { afp: string; filas: number; inversion_last: number | null; inversion_first: number | null; inversion_avg: number }[]
  preview: AfpRow[]
  excel_limit: number
}

export type AfpPivotRows = 'afp' | 'fondo' | 'afp_fondo' | 'nemo'
export type AfpPivotValue = 'inversion' | 'unidades' | 'precio'
export interface AfpPivot {
  filters: Record<string, string[]>
  dims: string[]
  months: string[] // 'YYYY-MM'
  rows: { key: (string | null)[]; values: Record<string, number | null> }[]
  total: Record<string, number> // solo para sumas (inversión, unidades)
  truncated: number
}

export interface AfpAgregadaStatus {
  folder: string
  output: string
  local: string[] // AAAAMM descargados
  pending_consolidation: string[]
  parquet: { rows: number; size_mb: number; modified: number } | null
  site: string[] | null // meses disponibles en el sitio
  site_error: string | null
  missing: string[] // en el sitio y no descargados
  last_job: Job | null
  running: boolean
}
export interface AfpCuadro {
  tema: number
  titulo: string
  desde: string // 'YYYY-MM'
  hasta: string
  meses: number
  secciones: { value: string; label: string }[]
  medidas: string[]
  columnas: string[]
}
export interface AfpSerieQuery {
  tema: number; seccion: string; medida: string | null; columnas: string[]; desde: string | null; hasta: string | null; texto: string | null
}
export interface AfpSerie {
  tema: number
  titulo: string
  subtitulo: string | null
  medida: string
  months: string[]
  columnas: string[]
  rows: { etiqueta: string; columna: string; values: Record<string, number> }[]
  truncated: boolean
  n_rows: number
}
export interface AfpRankingItem {
  nemo: string
  emisor: string | null
  inversion: number // $ (0 en faltantes)
  bench_ind: number | null // peso en la industria sin esta AFP, %
  bench_prom: number | null // peso promedio de las AFP del mes, %
}
export interface AfpRankingPanel {
  afp: string // código ('hab'…) o 'total'
  total_fondo: number // $ (pesos)
  total_acc: number
  items: AfpRankingItem[]
  faltantes: AfpRankingItem[] // acciones del benchmark que esta AFP no tiene
  activo_ind: number | null // inversión activa vs industria sin ella, %
  activo_prom: number | null // vs promedio simple de las AFP del mes, %
}
export interface AfpActivoSerie { fondo: string; meses: string[]; afps: Record<string, { ind: (number | null)[]; prom: (number | null)[] }> }
export interface AfpRanking { fondo: string; mes: string; meses: string[]; fondos: string[]; afps: AfpRankingPanel[]; total: AfpRankingPanel }
export interface AfpAgregadaRun { desde: string | null; hasta: string | null; download: boolean; redownload: boolean; consolidate: boolean; rebuild: boolean }

/** CSV de la inversión activa guardada: 'resumen' (por AFP y mes) o 'acciones' (peso activo por acción). */
// AFP › Rentabilidad: cartera de acciones a inicio de mes valorizada a fin de mes (mismos nominales)
export interface AfpRentSub {
  tipo: string; tipo_label: string; nemo: string; descrip: string | null; fec_lim: string | null
  nominales: number | null; px_fin: number | null; valor: number | null; nota: string | null
}
export interface AfpRentRow {
  nemo: string; emisor: string | null; n0: number; p0: number; n1: number; p1: number | null; div_ps: number
  dividendos: number; derechos: number; v0: number; v1: number | null; retorno: number | null; peso: number | null
  aporte: number | null; nota: string | null; sin_precio: boolean; subs: AfpRentSub[]
  fuente_ini: string | null; fuente_fin: string | null
}
export interface AfpRentPanel {
  afp: string; fecha_ini: string; fecha_fin: string; valor_ini: number; valor_fin: number; dividendos: number
  eventos: number; retorno: number | null; cobertura: number | null; n_sin_precio: number; rows: AfpRentRow[]
  fuentes: Record<FuenteCod, number | null> | null
}
export interface AfpRentIpsa { fecha_ini: string; valor_ini: number; fecha_fin: string; valor_fin: number; retorno: number }
export interface AfpRent { fondo: string; mes: string; meses: string[]; fondos: string[]; afps: AfpRentPanel[]; total: AfpRentPanel; ipsa: AfpRentIpsa | null }
export interface AfpRentSerie { fondo: string; meses: string[]; afps: Record<string, (number | null)[]>; ipsa: (number | null)[] }

export interface MercadoRow {
  key: string; group: string; calc: boolean; name: string; in_list: boolean; delisted: boolean
  ok_at: string | null; error: string | null; n_rows: number; first_date: string | null; last_date: string | null
  last: number | null; var_1d: number | null; var_1m: number | null; var_ytd: number | null; var_12m: number | null
}

export function mercadoExportUrl(keys: string[], freq: 'diaria' | 'mensual', desde?: string, sep = ';', hasta?: string): string {
  const q = new URLSearchParams({ keys: keys.join(','), freq, sep })
  if (desde) q.set('desde', desde)
  if (hasta) q.set('hasta', hasta)
  return `/api/eodhd/mercado/export?${q}`
}

export interface MercadoDiaria {
  key: string; fechas: string[]; valores: number[]
  stats?: { inicio: string; valor_inicio: number; fin: string; valor_fin: number; variacion: number | null
    anual: number | null; max: number; fecha_max: string; min: number; fecha_min: string; vol_anual: number | null; n: number }
}

export interface MontoExchange {
  code: string; name: string | null; currency: string | null; n_codes: number; built: boolean; stale: boolean
  built_at?: string; n_rows?: number; source?: string | null; semanal?: boolean
}
export interface MontoSub { bolsa: string; n_codes: number; share: number; principal: boolean }
export interface MontoResumen {
  periodos: string[]; sectores: string[]; total: number[]; dias: number[]; diario: (number | null)[]
  monto: Record<string, number[]>; share: Record<string, number[]>; n: Record<string, number[]>
  share_prom: Record<string, number>; n_codes: number
}
export interface MontoTop {
  periodo: string; sector: string | null; total: number; total_sector: number; n_codes: number
  rows: { code: string; nombre: string | null; sector: string; bolsa: string; monto: number; dias: number; max_dia: number
    share_sector: number | null; share_total: number | null; monto_total: number; n_atipicos: number }[]
}
type MontoQ = { bolsas?: string[]; freq?: 'anual' | 'mensual'; desde?: string; hasta?: string; limpio?: string }
const montoQs = (q: MontoQ & Record<string, string | string[] | undefined>) => {
  const u = new URLSearchParams()
  Object.entries(q).forEach(([k, v]) => { if (v !== undefined && v !== '') u.set(k, Array.isArray(v) ? v.join(',') : v) })
  return u.toString()
}
export function montoExportUrl(ex: string, q: MontoQ & { tabla: 'sector' | 'accion' }): string {
  return `/api/analisis/monto/${encodeURIComponent(ex)}/export?${montoQs({ ...q, sep: ';' })}`
}

/** Señal semanal por sector (app/analisis/senal_semanal.py). */
export interface SemStat {
  n: number; k: number; p: number | null; lo: number | null; hi: number | null; p_lado: number | null
  base: number | null; n_ret: number; ret: number | null; hit: number | null; t: number | null; ret_base: number | null
}
export type SemDir = 'alto' | 'bajo'
export interface SemActual {
  sector: string; share: number | null; normal: number | null; sd: number | null; z: number | null; dir: SemDir | null
  racha: number; n_acc: number; ret: number | null; exceso: number | null; z_parcial: number | null
  poco_peso?: boolean; peso?: number | null
  share_parcial: number | null; bucket?: string; p_sector?: SemStat; p_bucket?: SemStat; p_racha?: SemStat
}
export interface SemRetStats { n_ret: number; ret: number | null; hit: number | null; t: number | null }
export interface SemBucket extends SemRetStats { bucket: string; n: number; p_alto: number | null; p_bajo: number | null; z_sig: number | null }
export interface SemRacha extends SemRetStats { dir: SemDir; racha: number; n: number; p: number | null; lo: number | null; hi: number | null }
type SemTrio = { est: SemStat; prueba: SemStat; todo: SemStat }
export interface SemSenal {
  desde: string; desde_sugerido: string; min_peso?: number; poco_peso?: string[]; corte: string; ventana: number; umbral: number; ultima: string | null
  parcial: string | null; parcial_ult: string | null; primera: string; n_semanas: { est: number; prueba: number }
  sectores: string[]; actual: SemActual[]
  persistencia: { sector: string; alto: SemTrio; bajo: SemTrio }[]
  buckets: { est: SemBucket[]; prueba: SemBucket[] }; rachas: { est: SemRacha[]; prueba: SemRacha[] }
  vista: { semanas: string[]; z: Record<string, (number | null)[]>; share: Record<string, (number | null)[]>
    normal: Record<string, (number | null)[]>; exceso: Record<string, (number | null)[]>; mercado: (number | null)[] }
}
export interface SemTop {
  semana: string; sector: string | null; total: number; total_sector: number; n_codes: number
  rows: { code: string; nombre: string | null; sector: string; bolsa: string; monto: number; monto_total: number
    n_atipicos: number; dias: number; ret: number | null; share_sector: number | null; share_total: number | null }[]
}
export type SemQ = { bolsas?: string[]; limpio?: string; desde?: string; corte?: string; ventana?: string; umbral?: string; ver?: string }
export function semanalExportUrl(ex: string, q: SemQ): string {
  return `/api/analisis/semanal/${encodeURIComponent(ex)}/export?${montoQs({ bolsas: q.bolsas, limpio: q.limpio, desde: q.desde, ventana: q.ventana, sep: ';' })}`
}

export type FuentePrecio = 'safp' | 'cierre'
export const FUENTE_TITULO: Record<FuentePrecio, string> = { safp: 'precios SAFP', cierre: 'precios de cierre' }
export type FuenteCod = 'boletin' | 'eodhd' | 'boletin_pegado' | 'safp'
export const FUENTE_COD_LABEL: Record<FuenteCod, string> = {
  boletin: 'boletín', eodhd: 'EODHD', boletin_pegado: 'boletín anterior', safp: 'SAFP',
}

export function afpRentabilidadExportUrl(tabla: 'resumen' | 'detalle', fondo?: string, sep = ';', fuente: FuentePrecio = 'safp'): string {
  const q = new URLSearchParams({ tabla, sep, fuente })
  if (fondo) q.set('fondo', fondo)
  return `/api/afp/rentabilidad/export?${q}`
}

export function afpRentDiariaExportUrl(fondo?: string, sep = ';', fuente: FuentePrecio = 'safp'): string {
  const q = new URLSearchParams({ sep, fuente })
  if (fondo) q.set('fondo', fondo)
  return `/api/afp/rentabilidad/diaria/export?${q}`
}

export interface AfpDiariaStats {
  acumulado: number | null; n: number; max_caida: number | null; anual: number | null; vol_anual: number | null
  mejor: number | null; peor: number | null; corr_ipsa: number | null; beta_ipsa: number | null; te_anual: number | null
}
export interface AfpDiaria {
  fondo: string; fechas: string[]; primera: string; ultima: string; estimado_desde: string | null; ultima_cartera: string
  afps: Record<string, (number | null)[]>; eodhd: Record<string, (number | null)[]>; cobertura: Record<string, (number | null)[]>
  ipsa: (number | null)[]; stats: Record<string, AfpDiariaStats>
}
export type ControlEstado = 'ok' | 'revisar' | 'error' | 'sin_dato' | 'estimado'
export interface AfpDiariaControlFila {
  afp: string; mes: string; desde: string; hasta: string; dias: number; mensual: number | null; diaria: number | null
  dif_mensual: number | null; control_mensual: ControlEstado; cobertura_min: number | null; cobertura_ok: boolean
  eodhd: number | null; dif_eodhd: number | null; cobertura_eodhd: number | null; control_eodhd: ControlEstado
  fuentes: Record<FuenteCod, number | null> | null
  safp?: number | null; dif_safp?: number | null; control_safp?: ControlEstado
}
export interface AfpDiariaAlerta {
  mes: string; nemo: string; fecha_ini: string; fecha_fin: string; retorno_safp: number | null
  retorno_eodhd: number | null; dif: number | null; peso_max: number | null; n_carteras: number; fondos: string
}
export interface AfpDiariaControl {
  fondo: string; tol_mensual: number; tol_eodhd: [number, number]; cob_min: number; alerta_dif: number
  resumen: { control_mensual: Record<string, number>; control_eodhd: Record<string, number>; control_safp?: Record<string, number> }
  filas: AfpDiariaControlFila[]; alertas: AfpDiariaAlerta[]
}

export function afpActivoExportUrl(tabla: 'resumen' | 'acciones', fondo?: string, sep = ';'): string {
  const q = new URLSearchParams({ tabla, sep })
  if (fondo) q.set('fondo', fondo)
  return `/api/afp/ranking/activo/export?${q}`
}

export function afpExportUrl(f: AfpFilters, sep = ';'): string {
  const q = new URLSearchParams()
  f.afp.forEach((v) => q.append('afp', v))
  f.fondo.forEach((v) => q.append('fondo', v))
  f.instrumento.forEach((v) => q.append('instrumento', v))
  if (f.fecha.trim()) q.set('fecha', f.fecha.trim())
  if (f.texto.trim()) q.set('texto', f.texto.trim())
  q.set('sep', sep)
  return `/api/afp/export?${q}`
}

async function request<T>(path: string, init?: RequestInit, quiet = false): Promise<T> {
  if (!quiet) setInflight(1)
  try {
    const res = await fetch(`/api${path}`, {
      headers: init?.body instanceof FormData ? undefined : { 'Content-Type': 'application/json' },
      ...init,
    })
    if (!res.ok) {
      const detail = await res.text()
      throw new Error(`${res.status} ${res.statusText}: ${detail}`)
    }
    return (await res.json()) as T
  } finally {
    if (!quiet) setInflight(-1)
  }
}

export const api = {
  afpStatus() {
    return request<AfpStatus>('/afp/status')
  },
  afpConsolidate(rebuild = false, allow_overlap = false) {
    return request<{ job_id: string }>('/afp/consolidate', { method: 'POST', body: JSON.stringify({ rebuild, allow_overlap }) })
  },
  afpPivot(f: AfpFilters, rows: AfpPivotRows, value: AfpPivotValue) {
    return request<AfpPivot>('/afp/pivot', {
      method: 'POST',
      body: JSON.stringify({ ...f, fecha: f.fecha.trim() || null, texto: f.texto.trim() || null, rows, value }),
    })
  },
  afpAgregadaStatus(refresh = false) {
    return request<AfpAgregadaStatus>(`/afp/agregada/status${refresh ? '?refresh=true' : ''}`)
  },
  afpAgregadaRun(body: AfpAgregadaRun) {
    return request<{ job_id: string }>('/afp/agregada/run', { method: 'POST', body: JSON.stringify(body) })
  },
  afpRanking(fondo: string, mes?: string) {
    return request<AfpRanking>(`/afp/ranking?fondo=${encodeURIComponent(fondo)}${mes ? `&mes=${mes}` : ''}`, undefined, true)
  },
  afpRentabilidad(fondo: string, mes?: string, fuente: FuentePrecio = 'safp') {
    return request<AfpRent>(`/afp/rentabilidad?fondo=${encodeURIComponent(fondo)}&fuente=${fuente}${mes ? `&mes=${mes}` : ''}`, undefined, true)
  },
  afpRentabilidadSerie(fondo: string, fuente: FuentePrecio = 'safp') {
    return request<AfpRentSerie>(`/afp/rentabilidad/serie?fondo=${encodeURIComponent(fondo)}&fuente=${fuente}`)
  },
  afpRentDiaria(fondo: string, desde?: string, hasta?: string, fuente: FuentePrecio = 'safp') {
    const q = new URLSearchParams({ fondo, fuente })
    if (desde) q.set('desde', desde)
    if (hasta) q.set('hasta', hasta)
    return request<AfpDiaria>(`/afp/rentabilidad/diaria?${q}`, undefined, true)
  },
  afpRentDiariaControl(fondo: string, fuente: FuentePrecio = 'safp') {
    return request<AfpDiariaControl>(`/afp/rentabilidad/diaria/control?fondo=${encodeURIComponent(fondo)}&fuente=${fuente}`, undefined, true)
  },
  afpActivo(fondo: string) {
    return request<AfpActivoSerie>(`/afp/ranking/activo?fondo=${encodeURIComponent(fondo)}`)
  },
  afpCuadros() {
    return request<AfpCuadro[]>('/afp/agregada/cuadros')
  },
  afpSerie(q: AfpSerieQuery) {
    return request<AfpSerie>('/afp/agregada/serie', { method: 'POST', body: JSON.stringify(q) })
  },
  afpValues() {
    return request<AfpValues>('/afp/values')
  },
  afpQuery(f: AfpFilters, limit = 200) {
    return request<AfpQueryResult>('/afp/query', {
      method: 'POST',
      body: JSON.stringify({ ...f, fecha: f.fecha.trim() || null, texto: f.texto.trim() || null, limit }),
    })
  },
  eodhdExchanges() {
    return request<EodhdExchange[]>('/eodhd/exchanges')
  },
  eodhdRefreshExchanges() {
    return request<EodhdRefreshResult>('/eodhd/exchanges/refresh', { method: 'POST' })
  },
  eodhdRefreshSymbols(code: string) {
    return request<EodhdRefreshResult>(`/eodhd/exchanges/${encodeURIComponent(code)}/symbols/refresh`, { method: 'POST' })
  },
  eodhdSymbols(params: { exchange?: string; q?: string; type?: string; include_removed?: boolean; status?: '' | 'active' | 'delisted' | 'unknown'; limit?: number; offset?: number }) {
    const qs = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== '' && v !== false) qs.set(k, String(v))
    return request<{ total: number; rows: EodhdSymbol[]; types: string[] }>(`/eodhd/symbols?${qs}`)
  },
  eodhdDownload(kind: EodhdKind, body: { exchange_code: string; codes?: string[]; scope?: 'active' | 'delisted' | 'all'; skip_downloaded?: boolean }) {
    return request<{ job_id: string; n_tickers: number }>(`/eodhd/${kind}/download`, { method: 'POST', body: JSON.stringify(body) })
  },
  eodhdCancel(kind: EodhdKind, jobId: string) {
    return request<{ ok: boolean }>(`/eodhd/${kind}/jobs/${jobId}/cancel`, { method: 'POST' })
  },
  eodhdCurrentJob(kind: EodhdKind) {
    return request<{ job_id: string | null }>(`/eodhd/${kind}/current-job`)
  },
  eodhdCounts(kind: EodhdKind, exchange: string, quiet = false) {
    return request<EodhdEodCounts>(`/eodhd/${kind}/counts?exchange=${encodeURIComponent(exchange)}`, undefined, quiet)
  },
  eodhdStatus(kind: EodhdKind, params: { exchange: string; q?: string; only_errors?: boolean; with_data?: boolean; only_invalid?: boolean; limit?: number; offset?: number }, quiet = false) {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== '' && v !== false) qs.set(k, String(v)) })
    return request<{ total: number; rows: EodhdEodStatus[] }>(`/eodhd/${kind}/status?${qs}`, undefined, quiet)
  },
  eodhdDividends(exchange: string, code: string) {
    return request<EodhdDividend[]>(`/eodhd/div/dividends?exchange=${encodeURIComponent(exchange)}&code=${encodeURIComponent(code)}`)
  },
  eodhdEodPrices(exchange: string, code: string, limit = 30) {
    return request<EodhdEodPrice[]>(`/eodhd/eod/prices?exchange=${encodeURIComponent(exchange)}&code=${encodeURIComponent(code)}&limit=${limit}`)
  },
  eodhdBulkPlan(body: EodhdBulkBody, quiet = false) {
    return request<EodhdBulkPlan>('/eodhd/bulk/plan', { method: 'POST', body: JSON.stringify(body) }, quiet)
  },
  eodhdBulkDownload(body: EodhdBulkBody) {
    return request<{ job_id: string; n_requests: number; n_calls: number }>('/eodhd/bulk/download', { method: 'POST', body: JSON.stringify(body) })
  },
  eodhdBulkCancel(jobId: string) {
    return request<{ ok: boolean }>(`/eodhd/bulk/jobs/${jobId}/cancel`, { method: 'POST' })
  },
  eodhdBulkCurrentJob() {
    return request<{ job_id: string | null }>('/eodhd/bulk/current-job')
  },
  eodhdBulkStatus(params: { exchange: string; kind?: string; only_errors?: boolean; limit?: number; offset?: number }, quiet = false) {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== '' && v !== false) qs.set(k, String(v)) })
    return request<{ total: number; summary: { kind: EodhdBulkKind; n_days: number; first: string; last: string }[]; rows: EodhdBulkStatus[] }>(`/eodhd/bulk/status?${qs}`, undefined, quiet)
  },
  montoExchanges(quiet = false) {
    return request<MontoExchange[]>('/analisis/monto/bolsas', undefined, quiet)
  },
  montoSub(ex: string) {
    return request<MontoSub[]>(`/analisis/monto/${encodeURIComponent(ex)}/sub`)
  },
  montoResumen(ex: string, q: MontoQ) {
    return request<MontoResumen>(`/analisis/monto/${encodeURIComponent(ex)}/resumen?${montoQs(q)}`)
  },
  montoTop(ex: string, periodo: string, sector: string | null, bolsas?: string[], limpio?: string) {
    return request<MontoTop>(`/analisis/monto/${encodeURIComponent(ex)}/top?${montoQs({ periodo, sector: sector ?? undefined, bolsas, limpio })}`)
  },
  montoBuild(ex: string) {
    return request<{ job_id: string }>('/analisis/monto/calcular', { method: 'POST', body: JSON.stringify({ exchange_code: ex }) })
  },
  montoCancel(jobId: string) {
    return request<{ ok: boolean }>(`/analisis/monto/jobs/${jobId}/cancel`, { method: 'POST' })
  },
  semanalSenal(ex: string, q: SemQ) {
    return request<SemSenal>(`/analisis/semanal/${encodeURIComponent(ex)}/senal?${montoQs(q)}`)
  },
  semanalTop(ex: string, semana: string, sector: string | null, bolsas?: string[], limpio?: string) {
    return request<SemTop>(`/analisis/semanal/${encodeURIComponent(ex)}/top?${montoQs({ semana, sector: sector ?? undefined, bolsas, limpio })}`)
  },
  montoCurrentJob() {
    return request<{ job_id: string | null }>('/analisis/monto/current-job')
  },
  mercado(extra: string[], quiet = false) {
    const q = extra.length ? `?extra=${encodeURIComponent(extra.join(','))}` : ''
    return request<{ rows: MercadoRow[]; lists: Record<string, boolean> }>(`/eodhd/mercado${q}`, undefined, quiet)
  },
  mercadoDownload(keys: string[]) {
    return request<{ job_id: string; n_tickers: number }>('/eodhd/mercado/descargar', { method: 'POST', body: JSON.stringify({ keys }) })
  },
  mercadoSerie(keys: string[], desde?: string) {
    const q = new URLSearchParams({ keys: keys.join(',') })
    if (desde) q.set('desde', desde)
    return request<{ meses: string[]; series: Record<string, (number | null)[]> }>(`/eodhd/mercado/serie?${q}`)
  },
  mercadoDiaria(key: string, desde?: string, hasta?: string) {
    const q = new URLSearchParams({ key })
    if (desde) q.set('desde', desde)
    if (hasta) q.set('hasta', hasta)
    return request<MercadoDiaria>(`/eodhd/mercado/diaria?${q}`)
  },
  eodhdQuota(quiet = false) {
    return request<EodhdQuota>('/eodhd/quota', undefined, quiet)
  },
  fundStatus(quiet = false) {
    return request<FundStatus>('/eodhd/fund/status', undefined, quiet)
  },
  fundSectors(exchange?: string) {
    return request<{ sector: string; n: number }[]>(`/eodhd/fund/sectors${exchange ? `?exchange=${encodeURIComponent(exchange)}` : ''}`)
  },
  fundCompanies(params: { scope?: FundScope | ''; exchange?: string; delisted?: boolean; q?: string; sector?: string; status?: string; problem?: FundProblem | ''; limit?: number; offset?: number }, quiet = false) {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== '') qs.set(k, String(v)) })
    return request<{ total: number; rows: FundCompany[] }>(`/eodhd/fund/companies?${qs}`, undefined, quiet)
  },
  fundCounts(exchange: string, quiet = false) {
    return request<FundCounts>(`/eodhd/fund/counts?exchange=${encodeURIComponent(exchange)}`, undefined, quiet)
  },
  fundSymbols(params: { exchange: string; q?: string; status?: '' | 'active' | 'delisted'; limit?: number }) {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== '') qs.set(k, String(v)) })
    return request<{ total: number; rows: { code: string; name: string | null; delisted: boolean | null; status: string | null }[] }>(`/eodhd/fund/symbols?${qs}`)
  },
  fundDownload(body: FundDownloadBody) {
    return request<{ job_id: string; n_companies: number; calls: number }>('/eodhd/fund/download', { method: 'POST', body: JSON.stringify(body) })
  },
  fundReported(start: string, end: string) {
    return request<FundReported>(`/eodhd/fund/reported?start=${start}&end=${end}`)
  },
  fundRefresh(items: string[]) {
    return request<{ job_id: string; n_companies: number; calls: number }>('/eodhd/fund/refresh', { method: 'POST', body: JSON.stringify({ items }) })
  },
  fundUpdates(days: number, exchange: string) {
    return request<FundUpdates>(`/eodhd/fund/updates?days=${days}${exchange ? `&exchange=${exchange}` : ''}`)
  },
  fundUpdatesRefresh(days: number, exchange: string, situations: string[]) {
    return request<{ job_id: string; n_companies: number; calls: number }>('/eodhd/fund/updates/refresh', {
      method: 'POST', body: JSON.stringify({ days, exchange: exchange || null, situations }) })
  },
  fundUpdatesNews(days: number) {
    return request<FundNews[]>(`/eodhd/fund/updates/news?days=${days}`)
  },
  intradayStatus() {
    return request<IntradayStatus>('/intraday/status')
  },
  intradayPlan(body: IntradayPlanBody) {
    return request<IntradayPlan>('/intraday/plan', { method: 'POST', body: JSON.stringify(body) })
  },
  intradayDownload(body: IntradayPlanBody) {
    return request<{ job_id: string; windows: number; tickers: number; calls: number }>('/intraday/download', { method: 'POST', body: JSON.stringify(body) })
  },
  intradayCancel(jobId: string) {
    return request<{ ok: boolean }>(`/intraday/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' })
  },
  intradayCurrentJob() {
    return request<{ job_id: string | null }>('/intraday/current-job')
  },
  intradayCoverage(interval: string, q: string, problem: string, offset: number) {
    return request<{ total: number; rows: IntradayCoverageRow[] }>(
      `/intraday/coverage?interval=${interval}&q=${encodeURIComponent(q)}&problem=${problem}&limit=200&offset=${offset}`)
  },
  intradayQualityScan(body: { interval: string; codes: string[] | null; limit: number | null; start: string | null; jump: number; off: number }) {
    return request<{ job_id: string }>('/intraday/quality/scan', { method: 'POST', body: JSON.stringify(body) })
  },
  intradayQualityCancel(jobId: string) {
    return request<{ ok: boolean }>(`/intraday/quality/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' })
  },
  intradayQualityCurrentJob() {
    return request<{ job_id: string | null }>('/intraday/quality/current-job')
  },
  intradayQualitySummary() {
    return request<IntradayQualitySummary>('/intraday/quality/summary')
  },
  intradayQualityList(q: Record<string, string | number>) {
    const qs = Object.entries(q).filter(([, v]) => v !== '' && v !== 0).map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join('&')
    return request<{ total: number; rows: IntradayAnomaly[] }>(`/intraday/quality/list?${qs}`)
  },
  intradayQualityContext(code: string, ts: number, interval: string) {
    return request<IntradayQualityContext>(`/intraday/quality/context?code=${encodeURIComponent(code)}&ts=${ts}&interval=${interval}`)
  },
  intradayQualityStatus(body: { code: string; interval: string; ts: number; status: string; note: string | null }) {
    return request<{ ok: boolean }>('/intraday/quality/status', { method: 'POST', body: JSON.stringify(body) })
  },
  intradaySeries(p: { code: string; interval: string; start: string; end: string; rule: string; adjust: boolean }) {
    return request<IntradaySeries>(`/intraday/series?code=${encodeURIComponent(p.code)}&interval=${p.interval}&start=${p.start}&end=${p.end}&rule=${p.rule}&adjust=${p.adjust}`)
  },
  fundGaps(exchange: string) {
    return request<FundGaps>(`/eodhd/fund/gaps?exchange=${encodeURIComponent(exchange)}`)
  },
  fundCancel(jobId: string) {
    return request<{ ok: boolean }>(`/eodhd/fund/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' })
  },
  fundCurrentJob() {
    return request<{ job_id: string | null }>('/eodhd/fund/current-job')
  },
  fundCompany(exchange: string, code: string) {
    return request<FundCompanyDetail>(`/eodhd/fund/company/${encodeURIComponent(exchange)}/${encodeURIComponent(code)}`)
  },
  fundStatements(exchange: string, code: string, statement: FundStatement, periodType: 'yearly' | 'quarterly') {
    return request<FundStatementRows>(`/eodhd/fund/company/${encodeURIComponent(exchange)}/${encodeURIComponent(code)}/statements?statement=${statement}&period_type=${periodType}`)
  },
  eodhdSplits(params: { exchange: string; q?: string; limit?: number; offset?: number }) {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== '') qs.set(k, String(v)) })
    return request<{ total: number; rows: EodhdSplit[] }>(`/eodhd/splits?${qs}`)
  },
  eodhdFetches() {
    return request<EodhdFetch[]>('/eodhd/fetches')
  },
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

  safpStatus() {
    return request<SafpStatus>('/safp/status')
  },
  safpAccNemos() {
    return request<string[]>('/safp/acc/nemos')
  },
  safpAccCanjes() {
    return request<SafpCanje[]>('/safp/acc/canjes')
  },
  safpAccPrices(nemo: string) {
    return request<SafpPricePoint[]>(`/safp/acc/${encodeURIComponent(nemo)}/prices`)
  },
  safpAccPricesAdjusted(nemo: string) {
    return request<SafpAdjusted>(`/safp/acc/${encodeURIComponent(nemo)}/prices-adjusted`)
  },
  safpAliases() {
    return request<SafpAlias[]>('/safp/acc/aliases')
  },
  safpAliasCandidates() {
    return request<SafpRenameCandidate[]>('/safp/acc/alias-candidates')
  },
  safpAliasCreate(body: { old_nemo: string; new_nemo: string; last_date?: string; note?: string }) {
    return request<SafpAlias>('/safp/acc/aliases', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  },
  safpAliasRevoke(id: number) {
    return request<SafpAlias>(`/safp/acc/aliases/${id}/revoke`, { method: 'POST' })
  },
  returnsSummary(fuente: ReturnsSource) {
    return request<ReturnsSummary>(`/returns/monthly/summary?fuente=${fuente}`)
  },
  returnsByNemo(nemo: string, fuente: ReturnsSource) {
    return request<MonthlyReturn[]>(`/returns/monthly/by-nemo/${encodeURIComponent(nemo)}?fuente=${fuente}`)
  },
  returnsByYear(year: number, fuente: ReturnsSource) {
    return request<MonthlyReturn[]>(`/returns/monthly/by-year/${year}?fuente=${fuente}`)
  },
  returnsByMonth(mes: string, fuente: ReturnsSource) {
    return request<MonthlyReturn[]>(`/returns/monthly/by-month/${mes}?fuente=${fuente}`)
  },
  returnsExtremes(umbral: number, soloConCambios: boolean, fuente: ReturnsSource) {
    return request<MonthlyReturn[]>(`/returns/monthly/extremes?umbral=${umbral}&solo_con_cambios=${soloConCambios}&fuente=${fuente}`)
  },
  sourcesCompare(umbral: number) {
    return request<SourcesCompare>(`/returns/sources/compare?umbral=${umbral}`)
  },
  sourcesNemo(nemo: string, umbral: number) {
    return request<SourceNemo>(`/returns/sources/nemo/${encodeURIComponent(nemo)}?umbral=${umbral}`)
  },
  rightsIssues() {
    return request<RightsIssue[]>('/returns/rights-issues')
  },
  setRightsValue(body: { nemo: string; fec_lim: string; descrip: string; valor_derecho: number | null; note: string | null }) {
    return request<unknown>('/dividends/rights-terms', { method: 'PUT', body: JSON.stringify(body) })
  },
  returnsRebuild() {
    return request<{ job_id: string }>('/returns/monthly/rebuild', { method: 'POST' })
  },
  safpPriceSpikes(refresh = false) {
    return request<SafpPriceSpike[]>(`/safp/acc/price-spikes${refresh ? '?refresh=true' : ''}`)
  },
  safpPriceOverrides() {
    return request<SafpPriceOverride[]>('/safp/acc/price-overrides')
  },
  safpPriceOverrideSet(body: { nemo: string; fecha: string; action: 'replace' | 'exclude'; precio?: number; note?: string }) {
    return request<SafpPriceOverride>('/safp/acc/price-overrides', { method: 'POST', body: JSON.stringify(body) })
  },
  safpPriceOverrideRevoke(id: number) {
    return request<SafpPriceOverride>(`/safp/acc/price-overrides/${id}/revoke`, { method: 'POST' })
  },
  safpEndDateCandidates() {
    return request<SafpEndDateCandidate[]>('/safp/acc/end-date-candidates')
  },
  safpEndDates() {
    return request<SafpEndDate[]>('/safp/acc/end-dates')
  },
  safpEndDateSet(body: { nemo: string; end_date: string; note?: string }) {
    return request<SafpEndDate>('/safp/acc/end-dates', { method: 'POST', body: JSON.stringify(body) })
  },
  safpEndDateClear(nemo: string) {
    return request<SafpEndDate>(`/safp/acc/end-dates/${encodeURIComponent(nemo)}/clear`, { method: 'POST' })
  },
  safpAccQuality(refresh = false) {
    return request<{ computed_at: string; rows: SafpQualityRow[] }>(`/safp/acc/quality${refresh ? '?refresh=true' : ''}`)
  },
  safpRun() {
    return request<{ job_id: string }>('/safp/run', { method: 'POST' })
  },
  listJobs(params: { status?: JobStatus; type?: JobType } = {}) {
    const qs = new URLSearchParams(params as Record<string, string>).toString()
    return request<Job[]>(`/jobs${qs ? `?${qs}` : ''}`)
  },
  getJob(id: string) {
    return request<Job>(`/jobs/${id}`, undefined, true) // consulta periódica: no activa el cursor de espera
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
  listDividendStocks() {
    return request<string[]>('/dividends/stocks')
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
  createCorporateAction(body: {
    nemo: string
    action_type: string
    descrip_vc: string
    fec_lim: string
    fec_pago?: string
    legs: { counterparty_nemo: string; ratio_new: number; ratio_old: number }[]
    note?: string
    allow_duplicate?: boolean
  }) {
    return request<CorporateActionRow[]>('/dividends/corporate-actions', {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },
  investmentEvolution(body: {
    nemo: string
    shares: number
    start_date: string
    end_date?: string
    exercise: string[]
    skip?: string[]
    auto_exercise?: boolean
  }) {
    return request<InvestmentEvolution>('/dividends/investment-evolution', {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },
  setRightsTerms(body: {
    nemo: string
    fec_lim: string
    descrip: string
    strike_price?: number
    strike_currency?: string
    ratio_new?: number
    ratio_old?: number
    note?: string
  }) {
    return request<unknown>('/dividends/rights-terms', { method: 'PUT', body: JSON.stringify(body) })
  },
  createStock(body: { nemo: string; start_date?: string; note?: string }) {
    return request<{ id: number; nemo: string; origin: string }>('/dividends/stocks', {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },
  manualEntries() {
    return request<ManualEntries>('/dividends/manual-entries')
  },
  deleteManual(kind: 'dividends' | 'corporate-actions' | 'stocks', id: number) {
    return request<{ deleted: boolean }>(`/dividends/manual/${kind}/${id}`, { method: 'DELETE' })
  },
  manualRegistry() {
    return request<ManualRegistry>('/dividends/manual-registry')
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

  optStatus() {
    return request<OptStatus>('/options/status')
  },
  optCapture() {
    return request<{ job_id: string }>('/options/capture', { method: 'POST' })
  },
  optSummary(day: string) {
    return request<OptSummary[]>(`/options/summary?${new URLSearchParams({ day })}`)
  },
  optExpirations(symbol: string, day: string) {
    return request<OptExpiration[]>(`/options/expirations?${new URLSearchParams({ symbol, day })}`)
  },
  optChain(symbol: string, day: string, expiration: string) {
    return request<OptChain>(`/options/chain?${new URLSearchParams({ symbol, day, expiration })}`)
  },

  optDensity(symbol: string, expiration: string, days: string[]) {
    return request<OptDensity[]>(`/options/density?${new URLSearchParams({ symbol, expiration, days: days.join(',') })}`)
  },

  radarDates() {
    return request<{ dates: string[]; default_day: string | null; default_compare: string | null }>('/options/radar/dates')
  },
  radarOverview(symbol: string, day: string, compare?: string) {
    return request<RadarOverview>(`/options/radar/overview?${new URLSearchParams({ symbol, day, ...(compare ? { compare } : {}) })}`)
  },
  radarDetail(symbol: string, expiration: string, day: string, compare?: string) {
    return request<RadarDetail>(`/options/radar/detail?${new URLSearchParams({ symbol, expiration, day, ...(compare ? { compare } : {}) })}`)
  },
  radarOi(day: string, compare?: string) {
    return request<RadarOi>(`/options/radar/oi?${new URLSearchParams({ day, ...(compare ? { compare } : {}) })}`)
  },
  radarJoint(day: string, compare?: string) {
    return request<RadarJoint>(`/options/radar/joint?${new URLSearchParams({ day, ...(compare ? { compare } : {}) })}`)
  },
  intraDays() {
    return request<IntraDays>('/options/intraday/days')
  },
  intraDay(symbol: string, day: string, expiration?: string) {
    return request<IntraDay>(`/options/intraday/day?${new URLSearchParams({ symbol, day, ...(expiration ? { expiration } : {}) })}`)
  },
  radarMarket(day: string, compare?: string) {
    return request<RadarMarket>(`/options/radar/market?${new URLSearchParams({ day, ...(compare ? { compare } : {}) })}`)
  },
  radarReport(day: string, compare: string | undefined, symbol: string, expiration?: string, level?: number) {
    const q = new URLSearchParams({ day, symbol, ...(compare ? { compare } : {}), ...(expiration ? { expiration } : {}), ...(level != null ? { level: String(level) } : {}) })
    return request<RadarReport>(`/options/radar/report?${q}`)
  },

  autoTasks() {
    return request<AutoTasks>('/automation')
  },
  autoSave(id: string, body: { enabled: boolean; hour: number; minute: number; days: string; params: Record<string, unknown> }) {
    return request<AutoTask>(`/automation/${id}`, { method: 'PUT', body: JSON.stringify(body) })
  },
  autoPreview(id: string) {
    return request<{ calls: number | null; items?: { exchange: string; n_requests: number; n_skipped: number }[] }>(`/automation/${id}/preview`)
  },
  autoRuns(limit = 40) {
    return request<AutoRun[]>(`/automation/runs?limit=${limit}`, undefined, true)
  },
  autoRun(id: string) {
    return request<{ job_id: string }>(`/automation/${id}/run`, { method: 'POST' })
  },

  listTickers() {
    return request<string[]>('/analysis/tickers')
  },
  getRegression(ticker: string, window = 20) {
    const qs = new URLSearchParams({ ticker, window: String(window) }).toString()
    return request<RegressionResult>(`/analysis/regression?${qs}`)
  },
}

export function optChainExportUrl(symbol: string, day: string, expiration: string, compare?: string, sep = ';'): string {
  const q = new URLSearchParams({ symbol, day, expiration, sep })
  if (compare) q.set('compare', compare)
  return `/api/options/chain/export?${q}`
}

export interface OptStatus {
  symbols: { symbol: string; name: string }[]
  dates: { date: string; symbols: number; contracts: number; complete: boolean; captured_at: string }[]
  auto: boolean
  cron: string
  target: string | null
}
export interface OptSummary {
  symbol: string
  name: string
  source: string
  underlying_price: number | null
  n_contracts: number
  call_vol: number | null
  put_vol: number | null
  call_oi: number | null
  put_oi: number | null
  bidask_share: number | null
  atm_iv: number | null
}
export interface OptExpiration { expiration: string; contracts: number; volume: number | null; open_interest: number | null }
export interface OptQuote {
  type: 'C' | 'P'
  strike: number
  last: number | null
  bid: number | null
  ask: number | null
  volume: number | null
  open_interest: number | null
  iv: number | null
  last_trade_at: string | null
}
export interface OptChain { source: string | null; price: number | null; rows: OptQuote[] }
export interface OptDensity {
  date: string
  source?: string
  error?: string
  spot: number
  forward: number
  atm_iv: number
  std_pct: number
  move_1sd: number
  skew: number
  coverage: number
  n_strikes: number
  p5: number
  p25: number
  p50: number
  p75: number
  p95: number
  prob_below: Record<string, number>
  prob_above: Record<string, number>
  x: number[]
  pdf: number[]
}

export interface AutoTask {
  id: string
  name: string
  help: string
  enabled: boolean
  hour: number
  minute: number
  days: string
  params: Record<string, unknown>
  next_run: string | null
  last: { job_id: string; status: string; created_at: string; finished_at: string | null; log_tail: string } | null
}
export interface AutoTasks { timezone: string; day_labels: Record<string, string>; tasks: AutoTask[] }
export interface AutoRun {
  job_id: string
  task: string
  name: string
  status: string
  created_at: string
  started_at: string | null
  finished_at: string | null
  summary: string[]
  log: string
}

// ---- Opciones › Radar ----
export interface RadarMetrics {
  T: number; days: number; forward: number; atm_iv: number; exp_move: number; skew25: number | null; curv: number | null; vswap: number
  q: Record<string, number>; n_strikes: number; coverage: number; negative_share: number; p_rel: Record<string, number>
}
export interface RadarQuality { level: 'ok' | 'baja' | 'sin datos'; reasons: string[]; bidask_share?: number; spread_atm?: number | null; after_close?: boolean }
export interface RadarRel { level: number; before: number; now: number; delta: number; noise: number | null }
export interface RadarExp {
  expiration: string; days: number; quality: RadarQuality; error?: string; now?: RadarMetrics; prev?: RadarMetrics; prev_quality?: RadarQuality
  rel?: RadarRel[]; d_atm_iv?: number; d_exp_move?: number; d_skew25?: number | null; d_curv?: number | null
}
export interface RadarOverview { symbol: string; name: string; day: string; compare: string | null; spot: number; spot_prev: number | null; expirations: RadarExp[] }
export interface RadarReport {
  label: string; reasons: string[]; lines: { kind: 'head' | 'main' | 'text' | 'flow' | 'warn' | 'label' | 'info'; text: string }[]
  expiration?: string; quality?: string; quality_prev?: string; focal?: { level: number; before: number; now: number; delta: number; noise: number | null; band: number }
}
export interface RadarTail { k: number; before: number; now: number; delta: number; noise: number | null }
export interface RadarRank {
  symbol: string; name: string; expiration: string; days: number; atm_iv: number; d_atm_iv: number; down: RadarTail; up: RadarTail
  d_skew25: number | null; quality: string; quality_reasons: string[]
}
export interface RadarMarketDay {
  iv30: number | null; iv90: number | null; term: number | null; corr: number | null; corr_n: number; vix: number | null; rv20: number | null
  iv_rv: number | null; iv30_sectors: Record<string, number | null>
}
export interface RadarOiZone { now: number; prev: number; delta: number; pct: number | null; vol_prev: number; n: number }
export interface RadarOiRow {
  symbol: string; name: string; target: number; expiration: string; days: number
  zones: Record<'all' | 'put' | 'call' | 'put_low' | 'call_high', RadarOiZone>
  n_strikes: number; n_changed: number; stale: boolean; pc_now: number | null; pc_prev: number | null; text: string
  top: { type: 'C' | 'P'; strike: number; now: number; prev: number; delta: number; vol_prev: number }[]
}
export interface RadarOi { day: string; compare: string | null; rows: RadarOiRow[] }
export interface RadarJointRow {
  symbol: string; name: string; expiration: string; days: number; text: string
  tail: { down: RadarTail; up: RadarTail; d_atm_iv: number; quality: string } | null
  oi: { put: RadarOiZone; put_low: RadarOiZone; call: RadarOiZone; call_high: RadarOiZone; all: RadarOiZone; stale: boolean }
}
export interface RadarJoint { day: string; compare: string | null; tail_from: string | null; tail_to: string | null; rows: RadarJointRow[] }
export interface IntraDays { days: { day: string; symbols: Record<string, number>; first: string; last: string }[]; symbols: string[]; names: Record<string, string> }
export type IntraSides = { buy: number; sell: number; mid: number; unk: number }
export interface IntraDay {
  symbol: string; day: string; expiration: string; expirations: string[]; stale_passes: string[]
  captures: { t: string; hhmm: string; price: number | null; vol_call: number; vol_put: number; oi_call: number; oi_put: number; atm_iv: number | null }[]
  intervals: { hhmm: string; zones: Partial<Record<'put' | 'call' | 'put_low' | 'call_high', IntraSides>> }[]
  totals: Record<'put' | 'call' | 'put_low' | 'call_high', IntraSides>
  strikes: (IntraSides & { type: 'C' | 'P'; strike: number; vol: number; oi: number | null; otm_pct: number | null })[]
}
export interface RadarMarket { day: string; compare: string | null; weights: Record<string, number>; weights_as_of: string; now?: RadarMarketDay; prev?: RadarMarketDay; ranking?: RadarRank[] }
export interface RadarCurve { forward: number; price: number[]; pdf: number[]; cdf: number[] }
export interface RadarFlow {
  side: 'down' | 'up'; limit: number; vol_now: number; vol_prev: number | null; vol_avg: number | null; n_hist: number; ratio: number | null; basis: string
  oi_now: number; oi_prev: number | null; top: { strike: number; volume: number }[]; top_share: number | null
}
export interface RadarIvRow { strike: number; x: number; type: 'P' | 'C'; iv: number; hw: number | null; iv_prev: number; d_iv: number; sig: number }
export interface RadarDetail {
  symbol: string; expiration: string; day: string; compare: string | null; now: RadarMetrics; quality: RadarQuality; curve_now: RadarCurve; note?: string
  prev?: RadarMetrics; quality_prev?: RadarQuality; curve_prev?: RadarCurve
  fixed?: { K: number; rel: number; before: number; now: number; delta: number; shift: number; shape: number; noise: number | null }[]
  rel?: RadarRel[]; sigma?: RadarTail[]; sigma0?: number
  iv_strikes?: { rows: RadarIvRow[]; down: { n: number; up: number; down: number } | null; up: { n: number; up: number; down: number } | null }
  flow?: { down: RadarFlow; up: RadarFlow }
  strikes?: { strike: number; type: 'P' | 'C'; vol_now?: number; vol_prev?: number; oi_now?: number; oi_prev?: number }[]
}
