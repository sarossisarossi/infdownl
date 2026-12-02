import { useCallback, useEffect, useState } from 'react'
import { api, type DividendTypeCodes, type ManualEntries, type ManualRegistry } from '../lib/api'
import { dividendProblems, nemoError, normalizeNemo, parseDecimalStrict } from '../lib/manualValidation'
import { AddCorporateActionForm } from './DividendsPage'

function Problems({ items }: { items: string[] }) {
  if (!items.length) return null
  return (
    <ul className="error">
      {items.map((p) => (
        <li key={p}>{p}</li>
      ))}
    </ul>
  )
}

export function ManualEntryPage() {
  const [nemos, setNemos] = useState<string[]>([])
  const [types, setTypes] = useState<DividendTypeCodes | null>(null)
  const [registry, setRegistry] = useState<ManualRegistry | null>(null)
  const [entries, setEntries] = useState<ManualEntries | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(() => {
    api.listDividendStocks().then(setNemos).catch((e) => setError((e as Error).message))
    api.manualRegistry().then(setRegistry).catch((e) => setError((e as Error).message))
    api.manualEntries().then(setEntries).catch((e) => setError((e as Error).message))
  }, [])

  useEffect(() => {
    refresh()
    api.getDividendTypes().then(setTypes).catch((e) => setError((e as Error).message))
  }, [refresh])

  function downloadRegistry() {
    if (!registry) return
    const blob = new Blob([JSON.stringify(registry, null, 2)], { type: 'application/json' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = 'manual_registry.json'
    a.click()
    URL.revokeObjectURL(a.href)
  }

  async function remove(kind: 'dividends' | 'corporate-actions' | 'stocks', id: number, what: string) {
    if (!window.confirm(`¿Borrar ${what}? Solo se borra la carga manual; queda registrado en el historial.`)) return
    setError(null)
    try {
      await api.deleteManual(kind, id)
      refresh()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const createdDividends = entries?.dividends ?? []
  const createdActions = entries?.corporate_actions ?? []

  return (
    <>
      <h2>Carga manual</h2>
      <p className="muted">
        Todo lo que se ingresa aquí queda marcado como manual: las cargas automáticas nunca lo sobrescriben, se
        registra en el historial de cambios y se incluye en el registro manual para replicarlo en otro computador.
        Números con coma o punto decimal, sin separador de miles. El monto pagado es siempre CLP.
      </p>
      {error && <p className="error">{error}</p>}

      <h3>1. Crear ticker</h3>
      <StockForm onCreated={refresh} onError={setError} />

      <h3>2. Agregar dividendo</h3>
      <DividendForm nemos={nemos} types={types} onCreated={refresh} onError={setError} />

      <h3>3. Agregar acción corporativa (canje, conversión, split, emisión…)</h3>
      <AddCorporateActionForm nemos={nemos} types={types} onCreated={refresh} onError={setError} />

      <h3>Lo ingresado a mano</h3>
      <p className="muted">
        Aquí se pueden borrar solo las cargas manuales; las filas del archivo fuente no se borran (se excluyen
        desde Dividends). Un ticker se puede borrar cuando ya no tiene filas.
      </p>
      {registry && (
        <p className="muted">
          Filas del cargador marcadas manuales (editadas a mano):{' '}
          {registry.dividends.filter((d) => !d.created).length + registry.corporate_actions.filter((a) => !a.created).length}
          <button className="secondary" type="button" onClick={downloadRegistry} style={{ marginLeft: 12 }}>
            Exportar registro (JSON)
          </button>
          {' '}Para replicar: guardar el JSON en <code>manual_overrides/manual_registry.json</code> y comitearlo (o{' '}
          <code>python scripts/manual_registry.py export</code>).
        </p>
      )}
      {entries && (
        <>
          {entries.stocks.length > 0 && (
            <table>
              <thead>
                <tr>
                  <th>Ticker manual</th>
                  <th>Dividendos</th>
                  <th>Acciones corp.</th>
                  <th>Precios</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {entries.stocks.map((s) => {
                  const busy = s.dividends + s.corporate_actions + s.prices > 0
                  return (
                    <tr key={s.id}>
                      <td>{s.nemo}</td>
                      <td>{s.dividends}</td>
                      <td>{s.corporate_actions}</td>
                      <td>{s.prices}</td>
                      <td>
                        <button
                          className="secondary"
                          type="button"
                          disabled={busy}
                          title={busy ? 'Borre primero sus filas' : undefined}
                          onClick={() => remove('stocks', s.id, `el ticker ${s.nemo}`)}
                        >
                          borrar
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
          {createdActions.length > 0 && (
            <table>
              <thead>
                <tr>
                  <th>Ticker</th>
                  <th>fec_lim</th>
                  <th>Tipo</th>
                  <th>Descripción</th>
                  <th>Contraparte</th>
                  <th>Ratio</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {createdActions.map((a) => (
                  <tr key={a.id}>
                    <td>{a.nemo}</td>
                    <td>{a.fec_lim}</td>
                    <td>{a.action_type}</td>
                    <td>{a.descrip_vc}</td>
                    <td>{a.counterparty_nemo ?? '—'}</td>
                    <td>
                      {a.ratio_new} / {a.ratio_old}
                    </td>
                    <td>
                      <button
                        className="secondary"
                        type="button"
                        onClick={() => remove('corporate-actions', a.id, `la acción de ${a.nemo} del ${a.fec_lim} (${a.descrip_vc})`)}
                      >
                        borrar
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {createdDividends.length > 0 && (
            <table>
              <thead>
                <tr>
                  <th>Ticker</th>
                  <th>fec_lim</th>
                  <th>Descripción</th>
                  <th>Declarado</th>
                  <th>Pagado CLP</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {createdDividends.map((d) => (
                  <tr key={d.id}>
                    <td>{d.nemo}</td>
                    <td>{d.fec_lim}</td>
                    <td>{d.descrip_vc}</td>
                    <td>
                      {d.declared_amount ?? '—'} {d.declared_currency ?? ''}
                    </td>
                    <td>{d.paid_amount ?? '—'}</td>
                    <td>
                      <button
                        className="secondary"
                        type="button"
                        onClick={() => remove('dividends', d.id, `el dividendo de ${d.nemo} del ${d.fec_lim} (${d.descrip_vc})`)}
                      >
                        borrar
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </>
  )
}

function StockForm({ onCreated, onError }: { onCreated: () => void; onError: (m: string | null) => void }) {
  const [nemo, setNemo] = useState('')
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [result, setResult] = useState<string | null>(null)
  const problem = nemo ? nemoError(nemo) : null

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setSaving(true)
    setResult(null)
    onError(null)
    try {
      const s = await api.createStock({ nemo: normalizeNemo(nemo), note: note.trim() || undefined })
      setResult(`ticker ${s.nemo} creado (origen ${s.origin})`)
      setNemo('')
      setNote('')
      onCreated()
    } catch (err) {
      onError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <form className="inline" onSubmit={submit}>
        <label>
          Ticker
          <input type="text" value={nemo} onChange={(e) => setNemo(e.target.value)} size={14} required />
        </label>
        <label>
          Nota
          <input type="text" value={note} onChange={(e) => setNote(e.target.value)} size={30} />
        </label>
        <button className="primary" type="submit" disabled={saving || !nemo || !!problem}>
          {saving ? 'guardando…' : 'Crear ticker'}
        </button>
      </form>
      <Problems items={problem ? [problem] : []} />
      {result && <p className="muted">{result}</p>}
    </>
  )
}

function DividendForm({
  nemos,
  types,
  onCreated,
  onError,
}: {
  nemos: string[]
  types: DividendTypeCodes | null
  onCreated: () => void
  onError: (m: string | null) => void
}) {
  const [nemo, setNemo] = useState('')
  const [tipo, setTipo] = useState('definitivo')
  const [descrip, setDescrip] = useState('')
  const [fecLim, setFecLim] = useState('')
  const [fecPago, setFecPago] = useState('')
  const [declaredAmount, setDeclaredAmount] = useState('')
  const [currency, setCurrency] = useState('CLP')
  const [paidAmount, setPaidAmount] = useState('')
  const [saving, setSaving] = useState(false)
  const [result, setResult] = useState<string | null>(null)
  const [dupHint, setDupHint] = useState(false)
  const [allowDup, setAllowDup] = useState(false)

  const problems = dividendProblems({ nemo, known: nemos, descrip, fecLim, fecPago, declaredAmount, currency, paidAmount })

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setSaving(true)
    setResult(null)
    onError(null)
    try {
      const declared = declaredAmount.trim() ? parseDecimalStrict(declaredAmount) : null
      const paid = paidAmount.trim() ? parseDecimalStrict(paidAmount) : null
      const created = await api.createDividend({
        nemo: normalizeNemo(nemo),
        tipo,
        descrip_vc: descrip.trim(),
        fec_lim: fecLim,
        fec_pago: fecPago || undefined,
        declared_amount: declared ?? undefined,
        declared_currency: currency.trim() ? currency.trim().toUpperCase() : undefined,
        paid_amount: paid ?? undefined,
        allow_duplicate: allowDup || undefined,
      })
      setResult(`dividendo agregado: ${created.nemo} ${created.fec_lim} (id ${created.id})`)
      setDescrip('')
      setDeclaredAmount('')
      setPaidAmount('')
      setDupHint(false)
      setAllowDup(false)
      onCreated()
    } catch (err) {
      if ((err as Error).message.startsWith('409')) setDupHint(true)
      onError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <form className="inline" onSubmit={submit}>
        <label>
          Ticker
          <input type="text" list="manual-div-nemos" value={nemo} onChange={(e) => setNemo(e.target.value)} size={12} required />
          <datalist id="manual-div-nemos">
            {nemos.map((n) => (
              <option key={n} value={n} />
            ))}
          </datalist>
        </label>
        <label>
          Tipo
          <select value={tipo} onChange={(e) => setTipo(e.target.value)}>
            {types?.dividend_types.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <label>
          Descripción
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
        <br />
        <label>
          Monto declarado
          <input type="text" inputMode="decimal" value={declaredAmount} onChange={(e) => setDeclaredAmount(e.target.value)} size={12} />
        </label>
        <label>
          Moneda declarada
          <input type="text" value={currency} onChange={(e) => setCurrency(e.target.value)} size={5} />
        </label>
        <label>
          Monto pagado (CLP)
          <input type="text" inputMode="decimal" value={paidAmount} onChange={(e) => setPaidAmount(e.target.value)} size={12} />
        </label>
        <button className="primary" type="submit" disabled={saving || problems.length > 0}>
          {saving ? 'guardando…' : 'Agregar dividendo'}
        </button>
        {dupHint && (
          <label>
            <input type="checkbox" checked={allowDup} onChange={(e) => setAllowDup(e.target.checked)} /> es otro pago idéntico
          </label>
        )}
      </form>
      {nemo && <Problems items={problems} />}
      {result && <p className="muted">{result}</p>}
    </>
  )
}
