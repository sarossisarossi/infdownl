import { useCallback, useEffect, useState } from 'react'
import { api, type SafpPriceOverride, type SafpPriceSpike } from '../lib/api'
import { fmtNum } from '../lib/priceFormat'

const right = { textAlign: 'right' as const }
const key = (s: { nemo: string; fecha: string }) => `${s.nemo}|${s.fecha}`

export function PriceOverridesPage({ onOpen }: { onOpen: (nemo: string) => void }) {
  const [spikes, setSpikes] = useState<SafpPriceSpike[] | null>(null)
  const [ovs, setOvs] = useState<SafpPriceOverride[]>([])
  const [values, setValues] = useState<Record<string, string>>({}) // valor editado por nemo|fecha
  const [form, setForm] = useState({ nemo: '', fecha: '', precio: '', note: '' })
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const load = useCallback((refresh = false) => {
    setError(null)
    setSpikes(null)
    api.safpPriceOverrides().then(setOvs).catch((e) => setError((e as Error).message))
    api.safpPriceSpikes(refresh).then(setSpikes).catch((e) => setError((e as Error).message))
  }, [])
  useEffect(() => load(), [load])

  const save = (k: string, body: Parameters<typeof api.safpPriceOverrideSet>[0]) => {
    setBusy(k)
    setError(null)
    api.safpPriceOverrideSet(body)
      .then(() => load())
      .catch((e) => setError((e as Error).message))
      .finally(() => setBusy(null))
  }
  const replace = (s: SafpPriceSpike) => {
    const v = Number((values[key(s)] ?? String(s.sugerido ?? '')).replace(',', '.'))
    save(key(s), { nemo: s.nemo, fecha: s.fecha, action: 'replace', precio: v, note: `pico ×${s.salto.toPrecision(3)}; ${s.motivo}` })
  }
  const exclude = (s: SafpPriceSpike) =>
    save(key(s), { nemo: s.nemo, fecha: s.fecha, action: 'exclude', note: `pico ×${s.salto.toPrecision(3)}; día excluido` })
  const manual = (action: 'replace' | 'exclude') =>
    save('form', {
      nemo: form.nemo.trim(), fecha: form.fecha, action, note: form.note || undefined,
      precio: action === 'replace' ? Number(form.precio.replace(',', '.')) : undefined,
    })
  const revoke = (o: SafpPriceOverride) => {
    if (!window.confirm(`¿Anular la corrección de ${o.nemo} del ${o.fecha}? Vuelve el precio publicado por SAFP.`)) return
    setBusy(String(o.id))
    api.safpPriceOverrideRevoke(o.id).then(() => load()).catch((e) => setError((e as Error).message)).finally(() => setBusy(null))
  }

  const vigentes = ovs.filter((o) => !o.revoked_at)
  return (
    <div>
      <h2>Precios corregidos</h2>
      <p className="muted">
        Corrige un precio SAFP mal publicado: <strong>reemplazar</strong> usa otro valor; <strong>excluir</strong> quita el día de la
        serie. El archivo SAFP no se modifica: la corrección se aplica al leer los precios y la ven Price + CA, calidad, retornos y
        renombres. Cada cambio queda en el registro de cambios. Después de corregir, recalcula los retornos mensuales.
      </p>
      {error && <p className="error-text">{error}</p>}

      <h3>Picos sospechosos ({spikes?.length ?? '…'}) <button onClick={() => load(true)} disabled={spikes === null}>Recalcular</button></h3>
      <p className="muted">
        Días en que el precio ajustado salta al menos ~35 % y en 1 a 3 días vuelve al nivel anterior: típico de un dato mal publicado.
        Un pico también puede ser real (acción muy volátil o poco transada) o venir de una acción corporativa mal registrada: revisa
        en Price + CA antes de corregir. El valor sugerido corre la coma si calza con un día vecino; si no, repite el precio anterior.
      </p>
      {spikes === null && !error && <p className="muted">Buscando picos (puede tardar ~30 s la primera vez)…</p>}
      {spikes && spikes.length === 0 && <p className="muted">No hay picos pendientes.</p>}
      {spikes && spikes.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Nemo</th><th>Fecha</th><th style={right}>Antes</th><th style={right}>SAFP</th><th style={right}>Después</th>
              <th style={right}>Salto</th><th>Días</th><th>Valor corregido</th><th />
            </tr>
          </thead>
          <tbody>
            {spikes.map((s) => (
              <tr key={key(s)}>
                <td><a href="#" onClick={(e) => { e.preventDefault(); onOpen(s.nemo) }}>{s.nemo}</a></td>
                <td>{s.fecha}</td>
                <td style={right} title={s.fecha_anterior}>{fmtNum(s.precio_anterior)}</td>
                <td style={{ ...right, fontWeight: 600 }}>{fmtNum(s.precio_safp)}</td>
                <td style={right} title={s.fecha_siguiente}>{fmtNum(s.precio_siguiente)}</td>
                <td style={right}>×{s.salto.toPrecision(3)}</td>
                <td>{s.dias}</td>
                <td>
                  <input style={{ width: '8em' }} value={values[key(s)] ?? String(s.sugerido ?? '')} title={s.motivo}
                    onChange={(e) => setValues((v) => ({ ...v, [key(s)]: e.target.value }))} />
                </td>
                <td>
                  <button onClick={() => replace(s)} disabled={busy !== null}>{busy === key(s) ? 'guardando…' : 'Reemplazar'}</button>{' '}
                  <button onClick={() => exclude(s)} disabled={busy !== null}>Excluir día</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h3>Corregir otro día</h3>
      <p>
        <input placeholder="nemo" style={{ width: '9em' }} value={form.nemo} onChange={(e) => setForm({ ...form, nemo: e.target.value.toUpperCase() })} />{' '}
        <input type="date" value={form.fecha} onChange={(e) => setForm({ ...form, fecha: e.target.value })} />{' '}
        <input placeholder="precio corregido" style={{ width: '9em' }} value={form.precio} onChange={(e) => setForm({ ...form, precio: e.target.value })} />{' '}
        <input placeholder="nota" style={{ width: '16em' }} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />{' '}
        <button onClick={() => manual('replace')} disabled={busy !== null || !form.nemo || !form.fecha || !form.precio}>Reemplazar</button>{' '}
        <button onClick={() => manual('exclude')} disabled={busy !== null || !form.nemo || !form.fecha}>Excluir día</button>
      </p>

      <h3>Correcciones registradas ({vigentes.length} vigentes)</h3>
      {ovs.length === 0 ? (
        <p className="muted">Ninguna todavía.</p>
      ) : (
        <table>
          <thead>
            <tr><th>Nemo</th><th>Fecha</th><th style={right}>SAFP</th><th>Corrección</th><th>Nota</th><th>Estado</th><th /></tr>
          </thead>
          <tbody>
            {ovs.map((o) => (
              <tr key={o.id} style={o.revoked_at ? { opacity: 0.6 } : undefined}>
                <td><a href="#" onClick={(e) => { e.preventDefault(); onOpen(o.nemo) }}>{o.nemo}</a></td>
                <td>{o.fecha}</td>
                <td style={right}>{fmtNum(o.precio_original)}</td>
                <td>{o.action === 'exclude' ? 'día excluido' : fmtNum(o.precio)}</td>
                <td>{o.note ?? '—'}</td>
                <td>{o.revoked_at ? `anulada ${o.revoked_at.slice(0, 10)}` : 'vigente'}</td>
                <td>{!o.revoked_at && <button onClick={() => revoke(o)} disabled={busy !== null}>Anular</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
