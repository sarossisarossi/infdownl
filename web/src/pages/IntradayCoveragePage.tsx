import { useEffect, useState } from 'react'
import { api, type IntradayCoverageRow } from '../lib/api'

const nf = (n: number) => n.toLocaleString('es-CL')
const PAGE = 200

// Intradía › Cobertura: por ticker, cuántas ventanas se pidieron, cuántas vinieron vacías o con error y cuántas velas hay.
export function IntradayCoveragePage({ onView }: { onView: (code: string, interval: string) => void }) {
  const [interval, setIv] = useState('1m')
  const [q, setQ] = useState('')
  const [problem, setProblem] = useState('')
  const [offset, setOffset] = useState(0)
  const [res, setRes] = useState<{ total: number; rows: IntradayCoverageRow[] } | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const t = setTimeout(() => {
      api.intradayCoverage(interval, q, problem, offset).then(setRes).catch((e) => setError((e as Error).message))
    }, 250)
    return () => clearTimeout(t)
  }, [interval, q, problem, offset])

  return (
    <div>
      <h2>Intradía › Cobertura</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Qué hay por ticker. «Vacías»: EODHD respondió sin velas (antes de que cotizara, o sin intradía). «Con error»: se vuelven a pedir
        en la próxima descarga. Clic en un ticker para verlo.
      </p>
      {error && <p className="error-text">{error}</p>}
      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
        <select value={interval} onChange={(e) => { setIv(e.target.value); setOffset(0) }}>
          <option value="1m">1 min</option><option value="5m">5 min</option><option value="1h">1 hora</option>
        </select>
        <input placeholder="Buscar ticker" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0) }} />
        <select value={problem} onChange={(e) => { setProblem(e.target.value); setOffset(0) }}>
          <option value="">Todos</option><option value="error">Con error</option><option value="empty">Solo vacías (sin ninguna vela)</option>
        </select>
        {res && <span className="muted">{nf(res.total)} tickers</span>}
      </div>
      {res && (
        <div className="scroll-box" style={{ maxHeight: '32rem' }}>
          <table>
            <thead><tr><th>Ticker</th><th>Con datos</th><th>Vacías</th><th>Con error</th><th>Velas</th><th>Desde</th><th>Hasta</th><th>Último error</th></tr></thead>
            <tbody>
              {res.rows.map((r) => (
                <tr key={r.code}>
                  <td><a href="#" onClick={(e) => { e.preventDefault(); onView(r.code, interval) }}><b>{r.code}</b></a></td>
                  <td>{r.done}</td><td>{r.empty || ''}</td><td>{r.error || ''}</td><td>{nf(r.rows)}</td>
                  <td className="nowrap">{r.first ?? ''}</td><td className="nowrap">{r.last ?? ''}</td><td>{r.error_text ?? ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {res && res.total > PAGE && (
        <p>
          <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>‹ Anterior</button>{' '}
          {offset + 1}–{Math.min(offset + PAGE, res.total)} de {nf(res.total)}{' '}
          <button disabled={offset + PAGE >= res.total} onClick={() => setOffset(offset + PAGE)}>Siguiente ›</button>
        </p>
      )}
    </div>
  )
}
