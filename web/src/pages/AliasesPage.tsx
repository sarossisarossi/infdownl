import { useCallback, useEffect, useState } from 'react'
import { api, type SafpAlias, type SafpRenameCandidate } from '../lib/api'
import { fmtNum } from '../lib/priceFormat'

const pct = (v: number) => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`

export function AliasesPage({ onOpen }: { onOpen: (nemo: string) => void }) {
  const [cands, setCands] = useState<SafpRenameCandidate[] | null>(null)
  const [aliases, setAliases] = useState<SafpAlias[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const load = useCallback(() => {
    setError(null)
    // por separado: los alias responden al instante y no deben esperar al cálculo de candidatos
    api.safpAliases().then(setAliases).catch((e) => setError((e as Error).message))
    api.safpAliasCandidates().then(setCands).catch((e) => setError((e as Error).message))
  }, [])
  useEffect(() => load(), [load])

  const confirm = (c: SafpRenameCandidate) => {
    setBusy(c.old_nemo)
    api.safpAliasCreate({ old_nemo: c.old_nemo, new_nemo: c.new_nemo, last_date: c.last_date, note: `confirmado desde candidatos (${c.confidence}, dif. precio ${pct(c.diff)})` })
      .then(load)
      .catch((e) => setError((e as Error).message))
      .finally(() => setBusy(null))
  }
  const revoke = (a: SafpAlias) => {
    if (!window.confirm(`¿Anular el alias ${a.old_nemo} → ${a.new_nemo}? No se borra: queda registrado como anulado.`)) return
    setBusy(String(a.id))
    api.safpAliasRevoke(a.id).then(load).catch((e) => setError((e as Error).message)).finally(() => setBusy(null))
  }

  const vigentes = aliases.filter((a) => !a.revoked_at)
  return (
    <div>
      <h2>Renombres de nemotécnico</h2>
      <p className="muted">
        La bolsa guarda dividendos y acciones corporativas bajo el nombre nuevo; SAFP publica los precios con el nombre de cada época.
        Un alias dice que dos nombres son el mismo papel (razón 1 por 1) y empalma sus precios y eventos en Price + CA. No modifica
        ningún dato original y cada cambio queda en el registro de cambios.
      </p>
      {error && <p className="error-text">{error}</p>}

      <h3>Candidatos detectados ({cands?.length ?? '…'})</h3>
      <p className="muted">
        El nombre antiguo queda con el precio congelado justo cuando aparece el nuevo, que no existía antes y parte con un precio parecido.
        Confianza alta = diferencia de precio ≤ 3 %. Revisa antes de confirmar: una fusión o un cambio de serie también puede verse así.
      </p>
      {cands === null && !error && <p className="muted">Calculando candidatos…</p>}
      {cands && cands.length === 0 &&<p className="muted">No hay candidatos pendientes.</p>}
      {cands && cands.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Antiguo</th><th>Nuevo</th><th>Último día antiguo</th><th>Primer día nuevo</th>
              <th style={{ textAlign: 'right' }}>Precio antiguo</th><th style={{ textAlign: 'right' }}>Precio nuevo</th>
              <th style={{ textAlign: 'right' }}>Dif.</th><th>Confianza</th><th />
            </tr>
          </thead>
          <tbody>
            {cands.map((c) => (
              <tr key={`${c.old_nemo}-${c.new_nemo}`}>
                <td><a href="#" onClick={(e) => { e.preventDefault(); onOpen(c.old_nemo) }}>{c.old_nemo}</a></td>
                <td><a href="#" onClick={(e) => { e.preventDefault(); onOpen(c.new_nemo) }}>{c.new_nemo}</a></td>
                <td>{c.last_date}</td>
                <td>{c.first_new}</td>
                <td style={{ textAlign: 'right' }}>{fmtNum(c.price_old)}</td>
                <td style={{ textAlign: 'right' }}>{fmtNum(c.price_new)}</td>
                <td style={{ textAlign: 'right' }}>{pct(c.diff)}</td>
                <td>{c.confidence}</td>
                <td><button onClick={() => confirm(c)} disabled={busy !== null}>{busy === c.old_nemo ? 'guardando…' : 'Confirmar renombre'}</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h3>Alias registrados ({vigentes.length})</h3>
      {aliases.length === 0 ? (
        <p className="muted">Ninguno todavía.</p>
      ) : (
        <table>
          <thead>
            <tr><th>Antiguo</th><th>Nuevo</th><th>Último día antiguo</th><th>Nota</th><th>Estado</th><th /></tr>
          </thead>
          <tbody>
            {aliases.map((a) => (
              <tr key={a.id} style={a.revoked_at ? { opacity: 0.6 } : undefined}>
                <td>{a.old_nemo}</td>
                <td><a href="#" onClick={(e) => { e.preventDefault(); onOpen(a.new_nemo) }}>{a.new_nemo}</a></td>
                <td>{a.last_date}</td>
                <td>{a.note ?? '—'}</td>
                <td>{a.revoked_at ? `anulado ${a.revoked_at.slice(0, 10)}` : 'vigente'}</td>
                <td>{!a.revoked_at && <button onClick={() => revoke(a)} disabled={busy !== null}>Anular</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
