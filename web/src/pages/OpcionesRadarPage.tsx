import { Fragment, useEffect, useMemo, useState } from 'react'
import {
  api, type RadarCurve, type RadarDetail, type RadarExp, type RadarFlow, type RadarMarket, type RadarJoint, type RadarMarketDay, type RadarOi, type RadarOiRow, type RadarOverview,
  type RadarQuality, type RadarRel, type RadarReport, type RadarTail,
} from '../lib/api'

/** Opciones › Radar: cómo cambia, de un día al otro, la distribución de precios que implican las opciones.
 * Es la distribución que descuenta el mercado (incluye el premio por cubrirse), no la probabilidad real. */

const CSS = `
.radar { --now: #257de0; --prev: #f47230; --warn: #d28e05; }
@media (prefers-color-scheme: dark) { .radar { --now: #338ced; --prev: #e76624; --warn: #f2a600; } }
.radar td.n, .radar th.n { text-align: right; font-variant-numeric: tabular-nums; }
.radar .card { border: 1px solid var(--border); border-radius: 6px; padding: 0.7rem 0.9rem; margin: 0.6rem 0; }
.radar .kpis { display: flex; gap: 0.7rem; flex-wrap: wrap; margin: 0.6rem 0; }
.radar .kpi { border: 1px solid var(--border); border-radius: 6px; padding: 0.4rem 0.7rem; min-width: 9rem; }
.radar .kpi b { display: block; font-size: 1.1rem; }
.radar .badge { display: inline-block; border: 1px solid currentColor; border-radius: 10px; padding: 0 0.55rem; font-size: 0.8rem; }
.radar tr.sel td { background: color-mix(in srgb, var(--now) 12%, transparent); }
.radar tbody tr.clk { cursor: pointer; }
.radar .sig { font-weight: 700; }
.radar h3 { margin: 1.1rem 0 0.3rem; }
`
const num = (v: number | null | undefined, d = 0) =>
  v == null ? '—' : v.toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })
const pc = (v: number | null | undefined, d = 1) => (v == null ? '—' : `${num(v * 100, d)}%`)
const fecha = (d: string) => `${d.slice(8, 10)}-${d.slice(5, 7)}`
const fechaL = (d: string) => `${fecha(d)}-${d.slice(0, 4)}`
const FLOOR = 0.005 // mismo piso de ruido que el servidor: 0,5 pp

/** ¿El cambio supera la banda de ruido (2× el ruido del spread, mínimo 0,5 pp)? */
const isSig = (delta: number, noise: number | null) => Math.abs(delta) > Math.max(2 * (noise ?? 0), FLOOR)

function Delta({ d, noise, unit = 'pp' }: { d: number | null | undefined; noise?: number | null; unit?: 'pp' | 'iv' }) {
  if (d == null) return <span className="muted">—</span>
  const sig = noise !== undefined ? isSig(d, noise) : Math.abs(d) >= FLOOR
  const txt = `${d >= 0 ? '▲ +' : '▼ −'}${num(Math.abs(d) * 100, 1)} ${unit === 'iv' ? 'pts' : 'pp'}`
  return (
    <span className={sig ? 'sig' : 'muted'} title={sig ? 'Supera la banda de ruido del spread' : 'Dentro del ruido del spread'}>{txt}</span>
  )
}

const LEVEL_LABEL: Record<string, string> = { '-0.1': 'Bajo −10%', '-0.05': 'Bajo −5%', '-0.02': 'Bajo −2%', '0.02': 'Sobre +2%', '0.05': 'Sobre +5%', '0.1': 'Sobre +10%' }
const lvlName = (l: number) => LEVEL_LABEL[String(l)] ?? `${l}`

function Quality({ q, extra }: { q: RadarQuality; extra?: string }) {
  const bad = q.level !== 'ok'
  return (
    <span className="badge" style={bad ? { color: 'var(--warn)' } : { color: 'var(--muted)' }}
      title={[...q.reasons, extra].filter(Boolean).join('\n') || 'Sin observaciones'}>
      {q.level}{q.reasons.length ? ` (${q.reasons.length})` : ''}
    </span>
  )
}

export function OpcionesRadarPage() {
  const [dates, setDates] = useState<string[]>([])
  const [sym, setSym] = useState('SPY')
  const [day, setDay] = useState('')
  const [cmp, setCmp] = useState('')
  const [exp, setExp] = useState('')
  const [level, setLevel] = useState('')
  const [hide, setHide] = useState(true)
  const [ov, setOv] = useState<RadarOverview | null>(null)
  const [report, setReport] = useState<RadarReport | null>(null)
  const [market, setMarket] = useState<RadarMarket | null>(null)
  const [oi, setOi] = useState<RadarOi | null>(null)
  const [joint, setJoint] = useState<RadarJoint | null>(null)
  const [detail, setDetail] = useState<RadarDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [symbols, setSymbols] = useState<string[]>(['SPY'])

  useEffect(() => {
    api.radarDates().then((r) => {
      setDates(r.dates)
      setDay(r.default_day ?? '')
      setCmp(r.default_compare ?? '')
    }).catch((e) => setError((e as Error).message))
    api.optStatus().then((s) => setSymbols(s.symbols.map((x) => x.symbol))).catch(() => undefined)
  }, [])

  const fail = (e: unknown) => setError((e as Error).message)
  useEffect(() => {
    if (!day) return
    setOv(null); setError(null)
    api.radarOverview(sym, day, cmp || undefined).then(setOv).catch(fail)
  }, [sym, day, cmp])
  useEffect(() => {
    if (!day) return
    setReport(null)
    api.radarReport(day, cmp || undefined, sym, exp || undefined, level ? Number(level) : undefined).then(setReport).catch(fail)
  }, [sym, day, cmp, exp, level])
  useEffect(() => {
    if (!day) return
    setMarket(null)
    api.radarMarket(day, cmp || undefined).then(setMarket).catch(fail)
  }, [day, cmp])
  useEffect(() => {
    if (!day) return
    setOi(null)
    api.radarOi(day, cmp || undefined).then(setOi).catch(fail)
    setJoint(null)
    api.radarJoint(day, cmp || undefined).then(setJoint).catch(fail)
  }, [day, cmp])
  const selected = exp || report?.expiration || ''
  useEffect(() => {
    if (!day || !selected) { setDetail(null); return }
    setDetail(null)
    api.radarDetail(sym, selected, day, cmp || undefined).then(setDetail).catch(() => setDetail(null))
  }, [sym, selected, day, cmp])

  const shown = useMemo(() => (ov?.expirations ?? []).filter((e) => e.now && (!hide || e.days >= 4)), [ov, hide])

  return (
    <div className="radar">
      <style>{CSS}</style>
      <h2 style={{ marginBottom: 0 }}>Radar de opciones</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Cómo cambió, entre dos días, la distribución de precios que descuentan las opciones. Es la del mercado (incluye el premio que
        se cobra por cubrirse), no la probabilidad real. Se tratan como europeas y solo se usan las opciones fuera del dinero.
      </p>
      <div style={{ display: 'flex', gap: '0.9rem', flexWrap: 'wrap', alignItems: 'center' }}>
        <label>Símbolo{' '}
          <select value={sym} onChange={(e) => { setSym(e.target.value); setExp('') }}>{symbols.map((s) => <option key={s}>{s}</option>)}</select>
        </label>
        <label>Fecha{' '}
          <select value={day} onChange={(e) => setDay(e.target.value)}>{dates.map((d) => <option key={d} value={d}>{fechaL(d)}</option>)}</select>
        </label>
        <label>Comparar con{' '}
          <select value={cmp} onChange={(e) => setCmp(e.target.value)}>{dates.filter((d) => d < day).map((d) => <option key={d} value={d}>{fechaL(d)}</option>)}</select>
        </label>
        <label>Vencimiento{' '}
          <select value={exp} onChange={(e) => setExp(e.target.value)}>
            <option value="">Automático (≈30 días)</option>
            {(ov?.expirations ?? []).filter((x) => x.now).map((x) => <option key={x.expiration} value={x.expiration}>{fechaL(x.expiration)} ({x.days} d)</option>)}
          </select>
        </label>
        <label>Nivel del reporte{' '}
          <select value={level} onChange={(e) => setLevel(e.target.value)}>
            <option value="">El que más cambió</option>
            {Object.entries(LEVEL_LABEL).map(([k, v]) => <option key={k} value={k}>{v} del forward</option>)}
          </select>
        </label>
      </div>
      {error && <p className="error-text">{error}</p>}
      {dates.length < 2 && !error && <p className="muted">Hacen falta al menos dos días con foto completa para comparar.</p>}

      <ReportCard report={report} />
      <MarketPanel market={market} />
      <JointPanel joint={joint} />
      <OiPanel oi={oi} sym={sym} onPick={(s, e) => { setSym(s); setExp(e) }} />

      <h3>Todos los vencimientos de {sym} · {day && fechaL(day)}{cmp && <span className="muted"> vs {fechaL(cmp)}</span>}</h3>
      <label style={{ fontSize: '0.9rem' }}>
        <input type="checkbox" checked={hide} onChange={(e) => setHide(e.target.checked)} /> Ocultar vencimientos de 3 días o menos (inestables)
      </label>
      {!ov && !error && <p className="muted">Calculando…</p>}
      {ov && <>
        <Fan rows={shown} compare={ov.compare} />
        <ExpTable rows={shown} selected={selected} onPick={setExp} compare={ov.compare} />
      </>}

      {detail && <Detail d={detail} sym={sym} />}
      {!detail && selected && !error && <p className="muted">Cargando el detalle de {fechaL(selected)}…</p>}
    </div>
  )
}

// ---- reporte ------------------------------------------------------------------------------------------------------------
function ReportCard({ report }: { report: RadarReport | null }) {
  if (!report) return <div className="card muted">Calculando el reporte…</div>
  return (
    <div className="card" style={{ borderLeft: '4px solid var(--now)' }}>
      <div style={{ marginBottom: '0.3rem' }}><span className="badge">{report.label}</span></div>
      {report.lines.map((l, i) => (
        <p key={i} style={{
          margin: '0.25rem 0', fontWeight: l.kind === 'head' ? 700 : l.kind === 'main' ? 600 : 400,
          fontSize: l.kind === 'main' ? '1.05rem' : '0.92rem', color: l.kind === 'warn' ? 'var(--warn)' : l.kind === 'label' ? 'var(--muted)' : undefined,
        }}>{l.kind === 'warn' ? '⚠ ' : ''}{l.text}</p>
      ))}
      {report.reasons.length > 0 && (
        <details style={{ fontSize: '0.85rem', marginTop: '0.3rem' }}>
          <summary>Por qué esta lectura</summary>
          <ul style={{ margin: '0.2rem 0' }}>{report.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
          <span className="muted">
            Criterios: «amplio» = mismo sentido en al menos la mitad de los vencimientos, de los strikes de la cola y 60% de los sectores;
            «puntual» = poca amplitud y volumen en la zona 2 veces su referencia o más. El OI de hoy refleja lo transado ayer.
            No se sabe quién compró: eso requiere datos de trades con su lado.
          </span>
        </details>
      )}
    </div>
  )
}

// ---- panel de mercado -----------------------------------------------------------------------------------------------------------
function Kpi({ title, a, b, fmt, hint }: { title: string; a: number | null | undefined; b: number | null | undefined; fmt: (v: number) => string; hint?: string }) {
  return (
    <div className="kpi" title={hint}>
      <span className="muted" style={{ fontSize: '0.8rem' }}>{title}</span>
      <b>{a == null ? '—' : fmt(a)}</b>
      <span className="muted" style={{ fontSize: '0.8rem' }}>{b == null ? 'antes —' : `antes ${fmt(b)}`}</span>
    </div>
  )
}

function MarketPanel({ market }: { market: RadarMarket | null }) {
  if (!market) return <div className="card muted">Calculando el panel de mercado…</div>
  const n: RadarMarketDay | undefined = market.now
  const p: RadarMarketDay | undefined = market.prev
  const r2 = (v: number) => num(v, 2)
  return (
    <div>
      <h3>Mercado</h3>
      <div className="kpis">
        <Kpi title="VIX" a={n?.vix} b={p?.vix} fmt={(v) => num(v, 1)} hint="Cierre del índice (EODHD)" />
        <Kpi title="IV de SPY a 1 mes" a={n?.iv30} b={p?.iv30} fmt={(v) => pc(v)} hint="Volatilidad implícita ATM interpolada a 30 días" />
        <Kpi title="IV 1 mes / 3 meses" a={n?.term} b={p?.term} fmt={r2} hint="Menor que 1: curva normal. Mayor que 1 (invertida): tensión de corto plazo" />
        <Kpi title="IV 1m − realizada 20d" a={n?.iv_rv} b={p?.iv_rv} fmt={(v) => `${v >= 0 ? '+' : '−'}${num(Math.abs(v) * 100, 1)} pts`}
          hint={n?.rv20 != null ? `Volatilidad realizada de 20 días: ${pc(n.rv20)}. Negativo: el mercado descuenta menos movimiento que el reciente.` : undefined} />
        <Kpi title="Correlación implícita sectores" a={n?.corr} b={p?.corr} fmt={r2}
          hint={`Con ${n?.corr_n ?? 0} sectores y pesos aproximados (${market.weights_as_of}). Más alta: el mercado teme caídas conjuntas.`} />
      </div>
      {market.ranking && market.ranking.length > 0 && (
        <>
          <p className="muted" style={{ margin: '0.3rem 0' }}>
            Dónde cambió algo: probabilidad de terminar más de 1,5 desviaciones (con la volatilidad ATM de hoy) bajo o sobre el forward, en el vencimiento más
            cercano a 30 días de cada ETF. Ordenado por el cambio de la cola bajista frente a su ruido.
          </p>
          <table>
            <thead>
              <tr>
                <th>ETF</th><th>Vence</th><th className="n">IV ATM</th><th className="n">Cambio IV</th>
                <th className="n">Cola bajista −1,5σ</th><th className="n">Cola alcista +1,5σ</th><th className="n">Cambio skew 25Δ</th><th>Calidad</th>
              </tr>
            </thead>
            <tbody>
              {[...market.ranking].sort((a, b) => Math.abs(b.down.delta) / Math.max(b.down.noise ?? 0, FLOOR) - Math.abs(a.down.delta) / Math.max(a.down.noise ?? 0, FLOOR)).map((r) => (
                <tr key={r.symbol}>
                  <td><b>{r.symbol}</b> <span className="muted">{r.name}</span></td>
                  <td>{fecha(r.expiration)} <span className="muted">({r.days} d)</span></td>
                  <td className="n">{pc(r.atm_iv)}</td>
                  <td className="n"><Delta d={r.d_atm_iv} unit="iv" /></td>
                  <td className="n">{pc(r.down.now)} <Delta d={r.down.delta} noise={r.down.noise} /></td>
                  <td className="n">{pc(r.up.now)} <Delta d={r.up.delta} noise={r.up.noise} /></td>
                  <td className="n"><Delta d={r.d_skew25} unit="iv" /></td>
                  <td><Quality q={{ level: r.quality as RadarQuality['level'], reasons: r.quality_reasons }} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  )
}

// ---- lectura conjunta cola + OI --------------------------------------------------------------------------------------------------
function JointPanel({ joint }: { joint: RadarJoint | null }) {
  if (!joint) return <div className="card muted">Calculando la lectura conjunta…</div>
  if (!joint.compare || joint.rows.length === 0) return null
  const rows = [...joint.rows].sort((a, b) => {
    const k = (r: typeof a) => (r.tail ? Math.abs(r.tail.down.delta) / Math.max(r.tail.down.noise ?? 0, FLOOR) : 0) + Math.abs(r.oi.put_low.pct ?? 0) * 50
    return k(b) - k(a)
  })
  return (
    <div>
      <h3>Lectura conjunta: cola bajista + open interest</h3>
      <p className="muted" style={{ margin: '0.3rem 0' }}>
        El OI de {fechaL(joint.day)} recoge lo operado el {fechaL(joint.compare)}, así que se cruza con el cambio de la cola de esa misma sesión
        ({joint.tail_from ? `${fechaL(joint.tail_from)} → ${fechaL(joint.compare)}` : 'sin día anterior'}) y no con el de hoy. El cambio de hoy
        queda sin confirmar hasta que mañana se publique su OI. Vencimiento más cercano a 30 días.
      </p>
      <table>
        <thead>
          <tr>
            <th>ETF</th><th>Vence</th><th className="n">Cola −1,5σ ({joint.tail_to ? fecha(joint.tail_to) : ''})</th><th className="n">Cambio IV</th>
            <th className="n">OI puts bajo 95 %</th><th className="n">OI puts total</th><th className="n">OI calls total</th><th>Lectura</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.symbol}>
              <td><b>{r.symbol}</b> <span className="muted">{r.name}</span></td>
              <td>{fecha(r.expiration)} <span className="muted">({r.days} d)</span></td>
              <td className="n">{r.tail ? <>{pc(r.tail.down.now)} <Delta d={r.tail.down.delta} noise={r.tail.down.noise} /></> : '—'}</td>
              <td className="n">{r.tail ? <Delta d={r.tail.d_atm_iv} unit="iv" /> : '—'}</td>
              <td className="n">{r.oi.stale ? '—' : <OiCell z={r.oi.put_low} />}</td>
              <td className="n">{r.oi.stale ? '—' : <OiCell z={r.oi.put} />}</td>
              <td className="n">{r.oi.stale ? '—' : <OiCell z={r.oi.call} />}</td>
              <td>{r.text}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// ---- open interest ------------------------------------------------------------------------------------------------------------
function OiCell({ z }: { z: RadarOiRow['zones']['all'] }) {
  if (z.pct == null) return <>—</>
  const big = Math.abs(z.pct) >= 0.03
  return <span className={big ? 'sig' : undefined}>{z.pct >= 0 ? '+' : '−'}{num(Math.abs(z.pct) * 100, 1)}% <span className="muted">({z.delta >= 0 ? '+' : '−'}{num(Math.abs(z.delta))})</span></span>
}

function OiPanel({ oi, sym, onPick }: { oi: RadarOi | null; sym: string; onPick: (s: string, e: string) => void }) {
  const [open, setOpen] = useState<string>('')
  if (!oi) return <div className="card muted">Calculando el open interest…</div>
  if (!oi.compare || oi.rows.length === 0) return null
  const stale = oi.rows.length > 0 && oi.rows.every((r) => r.stale)
  return (
    <div>
      <h3>Open interest · cambio vs {fechaL(oi.compare)}</h3>
      <p className="muted" style={{ margin: '0.3rem 0' }}>
        Por ETF, el vencimiento más cercano a 30 y a 90 días (el mismo en ambos días; solo strikes presentes en los dos). Yahoo publica el OI del cierre anterior:
        el cambio que ves recoge lo operado el día {fechaL(oi.compare)}. Muestra que se abrieron o cerraron posiciones, no si fueron compras o ventas. En negrita, cambios de 3 % o más.
      </p>
      {stale && <p className="error-text">El OI es idéntico al del día de comparación (Yahoo no lo había actualizado al tomar la foto): no hay cambio que leer. Prueba con otra fecha.</p>}
      <table>
        <thead>
          <tr>
            <th>ETF</th><th>Plazo</th><th>Vence</th><th className="n">OI total</th><th className="n">Δ puts</th><th className="n">Δ calls</th>
            <th className="n">Δ puts bajo 95 %</th><th className="n">Δ calls sobre 105 %</th><th className="n">Puts / calls</th><th className="n">Δ OI / volumen previo</th>
          </tr>
        </thead>
        <tbody>
          {[...oi.rows].sort((a, b) => a.target - b.target || (a.symbol === sym ? -1 : b.symbol === sym ? 1 : 0)).map((r) => {
            const k = `${r.symbol}-${r.target}`
            const al = r.zones.all
            return (
              <Fragment key={k}>
                <tr className="clk" onClick={() => setOpen(open === k ? '' : k)} style={r.symbol === sym ? { fontWeight: 600 } : undefined}>
                  <td><b>{r.symbol}</b> <span className="muted">{r.name}</span></td>
                  <td>{r.target} d</td>
                  <td>{fecha(r.expiration)} <span className="muted">({r.days} d)</span></td>
                  <td className="n">{num(al.now)}</td>
                  <td className="n"><OiCell z={r.zones.put} /></td>
                  <td className="n"><OiCell z={r.zones.call} /></td>
                  <td className="n"><OiCell z={r.zones.put_low} /></td>
                  <td className="n"><OiCell z={r.zones.call_high} /></td>
                  <td className="n">{r.pc_now == null ? '—' : num(r.pc_now, 2)} <span className="muted">{r.pc_prev == null ? '' : `(antes ${num(r.pc_prev, 2)})`}</span></td>
                  <td className="n">{r.stale ? 'sin actualizar' : al.vol_prev > 0 ? pc(al.delta / al.vol_prev, 0) : '—'}</td>
                </tr>
                {open === k && (
                  <tr>
                    <td colSpan={10}>
                      <div style={{ padding: '0.3rem 0.5rem' }}>
                        <p style={{ margin: '0 0 0.3rem' }}>{r.text}</p>
                        <table>
                          <thead><tr><th>Strike con más cambio</th><th className="n">OI antes</th><th className="n">OI ahora</th><th className="n">Cambio</th><th className="n">Volumen del día previo</th></tr></thead>
                          <tbody>
                            {r.top.map((t) => (
                              <tr key={t.type + t.strike}>
                                <td>{t.type === 'P' ? 'Put' : 'Call'} {num(t.strike, 2)}</td>
                                <td className="n">{num(t.prev)}</td><td className="n">{num(t.now)}</td>
                                <td className="n sig">{t.delta >= 0 ? '+' : '−'}{num(Math.abs(t.delta))}</td><td className="n">{num(t.vol_prev)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                        <button style={{ marginTop: '0.4rem' }} onClick={() => onPick(r.symbol, r.expiration)}>Ver la distribución de {r.symbol} a {fecha(r.expiration)}</button>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

// ---- abanico por vencimiento --------------------------------------------------------------------------------------------------
function Fan({ rows, compare }: { rows: RadarExp[]; compare: string | null }) {
  if (rows.length < 2) return null
  const W = 1000, H = 280, L = 44, R = 12, T = 12, B = 40
  const ks = ['p5', 'p25', 'p50', 'p75', 'p95']
  const all = rows.flatMap((r) => [r.now!.q.p5, r.now!.q.p95, r.prev?.q.p5 ?? 0, r.prev?.q.p95 ?? 0])
  const lo = Math.min(...all), hi = Math.max(...all)
  const sx = (i: number) => L + ((i + 0.5) / rows.length) * (W - L - R)
  const sy = (v: number) => T + ((hi - v) / (hi - lo)) * (H - T - B)
  const path = (k: string, src: 'now' | 'prev') => rows.map((r, i) => (r[src] ? `${i ? 'L' : 'M'}${sx(i)},${sy(r[src]!.q[k])}` : '')).filter(Boolean).join('')
  const band = (a: string, b: string) => rows.map((r, i) => `${i ? 'L' : 'M'}${sx(i)},${sy(r.now!.q[a])}`).join('')
    + [...rows].map((r, i) => [r, i] as const).reverse().map(([r, i]) => `L${sx(i)},${sy(r.now!.q[b])}`).join('') + 'Z'
  const yt = Array.from({ length: 6 }, (_, i) => lo + ((hi - lo) * i) / 5)
  const step = Math.ceil(rows.length / 14)
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }}>
        {yt.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={sy(v)} y2={sy(v)} stroke="var(--border)" opacity="0.6" />
            <text x={L - 6} y={sy(v) + 4} textAnchor="end" fontSize="11" fill="var(--muted)">{v >= 0 ? '+' : ''}{num(v * 100, 0)}%</text>
          </g>
        ))}
        <line x1={L} x2={W - R} y1={sy(0)} y2={sy(0)} stroke="currentColor" opacity="0.4" strokeDasharray="3 4" />
        <path d={band('p5', 'p95')} fill="var(--now)" opacity="0.12" />
        <path d={band('p25', 'p75')} fill="var(--now)" opacity="0.22" />
        <path d={path('p50', 'now')} fill="none" stroke="var(--now)" strokeWidth="2" />
        {compare && ['p5', 'p95'].map((k) => <path key={k} d={path(k, 'prev')} fill="none" stroke="var(--prev)" strokeWidth="1.6" strokeDasharray="5 4" />)}
        {rows.map((r, i) => (
          <g key={r.expiration}>
            <rect x={sx(i) - (W - L - R) / rows.length / 2} y={T} width={(W - L - R) / rows.length} height={H - T - B} fill="transparent">
              <title>{`${fechaL(r.expiration)} (${r.days} d)\n` + ks.map((k) => `${k.toUpperCase()}: ${num(r.now!.q[k] * 100, 1)}%${r.prev ? ` (antes ${num(r.prev.q[k] * 100, 1)}%)` : ''}`).join('\n')}</title>
            </rect>
            {i % step === 0 && <text x={sx(i)} y={H - 22} textAnchor="middle" fontSize="11" fill="var(--muted)">{fecha(r.expiration)}</text>}
            {i % step === 0 && <text x={sx(i)} y={H - 8} textAnchor="middle" fontSize="10" fill="var(--muted)">{r.days} d</text>}
          </g>
        ))}
      </svg>
      <p className="muted" style={{ marginTop: 0 }}>
        <span style={{ color: 'var(--now)' }}>■</span> hoy: franja clara = percentiles 5–95, franja oscura = 25–75, línea = mediana, como % sobre el forward.{' '}
        {compare && <><span style={{ color: 'var(--prev)' }}>┅</span> percentiles 5 y 95 de {fechaL(compare)}. </>}
        Pasa el mouse por un vencimiento para ver los valores.
      </p>
    </div>
  )
}

function ExpTable({ rows, selected, onPick, compare }: { rows: RadarExp[]; selected: string; onPick: (e: string) => void; compare: string | null }) {
  const rel = (r: RadarExp, l: number): RadarRel | undefined => r.rel?.find((x) => Math.abs(x.level - l) < 1e-9)
  const cell = (r: RadarExp, l: number) => {
    const x = rel(r, l)
    if (!x) return <td className="n">—</td>
    return <td className="n">{pc(x.now)} <Delta d={x.delta} noise={x.noise} /></td>
  }
  return (
    <table>
      <thead>
        <tr>
          <th>Vence</th><th className="n">Días</th><th className="n">Forward</th><th className="n">IV ATM</th><th className="n">Mov. esperado ±</th>
          <th className="n">Bajo −10%</th><th className="n">Bajo −5%</th><th className="n">Sobre +5%</th><th className="n">Sobre +10%</th>
          <th className="n">Skew 25Δ</th><th className="n">Curvatura</th><th>Calidad</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.expiration} className={`clk${r.expiration === selected ? ' sel' : ''}`} onClick={() => onPick(r.expiration)} title="Ver el detalle de este vencimiento">
            <td><b>{fechaL(r.expiration)}</b></td>
            <td className="n">{r.days}</td>
            <td className="n">{num(r.now!.forward, 1)}</td>
            <td className="n">{pc(r.now!.atm_iv)} {compare && <Delta d={r.d_atm_iv} unit="iv" />}</td>
            <td className="n">{pc(r.now!.exp_move, 2)} {compare && <Delta d={r.d_exp_move} unit="iv" />}</td>
            {cell(r, -0.1)}{cell(r, -0.05)}{cell(r, 0.05)}{cell(r, 0.1)}
            <td className="n">{pc(r.now!.skew25)} {compare && <Delta d={r.d_skew25} unit="iv" />}</td>
            <td className="n">{pc(r.now!.curv)} {compare && <Delta d={r.d_curv} unit="iv" />}</td>
            <td><Quality q={r.quality} /></td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr><td colSpan={12} className="muted" style={{ fontSize: '0.8rem' }}>
          Cada nivel es relativo al forward de cada día, así que mide cambios de forma (colas), no del desplazamiento del precio. «Mov. esperado» es el precio del straddle ATM
          sobre el forward. Skew 25Δ = IV del put − IV del call a 25 delta; curvatura = promedio de ambas − IV ATM. ▲▼ en negrita = el cambio supera la banda de ruido (2× el ruido del spread, mínimo 0,5 pp).
          Clic en una fila para ver su detalle.
        </td></tr>
      </tfoot>
    </table>
  )
}

// ---- detalle ---------------------------------------------------------------------------------------------------------------
const interp = (xs: number[], ys: number[], v: number) => {
  if (v <= xs[0]) return ys[0]
  if (v >= xs[xs.length - 1]) return ys[ys.length - 1]
  let lo = 0, hi = xs.length - 1
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (xs[m] <= v) lo = m; else hi = m }
  return ys[lo] + ((ys[hi] - ys[lo]) * (v - xs[lo])) / (xs[hi] - xs[lo])
}

function Detail({ d, sym }: { d: RadarDetail; sym: string }) {
  const [mode, setMode] = useState<'precio' | 'rel'>('rel')
  const [fn, setFn] = useState<'pdf' | 'cdf'>('pdf')
  return (
    <div>
      <h3>Detalle · {sym} vence {fechaL(d.expiration)} ({d.now.days} días)</h3>
      <p style={{ margin: '0 0 0.3rem' }}>
        <Quality q={d.quality} extra="Día de hoy" /> {d.quality_prev && <> <Quality q={d.quality_prev} extra="Día de comparación" /> <span className="muted">(comparación)</span></>}{' '}
        <span className="muted">Strikes usados: {d.now.n_strikes}; cobertura de la densidad {pc(d.now.coverage, 0)}; masa negativa {pc(d.now.negative_share, 1)}.</span>
      </p>
      {d.note && <p className="muted">{d.note}</p>}
      <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', fontSize: '0.9rem' }}>
        <label>Eje{' '}
          <select value={mode} onChange={(e) => setMode(e.target.value as 'precio' | 'rel')}>
            <option value="precio">Precio fijo</option><option value="rel">Relativo al forward de cada día</option>
          </select>
        </label>
        <label>Curva{' '}
          <select value={fn} onChange={(e) => setFn(e.target.value as 'pdf' | 'cdf')}>
            <option value="pdf">Densidad</option><option value="cdf">Probabilidad acumulada (terminar bajo ese nivel)</option>
          </select>
        </label>
      </div>
      <CurveChart now={d.curve_now} prev={d.curve_prev} mode={mode} fn={fn} sym={sym} day={d.day} cmp={d.compare} />
      {d.fixed && d.rel && d.sigma && (
        <>
          <h4>Precio fijo: ¿se desplazó o cambió de forma?</h4>
          <table>
            <thead>
              <tr><th className="n">Nivel</th><th className="n">Terminar bajo… antes</th><th className="n">hoy</th><th className="n">Cambio</th><th className="n">Por desplazamiento del forward</th><th className="n">Por forma y tiempo</th></tr>
            </thead>
            <tbody>
              {d.fixed.map((r) => (
                <tr key={r.K}>
                  <td className="n"><b>{num(r.K, 2)}</b> <span className="muted">({r.rel >= 0 ? '+' : ''}{num(r.rel * 100, 1)}%)</span></td>
                  <td className="n">{pc(r.before)}</td><td className="n">{pc(r.now)}</td>
                  <td className="n"><Delta d={r.delta} noise={r.noise} /></td>
                  <td className="n"><Delta d={r.shift} /></td>
                  <td className="n"><Delta d={r.shape} noise={r.noise} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted" style={{ marginTop: 0 }}>
            Desplazamiento = lo que explicaría la distribución de ayer corrida al forward de hoy ({num(d.prev!.forward, 1)} → {num(d.now.forward, 1)}). Forma = el resto
            (incluye que quedó un día menos y el cambio de volatilidad). Si casi todo es desplazamiento, el mercado se movió; si no, cambiaron las colas.
          </p>
          <div style={{ display: 'flex', gap: '2rem', flexWrap: 'wrap' }}>
            <div>
              <h4 style={{ margin: '0.5rem 0 0.2rem' }}>Niveles relativos al forward (solo forma)</h4>
              <table>
                <thead><tr><th>Cola</th><th className="n">Antes</th><th className="n">Hoy</th><th className="n">Cambio</th></tr></thead>
                <tbody>
                  {d.rel.map((r) => (
                    <tr key={r.level}><td>{lvlName(r.level)}</td><td className="n">{pc(r.before)}</td><td className="n">{pc(r.now)}</td><td className="n"><Delta d={r.delta} noise={r.noise} /></td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div>
              <h4 style={{ margin: '0.5rem 0 0.2rem' }}>En desviaciones (σ ATM de hoy = {pc(d.sigma0)}, ajustado por plazo)</h4>
              <table>
                <thead><tr><th>Cola</th><th className="n">Antes</th><th className="n">Hoy</th><th className="n">Cambio</th></tr></thead>
                <tbody>
                  {d.sigma.map((r: RadarTail) => (
                    <tr key={r.k}><td>{r.k < 0 ? 'Bajo' : 'Sobre'} {num(Math.abs(r.k), 1)}σ</td><td className="n">{pc(r.before)}</td><td className="n">{pc(r.now)}</td><td className="n"><Delta d={r.delta} noise={r.noise} /></td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
      {d.iv_strikes && d.iv_strikes.rows.length > 0 && <IvChart d={d} />}
      {d.flow && <FlowBlock d={d} />}
    </div>
  )
}

function CurveChart({ now, prev, mode, fn, sym, day, cmp }: {
  now: RadarCurve; prev?: RadarCurve; mode: 'precio' | 'rel'; fn: 'pdf' | 'cdf'; sym: string; day: string; cmp: string | null
}) {
  const [hx, setHx] = useState<number | null>(null)
  const W = 1000, H = 320, L = 12, R = 12, T = 12, B = 28
  const curves = [{ c: now, col: 'var(--now)', name: fechaL(day) }, ...(prev && cmp ? [{ c: prev, col: 'var(--prev)', name: fechaL(cmp) }] : [])]
  const xs = (c: RadarCurve) => (mode === 'rel' ? c.price.map((p) => p / c.forward - 1) : c.price)
  const ys = (c: RadarCurve) => (fn === 'cdf' ? c.cdf : mode === 'rel' ? c.pdf.map((v) => v * c.forward) : c.pdf)
  const lo = Math.max(...curves.map(({ c }) => interp(c.cdf, xs(c), 0.003))), hi = Math.min(...curves.map(({ c }) => interp(c.cdf, xs(c), 0.997)))
  const lo2 = Math.min(...curves.map(({ c }) => interp(c.cdf, xs(c), 0.003))), hi2 = Math.max(...curves.map(({ c }) => interp(c.cdf, xs(c), 0.997)))
  const a = Math.min(lo, lo2), b = Math.max(hi, hi2)
  const ymax = fn === 'cdf' ? 1 : Math.max(...curves.flatMap(({ c }) => ys(c).filter((_, i) => xs(c)[i] >= a && xs(c)[i] <= b)))
  const sx = (v: number) => L + ((v - a) / (b - a)) * (W - L - R)
  const sy = (v: number) => H - B - (v / ymax) * (H - B - T)
  const fmt = (v: number) => (mode === 'rel' ? `${v >= 0 ? '+' : ''}${num(v * 100, 0)}%` : num(v, 0))
  const ticks = Array.from({ length: 9 }, (_, i) => a + ((b - a) * i) / 8)
  return (
    <div>
      <div style={{ minHeight: '1.5em', fontSize: '0.85rem', display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
        {hx == null ? <span className="muted">Pasa el mouse por el gráfico: muestra la probabilidad de terminar bajo ese nivel.</span> : (
          <>
            <b>{mode === 'rel' ? fmt(hx) : `${sym} ${fmt(hx)}`}</b>
            {curves.map(({ c, col, name }) => (
              <span key={name}><span style={{ color: col }}>■</span> {name}: <b>{pc(interp(xs(c), c.cdf, hx))}</b> bajo ese nivel</span>
            ))}
          </>
        )}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }} onMouseLeave={() => setHx(null)}
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          const v = a + ((((e.clientX - r.left) / r.width) * W - L) / (W - L - R)) * (b - a)
          setHx(v >= a && v <= b ? v : null)
        }}>
        <line x1={L} x2={W - R} y1={H - B} y2={H - B} stroke="var(--border)" />
        {ticks.map((t) => <text key={t} x={sx(t)} y={H - 8} textAnchor="middle" fontSize="11" fill="var(--muted)">{fmt(t)}</text>)}
        {mode === 'rel' && <line x1={sx(0)} x2={sx(0)} y1={T} y2={H - B} stroke="currentColor" strokeDasharray="3 4" opacity="0.5" />}
        {curves.map(({ c, col, name }, k) => {
          const x = xs(c), y = ys(c)
          const idx = x.map((v, i) => (v >= a && v <= b ? i : -1)).filter((i) => i >= 0)
          const line = idx.map((i, j) => `${j ? 'L' : 'M'}${sx(x[i])},${sy(y[i])}`).join('')
          return (
            <g key={name}>
              {fn === 'pdf' && <path d={`${line}L${sx(x[idx[idx.length - 1]])},${H - B}L${sx(x[idx[0]])},${H - B}Z`} fill={col} opacity="0.1" />}
              <path d={line} fill="none" stroke={col} strokeWidth="2" strokeDasharray={k ? '6 4' : undefined} />
              {mode === 'precio' && <line x1={sx(c.forward)} x2={sx(c.forward)} y1={T} y2={H - B} stroke={col} strokeDasharray="2 4" opacity="0.7" />}
            </g>
          )
        })}
        {hx != null && <line x1={sx(hx)} x2={sx(hx)} y1={T} y2={H - B} stroke="currentColor" opacity="0.5" />}
      </svg>
      <p className="muted" style={{ marginTop: 0 }}>
        <span style={{ color: 'var(--now)' }}>■</span> {fechaL(day)} {cmp && <><span style={{ color: 'var(--prev)' }}>┅</span> {fechaL(cmp)} </>}
        {mode === 'precio' ? '· las líneas punteadas verticales marcan el forward de cada día. En precio fijo, un corrimiento se ve como desplazamiento de toda la curva.'
          : '· en eje relativo cada curva se centra en su propio forward: si coinciden, la distribución solo se desplazó; si no, cambiaron las colas.'}
      </p>
    </div>
  )
}

function IvChart({ d }: { d: RadarDetail }) {
  const rows = d.iv_strikes!.rows
  const W = 1000, H = 260, L = 46, R = 12, T = 12, B = 28
  const xs = rows.map((r) => r.strike)
  const lo = Math.min(...xs), hi = Math.max(...xs)
  const all = rows.flatMap((r) => [r.iv, r.iv_prev])
  const ylo = Math.min(...all), yhi = Math.max(...all)
  const sx = (v: number) => L + ((v - lo) / (hi - lo)) * (W - L - R)
  const sy = (v: number) => T + ((yhi - v) / (yhi - ylo || 1)) * (H - T - B)
  const line = (key: 'iv' | 'iv_prev') => rows.map((r, i) => `${i ? 'L' : 'M'}${sx(r.strike)},${sy(r[key])}`).join('')
  const yt = Array.from({ length: 5 }, (_, i) => ylo + ((yhi - ylo) * i) / 4)
  const xt = Array.from({ length: 7 }, (_, i) => lo + ((hi - lo) * i) / 6)
  const F = d.now.forward
  return (
    <div>
      <h4>Volatilidad implícita por strike (fuera del dinero)</h4>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }}>
        {yt.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={sy(v)} y2={sy(v)} stroke="var(--border)" opacity="0.6" />
            <text x={L - 6} y={sy(v) + 4} textAnchor="end" fontSize="11" fill="var(--muted)">{pc(v, 0)}</text>
          </g>
        ))}
        {xt.map((v) => <text key={v} x={sx(v)} y={H - 8} textAnchor="middle" fontSize="11" fill="var(--muted)">{num(v, 0)}</text>)}
        <line x1={sx(F)} x2={sx(F)} y1={T} y2={H - B} stroke="currentColor" strokeDasharray="3 4" opacity="0.5" />
        <path d={line('iv_prev')} fill="none" stroke="var(--prev)" strokeWidth="1.6" strokeDasharray="5 4" />
        <path d={line('iv')} fill="none" stroke="var(--now)" strokeWidth="2" />
        {rows.filter((r) => r.sig !== 0).map((r) => (
          <circle key={`${r.type}${r.strike}`} cx={sx(r.strike)} cy={sy(r.iv)} r="3.5" fill="var(--now)" stroke="var(--bg, #fff)" strokeWidth="1.5">
            <title>{`${r.type === 'P' ? 'Put' : 'Call'} ${r.strike}: IV ${pc(r.iv)} (antes ${pc(r.iv_prev)}), cambio ${r.d_iv >= 0 ? '+' : '−'}${num(Math.abs(r.d_iv) * 100, 1)} pts, sobre su spread`}</title>
          </circle>
        ))}
      </svg>
      <p className="muted" style={{ marginTop: 0 }}>
        <span style={{ color: 'var(--now)' }}>■</span> hoy <span style={{ color: 'var(--prev)' }}>┅</span> antes, a la misma distancia del forward (la línea punteada vertical).
        Los puntos marcan strikes cuya IV cambió más que la suma de sus spreads bid/ask de ambos días.
        {d.iv_strikes!.down && <> Cola de puts (bajo −3%): {d.iv_strikes!.down.up} al alza y {d.iv_strikes!.down.down} a la baja de {d.iv_strikes!.down.n}.</>}
        {d.iv_strikes!.up && <> Cola de calls (sobre +3%): {d.iv_strikes!.up.up} al alza y {d.iv_strikes!.up.down} a la baja de {d.iv_strikes!.up.n}.</>}
      </p>
    </div>
  )
}

function FlowBlock({ d }: { d: RadarDetail }) {
  const f = d.flow!
  const row = (x: RadarFlow, name: string) => (
    <tr key={x.side}>
      <td><b>{name}</b> <span className="muted">({x.side === 'down' ? 'puts bajo' : 'calls sobre'} {num(x.limit, 0)})</span></td>
      <td className="n">{num(x.vol_now)}</td>
      <td className="n">{num(x.vol_prev)}</td>
      <td className="n">{x.ratio == null ? '—' : `${num(x.ratio, 1)}×`} <span className="muted">({x.basis})</span></td>
      <td className="n">{x.oi_prev == null ? '—' : `${x.oi_now - x.oi_prev >= 0 ? '+' : '−'}${num(Math.abs(x.oi_now - x.oi_prev))}`}</td>
      <td>{x.top.map((t) => `${num(t.strike, 0)} (${num(t.volume)})`).join(', ') || '—'}</td>
    </tr>
  )
  // volumen por strike (calls arriba, puts abajo), hoy como barra y antes como marca
  const rows = (d.strikes ?? []).filter((s) => (s.vol_now ?? 0) > 0 || (s.vol_prev ?? 0) > 0)
  const W = 1000, H = 220, L = 46, R = 12, T = 8, B = 24
  const xs = rows.map((r) => r.strike)
  const lo = Math.min(...xs), hi = Math.max(...xs)
  const vmax = Math.max(1, ...rows.map((r) => Math.max(r.vol_now ?? 0, r.vol_prev ?? 0)))
  const sx = (v: number) => L + ((v - lo) / (hi - lo || 1)) * (W - L - R)
  const mid = T + (H - T - B) / 2
  const sy = (v: number) => (v / vmax) * ((H - T - B) / 2 - 2)
  const bw = Math.max(1.5, (W - L - R) / Math.max(rows.length, 1) * 0.7)
  const xt = Array.from({ length: 7 }, (_, i) => lo + ((hi - lo) * i) / 6)
  return (
    <div>
      <h4>Flujo en las colas (contexto: no prueba quién compró)</h4>
      <table>
        <thead>
          <tr><th>Cola</th><th className="n">Volumen hoy</th><th className="n">Volumen antes</th><th className="n">Frente a su referencia</th><th className="n">Cambio del OI</th><th>Strikes con más volumen</th></tr>
        </thead>
        <tbody>{row(f.down, 'Bajista')}{row(f.up, 'Alcista')}</tbody>
      </table>
      <p className="muted" style={{ marginTop: 0 }}>
        El cambio del OI de hoy refleja lo transado ayer (Yahoo informa el OI del cierre anterior). Un volumen alto con OI que sube indica posiciones abiertas, no si las compró o vendió un cliente.
      </p>
      {rows.length > 1 && (
        <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }}>
          <line x1={L} x2={W - R} y1={mid} y2={mid} stroke="var(--border)" />
          {xt.map((v) => <text key={v} x={sx(v)} y={H - 8} textAnchor="middle" fontSize="11" fill="var(--muted)">{num(v, 0)}</text>)}
          <line x1={sx(d.now.forward)} x2={sx(d.now.forward)} y1={T} y2={H - B} stroke="currentColor" strokeDasharray="3 4" opacity="0.5" />
          <text x={L - 6} y={T + 10} textAnchor="end" fontSize="11" fill="var(--muted)">calls</text>
          <text x={L - 6} y={H - B - 4} textAnchor="end" fontSize="11" fill="var(--muted)">puts</text>
          {rows.map((r) => {
            const up = r.type === 'C'
            const h = sy(r.vol_now ?? 0), hp = sy(r.vol_prev ?? 0)
            return (
              <g key={`${r.type}${r.strike}`}>
                <rect x={sx(r.strike) - bw / 2} width={bw} y={up ? mid - h : mid} height={h} fill="var(--now)" opacity="0.8">
                  <title>{`${up ? 'Call' : 'Put'} ${r.strike}: volumen ${num(r.vol_now)} (antes ${num(r.vol_prev)}), OI ${num(r.oi_now)} (antes ${num(r.oi_prev)})`}</title>
                </rect>
                {hp > 0 && <line x1={sx(r.strike) - bw / 2} x2={sx(r.strike) + bw / 2} y1={up ? mid - hp : mid + hp} y2={up ? mid - hp : mid + hp} stroke="var(--prev)" strokeWidth="2" />}
              </g>
            )
          })}
        </svg>
      )}
      <p className="muted" style={{ marginTop: 0 }}>Barras: volumen de hoy por strike (calls arriba, puts abajo). <span style={{ color: 'var(--prev)' }}>━</span> volumen del día de comparación. La línea punteada es el forward.</p>
    </div>
  )
}
