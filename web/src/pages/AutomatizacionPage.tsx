import { useCallback, useEffect, useState } from 'react'
import { api, type AutoRun, type AutoTask, type AutoTasks } from '../lib/api'

/** Configuración › descargas automáticas de EODHD. Las horas son de Chile (America/Santiago). */

const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
const KINDS: [string, string][] = [['eod', 'Precios'], ['dividends', 'Dividendos'], ['splits', 'Splits']]
const nf = (v: number) => v.toLocaleString('es-CL')
const when = (s: string | null | undefined) =>
  s ? new Date(s).toLocaleString('es-CL', { weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', timeZone: 'America/Santiago' }) : '—'
const STATUS: Record<string, string> = { succeeded: 'terminó bien', failed: 'falló', running: 'en curso', pending: 'en cola', cancelled: 'cancelada' }

export function AutomatizacionPage() {
  const [data, setData] = useState<AutoTasks | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [runs, setRuns] = useState<AutoRun[]>([])
  const reload = useCallback(() => {
    api.autoRuns().then(setRuns).catch(() => {})
    return api.autoTasks().then((d) => { setData(d); setError(null) }).catch((e) => setError((e as Error).message))
  }, [])
  useEffect(() => {
    reload()
    const t = setInterval(reload, 10000)  // refresca el estado de la última ejecución
    return () => clearInterval(t)
  }, [reload])

  return (
    <div>
      <h2>Configuración — descargas automáticas</h2>
      <p className="muted">
        Se ejecutan solas a la hora indicada (hora de Chile), mientras la app esté encendida. Si estaba apagada a esa
        hora, se recuperan al encenderla (hasta 3 días atrás). Cada ejecución queda en la pestaña Jobs.
      </p>
      {error && <p className="error-text">{error}</p>}
      {data?.tasks.map((t) => <TaskCard key={t.id} task={t} labels={data.day_labels} onChange={reload} />)}
      <Historial runs={runs} />
    </div>
  )
}

function TaskCard({ task, labels, onChange }: { task: AutoTask; labels: Record<string, string>; onChange: () => void }) {
  const [enabled, setEnabled] = useState(task.enabled)
  const [time, setTime] = useState(`${String(task.hour).padStart(2, '0')}:${String(task.minute).padStart(2, '0')}`)
  const [days, setDays] = useState<string[]>(task.days === '*' ? DAYS : task.days.split(','))
  const [params, setParams] = useState<Record<string, unknown>>(task.params)
  const [msg, setMsg] = useState('')
  const [dirty, setDirty] = useState(false)
  const touch = <T,>(set: (v: T) => void) => (v: T) => { set(v); setDirty(true) }

  const save = () => {
    const [hour, minute] = time.split(':').map(Number)
    if (!days.length) { setMsg('Elija al menos un día'); return }
    api.autoSave(task.id, { enabled, hour, minute, days: days.length === 7 ? '*' : DAYS.filter((d) => days.includes(d)).join(','), params })
      .then(() => { setMsg('Guardado'); setDirty(false); onChange() })
      .catch((e) => setMsg((e as Error).message))
  }
  const run = async () => {
    try {
      const p = await api.autoPreview(task.id)
      const cost = p.calls == null ? 'el costo se calcula al correr' : `${nf(p.calls)} llamadas a EODHD`
      const detail = p.items ? '\n' + p.items.map((i) => `${i.exchange}: ${i.n_requests} consultas, ${i.n_skipped} ya descargadas`).join('\n') : ''
      if (!window.confirm(`Ejecutar ahora «${task.name}»: ${cost}.${detail}\n\n¿Seguir?`)) return
      await api.autoRun(task.id)
      setMsg('En marcha; el avance está en la pestaña Jobs')
      onChange()
    } catch (e) { setMsg((e as Error).message) }
  }
  const bulk = task.id === 'bulk'
  const list = (key: string) => (params[key] as string[]) ?? []
  const toggleIn = (key: string, v: string) => touch(setParams)({ ...params, [key]: list(key).includes(v) ? list(key).filter((x) => x !== v) : [...list(key), v] })

  return (
    <section style={{ border: '1px solid var(--border)', borderRadius: 6, padding: '0.8rem 1rem', margin: '0 0 1rem' }}>
      <div style={{ display: 'flex', gap: '1rem', alignItems: 'center', flexWrap: 'wrap' }}>
        <label style={{ fontWeight: 600 }}>
          <input type="checkbox" checked={enabled} onChange={(e) => touch(setEnabled)(e.target.checked)} /> {task.name}
        </label>
        <label>a las <input type="time" value={time} onChange={(e) => touch(setTime)(e.target.value)} /></label>
        <span className="muted">
          {enabled ? `Próxima: ${when(task.next_run)}` : 'Apagada'}
        </span>
      </div>
      <p className="muted" style={{ margin: '0.4rem 0' }}>{task.help}</p>
      <div style={{ display: 'flex', gap: '0.8rem', flexWrap: 'wrap', alignItems: 'center' }}>
        {DAYS.map((d) => (
          <label key={d}>
            <input type="checkbox" checked={days.includes(d)}
              onChange={() => touch(setDays)(days.includes(d) ? days.filter((x) => x !== d) : [...days, d])} /> {labels[d]}
          </label>
        ))}
      </div>
      {bulk && (
        <div style={{ display: 'flex', gap: '1.2rem', flexWrap: 'wrap', alignItems: 'center', marginTop: '0.4rem' }}>
          {['US', 'SN'].map((e) => (
            <label key={e}><input type="checkbox" checked={list('exchanges').includes(e)} onChange={() => toggleIn('exchanges', e)} /> {e === 'US' ? 'US (Estados Unidos)' : 'SN (Santiago)'}</label>
          ))}
          <span className="muted">|</span>
          {KINDS.map(([k, l]) => (
            <label key={k}><input type="checkbox" checked={list('kinds').includes(k)} onChange={() => toggleIn('kinds', k)} /> {l}</label>
          ))}
          <label>Recuperar hasta{' '}
            <input type="number" min={1} max={20} style={{ width: '3.5rem' }} value={Number(params.sessions ?? 5)}
              onChange={(e) => touch(setParams)({ ...params, sessions: Number(e.target.value) })} /> sesiones
          </label>
        </div>
      )}
      {task.id === 'fund_updates' && (
        <div style={{ marginTop: '0.4rem' }}>
          <label>Empresas que reportaron en los últimos{' '}
            <input type="number" min={1} max={92} style={{ width: '3.5rem' }} value={Number(params.days ?? 7)}
              onChange={(e) => touch(setParams)({ ...params, days: Number(e.target.value) })} /> días
          </label>
        </div>
      )}
      <div style={{ display: 'flex', gap: '0.8rem', alignItems: 'center', marginTop: '0.6rem', flexWrap: 'wrap' }}>
        <button onClick={save} disabled={!dirty}>Guardar</button>
        <button onClick={run}>Ejecutar ahora</button>
        {msg && <span className="muted">{msg}</span>}
      </div>
      {task.last && (
        <details style={{ marginTop: '0.5rem' }}>
          <summary className="muted">Última ejecución: {when(task.last.created_at)} — {STATUS[task.last.status] ?? task.last.status}</summary>
          <pre style={{ whiteSpace: 'pre-wrap', fontSize: '0.8rem' }}>{task.last.log_tail}</pre>
        </details>
      )}
    </section>
  )
}

const hora = (s: string | null) =>
  s ? new Date(s).toLocaleString('es-CL', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone: 'America/Santiago' }) : '—'
const dur = (a: string | null, b: string | null) => {
  if (!a || !b) return '—'
  const s = Math.round((Date.parse(b) - Date.parse(a)) / 1000)
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`
}

/** Qué se hizo y cuándo: una fila por ejecución (programada o manual), con sus líneas clave y el log completo. */
function Historial({ runs }: { runs: AutoRun[] }) {
  const [open, setOpen] = useState<string | null>(null)
  return (
    <div>
      <h3>Historial de ejecuciones <span className="muted" style={{ fontSize: '0.8rem', fontWeight: 400 }}>(hora de Chile)</span></h3>
      {!runs.length && <p className="muted">Todavía no hay ejecuciones. La primera programada es mañana a la hora indicada.</p>}
      {runs.length > 0 && (
        <table>
          <thead><tr><th>Inicio</th><th>Tarea</th><th>Resultado</th><th>Duración</th><th>Qué hizo</th></tr></thead>
          <tbody>
            {runs.map((r) => (
              <>
                <tr key={r.job_id} style={{ cursor: 'pointer' }} onClick={() => setOpen(open === r.job_id ? null : r.job_id)}>
                  <td>{hora(r.started_at ?? r.created_at)}</td>
                  <td>{r.name}</td>
                  <td>{r.status === 'failed' ? '✗ ' : r.status === 'succeeded' ? '✓ ' : ''}{STATUS[r.status] ?? r.status}</td>
                  <td>{dur(r.started_at, r.finished_at)}</td>
                  <td className="muted">{(r.summary.filter((l) => !l.startsWith('fin:')).join(' · ') || r.summary[0] || '—').slice(0, 260)}</td>
                </tr>
                {open === r.job_id && (
                  <tr key={`${r.job_id}-log`}><td colSpan={5}><pre style={{ whiteSpace: 'pre-wrap', fontSize: '0.8rem', margin: 0 }}>{r.log || '(sin log)'}</pre></td></tr>
                )}
              </>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
