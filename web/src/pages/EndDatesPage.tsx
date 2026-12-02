import { useCallback, useEffect, useState } from 'react'
import { api, type SafpEndDate, type SafpEndDateCandidate } from '../lib/api'
import { fmtNum } from '../lib/priceFormat'

const years = (days: number) => (days >= 365 ? `${(days / 365).toFixed(1)} años` : `${days} días`)

export function EndDatesPage({ onOpen }: { onOpen: (nemo: string) => void }) {
  const [cands, setCands] = useState<SafpEndDateCandidate[] | null>(null)
  const [ends, setEnds] = useState<SafpEndDate[]>([])
  const [dates, setDates] = useState<Record<string, string>>({}) // fecha editada por nemo
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const load = useCallback(() => {
    setError(null)
    api.safpEndDates().then(setEnds).catch((e) => setError((e as Error).message))
    api.safpEndDateCandidates().then(setCands).catch((e) => setError((e as Error).message))
  }, [])
  useEffect(() => load(), [load])

  const confirm = (c: SafpEndDateCandidate) => {
    const end = dates[c.nemo] ?? c.end_date
    setBusy(c.nemo)
    api.safpEndDateSet({ nemo: c.nemo, end_date: end, note: `confirmado desde sugerencias (congelado ${years(c.dias_congelado)})` })
      .then(load)
      .catch((e) => setError((e as Error).message))
      .finally(() => setBusy(null))
  }
  const clear = (e: SafpEndDate) => {
    if (!window.confirm(`¿Quitar la fecha de término de ${e.nemo}? Queda registrado en el log de cambios.`)) return
    setBusy(e.nemo)
    api.safpEndDateClear(e.nemo).then(load).catch((err) => setError((err as Error).message)).finally(() => setBusy(null))
  }

  return (
    <div>
      <h2>Fecha de término de acciones</h2>
      <p className="muted">
        SAFP sigue publicando el último precio de una acción que dejó de transarse. La fecha de término es el último día con
        precio real: lo posterior no cuenta como retorno (los retornos mensuales se cortan ahí). Se guarda en la ficha del
        ticker y cada cambio queda en el registro de cambios; los precios originales no se tocan. Después de confirmar,
        recalcula los retornos mensuales (<code>scripts/monthly_returns.py</code>).
      </p>
      {error && <p className="error-text">{error}</p>}

      <h3>Sugerencias ({cands?.length ?? '…'})</h3>
      <p className="muted">
        Precio sin cambios hasta el último día del archivo durante al menos 90 días. La fecha sugerida es el último día en que
        cambió el precio; puedes editarla antes de confirmar. Una acción poco transada pero vigente también puede verse así.
      </p>
      {cands === null && !error && <p className="muted">Calculando sugerencias…</p>}
      {cands && cands.length === 0 && <p className="muted">No hay sugerencias pendientes.</p>}
      {cands && cands.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Nemo</th><th>Primer precio</th><th>Fecha de término</th>
              <th style={{ textAlign: 'right' }}>Precio congelado</th><th style={{ textAlign: 'right' }}>Congelado</th><th />
            </tr>
          </thead>
          <tbody>
            {cands.map((c) => (
              <tr key={c.nemo}>
                <td><a href="#" onClick={(e) => { e.preventDefault(); onOpen(c.nemo) }}>{c.nemo}</a></td>
                <td>{c.primer_dia}</td>
                <td>
                  <input type="date" value={dates[c.nemo] ?? c.end_date} min={c.primer_dia}
                    onChange={(e) => setDates((d) => ({ ...d, [c.nemo]: e.target.value }))} />
                </td>
                <td style={{ textAlign: 'right' }}>{fmtNum(c.precio)}</td>
                <td style={{ textAlign: 'right' }}>{years(c.dias_congelado)}</td>
                <td><button onClick={() => confirm(c)} disabled={busy !== null}>{busy === c.nemo ? 'guardando…' : 'Confirmar término'}</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h3>Fechas de término registradas ({ends.length})</h3>
      {ends.length === 0 ? (
        <p className="muted">Ninguna todavía.</p>
      ) : (
        <table>
          <thead>
            <tr><th>Nemo</th><th>Fecha de término</th><th>Origen del ticker</th><th /></tr>
          </thead>
          <tbody>
            {ends.map((e) => (
              <tr key={e.nemo}>
                <td><a href="#" onClick={(ev) => { ev.preventDefault(); onOpen(e.nemo) }}>{e.nemo}</a></td>
                <td>{e.end_date}</td>
                <td>{e.origin}</td>
                <td><button onClick={() => clear(e)} disabled={busy !== null}>Quitar</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
