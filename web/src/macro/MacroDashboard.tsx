import { useEffect, useState } from 'react'
import LineChart, { Spark } from './LineChart'
import { fmt, macroApi, type Environments, type Valuation, type SurpriseRow, type Card, type Dashboard, type Liquidity, type RecessionRisk, type RegimeComp, type RegimeRow } from './macroApi'

const ARROW = { up: '▲', down: '▼', flat: '■' } as const
const MODE_LABEL = { level: '', yoy: 'var. anual', chg: 'cambio' } as const

function CardView({ c, onOpen }: { c: Card; onOpen: (code: string) => void }) {
  const pct = c.change_pct
  return (
    <button className="mc-card" onClick={() => onOpen(c.code)} title={`${c.name} · fuente ${c.source} (${c.source_id}) · clic para explorar`}>
      <div className="nm"><span>{c.name.length > 34 ? c.name.slice(0, 33) + '…' : c.name}</span><span>{ARROW[c.trend]}</span></div>
      <div className="val">{fmt(c.latest)}<span className="sub"> {c.mode === 'yoy' ? '%' : ''}</span></div>
      <div className="sub">
        {MODE_LABEL[c.mode] && <>{MODE_LABEL[c.mode]} · </>}anterior {fmt(c.previous)} ({c.change >= 0 ? '+' : ''}{fmt(c.change)}{pct !== null ? `, ${pct >= 0 ? '+' : ''}${fmt(pct, 1)} %` : ''})
      </div>
      <Spark points={c.spark} />
      <div className="sub">dato {c.obs_date}{c.published ? ` · publ. ${c.published}` : ''}</div>
      <div className="sub">{c.unit ? c.unit.slice(0, 28) + ' · ' : ''}{c.source}{c.frequency ? ` · ${c.frequency.slice(0, 9)}` : ''}</div>
    </button>
  )
}

const QUAD = [
  { x: 1, y: 0, name: 'Reflación', hint: 'crec. ↑ · infl. ↑' },
  { x: 0, y: 0, name: 'Estanflación', hint: 'crec. ↓ · infl. ↑' },
  { x: 1, y: 1, name: 'Goldilocks', hint: 'crec. ↑ · infl. ↓' },
  { x: 0, y: 1, name: 'Recesión', hint: 'crec. ↓ · infl. ↓' },
]

function Quadrant({ g, i, trail }: { g: number | null; i: number | null; trail: RegimeRow[] }) {
  const S = 240, R = 2.5
  const px = (z: number) => S / 2 + (Math.max(-R, Math.min(R, z)) / R) * (S / 2 - 6)
  const py = (z: number) => S / 2 - (Math.max(-R, Math.min(R, z)) / R) * (S / 2 - 6)
  const tr = trail.filter((t) => t.growth !== null && t.inflation !== null).slice(-12)
  return (
    <svg width={S} height={S} role="img" aria-label="Cuadrante de régimen: crecimiento (horizontal) contra inflación (vertical)">
      {QUAD.map((q) => (
        <g key={q.name}>
          <rect x={q.x * S / 2} y={q.y * S / 2} width={S / 2} height={S / 2} fill="var(--bg-alt)" stroke="var(--border)" />
          <text x={q.x * S / 2 + S / 4} y={q.y * S / 2 + 16} textAnchor="middle" fontSize={11} fill="var(--chart-text-secondary)">{q.name}</text>
          <text x={q.x * S / 2 + S / 4} y={q.y * S / 2 + 29} textAnchor="middle" fontSize={9} fill="var(--chart-text-muted)">{q.hint}</text>
        </g>
      ))}
      {tr.length > 1 && <path d={tr.map((t, k) => `${k ? 'L' : 'M'}${px(t.growth!)},${py(t.inflation!)}`).join('')} fill="none" stroke="var(--chart-text-muted)" strokeDasharray="3 3" />}
      {tr.map((t) => <circle key={t.date} cx={px(t.growth!)} cy={py(t.inflation!)} r={2.5} fill="var(--chart-text-muted)"><title>{t.date}</title></circle>)}
      {g !== null && i !== null && <circle cx={px(g)} cy={py(i)} r={6} fill="var(--mc-s2)" stroke="var(--chart-surface)" strokeWidth={2}><title>hoy: crecimiento {fmt(g)} · inflación {fmt(i)}</title></circle>}
      <text x={S - 4} y={S / 2 - 3} textAnchor="end" fontSize={9} fill="var(--chart-text-muted)">crecimiento →</text>
      <text x={S / 2 + 4} y={10} fontSize={9} fill="var(--chart-text-muted)">inflación ↑</text>
    </svg>
  )
}

function Comps({ rows }: { rows: RegimeComp[] }) {
  return (
    <table className="mc-table">
      <thead><tr><th>Componente</th><th>Valor</th><th>Δ 6m</th><th>z</th><th>Aporte</th></tr></thead>
      <tbody>{rows.map((c) => (
        <tr key={c.code} style={c.available ? undefined : { color: 'var(--muted)' }}>
          <td>{c.label}</td>
          <td>{c.available ? fmt(c.value) : 'sin dato'}</td><td>{c.available ? fmt(c.change) : ''}</td>
          <td>{c.available ? fmt(c.z) : ''}</td><td>{c.contribution != null ? fmt(c.contribution) : ''}</td>
        </tr>))}</tbody>
    </table>
  )
}

function RegimePanel({ d, trail }: { d: Dashboard; trail: RegimeRow[] }) {
  const r = d.regime
  const [open, setOpen] = useState(false)
  return (
    <div className="mc-panel">
      <h3>Régimen macro</h3>
      {r.regime === null ? <p className="muted">Sin datos suficientes para clasificar.</p> : (
        <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
          <Quadrant g={r.growth} i={r.inflation} trail={trail} />
          <div style={{ flex: 1, minWidth: 200 }}>
            <div className="mc-big">{r.name}{r.ambiguous ? ' (ambiguo)' : ''}</div>
            <div className="mc-note">{r.description}. {r.ambiguous && 'Al menos un puntaje está cerca de cero: la clasificación puede cambiar con el próximo dato.'}</div>
            <div>Crecimiento: <b>{fmt(r.growth)}</b> · Inflación: <b>{fmt(r.inflation)}</b></div>
            <div className="mc-note">Puntajes = promedio de z-scores del cambio a 6 meses frente a 10 años. Clasifica la dirección reciente; no predice ni recomienda.</div>
            <button className="secondary" onClick={() => setOpen(!open)}>{open ? 'Ocultar' : 'Ver'} componentes</button>
          </div>
        </div>
      )}
      {open && <><h4>Crecimiento</h4><Comps rows={r.growth_components} /><h4>Inflación</h4><Comps rows={r.inflation_components} /></>}
    </div>
  )
}

function RecessionPanel({ d, rr }: { d: Dashboard; rr: RecessionRisk | null }) {
  const r = d.recession
  const [open, setOpen] = useState(false)
  const v = rr?.validation?.variants?.LEVEL?.validation
  const s = r.score
  return (
    <div className="mc-panel">
      <h3>Riesgo de recesión <span className="muted" style={{ fontWeight: 400, fontSize: '.8rem' }}>puntaje 0–100, no es una probabilidad</span></h3>
      {s === null ? <p className="muted">Sin cobertura suficiente ({fmt(r.coverage * 100, 0)} % del peso).</p> : (
        <>
          <div className="mc-big">{fmt(s, 0)} <span className="muted" style={{ fontSize: '.9rem', fontWeight: 400 }}>/ 100 · cobertura {fmt(r.coverage * 100, 0)} %</span></div>
          <div className="mc-bar" role="img" aria-label={`puntaje ${fmt(s, 0)} de 100`}><span style={{ width: `${s}%` }} /></div>
        </>
      )}
      {d.recession_history.length > 1 && (
        <LineChart height={170} yDigits={0} hlines={[{ value: 50, label: 'umbral 50' }]}
          series={[{ id: 'rs', label: 'Puntaje', color: 'var(--mc-s1)', points: d.recession_history }]} />
      )}
      {v && (
        <p className="mc-note">Validación contra recesiones NBER ({v.first.slice(0, 4)}–{v.last.slice(0, 4)}, punto en el tiempo aproximado): promedio {fmt(v.mean_in_recession, 0)} en recesión y {fmt(v.mean_in_expansion, 0)} en expansión;
          AUC {fmt(v.auc_recession_within_6m, 2)}; {v.months_above_threshold_outside} de {v.months_outside} meses fuera de recesión sobre {v.threshold}. Solo 3 recesiones: muestra chica. La de 2020 fue un shock externo y el puntaje solo reaccionó cuando llegaron los datos.</p>
      )}
      <button className="secondary" onClick={() => setOpen(!open)}>{open ? 'Ocultar' : 'Ver'} componentes</button>
      {open && (
        <table className="mc-table">
          <thead><tr><th>Componente</th><th>Valor</th><th>Sin riesgo → máximo</th><th>Riesgo</th><th>Peso</th></tr></thead>
          <tbody>{r.components.map((c) => (
            <tr key={c.code} style={c.available ? undefined : { color: 'var(--muted)' }}>
              <td>{c.label}</td><td>{c.available ? fmt(c.value) : 'sin dato'}</td><td>{fmt(c.ok)} → {fmt(c.max)}</td>
              <td>{c.available ? fmt(c.risk, 0) : ''}</td><td>{fmt(c.weight * 100, 0)} %</td>
            </tr>))}</tbody>
        </table>
      )}
    </div>
  )
}

function ValuationPanel({ v }: { v: Valuation }) {
  const x = v.valuation
  const n = (k: string) => (x && typeof x[k] === 'number' ? (x[k] as number) : null)
  const rows: [string, number | null, string][] = [
    ['P/E forward', n('LEVEL'), 'veces'], ['P/E últimos 12 meses', n('TRAILING_PE'), 'veces'], ['Rendimiento de utilidades forward', n('EARNINGS_YIELD'), '%'],
    ['Prima de riesgo vs Tesoro 10 años', n('ERP_NOMINAL'), 'pp'], ['Prima de riesgo vs TIPS 10 años', n('ERP_REAL'), 'pp'],
    ['Revisión utilidad próximo año, 30 días', n('REVISION_30D'), '%'], ['Revisión utilidad próximo año, 90 días', n('REVISION_90D'), '%'],
    ['Revisiones al alza (30 días)', n('REVISION_UP_SHARE'), '% del total'], ['Recompras 12 meses / capitalización', n('BUYBACK_YIELD'), '%'],
    ['Dividendos', n('DIVIDEND_YIELD'), '%'],
  ]
  const b = v.breadth, p = v.put_call
  return (
    <div className="mc-panels">
      <div className="mc-panel">
        <h3>Valoración del S&P 500 <span className="muted" style={{ fontWeight: 400, fontSize: '.8rem' }}>fichas EODHD {x ? `${x._first_fetch} a ${x._asof}` : ''}</span></h3>
        {!x ? <p className="muted">Sin datos.</p> : (
          <table className="mc-table"><tbody>{rows.map(([l, val, u]) => <tr key={l}><td>{l}</td><td>{fmt(val)}</td><td style={{ textAlign: 'left' }}>{u}</td></tr>)}</tbody></table>
        )}
        {x && <p className="mc-note">{String(x._n)} empresas; {String(x._n_negative_or_missing_fpe)} sin P/E forward positivo quedan fuera del P/E. Es una foto: la historia se arma con cada foto nueva.</p>}
      </div>
      <div className="mc-panel">
        <h3>Amplitud y posicionamiento</h3>
        <table className="mc-table"><tbody>
          <tr><td>% del S&P 500 sobre su media de 200 días</td><td>{fmt(b.LEVEL?.value, 1)}</td><td>{b.LEVEL?.date}</td></tr>
          <tr><td>% sobre su media de 50 días</td><td>{fmt(b.PCT_ABOVE_50?.value, 1)}</td><td>{b.PCT_ABOVE_50?.date}</td></tr>
          <tr><td>Avances − declives (día)</td><td>{fmt(b.AD_NET?.value, 0)}</td><td>{b.AD_NET?.date}</td></tr>
          <tr><td>Nuevos máximos − mínimos de 52 semanas</td><td>{fmt(b.NET_HIGHS?.value, 0)}</td><td>{b.NET_HIGHS?.date}</td></tr>
          <tr><td>Put/call SPY (volumen)</td><td>{fmt(p.LEVEL?.value)}</td><td>{p.LEVEL?.date}</td></tr>
          <tr><td>Put/call SPY (open interest)</td><td>{fmt(p.SPY_OI?.value)}</td><td>{p.SPY_OI?.date}</td></tr>
          <tr><td>Put/call 11 sectores (volumen)</td><td>{fmt(p.SECTORS_VOL?.value)}</td><td>{p.SECTORS_VOL?.date}</td></tr>
        </tbody></table>
        <p className="mc-note">{v.method}</p>
      </div>
    </div>
  )
}

function EnvPanel({ e }: { e: Environments }) {
  const [by, setBy] = useState<'regime' | 'recession'>('regime')
  const rows = by === 'regime' ? e.by_regime : e.by_recession
  const cols = rows.length ? Object.keys(rows[0].by) : []
  const cell = (s: { n: number; mean?: number; hit?: number; t?: number | null }, k: string) => {
    if (!s.n) return <td key={k} className="muted">—</td>
    const strong = s.t != null && Math.abs(s.t) >= 2
    return <td key={k} title={`${s.n} meses · ${fmt(s.hit, 0)} % de meses sobre SPY · t ${fmt(s.t ?? null, 1)}`} style={{ fontWeight: strong ? 700 : 400 }}>
      {s.mean! >= 0 ? '+' : ''}{fmt(s.mean, 2)}<span className="muted" style={{ fontSize: '.7rem' }}> n{s.n}</span></td>
  }
  return (
    <div className="mc-panel" style={{ marginBottom: '.8rem' }}>
      <h3>Entornos: sectores y estilos el mes siguiente <span className="muted" style={{ fontWeight: 400, fontSize: '.8rem' }}>exceso mensual promedio sobre SPY, % · {e.first_month.slice(0, 7)} a {e.last_month.slice(0, 7)}</span></h3>
      <div className="mc-seg" style={{ marginBottom: '.3rem' }}>
        <button className={by === 'regime' ? 'active' : ''} onClick={() => setBy('regime')}>Por régimen</button>
        <button className={by === 'recession' ? 'active' : ''} onClick={() => setBy('recession')}>Por riesgo de recesión</button>
      </div>
      <table className="mc-table">
        <thead><tr><th>Activo</th>{cols.map((c) => <th key={c} style={by === 'regime' && c === e.current_regime ? { textDecoration: 'underline' } : undefined}>{c}</th>)}<th>Todos</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.code}><td>{r.name} <span className="muted">{r.code}</span></td>{cols.map((c) => cell(r.by[c], c))}{cell(r.all, 'all')}</tr>)}</tbody>
      </table>
      <p className="mc-note">Régimen actual: {e.current_regime ?? '—'}{e.current_ambiguous ? ' (ambiguo)' : ''} (subrayado). En negrita, |t| ≥ 2; el resto no se distingue del azar.
        Meses por régimen: {Object.entries(e.regime_months).map(([k, v]) => `${k} ${v}`).join(', ')}. {e.method}</p>
    </div>
  )
}

function SurprisePanel({ rows }: { rows: SurpriseRow[] }) {
  const shown = rows.filter((r) => r.latest)
  if (!shown.length) return null
  return (
    <div className="mc-panel" style={{ marginBottom: '.8rem' }}>
      <h3>Sorpresas: dato publicado menos consenso <span className="muted" style={{ fontWeight: 400, fontSize: '.8rem' }}>consenso de EODHD</span></h3>
      <table className="mc-table">
        <thead><tr><th>Indicador</th><th>Período</th><th>Dato</th><th>Consenso</th><th>Sorpresa</th><th>Últimas 6 con consenso: sobre / bajo / igual</th></tr></thead>
        <tbody>{shown.map((r) => (
          <tr key={r.type}>
            <td>{r.name}</td><td>{r.latest!.period}</td><td>{fmt(r.latest!.actual)}</td><td>{r.latest!.estimate === null ? 'sin consenso' : fmt(r.latest!.estimate)}</td>
            <td>{r.latest!.surprise === null ? '—' : `${r.latest!.surprise > 0 ? '▲ +' : r.latest!.surprise < 0 ? '▼ ' : '■ '}${fmt(r.latest!.surprise)}`}</td>
            <td>{r.n_with_consensus ? `${r.beat} / ${r.miss} / ${r.in_line}` : '—'}</td>
          </tr>))}</tbody>
      </table>
      <p className="mc-note">Sorpresa positiva = el dato superó al consenso (no dice si es bueno o malo para el mercado). Donde EODHD no entrega consenso queda «sin consenso»; nunca se estima.</p>
    </div>
  )
}

export default function MacroDashboard({ onOpen }: { onOpen: (code: string) => void }) {
  const [d, setD] = useState<Dashboard | null>(null)
  const [trail, setTrail] = useState<RegimeRow[]>([])
  const [rr, setRr] = useState<RecessionRisk | null>(null)
  const [liq, setLiq] = useState<Liquidity | null>(null)
  const [sur, setSur] = useState<SurpriseRow[]>([])
  const [val, setVal] = useState<Valuation | null>(null)
  const [env, setEnv] = useState<Environments | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    macroApi.dashboard().then(setD).catch((e) => setErr(String(e)))
    macroApi.regimes(14).then((x) => setTrail(x.history)).catch(() => undefined)
    macroApi.recessionRisk().then(setRr).catch(() => undefined)
    macroApi.liquidity().then(setLiq).catch(() => undefined)
    macroApi.surprises(6).then((r) => setSur(r.surprises)).catch(() => undefined)
    macroApi.valuation().then(setVal).catch(() => undefined)
    macroApi.environments().then(setEnv).catch(() => undefined)
  }, [])
  if (err) return <p className="error">No se pudo cargar el tablero: {err}</p>
  if (!d) return <p className="muted">Cargando…</p>
  return (
    <div>
      <div className="mc-note">
        Datos al {d.as_of}{d.last_update ? ` · última descarga ${d.last_update.slice(0, 16).replace('T', ' ')} UTC` : ''}
        {d.series_with_error > 0 && <b style={{ color: 'var(--chart-critical)' }}> · {d.series_with_error} serie(s) con error en el último intento</b>}
      </div>
      <div className="mc-panels">
        <RegimePanel d={d} trail={trail} />
        <RecessionPanel d={d} rr={rr} />
      </div>
      {liq?.reading && <div className="mc-panel" style={{ marginBottom: '.8rem' }}><h3>Liquidez</h3><div>{liq.reading}</div><div className="mc-note">{liq.method}</div></div>}
      <SurprisePanel rows={sur} />
      {val && <ValuationPanel v={val} />}
      {env && <EnvPanel e={env} />}
      {d.sections.map((s) => (
        <section key={s.key} style={{ marginBottom: '1rem' }}>
          <h3 style={{ margin: '.6rem 0 .4rem' }}>{s.name}</h3>
          <div className="mc-grid">{s.cards.map((c) => <CardView key={c.code} c={c} onOpen={onOpen} />)}</div>
        </section>
      ))}
      <p className="mc-note">▲▼ compara el último dato con el de 3 observaciones atrás; no indica si es bueno o malo. «Publ.» es la primera publicación de ese dato (series de mercado: día hábil siguiente).
        El ISM y el consenso vienen del calendario de EODHD (desde 2019); antes de esa fecha no hay y no se estima. El índice regional compuesto es un sustituto, no el ISM.</p>
    </div>
  )
}
