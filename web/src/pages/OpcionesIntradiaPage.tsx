import { useEffect, useMemo, useState } from 'react'
import { api, type IntraDay, type IntraDays, type IntraSides } from '../lib/api'

/** Opciones › Intradía: cómo se movió un día, pasada a pasada (cada 15 min), el precio del subyacente, el volumen y el OI
 * de un vencimiento, con una estimación del lado (compra o venta) del volumen nuevo según dónde cayó el último precio
 * operado dentro del bid/ask. Es una aproximación: Yahoo entrega solo el último trade de cada contrato. */

const CSS = `
.intra { --calls: #257de0; --puts: #f47230; --grid: #8884; }
@media (prefers-color-scheme: dark) { .intra { --calls: #338ced; --puts: #e76624; } }
.intra td.n, .intra th.n { text-align: right; font-variant-numeric: tabular-nums; }
.intra .card { border: 1px solid var(--border); border-radius: 6px; padding: 0.7rem 0.9rem; margin: 0.6rem 0; }
.intra .kpis { display: flex; gap: 0.7rem; flex-wrap: wrap; margin: 0.6rem 0; }
.intra .kpi { border: 1px solid var(--border); border-radius: 6px; padding: 0.4rem 0.7rem; min-width: 9rem; }
.intra .kpi b { display: block; font-size: 1.1rem; }
.intra h3 { margin: 1.1rem 0 0.3rem; }
.intra svg text { fill: currentColor; font-size: 11px; }
.intra .legend { display: flex; gap: 1rem; font-size: 0.85rem; margin: 0.2rem 0; }
.intra .dot { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 0.3rem; }
`
const num = (v: number | null | undefined, d = 0) =>
  v == null ? '—' : v.toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })
const fechaL = (d: string) => `${d.slice(8, 10)}-${d.slice(5, 7)}-${d.slice(0, 4)}`
const W = 900
const L = 56
const R = 14

type Serie = { name: string; color: string; v: (number | null)[] }

/** Líneas sobre un eje X común de horas (una por pasada). Hover: guía y valores de cada serie. */
function Lines({ labels, series, fmt, height = 150 }: { labels: string[]; series: Serie[]; fmt: (v: number) => string; height?: number }) {
  const [hov, setHov] = useState<number | null>(null)
  const vals = series.flatMap((s) => s.v).filter((v): v is number => v != null)
  if (labels.length < 2 || vals.length === 0) return <p className="muted">Se necesitan al menos dos pasadas.</p>
  let lo = Math.min(...vals)
  let hi = Math.max(...vals)
  if (hi === lo) { hi += 1; lo -= 1 }
  const pad = (hi - lo) * 0.08
  lo -= pad; hi += pad
  const T = 8
  const B = 22
  const x = (i: number) => L + (i / (labels.length - 1)) * (W - L - R)
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (height - T - B)
  const ticks = [0, 1, 2, 3].map((k) => lo + ((hi - lo) * k) / 3)
  const step = Math.max(1, Math.ceil(labels.length / 12))
  return (
    <div style={{ position: 'relative' }}>
      <svg viewBox={`0 0 ${W} ${height}`} width="100%" onMouseLeave={() => setHov(null)}
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          const px = ((e.clientX - r.left) / r.width) * W
          setHov(Math.max(0, Math.min(labels.length - 1, Math.round(((px - L) / (W - L - R)) * (labels.length - 1)))))
        }}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="var(--grid)" strokeWidth="1" />
            <text x={L - 6} y={y(t) + 4} textAnchor="end">{fmt(t)}</text>
          </g>
        ))}
        {labels.map((l, i) => (i % step === 0 ? <text key={i} x={x(i)} y={height - 6} textAnchor="middle">{l}</text> : null))}
        {series.map((s) => (
          <polyline key={s.name} fill="none" stroke={s.color} strokeWidth="2" strokeLinejoin="round"
            points={s.v.map((v, i) => (v == null ? null : `${x(i)},${y(v)}`)).filter(Boolean).join(' ')} />
        ))}
        {hov != null && (
          <>
            <line x1={x(hov)} x2={x(hov)} y1={T} y2={height - B} stroke="currentColor" strokeOpacity="0.4" />
            {series.map((s) => (s.v[hov] == null ? null : <circle key={s.name} cx={x(hov)} cy={y(s.v[hov] as number)} r="4" fill={s.color} stroke="var(--bg, #fff)" strokeWidth="2" />))}
          </>
        )}
      </svg>
      {hov != null && (
        <div style={{ position: 'absolute', top: 0, left: `${(x(hov) / W) * 100}%`, transform: hov > labels.length / 2 ? 'translateX(-105%)' : 'translateX(5%)',
          background: 'var(--bg, #fff)', border: '1px solid var(--border)', borderRadius: 6, padding: '0.2rem 0.5rem', fontSize: '0.8rem', pointerEvents: 'none' }}>
          <b>{labels[hov]}</b>
          {series.map((s) => <div key={s.name}><span className="dot" style={{ background: s.color }} />{s.name}: {s.v[hov] == null ? '—' : fmt(s.v[hov] as number)}</div>)}
        </div>
      )}
    </div>
  )
}

const ZONES = {
  put: 'Puts (todos los strikes)',
  put_low: 'Puts bajo 95 % del spot (cobertura)',
  call: 'Calls (todos los strikes)',
  call_high: 'Calls sobre 105 % del spot',
} as const
type Zone = keyof typeof ZONES

/** Barras por intervalo: arriba compra estimada, abajo venta estimada (contratos nuevos). */
function FlowBars({ iv, zone }: { iv: IntraDay['intervals']; zone: Zone }) {
  const [hov, setHov] = useState<number | null>(null)
  const data = iv.map((i) => i.zones[zone] ?? { buy: 0, sell: 0, mid: 0, unk: 0 })
  const mx = Math.max(1, ...data.map((d) => Math.max(d.buy, d.sell)))
  if (iv.length === 0) return <p className="muted">Se necesitan al menos dos pasadas.</p>
  const H = 170
  const mid = H / 2 - 6
  const bw = Math.max(2, ((W - L - R) / iv.length) * 0.7)
  const x = (i: number) => L + ((i + 0.5) / iv.length) * (W - L - R)
  const step = Math.max(1, Math.ceil(iv.length / 12))
  const color = zone.startsWith('put') ? 'var(--puts)' : 'var(--calls)'
  return (
    <div style={{ position: 'relative' }}>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" onMouseLeave={() => setHov(null)}>
        <line x1={L} x2={W - R} y1={mid} y2={mid} stroke="currentColor" strokeOpacity="0.5" />
        <text x={L - 6} y={14} textAnchor="end">{num(mx)}</text>
        <text x={L - 6} y={mid - 2} textAnchor="end">0</text>
        <text x={L - 6} y={H - 22} textAnchor="end">−{num(mx)}</text>
        {data.map((d, i) => (
          <g key={i} onMouseEnter={() => setHov(i)}>
            <rect x={x(i) - bw / 2} y={mid - (d.buy / mx) * (mid - 10)} width={bw} height={(d.buy / mx) * (mid - 10)} fill={color} rx="2" />
            <rect x={x(i) - bw / 2} y={mid + 2} width={bw} height={(d.sell / mx) * (mid - 10)} fill={color} fillOpacity="0.4" rx="2" />
            <rect x={x(i) - bw / 2 - 2} y={0} width={bw + 4} height={H - 16} fill="transparent" />
            {i % step === 0 && <text x={x(i)} y={H - 4} textAnchor="middle">{iv[i].hhmm}</text>}
          </g>
        ))}
      </svg>
      {hov != null && (
        <div style={{ position: 'absolute', top: 0, left: `${(x(hov) / W) * 100}%`, transform: hov > iv.length / 2 ? 'translateX(-105%)' : 'translateX(5%)',
          background: 'var(--bg, #fff)', border: '1px solid var(--border)', borderRadius: 6, padding: '0.2rem 0.5rem', fontSize: '0.8rem', pointerEvents: 'none' }}>
          <b>{iv[hov].hhmm}</b>
          <div>Compra estimada: {num(data[hov].buy)}</div>
          <div>Venta estimada: {num(data[hov].sell)}</div>
          <div>Al medio: {num(data[hov].mid)} · sin clasificar: {num(data[hov].unk)}</div>
        </div>
      )}
    </div>
  )
}

export function OpcionesIntradiaPage() {
  const [days, setDays] = useState<IntraDays | null>(null)
  const [sym, setSym] = useState('SPY')
  const [day, setDay] = useState('')
  const [exp, setExp] = useState('')
  const [zone, setZone] = useState<Zone>('put_low')
  const [d, setD] = useState<IntraDay | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.intraDays().then((r) => { setDays(r); if (r.days[0]) setDay(r.days[0].day) }).catch((e) => setError((e as Error).message))
  }, [])
  useEffect(() => {
    if (!day) return
    setD(null); setError(null)
    api.intraDay(sym, day, exp || undefined).then(setD).catch((e) => setError((e as Error).message))
  }, [sym, day, exp])

  const caps = d?.captures ?? []
  const labels = useMemo(() => caps.map((c) => c.hhmm), [caps])
  const first = caps[0]
  const last = caps[caps.length - 1]
  const avail = days?.days.find((x) => x.day === day)

  return (
    <div className="intra">
      <style>{CSS}</style>
      <h2 style={{ marginBottom: 0 }}>Opciones intradía</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Pasadas cada 15 minutos de las cadenas de Yahoo en horario de mercado (hora de Nueva York). Se conservan 30 días. El OI de Yahoo cambia una vez al día,
        no durante la sesión; lo que se mueve en el día es el precio y el volumen. El lado compra/venta es una estimación.
        Yahoo entrega las opciones con unos 15 minutos de retraso: la hora es la de la captura, y la pasada de la apertura trae casi todo sin bid/ask.
      </p>
      <div style={{ display: 'flex', gap: '0.9rem', flexWrap: 'wrap', alignItems: 'center' }}>
        <label>Símbolo{' '}
          <select value={sym} onChange={(e) => { setSym(e.target.value); setExp('') }}>{(days?.symbols ?? ['SPY']).map((s) => <option key={s}>{s}</option>)}</select>
        </label>
        <label>Día{' '}
          <select value={day} onChange={(e) => { setDay(e.target.value); setExp('') }}>
            {(days?.days ?? []).map((x) => <option key={x.day} value={x.day}>{fechaL(x.day)}</option>)}
          </select>
        </label>
        <label>Vencimiento{' '}
          <select value={exp} onChange={(e) => setExp(e.target.value)}>
            <option value="">Automático (≈30 días)</option>
            <option value="all">Todos</option>
            {(d?.expirations ?? []).map((x) => <option key={x} value={x}>{fechaL(x)}</option>)}
          </select>
        </label>
        <label>Zona del flujo{' '}
          <select value={zone} onChange={(e) => setZone(e.target.value as Zone)}>
            {Object.entries(ZONES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
      </div>
      {days && days.days.length === 0 && (
        <p className="card muted">Aún no hay pasadas intradía. Se guardan desde la próxima pasada con el mercado abierto (09:30–16:00 de Nueva York, días hábiles).</p>
      )}
      {error && <p className="error-text">{error}</p>}
      {avail && <p className="muted" style={{ margin: '0.3rem 0' }}>Pasadas de {sym} ese día: {avail.symbols[sym] ?? 0} ({avail.first}–{avail.last}).</p>}
      {!d && !error && day && <p className="muted">Cargando…</p>}
      {d && d.stale_passes.length > 0 && (
        <p className="muted" style={{ margin: '0.3rem 0' }}>
          Pasadas sin operaciones del día todavía: {d.stale_passes.join(', ')}. Yahoo deja el volumen de la sesión anterior en los contratos que no han operado; aquí solo
          cuenta el volumen de contratos con último trade de hoy.
        </p>
      )}
      {d && first && last && (
        <>
          <div className="kpis">
            <div className="kpi"><span className="muted">Subyacente</span><b>{num(first.price, 2)} → {num(last.price, 2)}</b>
              <span className="muted">{first.price && last.price ? `${last.price >= first.price ? '+' : '−'}${num(Math.abs(last.price / first.price - 1) * 100, 2)}%` : ''}</span></div>
            <div className="kpi"><span className="muted">Volumen del día</span><b>{num(last.vol_put)} puts · {num(last.vol_call)} calls</b>
              <span className="muted">puts/calls {last.vol_call ? num(last.vol_put / last.vol_call, 2) : '—'}</span></div>
            <div className="kpi"><span className="muted">OI total (puts + calls)</span><b>{num(first.oi_put + first.oi_call)} → {num(last.oi_put + last.oi_call)}</b>
              <span className="muted">{first.oi_put + first.oi_call === last.oi_put + last.oi_call ? 'sin cambio en el día' : 'cambió durante el día'}</span></div>
            <div className="kpi"><span className="muted">IV ATM</span><b>{first.atm_iv != null ? `${num(first.atm_iv * 100, 1)}%` : '—'} → {last.atm_iv != null ? `${num(last.atm_iv * 100, 1)}%` : '—'}</b>
              <span className="muted">valor de Yahoo, ruidoso</span></div>
          </div>

          <h3>Subyacente</h3>
          <Lines labels={labels} fmt={(v) => num(v, 2)} series={[{ name: sym, color: 'var(--calls)', v: caps.map((c) => c.price) }]} />

          <h3>Volumen acumulado del día · {d.expiration === 'all' ? 'todos los vencimientos' : `vence ${fechaL(d.expiration)}`}</h3>
          <div className="legend"><span><span className="dot" style={{ background: 'var(--puts)' }} />Puts</span><span><span className="dot" style={{ background: 'var(--calls)' }} />Calls</span></div>
          <Lines labels={labels} fmt={(v) => num(v)} series={[
            { name: 'Puts', color: 'var(--puts)', v: caps.map((c) => c.vol_put) },
            { name: 'Calls', color: 'var(--calls)', v: caps.map((c) => c.vol_call) },
          ]} />

          <h3>Volumen nuevo por pasada · {ZONES[zone]}</h3>
          <p className="muted" style={{ margin: '0.2rem 0' }}>
            Barra llena arriba: contratos nuevos con el último precio cerca del ask (compra estimada). Barra pálida abajo: cerca del bid (venta estimada).
          </p>
          <FlowBars iv={d.intervals} zone={zone} />

          <h3>Resumen del día por zona (contratos)</h3>
          <table>
            <thead><tr><th>Zona</th><th className="n">Volumen nuevo</th><th className="n">Compra</th><th className="n">Venta</th><th className="n">Al medio</th><th className="n">Sin clasificar</th><th className="n">% clasificado</th><th className="n">Compra − venta</th></tr></thead>
            <tbody>
              {(Object.keys(ZONES) as Zone[]).map((z) => (
                <tr key={z} style={z === zone ? { fontWeight: 600 } : undefined}><td>{ZONES[z]}</td>{(() => { const s = d.totals[z]; return <SidesCells s={s} /> })()}</tr>
              ))}
            </tbody>
          </table>
          <p className="muted" style={{ margin: '0.3rem 0' }}>
            «Sin clasificar»: el último trade del contrato no cae en ese intervalo o no hay bid/ask válido. Si es una parte grande, el signo de «compra − venta» dice poco.
          </p>

          <h3>Strikes con más volumen nuevo del día</h3>
          <table>
            <thead><tr><th>Contrato</th><th className="n">Distancia al spot</th><th className="n">Volumen nuevo</th><th className="n">Compra</th><th className="n">Venta</th><th className="n">Al medio</th><th className="n">Sin clasificar</th><th className="n">OI</th></tr></thead>
            <tbody>
              {d.strikes.map((s) => (
                <tr key={s.type + s.strike}>
                  <td>{s.type === 'P' ? 'Put' : 'Call'} {num(s.strike, 2)}</td>
                  <td className="n">{s.otm_pct == null ? '—' : `${s.otm_pct >= 0 ? '+' : '−'}${num(Math.abs(s.otm_pct) * 100, 1)}%`}</td>
                  <td className="n"><b>{num(s.vol)}</b></td>
                  <td className="n">{num(s.buy)}</td><td className="n">{num(s.sell)}</td><td className="n">{num(s.mid)}</td><td className="n">{num(s.unk)}</td>
                  <td className="n">{num(s.oi)}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <h3>Open interest y volatilidad por pasada</h3>
          <div className="legend"><span><span className="dot" style={{ background: 'var(--puts)' }} />OI puts</span><span><span className="dot" style={{ background: 'var(--calls)' }} />OI calls</span></div>
          <Lines labels={labels} fmt={(v) => num(v)} height={130} series={[
            { name: 'OI puts', color: 'var(--puts)', v: caps.map((c) => c.oi_put) },
            { name: 'OI calls', color: 'var(--calls)', v: caps.map((c) => c.oi_call) },
          ]} />
          {d.expiration !== 'all' && (
            <Lines labels={labels} fmt={(v) => `${num(v * 100, 1)}%`} height={120} series={[{ name: 'IV ATM', color: 'var(--calls)', v: caps.map((c) => c.atm_iv) }]} />
          )}
        </>
      )}
    </div>
  )
}

function SidesCells({ s }: { s: IntraSides }) {
  const tot = s.buy + s.sell + s.mid + s.unk
  const cls = s.buy + s.sell + s.mid
  const net = s.buy - s.sell
  return (
    <>
      <td className="n">{num(tot)}</td><td className="n">{num(s.buy)}</td><td className="n">{num(s.sell)}</td><td className="n">{num(s.mid)}</td>
      <td className="n">{num(s.unk)}</td><td className="n">{tot ? `${num((cls / tot) * 100, 0)}%` : '—'}</td>
      <td className="n"><b>{net >= 0 ? '+' : '−'}{num(Math.abs(net))}</b></td>
    </>
  )
}
