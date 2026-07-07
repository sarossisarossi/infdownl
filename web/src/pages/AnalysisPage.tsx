import { useEffect, useState } from 'react'
import { api, type RegressionResult } from '../lib/api'
import { RegressionChart } from '../lib/RegressionChart'

export function AnalysisPage() {
  const [tickers, setTickers] = useState<string[]>([])
  const [ticker, setTicker] = useState('')
  const [window_, setWindow] = useState(20)
  const [result, setResult] = useState<RegressionResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .listTickers()
      .then((list) => {
        setTickers(list)
        if (list.length > 0) setTicker(list.includes('FALABELLA') ? 'FALABELLA' : list[0])
      })
      .catch((e) => setError((e as Error).message))
  }, [])

  useEffect(() => {
    if (!ticker) return
    setLoading(true)
    setError(null)
    api
      .getRegression(ticker, window_)
      .then(setResult)
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false))
  }, [ticker, window_])

  const buys = result?.trades.filter((t) => t.action === 'buy').length ?? 0
  const sells = result?.trades.filter((t) => t.action === 'sell').length ?? 0

  return (
    <section>
      <h2>Analysis</h2>
      <p className="muted">
        Walk-forward rolling-linear-regression price channel: fits an OLS line on the trailing N trading days, refits whenever
        price breaks outside the fitted line's own historical residual band, and marks buy/sell signals from the trend's
        implied annualized return.
      </p>

      <form className="inline" onSubmit={(e) => e.preventDefault()}>
        <label>
          Ticker
          <select value={ticker} onChange={(e) => setTicker(e.target.value)}>
            {tickers.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <label>
          Window (trading days)
          <input type="number" min={5} max={120} value={window_} onChange={(e) => setWindow(Number(e.target.value))} />
        </label>
      </form>

      {error && <p className="error-text">{error}</p>}
      {loading && <p className="muted">loading…</p>}

      {result && !loading && (
        <>
          <p>
            <strong>{result.trades.length}</strong> signals ({buys} buy / {sells} sell) over {result.points.length} trading
            days &mdash; simulated P&amp;L: <strong>{result.final_pnl.toLocaleString(undefined, { maximumFractionDigits: 0 })}</strong>
          </p>
          <RegressionChart points={result.points} trades={result.trades} />
        </>
      )}
    </section>
  )
}
