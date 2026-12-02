import { useCallback, useEffect, useState } from 'react'
import { api, type EvolutionLot, type EvolutionRow, type InvestmentEvolution } from '../lib/api'

// Números con coma decimal y sin separador de miles.
const fmt = (n: number | undefined | null) =>
  n === undefined || n === null ? '—' : String(Number(n.toFixed(6))).replace('.', ',')
const signed = (n: number) => (n > 0 ? '+' : n < 0 ? '−' : '') + fmt(Math.abs(n))
const parseDecimal = (v: string) => Number(v.trim().replace(',', '.'))

const SOURCE: Record<string, string> = { texto: 'del texto', override: 'editado a mano', guardado: 'guardado' }

export function InvestmentEvolutionPage() {
  const [stocks, setStocks] = useState<string[]>([])
  const [nemo, setNemo] = useState('')
  const [shares, setShares] = useState('100')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [exercise, setExercise] = useState<string[]>([])
  const [skip, setSkip] = useState<string[]>([])
  const [auto, setAuto] = useState(false)
  const [data, setData] = useState<InvestmentEvolution | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [edits, setEdits] = useState<Record<string, { strike: string; currency: string }>>({})

  useEffect(() => {
    api.listDividendStocks().then(setStocks).catch((e) => setError((e as Error).message))
  }, [])

  const run = useCallback(
    async (ex: string[], sk: string[] = skip, au: boolean = auto) => {
      const qty = Number(shares)
      if (!nemo || !startDate || !Number.isInteger(qty) || qty <= 0) {
        setError('Elige un ticker, una cantidad entera mayor que 0 y una fecha de inicio.')
        return
      }
      setLoading(true)
      setError(null)
      try {
        setData(
          await api.investmentEvolution({
            nemo,
            shares: qty,
            start_date: startDate,
            end_date: endDate || undefined,
            exercise: ex,
            skip: sk,
            auto_exercise: au,
          }),
        )
      } catch (e) {
        setError((e as Error).message)
      } finally {
        setLoading(false)
      }
    },
    [nemo, shares, startDate, endDate, skip, auto],
  )

  function toggleExercise(key: string, on: boolean) {
    const next = on ? [...exercise.filter((k) => k !== key), key] : exercise.filter((k) => k !== key)
    const nextSkip = on ? skip.filter((k) => k !== key) : [...skip.filter((k) => k !== key), key]
    setExercise(next)
    setSkip(nextSkip)
    run(next, nextSkip)
  }

  function toggleAuto(on: boolean) {
    setAuto(on)
    setExercise([])
    setSkip([])
    if (data) run([], [], on)
  }

  async function saveTerms(lot: EvolutionLot) {
    const e = edits[lot.key]
    if (!e) return
    const strike = parseDecimal(e.strike)
    if (!(strike > 0) || !e.currency.trim()) {
      setError('El precio de ejercicio debe ser mayor que 0 y llevar moneda (CLP, UF, USD…).')
      return
    }
    setError(null)
    try {
      await api.setRightsTerms({
        nemo: lot.nemo,
        fec_lim: lot.fec_lim,
        descrip: lot.descrip,
        strike_price: strike,
        strike_currency: e.currency.trim().toUpperCase(),
        note: 'Editado desde la calculadora de evolución',
      })
      setEdits((prev) => {
        const { [lot.key]: _, ...rest } = prev
        return rest
      })
      await run(exercise, skip)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  const tickers = data?.tickers ?? []
  const currencies = data?.currencies ?? []

  return (
    <>
      <h2>Evolución inversión</h2>
      <p className="muted">
        Cuántas acciones, OSA y caja quedan tras cada evento. Tienes derecho a un evento si tienes la acción el día
        <em> fec. límite</em> (empezar ese día cuenta). Las cantidades se redondean hacia abajo. Las acciones liberadas
        entran a costo 0. Una OSA da derecho a una acción: sin ejercer se vende el día que se recibe (valor no
        disponible, no hay precios); al ejercer, en <em>fec. pago</em> se paga el precio de ejercicio en su moneda.
      </p>

      <form
        className="inline"
        onSubmit={(e) => {
          e.preventDefault()
          setExercise([])
          setSkip([])
          run([], [])
        }}
      >
        <label>
          Ticker
          <input type="text" list="evo-stocks" value={nemo} onChange={(e) => setNemo(e.target.value)} size={12} required />
          <datalist id="evo-stocks">
            {stocks.map((s) => (
              <option key={s} value={s} />
            ))}
          </datalist>
        </label>
        <label>
          Acciones iniciales
          <input type="number" min={1} step={1} value={shares} onChange={(e) => setShares(e.target.value)} size={10} />
        </label>
        <label>
          Fecha de inicio
          <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} required />
        </label>
        <label>
          Hasta (opcional)
          <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
        </label>
        <button className="primary" type="submit" disabled={loading}>
          {loading ? 'calculando…' : 'Calcular'}
        </button>
      </form>
      <p>
        <label>
          <input type="checkbox" checked={auto} onChange={(e) => toggleAuto(e.target.checked)} /> Ejercer todas las OSA
          en el dinero
        </label>{' '}
        <span className="muted">
          compara el precio de la acción que se recibe (último cierre hasta 7 días antes de la fecha de pago) con el
          precio de ejercicio en CLP; si no hay precio o el ejercicio no es en CLP, se ejerce igual. Puedes
          desmarcar una a mano.
        </span>
      </p>

      {error && <p className="error">{error}</p>}

      {data && (
        <>
          <p>
            <strong>Resultado:</strong>{' '}
            {Object.entries(data.final.holdings)
              .map(([t, n]) => `${fmt(n)} ${t}`)
              .join(' · ')}
            {data.final.osa ? ` · ${fmt(data.final.osa)} OSA` : ''}
            {Object.keys(data.final.cash).length > 0 && ' · caja: '}
            {Object.entries(data.final.cash)
              .map(([c, v]) => `${signed(v)} ${c}`)
              .join(' · ')}
          </p>
          <div style={{ overflowX: 'auto' }}>
            <table>
              <thead>
                <tr>
                  <th>Fecha</th>
                  <th>Evento</th>
                  <th>Descripción</th>
                  <th>Cambio</th>
                  {tickers.map((t) => (
                    <th key={t}>Acciones {t}</th>
                  ))}
                  <th>OSA</th>
                  {currencies.map((c) => (
                    <th key={c}>Caja {c}</th>
                  ))}
                  <th>Detalle</th>
                </tr>
              </thead>
              <tbody>
                {data.rows.map((r, i) => (
                  <Row
                    key={i}
                    r={r}
                    tickers={tickers}
                    currencies={currencies}
                    exercised={r.lot ? r.lot.exercised : false}
                    edit={r.lot ? edits[r.lot.key] : undefined}
                    onToggle={toggleExercise}
                    onEdit={(lot, v) => setEdits((prev) => ({ ...prev, [lot.key]: v }))}
                    onSave={saveTerms}
                  />
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  )
}

function Row({
  r,
  tickers,
  currencies,
  exercised,
  edit,
  onToggle,
  onEdit,
  onSave,
}: {
  r: EvolutionRow
  tickers: string[]
  currencies: string[]
  exercised: boolean
  edit: { strike: string; currency: string } | undefined
  onToggle: (key: string, on: boolean) => void
  onEdit: (lot: EvolutionLot, v: { strike: string; currency: string }) => void
  onSave: (lot: EvolutionLot) => void
}) {
  const deltas = [
    ...Object.entries(r.delta_shares).map(([t, n]) => `${t} ${signed(n)}`),
    ...(r.delta_osa ? [`OSA ${signed(r.delta_osa)}`] : []),
    ...Object.entries(r.delta_cash).map(([c, v]) => `${c} ${signed(v)}`),
  ]
  const lot = r.lot
  const strikeText = edit?.strike ?? (lot?.strike != null ? fmt(lot.strike) : '')
  const currencyText = edit?.currency ?? lot?.currency ?? ''
  return (
    <tr style={r.calculated ? undefined : { background: 'rgba(255,170,0,0.12)' }}>
      <td>{r.date}</td>
      <td>
        {r.label}
        {!r.calculated && <span className="badge badge-error"> ⚠ no calculado</span>}
        {r.unavailable && (
          <span title="Valor no disponible: no hay precios" style={{ marginLeft: 6 }}>
            ☁ no disponible
          </span>
        )}
      </td>
      <td>{r.description}</td>
      <td>{deltas.length ? deltas.map((d, i) => <div key={i}>{d}</div>) : '—'}</td>
      {tickers.map((t) => (
        <td key={t}>{r.holdings[t] === undefined ? '—' : fmt(r.holdings[t])}</td>
      ))}
      <td>{r.osa ? fmt(r.osa) : '—'}</td>
      {currencies.map((c) => (
        <td key={c}>{r.cash[c] === undefined ? '—' : signed(r.cash[c])}</td>
      ))}
      <td>
        {r.notes.map((n, i) => (
          <div key={i} className="muted">
            {n}
          </div>
        ))}
        {lot && r.kind === 'osa_received' && (
          <div style={{ marginTop: 4 }}>
            <label>
              <input
                type="checkbox"
                checked={exercised}
                disabled={lot.strike == null || lot.qty === 0}
                onChange={(e) => onToggle(lot.key, e.target.checked)}
              />{' '}
              Ejercer {fmt(lot.qty)} OSA
            </label>{' '}
            <span className="muted">
              precio ({lot.strike_source ? SOURCE[lot.strike_source] : 'falta'}):
            </span>{' '}
            <input
              type="text"
              inputMode="decimal"
              size={9}
              value={strikeText}
              placeholder="precio"
              onChange={(e) => onEdit(lot, { strike: e.target.value, currency: currencyText })}
            />{' '}
            <input
              type="text"
              size={4}
              value={currencyText}
              placeholder="mon."
              onChange={(e) => onEdit(lot, { strike: strikeText, currency: e.target.value })}
            />{' '}
            {edit && (
              <button className="secondary" type="button" onClick={() => onSave(lot)}>
                guardar
              </button>
            )}
            {lot.itm === true && <span className="badge"> en el dinero</span>}
            {lot.itm === false && <span className="badge badge-error"> fuera del dinero</span>}
          </div>
        )}
      </td>
    </tr>
  )
}
