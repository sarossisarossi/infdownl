import { useEffect, useMemo, useState } from 'react'
import LineChart, { type LSeries } from './LineChart'
import { SERIES_COLORS, fmt, macroApi, type Calendar, type EcoEvent, type IndicatorDetail, type IndicatorRow, type ObsSeries } from './macroApi'

const PERIODS: { id: string; label: string; years: number | null }[] = [
  { id: '1y', label: '1 a', years: 1 }, { id: '5y', label: '5 a', years: 5 }, { id: '10y', label: '10 a', years: 10 },
  { id: '20y', label: '20 a', years: 20 }, { id: 'all', label: 'Todo', years: null },
]
const TRANSFORMS = [{ id: 'level', label: 'Nivel' }, { id: 'yoy', label: 'Var. anual %' }, { id: 'pct', label: 'Var. período %' }, { id: 'diff', label: 'Diferencia' }]
const PRESETS: { label: string; codes: string[]; transform: string; rebase?: boolean; period: string }[] = [
  { label: 'M2 (var. anual) vs S&P 500', codes: ['M2.YOY', 'SP500.YOY'], transform: 'level', period: '20y' },
  { label: 'Liquidez neta vs S&P 500 (base 100)', codes: ['NET_LIQUIDITY', 'SP500'], transform: 'level', rebase: true, period: '5y' },
  { label: 'Curva 10a−3m vs desempleo', codes: ['SPREAD_10Y3M', 'UNEMPLOYMENT'], transform: 'level', period: 'all' },
  { label: 'Inflación (IPC y subyacente) vs tasa Fed', codes: ['CPI.YOY', 'CORE_CPI.YOY', 'FED_FUNDS'], transform: 'level', period: '20y' },
  { label: 'Dólar (DXY) vs oro (base 100)', codes: ['DXY', 'GOLD'], transform: 'level', rebase: true, period: '20y' },
  { label: 'Tasa 10a vs inflación implícita 10a', codes: ['UST_10Y', 'BREAKEVEN_10Y'], transform: 'level', period: '20y' },
  { label: 'Spread de crédito HY vs VIX', codes: ['HY_SPREAD', 'VIX'], transform: 'level', period: '10y' },
  { label: 'Índice manufacturero regional vs producción industrial (var. anual)', codes: ['REGIONAL_PMI', 'INDUSTRIAL_PROD.YOY'], transform: 'level', period: '20y' },
  { label: 'Amplitud: % del S&P 500 sobre su media de 200 días vs S&P 500 (var. anual)', codes: ['SP500_BREADTH', 'SP500.YOY'], transform: 'level', period: '10y' },
  { label: 'Puntaje de recesión vs desempleo', codes: ['RECESSION_SCORE', 'UNEMPLOYMENT'], transform: 'level', period: 'all' },
]

function startOf(period: string): string | undefined {
  const p = PERIODS.find((x) => x.id === period)
  if (!p?.years) return undefined
  const d = new Date(); d.setFullYear(d.getFullYear() - p.years)
  return d.toISOString().slice(0, 10)
}

export default function MacroResearch({ initial }: { initial?: string }) {
  const [rows, setRows] = useState<IndicatorRow[]>([])
  const [cats, setCats] = useState<Record<string, string>>({})
  const [q, setQ] = useState('')
  const [cat, setCat] = useState('')
  const [sel, setSel] = useState<string[]>(initial ? [initial] : ['SP500'])
  const [period, setPeriod] = useState('10y')
  const [transform, setTransform] = useState('level')
  const [rebase, setRebase] = useState(false)
  const [nber, setNber] = useState(true)
  const [data, setData] = useState<Record<string, ObsSeries>>({})
  const [shade, setShade] = useState<{ from: string; to: string }[]>([])
  const [detail, setDetail] = useState<IndicatorDetail | null>(null)
  const [cal, setCal] = useState<Calendar | null>(null)
  const [evs, setEvs] = useState<EcoEvent[]>([])
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    macroApi.indicators().then((r) => setRows(r.indicators)).catch((e) => setErr(String(e)))
    macroApi.categories().then((r) => setCats(r.categories)).catch(() => undefined)
    macroApi.calendar().then(setCal).catch(() => undefined)
    const t = new Date(), e = new Date(); e.setDate(e.getDate() + 21); t.setDate(t.getDate() - 2)
    macroApi.events(t.toISOString().slice(0, 10), e.toISOString().slice(0, 10), 'high').then((r) => setEvs(r.events)).catch(() => undefined)
  }, [])
  useEffect(() => { if (initial) setSel([initial]) }, [initial])

  const start = startOf(period)
  useEffect(() => {
    if (!sel.length) { setData({}); return }
    setErr(null)
    macroApi.observations(sel, { start, transform }).then((r) => setData(r.series)).catch((e) => setErr(String(e)))
  }, [sel, start, transform])
  useEffect(() => {
    if (!nber) { setShade([]); return }
    macroApi.observations(['NBER_RECESSION'], { start, maxPoints: 5000 }).then((r) => {
      const pts = r.series.NBER_RECESSION?.points ?? []
      const out: { from: string; to: string }[] = []
      let from: string | null = null
      for (const p of pts) {
        if (p.value >= 1 && from === null) from = p.date
        if (p.value < 1 && from !== null) { out.push({ from, to: p.date }); from = null }
      }
      if (from !== null && pts.length) out.push({ from, to: pts[pts.length - 1].date })
      setShade(out)
    }).catch(() => setShade([]))
  }, [nber, start])
  useEffect(() => { setDetail(null); if (sel.length) macroApi.indicator(sel[sel.length - 1].split('.')[0]).then(setDetail).catch(() => undefined) }, [sel])

  const names = useMemo(() => Object.fromEntries(rows.map((r) => [r.code, r.name])), [rows])
  const label = (c: string) => { const [b, k] = c.split('.'); return k ? `${names[b] ?? b} · ${k}` : names[b] ?? c }
  const series: LSeries[] = useMemo(() => {
    const ordered = sel.filter((c) => data[c])
    let from = ''
    if (rebase) from = ordered.map((c) => data[c].points[0]?.date ?? '').reduce((a, b) => (a > b ? a : b), '')
    return ordered.map((c, i) => {
      let pts = data[c].points
      if (rebase) {
        pts = pts.filter((p) => p.date >= from)
        const b = pts[0]?.value
        pts = b ? pts.map((p) => ({ date: p.date, value: (p.value / b) * 100 })) : []
      }
      return { id: c, label: c.includes('.') ? c : c, color: SERIES_COLORS[i % SERIES_COLORS.length], points: pts, dash: i >= 3 ? '5 3' : undefined }
    })
  }, [data, sel, rebase])

  const shown = rows.filter((r) => (!cat || r.category === cat) && (!q || r.code.toLowerCase().includes(q.toLowerCase()) || r.name.toLowerCase().includes(q.toLowerCase())))
  const toggle = (c: string) => setSel((s) => (s.includes(c) ? s.filter((x) => x !== c) : s.length >= 6 ? s : [...s, c]))
  const csv = sel.length ? macroApi.csvUrl(sel, { start, transform }) : ''
  // con más de una serie y escalas distintas conviene rebasar: se avisa en vez de usar doble eje
  const scaleWarn = useMemo(() => {
    const m = series.map((s) => Math.max(...s.points.map((p) => Math.abs(p.value)), 0)).filter((v) => v > 0)
    return !rebase && m.length > 1 && Math.max(...m) / Math.min(...m) > 20
  }, [series, rebase])

  return (
    <div className="mc-research">
      <div>
        <input type="search" placeholder="Buscar indicador…" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: '100%', marginBottom: '.3rem' }} />
        <select value={cat} onChange={(e) => setCat(e.target.value)} style={{ width: '100%', marginBottom: '.3rem' }}>
          <option value="">Todas las categorías</option>
          {Object.entries(cats).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <div className="mc-list">
          {shown.map((r) => (
            <button key={r.code} className={sel.includes(r.code) ? 'on' : ''} onClick={() => toggle(r.code)} title={`${r.name} · ${r.source}`}>
              <span>{r.name.length > 34 ? r.name.slice(0, 33) + '…' : r.name}</span>
              <span className="muted">{r.frequency_short ?? ''}{r.last_error ? ' ⚠' : ''}</span>
            </button>
          ))}
          {!shown.length && <p className="muted" style={{ padding: '.5rem' }}>Sin resultados.</p>}
        </div>
        <p className="mc-note">Hasta 6 series. Para ver un cálculo (p. ej. variación anual) elige el indicador y agrégalo desde su ficha.</p>
      </div>

      <div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '.5rem', alignItems: 'center', marginBottom: '.4rem' }}>
          <span className="mc-seg">{PERIODS.map((p) => <button key={p.id} className={period === p.id ? 'active' : ''} onClick={() => setPeriod(p.id)}>{p.label}</button>)}</span>
          <select value={transform} onChange={(e) => setTransform(e.target.value)}>{TRANSFORMS.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}</select>
          <label><input type="checkbox" checked={rebase} onChange={(e) => setRebase(e.target.checked)} /> Base 100</label>
          <label><input type="checkbox" checked={nber} onChange={(e) => setNber(e.target.checked)} /> Recesiones NBER</label>
          {csv && <a href={csv} download="macro.csv"><button className="secondary">Descargar CSV</button></a>}
        </div>
        <div style={{ marginBottom: '.3rem' }}>
          {sel.map((c, i) => (
            <span key={c} className="mc-chip"><i style={{ background: SERIES_COLORS[i % SERIES_COLORS.length] }} />{label(c)}
              <button aria-label={`quitar ${c}`} onClick={() => setSel((s) => s.filter((x) => x !== c))}>×</button></span>
          ))}
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '.3rem', marginBottom: '.5rem' }}>
          {PRESETS.map((p) => (
            <button key={p.label} className="secondary" style={{ fontSize: '.75rem' }}
              onClick={() => { setSel(p.codes); setTransform(p.transform); setRebase(!!p.rebase); setPeriod(p.period) }}>{p.label}</button>
          ))}
        </div>
        {err && <p className="error">{err}</p>}
        {scaleWarn && <p className="mc-note">Las series tienen escalas muy distintas: activa «Base 100» o cambia a variación anual para compararlas (no se usan dos ejes).</p>}
        <LineChart series={series} shade={shade} height={340} />

        {sel.length > 0 && series.length > 0 && (
          <table className="mc-table" style={{ marginTop: '.5rem' }}>
            <thead><tr><th>Serie</th><th>Último</th><th>Fecha</th><th>Mín.</th><th>Máx.</th><th>Puntos</th></tr></thead>
            <tbody>{series.map((s) => {
              const v = s.points.map((p) => p.value)
              const l = s.points[s.points.length - 1]
              return <tr key={s.id}><td>{label(s.id)}</td><td>{fmt(l?.value)}</td><td>{l?.date}</td><td>{fmt(Math.min(...v))}</td><td>{fmt(Math.max(...v))}</td><td>{data[s.id]?.total}</td></tr>
            })}</tbody>
          </table>
        )}

        {detail && (
          <div className="mc-panel" style={{ marginTop: '.8rem' }}>
            <h3>{detail.name} <span className="muted" style={{ fontWeight: 400, fontSize: '.8rem' }}>{detail.code}</span></h3>
            <div className="mc-note">
              {detail.description ?? ''} Fuente: {detail.source} ({detail.source_series_id}) · {detail.frequency ?? ''} · {detail.seasonal_adjustment ?? ''} · unidad: {detail.unit ?? detail.unit_short ?? '—'}
              {detail.release_name ? ` · publicación: ${detail.release_name}` : ''}
            </div>
            {detail.note && <div className="mc-note">{detail.note}</div>}
            <div>
              {detail.latest && <>Último: <b>{fmt(detail.latest.value)}</b> ({detail.latest.date}{detail.latest.published ? `, publicado ${detail.latest.published}` : ''}) · </>}
              próxima publicación: {detail.next_release ?? 'aún no anunciada'} · {detail.n_observations.toLocaleString('es-CL')} observaciones
              {!detail.point_in_time && <span className="mc-note"> · sin vintages: no es estrictamente «punto en el tiempo»</span>}
            </div>
            {detail.last_error && <div className="error">Último error de descarga: {detail.last_error}</div>}
            {detail.calculations.length > 0 && (
              <div style={{ marginTop: '.4rem' }}>
                <div className="mc-note">Agregar cálculo al gráfico:</div>
                {detail.calculations.map((c) => (
                  <button key={c.series} className="secondary" style={{ fontSize: '.75rem', margin: '0 .3rem .3rem 0' }} title={c.description ?? ''} onClick={() => toggle(c.series)}>
                    {c.code}{c.unit ? ` (${c.unit})` : ''}
                  </button>
                ))}
              </div>
            )}
            {detail.revisions.length > 0 && (
              <>
                <div className="mc-note" style={{ marginTop: '.4rem' }}>Revisiones (primera publicación → valor vigente), últimas observaciones:</div>
                <table className="mc-table"><thead><tr><th>Período</th><th>Primera publ.</th><th>Fecha</th><th>Vigente</th><th>Versiones</th></tr></thead>
                  <tbody>{detail.revisions.map((r) => <tr key={r.observation_date}><td>{r.observation_date}</td><td>{fmt(r.first_value)}</td><td>{r.published}</td><td>{fmt(r.current_value)}</td><td>{r.n}</td></tr>)}</tbody></table>
              </>
            )}
          </div>
        )}

        {cal && (
          <div className="mc-panel" style={{ marginTop: '.8rem' }}>
            <h3>Calendario económico</h3>
            <table className="mc-table">
              <thead><tr><th>Publicación</th><th>Última</th><th>Próxima</th></tr></thead>
              <tbody>
                {cal.next_fomc && <tr><td>Reunión FOMC</td><td></td><td>{cal.next_fomc}</td></tr>}
                {cal.releases.map((r) => <tr key={r.name}><td>{r.name}</td><td>{r.last ?? '—'}</td><td>{r.next ?? <span className="muted">aún no anunciada</span>}</td></tr>)}
              </tbody>
            </table>
            {evs.length > 0 && (
              <>
                <h4 style={{ margin: '.6rem 0 .2rem' }}>Próximos eventos de alta importancia (EODHD, hora de Chile)</h4>
                <table className="mc-table">
                  <thead><tr><th>Fecha</th><th>Evento</th><th>Período</th><th>Dato</th><th>Consenso</th><th>Anterior</th></tr></thead>
                  <tbody>{evs.map((e) => (
                    <tr key={e.id}><td>{new Date(e.event_at).toLocaleString('es-CL', { timeZone: 'America/Santiago', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}</td>
                      <td>{e.type}{e.comparison ? ` (${e.comparison})` : ''}</td><td>{e.period ?? ''}</td><td>{fmt(e.actual)}</td>
                      <td>{e.estimate === null ? <span className="muted">sin consenso</span> : fmt(e.estimate)}</td><td>{fmt(e.previous)}</td></tr>))}</tbody>
                </table>
              </>
            )}
            <p className="mc-note">FRED anuncia las fechas solo unas semanas antes; las no anunciadas no se estiman. {cal.consensus}</p>
          </div>
        )}
      </div>
    </div>
  )
}
