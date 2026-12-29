// Cliente tipado de /api/macro (el resto de la app usa lib/api.ts; el módulo Macro va aparte).
export interface Spark { date: string; value: number }
export interface Card {
  code: string; name: string; mode: 'level' | 'yoy' | 'chg'; unit: string; frequency: string | null; source: string; source_id: string
  latest: number; previous: number; change: number; change_pct: number | null
  obs_date: string; prev_date: string; published: string | null; last_download: string | null
  trend: 'up' | 'down' | 'flat'; spark: Spark[]
}
export interface Section { key: string; name: string; cards: Card[] }
export interface RegimeComp {
  code: string; label: string; available: boolean; value?: number; change?: number; z?: number; weight?: number; contribution?: number | null; last_obs?: string
}
export interface Regime {
  asof: string | null; growth: number | null; inflation: number | null; regime: number | null; name?: string; description?: string
  confidence?: number; ambiguous?: boolean; growth_components: RegimeComp[]; inflation_components: RegimeComp[]
}
export interface RecComp { code: string; label: string; weight: number; ok: number; max: number; available: boolean; value?: number; risk?: number; last_obs?: string }
export interface Recession { asof: string | null; score: number | null; coverage: number; components: RecComp[] }
export interface Dashboard {
  as_of: string; last_update: string | null; series_with_error: number; regime: Regime; regimes: Record<string, string>
  regime_history: { date: string; regime: number }[]; recession: Recession; recession_history: { date: string; value: number }[]; sections: Section[]
}
export interface RegimeRow { date: string; growth: number | null; inflation: number | null; regime: number | null }
export interface RecValidation {
  months: number; first: string; last: string; mean_in_recession: number | null; mean_in_expansion: number; auc_recession_within_6m: number | null
  threshold: number; months_above_threshold_outside: number; months_outside: number
  recessions: { start: string; end: string; peak: number | null; score_6m_before: number | null; score_at_start: number | null; first_signal: string | null; lead_months: number | null }[]
}
export interface RecessionRisk {
  current: Recession; history: { date: string; value: number }[]; variant: string; method: string; validated_at: string | null
  validation: { variants: Record<string, { approximate: boolean; validation: RecValidation }> } | null
}
export interface IndicatorRow {
  code: string; name: string; category: string; source: string; source_series_id: string; unit_short: string | null; frequency_short: string | null
  vintage_mode: string; observation_start: string | null; observation_end: string | null; last_success_at: string | null; last_error: string | null; n_rows: number
}
export interface IndicatorDetail {
  code: string; name: string; description: string | null; category: string; source: string; source_series_id: string; unit: string | null; unit_short: string | null
  frequency: string | null; seasonal_adjustment: string | null; vintage_mode: string; note: string | null; observation_start: string | null; observation_end: string | null
  last_success_at: string | null; last_error: string | null; release_name: string | null; n_observations: number; next_release: string | null; point_in_time: boolean
  latest: { date: string; value: number; published: string | null } | null
  calculations: { code: string; series: string; description: string | null; unit: string | null }[]
  revisions: { observation_date: string; n: number; first_value: number | null; current_value: number | null; published: string }[]
}
export interface ObsSeries { name: string; unit: string | null; total: number; points: { date: string; value: number }[] }
export interface Calendar {
  today: string; next_fomc: string | null; consensus: string
  events: { date: string; kind: 'release' | 'fomc'; name: string; note?: string | null; upcoming: boolean }[]
  releases: { name: string; last: string | null; next: string | null }[]
}
export interface EcoEvent {
  id: string; type: string; comparison: string | null; period: string | null; event_at: string; actual: number | null; estimate: number | null
  previous: number | null; importance: string | null; unit: string | null; scale: string | null; status: string | null; surprise: number | null
}
export interface SurpriseRow { type: string; name: string; latest: { period: string | null; event_at: string; actual: number; estimate: number | null; previous: number | null; surprise: number | null } | null
  n_with_consensus: number; beat: number; miss: number; in_line: number }
export interface LastVal { date: string | null; value: number | null; previous: number | null }
export interface Valuation {
  valuation: Record<string, number | string | null> | null; computed_at: string | null; labels: Record<string, string>
  breadth: Record<string, LastVal>; put_call: Record<string, LastVal>; method: string
}
export interface EnvStat { n: number; mean?: number; hit?: number; t?: number | null }
export interface EnvRow { code: string; name: string; kind: string; by: Record<string, EnvStat>; all: EnvStat }
export interface Environments {
  first_month: string; last_month: string; regime_months: Record<string, number>; spy_by_regime: Record<string, EnvStat>
  by_regime: EnvRow[]; by_recession: EnvRow[]; method: string; current_regime: string | null; current_ambiguous: boolean | null
}
export interface Liquidity { reading: string | null; method: string; net_liquidity: { date: string | null; latest: number | null; change_4w: number | null; yoy: number | null } }

async function get<T>(path: string): Promise<T> {
  const r = await fetch(`/api/macro${path}`)
  if (!r.ok) throw new Error(`${r.status}: ${(await r.text()).slice(0, 300)}`)
  return r.json() as Promise<T>
}

export const macroApi = {
  dashboard: () => get<Dashboard>('/dashboard'),
  regimes: (months = 60) => get<{ history: RegimeRow[]; method: string }>(`/regimes?months=${months}`),
  recessionRisk: () => get<RecessionRisk>('/recession-risk?months=360'),
  liquidity: () => get<Liquidity>('/liquidity?years=2'),
  indicators: () => get<{ indicators: IndicatorRow[] }>('/indicators'),
  categories: () => get<{ categories: Record<string, string> }>('/categories'),
  indicator: (code: string) => get<IndicatorDetail>(`/indicators/${encodeURIComponent(code)}`),
  events: (start: string, end: string, importance = 'high,medium') => get<{ events: EcoEvent[]; note: string }>(`/events?start=${start}&end=${end}&importance=${importance}`),
  surprises: (n = 6) => get<{ surprises: SurpriseRow[]; note: string }>(`/surprises?n=${n}`),
  valuation: () => get<Valuation>('/valuation'),
  environments: () => get<Environments>('/environments'),
  calendar: () => get<Calendar>('/calendar?days=45&back=7'),
  observations: (codes: string[], o: { start?: string; transform?: string; maxPoints?: number } = {}) => {
    const q = new URLSearchParams({ codes: codes.join(','), transform: o.transform ?? 'level', max_points: String(o.maxPoints ?? 1200) })
    if (o.start) q.set('start', o.start)
    return get<{ series: Record<string, ObsSeries> }>(`/observations?${q}`)
  },
  csvUrl: (codes: string[], o: { start?: string; transform?: string } = {}) => {
    const q = new URLSearchParams({ codes: codes.join(','), transform: o.transform ?? 'level', format: 'csv' })
    if (o.start) q.set('start', o.start)
    return `/api/macro/observations?${q}`
  },
}

export function fmt(v: number | null | undefined, digits?: number): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—'
  const a = Math.abs(v)
  const d = digits ?? (a >= 1000 ? 0 : a >= 100 ? 1 : a >= 10 ? 2 : 2)
  return v.toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })
}
export const SERIES_COLORS = ['var(--mc-s1)', 'var(--mc-s2)', 'var(--mc-s3)', 'var(--mc-s4)', 'var(--mc-s5)', 'var(--mc-s6)']
