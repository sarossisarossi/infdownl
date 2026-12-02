import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, type QualityState, type SafpQualityRow } from '../lib/api'

const LABEL: Record<QualityState, string> = {
  bien: 'Bien',
  revisar: 'Revisar',
  detalle: 'Revisar en detalle',
  inactiva: 'Inactiva',
}
const BADGE: Record<QualityState, string> = {
  bien: 'badge-succeeded',
  revisar: 'badge-running',
  detalle: 'badge-failed',
  inactiva: 'badge-pending',
}
const ORDER: QualityState[] = ['detalle', 'revisar', 'inactiva', 'bien']
const pct = (v: number | null | undefined) => (v === null || v === undefined ? '—' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(0)}%`)

export function QualityPage({ onOpen }: { onOpen: (nemo: string) => void }) {
  const [rows, setRows] = useState<SafpQualityRow[] | null>(null)
  const [at, setAt] = useState<string | null>(null)
  const [filter, setFilter] = useState<QualityState | 'todas'>('detalle')
  const [text, setText] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback((refresh: boolean) => {
    setLoading(true)
    setError(null)
    api.safpAccQuality(refresh)
      .then((r) => {
        setRows(r.rows)
        setAt(r.computed_at)
      })
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => load(false), [load])

  const counts = useMemo(() => {
    const c: Record<string, number> = {}
    for (const r of rows ?? []) c[r.estado] = (c[r.estado] ?? 0) + 1
    return c
  }, [rows])

  const shown = useMemo(
    () =>
      (rows ?? [])
        .filter((r) => (filter === 'todas' || r.estado === filter) && r.nemo.toLowerCase().includes(text.toLowerCase()))
        .sort((a, b) => ORDER.indexOf(a.estado) - ORDER.indexOf(b.estado) || b.puntaje - a.puntaje || a.nemo.localeCompare(b.nemo)),
    [rows, filter, text],
  )

  return (
    <div>
      <h2>Calidad de precios (SAFP, tipo ACC)</h2>
      <p className="muted">
        Se miran los retornos de la serie ya ajustada (splits, liberadas, canjes y dividendos). Un buen precio no debería tener saltos
        enormes de un día a otro: lo que queda es un dato dudoso o una acción corporativa que falta registrar. Un <strong>escalón</strong> es un
        salto en que el precio se queda en el nuevo nivel (típico de una acción corporativa faltante); un <strong>pico</strong> vuelve al nivel
        anterior (típico de un dato malo). «Inactiva» = el mismo precio repetido al final de la serie, sin transacciones.
      </p>
      {error && <p className="error-text">{error}</p>}
      <p>
        {(['todas', ...ORDER] as const).map((k) => (
          <button key={k} className={filter === k ? 'primary' : ''} onClick={() => setFilter(k)} style={{ marginRight: 6 }}>
            {k === 'todas' ? `Todas (${rows?.length ?? 0})` : `${LABEL[k]} (${counts[k] ?? 0})`}
          </button>
        ))}{' '}
        <input placeholder="buscar nemo…" value={text} onChange={(e) => setText(e.target.value)} />{' '}
        <button onClick={() => load(true)} disabled={loading}>
          {loading ? 'calculando… (≈20 s)' : 'Recalcular'}
        </button>{' '}
        {at && <span className="muted">calculado {new Date(at).toLocaleString()}</span>}
      </p>
      {loading && !rows && <p className="muted">Calculando la primera vez (≈20 segundos)…</p>}

      {rows && (
        <div style={{ maxHeight: 640, overflow: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>Nemo</th>
                <th>Estado</th>
                <th style={{ textAlign: 'right' }}>Puntaje</th>
                <th>Rango</th>
                <th style={{ textAlign: 'right' }}>Saltos ≥25% / ≥50%</th>
                <th style={{ textAlign: 'right' }}>Mayor retorno diario</th>
                <th style={{ textAlign: 'right' }}>Eventos (ap./sin ap.)</th>
                <th>Por qué</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.nemo}>
                  <td>{r.nemo}</td>
                  <td><span className={`badge ${BADGE[r.estado]}`}>{LABEL[r.estado]}</span></td>
                  <td style={{ textAlign: 'right' }}>{r.puntaje}</td>
                  <td>{r.desde} → {r.hasta}</td>
                  <td style={{ textAlign: 'right' }}>{r.saltos_25} / {r.saltos_50}</td>
                  <td style={{ textAlign: 'right' }}>{pct(r.max_ret_dia)}</td>
                  <td style={{ textAlign: 'right' }}>{r.eventos_aplicados} / {r.eventos_sin_aplicar}</td>
                  <td>
                    {r.razones.length === 0 ? <span className="muted">—</span> : r.razones.map((x, i) => <div key={i}>{x}</div>)}
                    {r.top_saltos.length > 0 && (
                      <details>
                        <summary className="muted">mayores saltos</summary>
                        {r.top_saltos.map((j) => (
                          <div key={j.fecha}>
                            {j.fecha}: {pct(j.ret)} ({j.antes.toFixed(2)} → {j.despues.toFixed(2)}) · {j.tipo === 'pico' ? 'pico' : 'escalón'}
                          </div>
                        ))}
                      </details>
                    )}
                  </td>
                  <td><button onClick={() => onOpen(r.nemo)}>Ver</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
