import { useCallback, useEffect, useState } from 'react'
import {
  api,
  type CorporateActionOverride,
  type CorporateActionRow,
  type DividendFilters,
  type DividendOverride,
  type DividendRow,
  type DividendsSummary,
  type DividendTypeCodes,
} from '../lib/api'
import { DividendTimeline } from '../lib/DividendTimeline'
import { JobWatcher } from '../lib/JobWatcher'

const PAGE_SIZE = 100
const EXPORT_LIMIT = 10000

const CSV_COLUMNS: (keyof DividendRow)[] = [
  'nemo', 'fec_lim', 'fec_pago', 'tipo', 'descrip_vc', 'declared_currency', 'declared_amount',
  'paid_amount', 'fx_pending', 'num_acc_ant', 'num_acc_der', 'num_acc_nue', 'pre_ant_vc',
  'pre_ex_vc', 'dedup_seq', 'source_file', 'classification_source',
]

function toCsv(rows: DividendRow[]): string {
  const escape = (v: unknown) => {
    if (v == null) return ''
    const s = String(v)
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  const header = CSV_COLUMNS.join(',')
  const lines = rows.map((r) => CSV_COLUMNS.map((c) => escape(r[c])).join(','))
  return [header, ...lines].join('\n')
}

function amount(v: number | null): string {
  return v == null ? '—' : v.toLocaleString(undefined, { maximumFractionDigits: 4 })
}

export function DividendsPage() {
  const [summary, setSummary] = useState<DividendsSummary | null>(null)
  const [nemos, setNemos] = useState<string[]>([])
  const [types, setTypes] = useState<DividendTypeCodes | null>(null)
  const [error, setError] = useState<string | null>(null)

  // browse filters
  const [nemo, setNemo] = useState('')
  const [tipo, setTipo] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [fxOnly, setFxOnly] = useState(false)
  const [page, setPage] = useState(0)
  const [dividends, setDividends] = useState<{ total: number; rows: DividendRow[] } | null>(null)
  const [timelineRows, setTimelineRows] = useState<DividendRow[]>([])

  // special cases
  const [pendingActions, setPendingActions] = useState<CorporateActionRow[]>([])
  const [showAllActions, setShowAllActions] = useState(false)
  const [allActions, setAllActions] = useState<{ total: number; rows: CorporateActionRow[] } | null>(null)

  // overrides
  const [divOverrides, setDivOverrides] = useState<DividendOverride[]>([])
  const [caOverrides, setCaOverrides] = useState<CorporateActionOverride[]>([])

  const [loadJobId, setLoadJobId] = useState<string | null>(null)

  const refreshSummary = useCallback(() => {
    api.getDividendsSummary().then(setSummary).catch((e) => setError((e as Error).message))
  }, [])

  const refreshSpecialCases = useCallback(() => {
    api
      .listCorporateActions({ pending_only: true, limit: 200 })
      .then((res) => setPendingActions(res.rows))
      .catch((e) => setError((e as Error).message))
  }, [])

  const refreshOverrides = useCallback(() => {
    api.listDividendOverrides().then(setDivOverrides).catch((e) => setError((e as Error).message))
    api.listCorporateActionOverrides().then(setCaOverrides).catch((e) => setError((e as Error).message))
  }, [])

  useEffect(() => {
    refreshSummary()
    refreshSpecialCases()
    refreshOverrides()
    api.listDividendNemos().then(setNemos).catch((e) => setError((e as Error).message))
    api.getDividendTypes().then(setTypes).catch((e) => setError((e as Error).message))
  }, [refreshSummary, refreshSpecialCases, refreshOverrides])

  const filters = useCallback(
    (): DividendFilters => ({
      nemo: nemo || undefined,
      tipo: tipo || undefined,
      date_from: dateFrom || undefined,
      date_to: dateTo || undefined,
      fx_pending: fxOnly ? true : undefined,
    }),
    [nemo, tipo, dateFrom, dateTo, fxOnly],
  )

  useEffect(() => {
    api
      .listDividends({ ...filters(), limit: PAGE_SIZE, offset: page * PAGE_SIZE })
      .then(setDividends)
      .catch((e) => setError((e as Error).message))
  }, [filters, page])

  useEffect(() => {
    if (!nemo) {
      setTimelineRows([])
      return
    }
    api
      .listDividends({ nemo, limit: EXPORT_LIMIT })
      .then((res) => setTimelineRows(res.rows))
      .catch((e) => setError((e as Error).message))
  }, [nemo])

  useEffect(() => {
    if (!showAllActions) return
    api
      .listCorporateActions({ limit: 500 })
      .then(setAllActions)
      .catch((e) => setError((e as Error).message))
  }, [showAllActions])

  async function handleExportCsv() {
    setError(null)
    try {
      const res = await api.listDividends({ ...filters(), limit: EXPORT_LIMIT })
      const blob = new Blob([toCsv(res.rows)], { type: 'text/csv;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `dividends${nemo ? `_${nemo}` : ''}.csv`
      a.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  async function handleReload() {
    setError(null)
    try {
      const { job_id } = await api.triggerLoadDividendos()
      setLoadJobId(job_id)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  const totalPages = dividends ? Math.max(1, Math.ceil(dividends.total / PAGE_SIZE)) : 1

  return (
    <section>
      <h2>Dividends</h2>
      <p className="muted">
        Chilean dividends and corporate actions loaded from the dividendosbolsa archive — browse and export the
        history, review special cases (spin-offs, exchanges, unresolved tickers), and record manual corrections that
        survive reloads.
      </p>
      {error && <p className="error-text">{error}</p>}

      {summary && (
        <>
          <div className="stat-tiles">
            <div className="stat-tile">
              <div className="stat-value">{summary.dividends.toLocaleString()}</div>
              <div className="stat-label muted">dividends</div>
            </div>
            <div className="stat-tile">
              <div className="stat-value">{summary.corporate_actions.toLocaleString()}</div>
              <div className="stat-label muted">corporate actions</div>
            </div>
            <div className="stat-tile">
              <div className="stat-value">{summary.manual_review_pending + summary.unresolved_counterparties}</div>
              <div className="stat-label muted">special cases pending</div>
            </div>
            <div className="stat-tile">
              <div className="stat-value">{summary.fx_pending}</div>
              <div className="stat-label muted">fx pending</div>
            </div>
            <div className="stat-tile">
              <div className="stat-value">{summary.dividend_overrides + summary.corporate_action_overrides}</div>
              <div className="stat-label muted">active overrides</div>
            </div>
          </div>

          <div className="split-2">
            <div>
              <h3>By dividend type</h3>
              <table>
                <thead>
                  <tr>
                    <th>Type</th>
                    <th>Count</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.by_dividend_type.map((t) => (
                    <tr key={t.code}>
                      <td>{t.code}</td>
                      <td>{t.count.toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div>
              <h3>By corporate action type</h3>
              <table>
                <thead>
                  <tr>
                    <th>Type</th>
                    <th>Count</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.by_action_type.map((t) => (
                    <tr key={t.code}>
                      <td>{t.code}</td>
                      <td>{t.count.toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}

      <h3>Browse dividends</h3>
      <form className="inline" onSubmit={(e) => e.preventDefault()}>
        <label>
          Ticker
          <select value={nemo} onChange={(e) => { setNemo(e.target.value); setPage(0) }}>
            <option value="">all</option>
            {nemos.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <label>
          Type
          <select value={tipo} onChange={(e) => { setTipo(e.target.value); setPage(0) }}>
            <option value="">all</option>
            {types?.dividend_types.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <label>
          From
          <input type="date" value={dateFrom} onChange={(e) => { setDateFrom(e.target.value); setPage(0) }} />
        </label>
        <label>
          To
          <input type="date" value={dateTo} onChange={(e) => { setDateTo(e.target.value); setPage(0) }} />
        </label>
        <label>
          FX pending only
          <input type="checkbox" checked={fxOnly} onChange={(e) => { setFxOnly(e.target.checked); setPage(0) }} />
        </label>
        <button className="secondary" type="button" onClick={handleExportCsv}>
          Export CSV
        </button>
      </form>

      {nemo && timelineRows.length > 0 && (
        <>
          <h3>Payment history — {nemo}</h3>
          <DividendTimeline rows={timelineRows} />
        </>
      )}

      {dividends ? (
        <>
          <p className="muted">
            {dividends.total.toLocaleString()} row(s)
            {dividends.total > PAGE_SIZE && ` — page ${page + 1} of ${totalPages}`}
          </p>
          <table>
            <thead>
              <tr>
                <th>Ticker</th>
                <th>Fec. límite</th>
                <th>Fec. pago</th>
                <th>Type</th>
                <th>Paid</th>
                <th>Declared</th>
                <th>Source</th>
                <th>Description</th>
              </tr>
            </thead>
            <tbody>
              {dividends.rows.map((d) => (
                <tr key={d.id}>
                  <td>{d.nemo}</td>
                  <td>{d.fec_lim}</td>
                  <td>{d.fec_pago ?? '—'}</td>
                  <td>
                    <span className="badge badge-pending">{d.tipo}</span>
                  </td>
                  <td>{amount(d.paid_amount)}</td>
                  <td>
                    {amount(d.declared_amount)}
                    {d.declared_currency ? ` ${d.declared_currency}` : ''}
                    {d.fx_pending && (
                      <>
                        {' '}
                        <span className="badge badge-extracted">fx pending</span>
                      </>
                    )}
                  </td>
                  <td>
                    {d.classification_source === 'manual' ? (
                      <span className="badge badge-loaded">manual</span>
                    ) : (
                      <span className="muted">auto</span>
                    )}
                  </td>
                  <td>{d.descrip_vc}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {dividends.total > PAGE_SIZE && (
            <form className="inline" onSubmit={(e) => e.preventDefault()}>
              <button className="secondary" type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>
                ← Prev
              </button>
              <button
                className="secondary"
                type="button"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage(page + 1)}
              >
                Next →
              </button>
            </form>
          )}
        </>
      ) : (
        <p className="muted">loading dividends…</p>
      )}

      <h3>Special cases</h3>
      <p className="muted">
        Corporate actions that need a human decision: unclassified rows and counterparty tickers that don't resolve to
        a known stock (equity conversions like ENERSIS → ENELAM/ENELCHILE, or renames like LAN → LTM). Resolving marks
        the row manual so reloads never overwrite it; saving an override also re-applies the fix on every future load.
      </p>
      <SpecialCasesTable
        rows={pendingActions}
        types={types}
        onChanged={() => {
          refreshSpecialCases()
          refreshSummary()
          refreshOverrides()
        }}
        onError={setError}
      />
      <form className="inline" onSubmit={(e) => e.preventDefault()}>
        <button className="secondary" type="button" onClick={() => setShowAllActions(!showAllActions)}>
          {showAllActions ? 'Hide' : 'Show'} all corporate actions
        </button>
      </form>
      {showAllActions && allActions && (
        <>
          <p className="muted">{allActions.total.toLocaleString()} corporate action(s), most recent first (max 500 shown)</p>
          <SpecialCasesTable
            rows={allActions.rows}
            types={types}
            onChanged={() => {
              refreshSpecialCases()
              refreshSummary()
              refreshOverrides()
              api.listCorporateActions({ limit: 500 }).then(setAllActions).catch((e) => setError((e as Error).message))
            }}
            onError={setError}
          />
        </>
      )}

      <h3>Add a manual dividend</h3>
      <AddDividendForm
        nemos={nemos}
        types={types}
        onCreated={() => {
          refreshSummary()
          api
            .listDividends({ ...filters(), limit: PAGE_SIZE, offset: page * PAGE_SIZE })
            .then(setDividends)
            .catch((e) => setError((e as Error).message))
        }}
        onError={setError}
      />

      <h3>Classification overrides</h3>
      <p className="muted">
        Keyed by normalized description — applied to every matching row on each reload, so corrections persist even if
        the source archive is re-imported from scratch.
      </p>
      <OverrideForms types={types} onCreated={() => { refreshOverrides(); refreshSummary() }} onError={setError} />
      <OverridesList
        divOverrides={divOverrides}
        caOverrides={caOverrides}
        onChanged={() => {
          refreshOverrides()
          refreshSummary()
        }}
        onError={setError}
      />

      <h3>Reload from source</h3>
      <form className="inline" onSubmit={(e) => e.preventDefault()}>
        <button className="primary" type="button" onClick={handleReload}>
          Load dividendos archive
        </button>
        <span className="muted">idempotent — applies overrides, never overwrites manual rows</span>
      </form>
      {loadJobId && <JobWatcher jobId={loadJobId} />}
    </section>
  )
}

function SpecialCasesTable({
  rows,
  types,
  onChanged,
  onError,
}: {
  rows: CorporateActionRow[]
  types: DividendTypeCodes | null
  onChanged: () => void
  onError: (msg: string | null) => void
}) {
  const [resolvingId, setResolvingId] = useState<number | null>(null)

  if (rows.length === 0) {
    return <p className="muted">Nothing pending — all corporate actions are classified and resolved.</p>
  }

  return (
    <table>
      <thead>
        <tr>
          <th>Ticker</th>
          <th>Fec. límite</th>
          <th>Type</th>
          <th>Ratio</th>
          <th>Counterparty</th>
          <th>Description</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        {rows.map((a) => (
          <SpecialCaseRow
            key={a.id}
            action={a}
            types={types}
            resolving={resolvingId === a.id}
            onToggleResolve={() => setResolvingId(resolvingId === a.id ? null : a.id)}
            onChanged={() => {
              setResolvingId(null)
              onChanged()
            }}
            onError={onError}
          />
        ))}
      </tbody>
    </table>
  )
}

function SpecialCaseRow({
  action,
  types,
  resolving,
  onToggleResolve,
  onChanged,
  onError,
}: {
  action: CorporateActionRow
  types: DividendTypeCodes | null
  resolving: boolean
  onToggleResolve: () => void
  onChanged: () => void
  onError: (msg: string | null) => void
}) {
  const [actionType, setActionType] = useState(action.action_type)
  const [ratioNew, setRatioNew] = useState(action.ratio_new?.toString() ?? '')
  const [ratioOld, setRatioOld] = useState(action.ratio_old?.toString() ?? '')
  const [counterparty, setCounterparty] = useState(action.counterparty_nemo ?? '')
  const [alsoOverride, setAlsoOverride] = useState(false)
  const [saving, setSaving] = useState(false)

  async function handleSave() {
    setSaving(true)
    onError(null)
    try {
      await api.reviewCorporateAction(action.id, {
        action_type: actionType,
        ratio_new: ratioNew ? Number(ratioNew) : undefined,
        ratio_old: ratioOld ? Number(ratioOld) : undefined,
        counterparty_nemo: counterparty || undefined,
      })
      if (alsoOverride) {
        await api.createCorporateActionOverride({
          descrip: action.descrip_vc,
          action_type_code: actionType,
          ratio_new: ratioNew ? Number(ratioNew) : undefined,
          ratio_old: ratioOld ? Number(ratioOld) : undefined,
          counterparty_nemo: counterparty || undefined,
          note: `resolved from UI (${action.nemo} ${action.fec_lim})`,
        })
      }
      onChanged()
    } catch (err) {
      onError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <tr>
        <td>{action.nemo}</td>
        <td>{action.fec_lim}</td>
        <td>
          <span className={action.action_type === 'manual_review' ? 'badge badge-error' : 'badge badge-pending'}>
            {action.action_type}
          </span>
          {action.reviewed_at && <span className="badge badge-loaded">reviewed</span>}
        </td>
        <td>{action.ratio_new != null && action.ratio_old != null ? `${action.ratio_new} × ${action.ratio_old}` : '—'}</td>
        <td>
          {action.counterparty_nemo ?? '—'}
          {action.counterparty_nemo && !action.counterparty_resolved && (
            <>
              {' '}
              <span className="badge badge-extracted">unknown ticker</span>
            </>
          )}
        </td>
        <td>{action.descrip_vc}</td>
        <td>
          <button className="secondary" type="button" onClick={onToggleResolve}>
            {resolving ? 'Cancel' : 'Resolve'}
          </button>
        </td>
      </tr>
      {resolving && (
        <tr>
          <td colSpan={7}>
            <form className="inline" onSubmit={(e) => e.preventDefault()}>
              <label>
                Action type
                <select value={actionType} onChange={(e) => setActionType(e.target.value)}>
                  {types?.corporate_action_types.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                New shares
                <input type="number" step="any" value={ratioNew} onChange={(e) => setRatioNew(e.target.value)} size={8} />
              </label>
              <label>
                Old shares
                <input type="number" step="any" value={ratioOld} onChange={(e) => setRatioOld(e.target.value)} size={8} />
              </label>
              <label>
                Counterparty ticker
                <input type="text" value={counterparty} onChange={(e) => setCounterparty(e.target.value)} size={12} />
              </label>
              <label>
                Also save as override
                <input type="checkbox" checked={alsoOverride} onChange={(e) => setAlsoOverride(e.target.checked)} />
              </label>
              <button className="primary" type="button" onClick={handleSave} disabled={saving}>
                {saving ? 'saving…' : 'Save & mark reviewed'}
              </button>
            </form>
          </td>
        </tr>
      )}
    </>
  )
}

function AddDividendForm({
  nemos,
  types,
  onCreated,
  onError,
}: {
  nemos: string[]
  types: DividendTypeCodes | null
  onCreated: () => void
  onError: (msg: string | null) => void
}) {
  const [nemo, setNemo] = useState('')
  const [tipo, setTipo] = useState('definitivo')
  const [descrip, setDescrip] = useState('')
  const [fecLim, setFecLim] = useState('')
  const [fecPago, setFecPago] = useState('')
  const [paidAmount, setPaidAmount] = useState('')
  const [currency, setCurrency] = useState('CLP')
  const [saving, setSaving] = useState(false)
  const [result, setResult] = useState<string | null>(null)

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setSaving(true)
    setResult(null)
    onError(null)
    try {
      const created = await api.createDividend({
        nemo,
        tipo,
        descrip_vc: descrip,
        fec_lim: fecLim,
        fec_pago: fecPago || undefined,
        paid_amount: paidAmount ? Number(paidAmount) : undefined,
        declared_amount: paidAmount ? Number(paidAmount) : undefined,
        declared_currency: currency || undefined,
      })
      setResult(`added ${created.nemo} ${created.fec_lim} (id ${created.id})`)
      setDescrip('')
      setPaidAmount('')
      onCreated()
    } catch (err) {
      onError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <form className="inline" onSubmit={handleSubmit}>
        <label>
          Ticker
          <input type="text" list="dividend-nemos" value={nemo} onChange={(e) => setNemo(e.target.value)} size={12} required />
          <datalist id="dividend-nemos">
            {nemos.map((n) => (
              <option key={n} value={n} />
            ))}
          </datalist>
        </label>
        <label>
          Type
          <select value={tipo} onChange={(e) => setTipo(e.target.value)}>
            {types?.dividend_types.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <label>
          Description
          <input type="text" value={descrip} onChange={(e) => setDescrip(e.target.value)} size={28} required />
        </label>
        <label>
          Fec. límite
          <input type="date" value={fecLim} onChange={(e) => setFecLim(e.target.value)} required />
        </label>
        <label>
          Fec. pago
          <input type="date" value={fecPago} onChange={(e) => setFecPago(e.target.value)} />
        </label>
        <label>
          Amount / share
          <input type="number" step="any" value={paidAmount} onChange={(e) => setPaidAmount(e.target.value)} size={10} />
        </label>
        <label>
          Currency
          <input type="text" value={currency} onChange={(e) => setCurrency(e.target.value)} size={5} />
        </label>
        <button className="primary" type="submit" disabled={saving || !nemo || !descrip || !fecLim}>
          {saving ? 'saving…' : 'Add dividend'}
        </button>
      </form>
      {result && <p className="muted">{result}</p>}
    </>
  )
}

function OverrideForms({
  types,
  onCreated,
  onError,
}: {
  types: DividendTypeCodes | null
  onCreated: () => void
  onError: (msg: string | null) => void
}) {
  const [kind, setKind] = useState<'dividend' | 'corporate_action'>('dividend')
  const [descrip, setDescrip] = useState('')
  const [typeCode, setTypeCode] = useState('')
  const [ratioNew, setRatioNew] = useState('')
  const [ratioOld, setRatioOld] = useState('')
  const [counterparty, setCounterparty] = useState('')
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)

  const codes = kind === 'dividend' ? types?.dividend_types : types?.corporate_action_types

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!typeCode) return
    setSaving(true)
    onError(null)
    try {
      if (kind === 'dividend') {
        await api.createDividendOverride({ descrip, tipo_code: typeCode, note: note || undefined })
      } else {
        await api.createCorporateActionOverride({
          descrip,
          action_type_code: typeCode,
          ratio_new: ratioNew ? Number(ratioNew) : undefined,
          ratio_old: ratioOld ? Number(ratioOld) : undefined,
          counterparty_nemo: counterparty || undefined,
          note: note || undefined,
        })
      }
      setDescrip('')
      setNote('')
      onCreated()
    } catch (err) {
      onError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <form className="inline" onSubmit={handleSubmit}>
      <label>
        Kind
        <select
          value={kind}
          onChange={(e) => {
            setKind(e.target.value as 'dividend' | 'corporate_action')
            setTypeCode('')
          }}
        >
          <option value="dividend">dividend</option>
          <option value="corporate_action">corporate action</option>
        </select>
      </label>
      <label>
        Description to match
        <input type="text" value={descrip} onChange={(e) => setDescrip(e.target.value)} size={30} required />
      </label>
      <label>
        Reclassify as
        <select value={typeCode} onChange={(e) => setTypeCode(e.target.value)} required>
          <option value="">choose…</option>
          {codes?.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>
      </label>
      {kind === 'corporate_action' && (
        <>
          <label>
            New shares
            <input type="number" step="any" value={ratioNew} onChange={(e) => setRatioNew(e.target.value)} size={8} />
          </label>
          <label>
            Old shares
            <input type="number" step="any" value={ratioOld} onChange={(e) => setRatioOld(e.target.value)} size={8} />
          </label>
          <label>
            Counterparty ticker
            <input type="text" value={counterparty} onChange={(e) => setCounterparty(e.target.value)} size={12} />
          </label>
        </>
      )}
      <label>
        Note
        <input type="text" value={note} onChange={(e) => setNote(e.target.value)} size={20} />
      </label>
      <button className="primary" type="submit" disabled={saving || !descrip || !typeCode}>
        {saving ? 'saving…' : 'Save override'}
      </button>
    </form>
  )
}

function OverridesList({
  divOverrides,
  caOverrides,
  onChanged,
  onError,
}: {
  divOverrides: DividendOverride[]
  caOverrides: CorporateActionOverride[]
  onChanged: () => void
  onError: (msg: string | null) => void
}) {
  async function handleDelete(kind: 'dividend' | 'corporate_action', descripNorm: string) {
    onError(null)
    try {
      if (kind === 'dividend') await api.deleteDividendOverride(descripNorm)
      else await api.deleteCorporateActionOverride(descripNorm)
      onChanged()
    } catch (err) {
      onError((err as Error).message)
    }
  }

  if (divOverrides.length === 0 && caOverrides.length === 0) {
    return <p className="muted">No overrides defined yet.</p>
  }

  return (
    <table>
      <thead>
        <tr>
          <th>Kind</th>
          <th>Description (normalized)</th>
          <th>Reclassified as</th>
          <th>Details</th>
          <th>Note</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        {divOverrides.map((o) => (
          <tr key={`d-${o.descrip_norm}`}>
            <td>dividend</td>
            <td>{o.descrip_norm}</td>
            <td>
              <span className="badge badge-pending">{o.tipo_code}</span>
            </td>
            <td>
              {o.declared_amount != null ? `${o.declared_amount} ${o.declared_currency ?? ''}` : '—'}
            </td>
            <td>{o.note ?? '—'}</td>
            <td>
              <button className="secondary" type="button" onClick={() => handleDelete('dividend', o.descrip_norm)}>
                Delete
              </button>
            </td>
          </tr>
        ))}
        {caOverrides.map((o) => (
          <tr key={`c-${o.descrip_norm}`}>
            <td>corp. action</td>
            <td>{o.descrip_norm}</td>
            <td>
              <span className="badge badge-pending">{o.action_type_code}</span>
            </td>
            <td>
              {o.ratio_new != null && o.ratio_old != null ? `${o.ratio_new} × ${o.ratio_old}` : ''}
              {o.counterparty_nemo ? ` → ${o.counterparty_nemo}` : ''}
              {o.ratio_new == null && !o.counterparty_nemo ? '—' : ''}
            </td>
            <td>{o.note ?? '—'}</td>
            <td>
              <button
                className="secondary"
                type="button"
                onClick={() => handleDelete('corporate_action', o.descrip_norm)}
              >
                Delete
              </button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
