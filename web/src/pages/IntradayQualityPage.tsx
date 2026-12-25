import { useCallback, useEffect, useState } from 'react'
import { api, type IntradayAnomaly, type IntradayQualityContext, type IntradayQualityDay, type IntradayQualitySummary, type Job } from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'

// Intradía › Calidad datos (paso 1: solo detectar y mostrar). Lista los saltos de más de 5 % entre velas seguidas y, al
// elegir uno, muestra el día anterior, el día del salto y el día siguiente. No modifica las velas guardadas.

const nf = (n: number) => n.toLocaleString('es-CL')
const pct = (x: number) => `${x >= 0 ? '+' : ''}${(100 * (Math.exp(x) - 1)).toLocaleString('es-CL', { maximumFractionDigits: 1 })} %`
const NY = 'America/New_York'
const hhmm = (ts: number) => new Date(ts * 1000).toLocaleTimeString('es-CL', { timeZone: NY, hour: '2-digit', minute: '2-digit', hour12: false })
const KIND: Record<string, string> = { fuera_de_escala: 'fuera de escala', pico: 'pico (se deshace)', salto_nivel: 'salto de nivel' }
const SES: Record<string, string> = { pre: 'premercado', regular: 'regular', post: 'postmercado' }
const KIND_HELP = 'fuera de escala: el precio está a más de 30 % del cierre diario de ese día (error casi seguro). ' +
  'Pico: el salto se deshace en la vela siguiente. Salto de nivel: el precio se queda en el nuevo nivel (noticia, apertura o split sin ajustar).'
const COLOR: Record<string, string> = { fuera_de_escala: '#c0392b', pico: '#d68910', salto_nivel: '#2471a3' }
const PAGE = 100

function DayChart({ d, mark }: { d: IntradayQualityDay; mark: number }) {
  const W = 360, H = 190, HV = 44, PL = 44, PR = 6, PT = 6
  if (!d.n) return <div className="muted">sin velas</div>
  const px = [...d.c, ...(d.eod_close ? [d.eod_close] : [])]
  const lo = Math.min(...px), hi = Math.max(...px), vmax = Math.max(...d.v, 1)
  const x = (m: number) => PL + ((m - 240) / (1200 - 240)) * (W - PL - PR)
  const y = (p: number) => PT + (H - PT - HV - 14) * (1 - (p - lo) / (hi - lo || 1))
  const pts = d.minute.map((m, i) => `${x(m).toFixed(1)},${y(d.c[i]).toFixed(1)}`).join(' ')
  const anom = new Map(d.anomalies.map((a) => [a.ts, a]))
  const ratio = d.eod_volume ? d.volume_1m / d.eod_volume : null
  return (
    <div style={{ flex: '1 1 340px', minWidth: 320 }}>
      <div style={{ fontWeight: 600 }}>
        {d.role === 'salto' ? 'Día del salto' : d.role === 'anterior' ? 'Día anterior' : 'Día siguiente'} · {d.day}
      </div>
      <div className="muted" style={{ fontSize: '0.85em' }}>
        {nf(d.n)} velas · cierre diario {d.eod_close ?? '—'} · volumen velas {nf(d.volume_1m)}
        {ratio !== null && <> ({ratio.toLocaleString('es-CL', { maximumFractionDigits: 2 })}× el volumen diario)</>}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', background: '#fff', border: '1px solid #ddd' }}>
        {/* sesión regular 9:30–16:00 */}
        <rect x={x(570)} y={PT} width={x(960) - x(570)} height={H - PT - HV - 14} fill="#f3f6fa" />
        {d.eod_close && <line x1={PL} x2={W - PR} y1={y(d.eod_close)} y2={y(d.eod_close)} stroke="#888" strokeDasharray="4 3" />}
        <polyline points={pts} fill="none" stroke="#333" strokeWidth={1} />
        {d.minute.map((m, i) => {
          const a = anom.get(d.t[i])
          return a ? <circle key={i} cx={x(m)} cy={y(d.c[i])} r={a.ts === mark ? 5 : 3.5} fill={COLOR[a.kind] ?? '#c0392b'} stroke={a.ts === mark ? '#000' : 'none'} /> : null
        })}
        {d.minute.map((m, i) => <line key={`v${i}`} x1={x(m)} x2={x(m)} y1={H - 14} y2={H - 14 - (d.v[i] / vmax) * (HV - 4)} stroke="#9bb" strokeWidth={0.8} />)}
        <text x={2} y={y(hi) + 9} fontSize={9}>{hi.toPrecision(5)}</text>
        <text x={2} y={y(lo)} fontSize={9}>{lo.toPrecision(5)}</text>
        {[4, 9.5, 16, 20].map((h) => <text key={h} x={x(h * 60)} y={H - 2} fontSize={9} textAnchor="middle">{Math.floor(h)}:{h % 1 ? '30' : '00'}</text>)}
      </svg>
    </div>
  )
}

export function IntradayQualityPage({ onView }: { onView: (code: string, interval: string) => void }) {
  const [sum, setSum] = useState<IntradayQualitySummary | null>(null)
  const [kind, setKind] = useState('')
  const [session, setSession] = useState('')
  const [status, setStatus] = useState('nuevo')
  const [code, setCode] = useState('')
  const [minRet, setMinRet] = useState('')
  const [order, setOrder] = useState('ret')
  const [offset, setOffset] = useState(0)
  const [res, setRes] = useState<{ total: number; rows: IntradayAnomaly[] } | null>(null)
  const [sel, setSel] = useState<IntradayAnomaly | null>(null)
  const [ctx, setCtx] = useState<IntradayQualityContext | null>(null)
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  // revisión
  const [codes, setCodes] = useState('')
  const [limit, setLimit] = useState('')
  const [since, setSince] = useState('')
  const [jump, setJump] = useState('5')
  const [off, setOff] = useState('30')
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const running = job?.status === 'pending' || job?.status === 'running'

  const loadList = useCallback(() => {
    api.intradayQualityList({ kind, session, status, code: code.trim().toUpperCase(), min_ret: minRet ? Math.log(1 + Number(minRet) / 100) : 0, order, limit: PAGE, offset })
      .then(setRes).catch((e) => setError((e as Error).message))
    api.intradayQualitySummary().then(setSum).catch(() => {})
  }, [kind, session, status, code, minRet, order, offset])
  useEffect(() => { const t = setTimeout(loadList, 250); return () => clearTimeout(t) }, [loadList])
  useEffect(() => { setOffset(0) }, [kind, session, status, code, minRet, order])
  useEffect(() => { api.intradayQualityCurrentJob().then((r) => setJobId(r.job_id)).catch(() => {}) }, [])
  useEffect(() => {
    if (!jobId) return
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    const poll = () => api.getJob(jobId).then((j) => {
      if (stop) return
      setJob(j)
      if (j.status === 'pending' || j.status === 'running') timer = setTimeout(poll, 2000)
      else loadList()
    }).catch(() => { if (!stop) timer = setTimeout(poll, 4000) })
    poll()
    return () => { stop = true; clearTimeout(timer) }
  }, [jobId]) // eslint-disable-line react-hooks/exhaustive-deps

  const open = (a: IntradayAnomaly) => {
    setSel(a); setNote(a.note ?? ''); setCtx(null); setError(null)
    api.intradayQualityContext(a.code, a.ts, a.interval).then(setCtx).catch((e) => setError((e as Error).message))
  }
  const mark = (st: string) => {
    if (!sel) return
    api.intradayQualityStatus({ code: sel.code, interval: sel.interval, ts: sel.ts, status: st, note: note || null })
      .then(() => { setSel({ ...sel, status: st as IntradayAnomaly['status'], note: note || null }); setMsg(`Marcado como ${st}.`); loadList() })
      .catch((e) => setError((e as Error).message))
  }
  const scan = () => {
    setError(null); setMsg(null)
    const list = codes.split(/[,\s]+/).map((c) => c.trim().toUpperCase()).filter(Boolean)
    api.intradayQualityScan({ interval: '1m', codes: list.length ? list : null, limit: limit ? Number(limit) : null,
      start: since || null, jump: Number(jump) / 100, off: Number(off) / 100 })
      .then((r) => { setJobId(r.job_id); setJob(null) }).catch((e) => setError((e as Error).message))
  }
  const count = (f: (r: IntradayQualitySummary['rows'][number]) => boolean) => (sum?.rows ?? []).filter(f).reduce((a, r) => a + r.n, 0)
  const last = (job?.log ?? '').trim().split('\n').slice(-1)[0]

  return (
    <div>
      <h2>Intradía › Calidad datos</h2>
      <p className="muted" style={{ margin: '0 0 0.5rem' }}>
        Paso 1: detectar y mostrar. Busca saltos de más de 5 % entre velas seguidas del mismo día en lo ya descargado, los guarda en una
        tabla y los muestra con el día anterior, el del salto y el siguiente. No modifica las velas ni gasta cuota.
      </p>
      {error && <p className="error-text">{error}</p>}
      {msg && <p className="ok-text">{msg}</p>}

      <fieldset style={{ marginBottom: '0.75rem' }}>
        <legend>Revisar velas guardadas</legend>
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center' }}>
          <label>Tickers <input value={codes} onChange={(e) => setCodes(e.target.value)} placeholder="vacío = todos los bajados" style={{ width: '14rem' }} /></label>
          <label title="Solo los N primeros (orden alfabético), para pruebas">Tope <input type="number" min={1} value={limit} onChange={(e) => setLimit(e.target.value)} style={{ width: '5rem' }} /></label>
          <label>Desde <input type="date" value={since} onChange={(e) => setSince(e.target.value)} /></label>
          <label>Salto mínimo (%) <input type="number" min={1} step={1} value={jump} onChange={(e) => setJump(e.target.value)} style={{ width: '4rem' }} /></label>
          <label title="Distancia al cierre diario de ese día desde la cual se considera error casi seguro">Fuera de escala (%) <input type="number" min={5} step={5} value={off} onChange={(e) => setOff(e.target.value)} style={{ width: '4rem' }} /></label>
          <button disabled={running} onClick={scan}>{running ? 'Revisando…' : 'Revisar'}</button>
          {running && jobId && <button onClick={() => api.intradayQualityCancel(jobId)}>Detener</button>}
        </div>
        {job && <p className="muted" style={{ margin: '0.4rem 0 0' }}><StatusBadge status={job.status} /> {job.progress_current ?? 0}/{job.progress_total ?? 0} · {last}</p>}
      </fieldset>

      {sum && (
        <p>
          <b>{nf(sum.total)}</b> saltos en <b>{nf(sum.tickers)}</b> tickers ·{' '}
          {Object.keys(KIND).map((k) => <span key={k} style={{ marginRight: '0.8rem' }}><span style={{ color: COLOR[k] }}>●</span> {KIND[k]}: <b>{nf(count((r) => r.kind === k))}</b></span>)}
          · pre/post: <b>{nf(count((r) => r.session !== 'regular'))}</b> · regular: <b>{nf(count((r) => r.session === 'regular'))}</b> · nuevos: <b>{nf(count((r) => r.status === 'nuevo'))}</b>
        </p>
      )}

      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label title={KIND_HELP}>Tipo <select value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">todos</option>{Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label>Sesión <select value={session} onChange={(e) => setSession(e.target.value)}>
          <option value="">todas</option>{Object.entries(SES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label>Estado <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">todos</option><option value="nuevo">nuevo</option><option value="reportado">reportado</option><option value="descartado">descartado</option></select></label>
        <label>Ticker <input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} style={{ width: '6rem' }} /></label>
        <label>Salto ≥ (%) <input type="number" min={0} value={minRet} onChange={(e) => setMinRet(e.target.value)} style={{ width: '4.5rem' }} /></label>
        <label>Orden <select value={order} onChange={(e) => setOrder(e.target.value)}>
          <option value="ret">mayor salto</option><option value="reciente">más reciente</option><option value="volumen">mayor volumen</option><option value="ticker">ticker</option></select></label>
      </div>

      {res && (
        <div style={{ maxHeight: 300, overflow: 'auto', border: '1px solid #ddd' }}>
          <table className="data-table" style={{ width: '100%' }}>
            <thead><tr><th>Ticker</th><th>Día (NY)</th><th>Hora</th><th>Sesión</th><th>Tipo</th><th>Salto</th><th>Precio antes → después</th><th>Cierre diario</th><th>Volumen vela</th><th>Estado</th></tr></thead>
            <tbody>
              {res.rows.map((a) => (
                <tr key={`${a.code}-${a.ts}`} onClick={() => open(a)} style={{ cursor: 'pointer', background: sel && sel.code === a.code && sel.ts === a.ts ? '#e8f0fb' : undefined }}>
                  <td><b>{a.code}</b></td><td>{a.day}</td><td>{hhmm(a.ts)}</td><td>{SES[a.session]}</td>
                  <td style={{ color: COLOR[a.kind] }}>{KIND[a.kind]}</td><td style={{ textAlign: 'right' }}>{pct(a.ret)}</td>
                  <td style={{ textAlign: 'right' }}>{a.price_prev.toPrecision(6)} → {a.price.toPrecision(6)}</td>
                  <td style={{ textAlign: 'right' }}>{a.eod_close ?? '—'}</td><td style={{ textAlign: 'right' }}>{nf(a.volume)}</td><td>{a.status}</td>
                </tr>
              ))}
              {res.rows.length === 0 && <tr><td colSpan={10} className="muted">Sin saltos con estos filtros. Si aún no revisaste, usa «Revisar».</td></tr>}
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

      {sel && (
        <div style={{ marginTop: '0.75rem' }}>
          <h3 style={{ margin: '0 0 0.25rem' }}>{sel.code} · {sel.day} {hhmm(sel.ts)} NY · <span style={{ color: COLOR[sel.kind] }}>{KIND[sel.kind]}</span> {pct(sel.ret)}</h3>
          <p className="muted" style={{ margin: '0 0 0.4rem' }}>
            Vela de 1 min a las {hhmm(sel.ts)} ({SES[sel.session]}): {sel.price_prev} → {sel.price}, volumen {nf(sel.volume)}; cierre diario del día {sel.eod_close ?? '—'}.
            Punto grande = este salto; línea punteada = cierre diario; zona azul = sesión regular; barras = volumen. Eje: hora de Nueva York.
          </p>
          <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap' }}>
            {ctx ? ctx.days.map((d) => <DayChart key={d.day} d={d} mark={sel.ts} />) : <span className="muted">Cargando…</span>}
          </div>
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', marginTop: '0.5rem' }}>
            <label>Nota <input value={note} onChange={(e) => setNote(e.target.value)} style={{ width: '24rem' }} placeholder="ej. precio 273 con 1 acción; el cierre fue 83" /></label>
            <button onClick={() => mark('reportado')}>Marcar reportado</button>
            <button onClick={() => mark('descartado')}>Descartar (es real)</button>
            <button onClick={() => mark('nuevo')}>Volver a nuevo</button>
            <button onClick={() => onView(sel.code, sel.interval)}>Abrir en Ver</button>
          </div>
        </div>
      )}
    </div>
  )
}
