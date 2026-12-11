import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  api, montoExportUrl, type Job, type MontoExchange, type MontoResumen, type MontoSub, type MontoTop,
} from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'
import { AfpLinesChart } from '../components/AfpLinesChart'

// Paleta categórica en orden fijo para las líneas (cada sector toma el primer color libre al marcarlo).
const PALETTE = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2']
// Mapa de calor: secuencial (un tono, claro -> oscuro) para la participación; divergente (azul = bajo su
// promedio, naranja = sobre su promedio, gris neutro al medio) para el desvío.
const SEQ = ['#f0f5fc', '#0b3d91']
const DIV_NEG = '#1f6fd1', DIV_MID = '#ececec', DIV_POS = '#e8590c'

const hex = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16))
const mix = (a: string, b: string, t: number) => {
  const A = hex(a), B = hex(b)
  return `rgb(${A.map((v, i) => Math.round(v + (B[i] - v) * Math.max(0, Math.min(1, t)))).join(',')})`
}
const ink = (bg: string) => {
  const [r, g, b] = bg.match(/\d+/g)!.map(Number)
  return 0.299 * r + 0.587 * g + 0.114 * b < 140 ? '#fff' : '#191919'
}
const pad = (n: number) => String(n).padStart(2, '0')
const fmtTs = (s?: string | null) => {
  if (!s) return '—'
  const d = new Date(s)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}
const nf = (v: number, d = 1) => v.toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })
const money = (v: number, cur: string | null) => {
  const a = Math.abs(v)
  const s = a >= 1e12 ? `${nf(v / 1e12, 2)} billones` : a >= 1e9 ? `${nf(v / 1e9, 1)} mil millones` : `${nf(v / 1e6, 1)} millones`
  return `${s}${cur ? ` ${cur}` : ''}`
}
const pp = (v: number) => `${v > 0 ? '+' : ''}${nf(v, 1)} pp`

export function AnalisisMontoPage() {
  const [exs, setExs] = useState<MontoExchange[]>([])
  const [ex, setEx] = useState<string>(() => localStorage.getItem('mdhub.monto.ex') ?? 'SN')
  const [subs, setSubs] = useState<MontoSub[]>([])
  const [sel, setSel] = useState<string[] | null>(null)
  const [freq, setFreq] = useState<'anual' | 'mensual'>('anual')
  const [desde, setDesde] = useState('')
  const [hasta, setHasta] = useState('')
  const [limpio, setLimpio] = useState(true)
  const [res, setRes] = useState<MontoResumen | null>(null)
  const [modo, setModo] = useState<'share' | 'desvio'>('desvio')
  const [lineSel, setLineSel] = useState<Record<string, number>>({})
  const [drill, setDrill] = useState<{ periodo: string; sector: string | null } | null>(null)
  const [top, setTop] = useState<MontoTop | null>(null)
  const [hover, setHover] = useState<{ s: string; i: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)

  const loadExs = useCallback(() => {
    api.montoExchanges(true).then(setExs).catch((e) => setError((e as Error).message))
  }, [])
  useEffect(loadExs, [loadExs])
  useEffect(() => { localStorage.setItem('mdhub.monto.ex', ex) }, [ex])
  useEffect(() => { api.montoCurrentJob().then((r) => r.job_id && setJobId(r.job_id)).catch(() => {}) }, [])

  const cur = exs.find((e) => e.code === ex)
  const running = job?.status === 'pending' || job?.status === 'running'

  useEffect(() => {
    if (!jobId) return
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    const poll = () => api.getJob(jobId).then((j) => {
      if (stop) return
      setJob(j)
      if (j.status === 'pending' || j.status === 'running') timer = setTimeout(poll, 2000)
      else loadExs()
    }).catch(() => { if (!stop) timer = setTimeout(poll, 4000) })
    poll()
    return () => { stop = true; clearTimeout(timer) }
  }, [jobId, loadExs])

  // sub-bolsas (en US: NYSE, NASDAQ, OTC…); por omisión solo las principales
  useEffect(() => {
    setSubs([]); setSel(null); setRes(null); setDrill(null)
    if (!cur?.built) return
    api.montoSub(ex).then((s) => { setSubs(s); setSel(s.filter((b) => b.principal).map((b) => b.bolsa)) })
      .catch((e) => setError((e as Error).message))
  }, [ex, cur?.built, cur?.built_at]) // eslint-disable-line react-hooks/exhaustive-deps

  const allSel = sel !== null && sel.length === subs.length
  const q = useMemo(() => ({ bolsas: allSel ? undefined : sel ?? undefined, freq, desde: desde || undefined, hasta: hasta || undefined,
    limpio: limpio ? 'true' : 'false' }), [sel, allSel, freq, desde, hasta, limpio])

  useEffect(() => {
    if (!cur?.built || sel === null) return
    if (!sel.length) { setRes(null); return }
    api.montoResumen(ex, q).then((r) => {
      setRes(r); setError(null)
      setLineSel((s) => (Object.keys(s).length ? s : Object.fromEntries(r.sectores.slice(0, 3).map((x, i) => [x, i]))))
    }).catch((e) => setError((e as Error).message))
  }, [ex, q, cur?.built, cur?.built_at]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!drill) { setTop(null); return }
    api.montoTop(ex, drill.periodo, drill.sector, q.bolsas, q.limpio).then(setTop).catch((e) => setError((e as Error).message))
  }, [drill, ex, q.bolsas, q.limpio])

  const build = () => api.montoBuild(ex).then((r) => setJobId(r.job_id)).catch((e) => setError((e as Error).message))

  const toggleLine = (s: string) => setLineSel((cur) => {
    if (s in cur) { const { [s]: _, ...rest } = cur; return rest }
    const used = new Set(Object.values(cur))
    const free = PALETTE.findIndex((_, i) => !used.has(i))
    return free < 0 ? cur : { ...cur, [s]: free }
  })

  // escala del mapa de calor
  const maxShare = res ? Math.max(1e-9, ...res.sectores.flatMap((s) => res.share[s])) : 1
  const maxDev = res ? Math.max(1e-9, ...res.sectores.flatMap((s) => res.share[s].map((v) => Math.abs(v - res.share_prom[s])))) : 1
  const cellColor = (s: string, i: number) => {
    if (!res) return DIV_MID
    const v = res.share[s][i]
    if (modo === 'share') return mix(SEQ[0], SEQ[1], Math.sqrt(v / maxShare))
    const d = v - res.share_prom[s]
    return d >= 0 ? mix(DIV_MID, DIV_POS, d / maxDev) : mix(DIV_MID, DIV_NEG, -d / maxDev)
  }

  const lineSeries = useMemo(() => {
    if (!res) return {}
    return Object.fromEntries(Object.keys(lineSel).filter((s) => s in res.share).map((s) => [s, res.share[s]]))
  }, [res, lineSel])

  const nP = res?.periodos.length ?? 0
  const showNums = nP > 0 && nP <= 16
  const cw = showNums ? 44 : Math.max(3, Math.min(30, Math.floor(600 / Math.max(1, nP))) - 2)
  const cur$ = cur?.currency ?? null
  const pctBar = job && job.progress_total > 0 ? (100 * job.progress_current) / job.progress_total : 0

  return (
    <div>
      <h2>Análisis — monto transado por sector</h2>
      <p className="muted">
        Monto de cada acción y día = precio promedio <code>(open + high + low + close) / 4</code> × acciones transadas,
        sumado por mes. Cada bolsa por separado, en su moneda. Solo acciones (Common Stock) con precios de EODHD,
        incluidas las deslistadas que estén descargadas. EODHD entrega el volumen <b>ajustado por splits</b> y el precio
        sin ajustar: el cálculo deshace el ajuste del volumen (si no, AAPL antes de su split 4:1 de 2020 saldría ×4).
        Sector GICS de los fundamentales de EODHD. La <b>participación</b> es el monto del sector dividido por el del
        mercado en el mismo período, así que no depende de cuánto creció el mercado; el <b>desvío</b> la compara con el
        promedio del sector en el rango elegido.
      </p>
      {error && <p className="error-text">{error}</p>}

      <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label>Bolsa{' '}
          <select value={ex} onChange={(e) => setEx(e.target.value)}>
            {exs.map((e) => <option key={e.code} value={e.code}>{e.code} — {e.name} ({e.n_codes} acciones)</option>)}
          </select>
        </label>
        {cur && (cur.built
          ? <span className="muted">calculado {fmtTs(cur.built_at)}{cur.stale && <span className="error-text"> · hay precios más nuevos: recalcular</span>}</span>
          : <span className="error-text">sin calcular</span>)}
        <button disabled={running || !cur} onClick={build}>{cur?.built ? 'Recalcular' : 'Calcular'} {ex}</button>
        {ex === 'US' && <span className="muted">(US: unos 3 minutos)</span>}
      </div>

      {job && (running || job.status === 'failed') && (
        <div className="job-inline" style={{ marginBottom: '1rem' }}>
          <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center', flexWrap: 'wrap' }}>
            {running && <span className="spinner" />}
            <strong>Cálculo {String(job.params?.exchange_code ?? '')}</strong>
            <StatusBadge status={job.status} />
            {job.progress_total > 0 && <span className="muted">{job.progress_current} / {job.progress_total} acciones ({pctBar.toFixed(0)} %)</span>}
            {running && <button onClick={() => api.montoCancel(job.id).catch((e) => setError((e as Error).message))}>Detener</button>}
          </div>
          {job.log && <pre className="log">{job.log.trimEnd().split('\n').slice(-5).join('\n')}</pre>}
        </div>
      )}

      {subs.length > 1 && (
        <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem', fontSize: '0.9rem' }}>
          <span>Mercados:</span>
          {subs.map((b) => (
            <label key={b.bolsa} title={`${b.n_codes} acciones`}>
              <input type="checkbox" checked={sel?.includes(b.bolsa) ?? false}
                onChange={() => setSel((s) => (s?.includes(b.bolsa) ? s.filter((x) => x !== b.bolsa) : [...(s ?? []), b.bolsa]))} />
              {' '}{b.bolsa} <span className="muted">{nf(b.share * 100, 1)}%</span>
            </label>
          ))}
          <button onClick={() => setSel(subs.filter((b) => b.principal).map((b) => b.bolsa))}>Principales</button>
          <button onClick={() => setSel(subs.map((b) => b.bolsa))}>Todos</button>
        </div>
      )}

      {cur?.built && (
        <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '1rem' }}>
          <label><input type="radio" checked={freq === 'anual'} onChange={() => { setFreq('anual'); setDrill(null) }} /> Anual</label>
          <label><input type="radio" checked={freq === 'mensual'} onChange={() => { setFreq('mensual'); setDrill(null) }} /> Mensual</label>
          <label>Desde <input type="month" value={desde} onChange={(e) => setDesde(e.target.value)} /></label>
          <label>Hasta <input type="month" value={hasta} onChange={(e) => setHasta(e.target.value)} /></label>
          {(desde || hasta) && <button onClick={() => { setDesde(''); setHasta('') }}>Todo el período</button>}
          <label title="Día atípico: más de 100 veces el monto normal de esa acción (media de los 20 días antes y 20 después). Suele ser un dato malo de EODHD, pero también puede ser una operación real (OPA, salida a bolsa).">
            <input type="checkbox" checked={limpio} onChange={(e) => setLimpio(e.target.checked)} /> Sin días atípicos
          </label>
          {res && <span className="muted">{res.n_codes} acciones con transacciones en el rango</span>}
        </div>
      )}

      {res && nP > 0 && (
        <>
          <h3>Monto transado del mercado ({freq === 'anual' ? 'por año' : 'por mes'})</h3>
          <TotalBars res={res} cur={cur$} onPick={(p) => setDrill({ periodo: p, sector: null })} />

          <h3>Participación de cada sector en el monto total</h3>
          <div style={{ display: 'flex', gap: '1rem', alignItems: 'center', marginBottom: '0.4rem', flexWrap: 'wrap' }}>
            <label><input type="radio" checked={modo === 'desvio'} onChange={() => setModo('desvio')} /> Desvío vs su promedio (pp)</label>
            <label><input type="radio" checked={modo === 'share'} onChange={() => setModo('share')} /> Participación (%)</label>
            <span className="muted" style={{ fontSize: '0.85rem' }}>
              {modo === 'desvio'
                ? <>naranja = el sector pesó <b>más</b> que su promedio del rango; azul = menos. Clic en una celda: acciones que lo explican.</>
                : <>más oscuro = mayor participación. Clic en una celda: acciones que la explican.</>}
            </span>
          </div>
          <div style={{ overflowX: 'auto', position: 'relative' }}>
            <table style={{ borderCollapse: 'separate', borderSpacing: 2, fontSize: '0.78rem', tableLayout: 'fixed',
              width: 230 + 60 + nP * (cw + 2) }}>
              <colgroup>
                <col style={{ width: 230 }} /><col style={{ width: 60 }} />
                {res.periodos.map((p) => <col key={p} style={{ width: cw }} />)}
              </colgroup>
              <thead>
                <tr>
                  <th style={{ textAlign: 'left' }}>Sector</th>
                  <th className="num">Prom.</th>
                  {res.periodos.map((p, i) => (
                    <th key={p} style={{ fontWeight: 400, padding: 0, overflow: 'visible', whiteSpace: 'nowrap', textAlign: 'left' }}>
                      {showNums || (freq === 'anual' ? i % 5 === 0 : p.endsWith('-01') && Number(p.slice(0, 4)) % 5 === 0)
                        ? (freq === 'anual' ? p : p.slice(0, 4)) : ''}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {res.sectores.map((s) => (
                  <tr key={s}>
                    <td className="nowrap" style={{ paddingRight: 8 }}>{s}</td>
                    <td className="num nowrap" style={{ paddingRight: 8 }}>{nf(res.share_prom[s], 1)}%</td>
                    {res.periodos.map((p, i) => {
                      const bg = cellColor(s, i)
                      const v = res.share[s][i], d = v - res.share_prom[s]
                      const on = drill?.periodo === p && drill.sector === s
                      return (
                        <td key={p} onClick={() => setDrill({ periodo: p, sector: s })}
                          onMouseEnter={() => setHover({ s, i })} onMouseLeave={() => setHover(null)}
                          style={{ background: bg, color: ink(bg), textAlign: 'center', cursor: 'pointer', height: 20, padding: 0, overflow: 'hidden',
                            outline: on ? '2px solid #191919' : hover?.s === s && hover.i === i ? '1px solid #191919' : undefined }}>
                          {showNums ? (modo === 'share' ? nf(v, 1) : `${d > 0 ? '+' : ''}${nf(d, 1)}`) : ''}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            {hover && (
              <div className="muted" style={{ fontSize: '0.82rem', marginTop: 4 }}>
                <b>{hover.s}</b> · {res.periodos[hover.i]}: {nf(res.share[hover.s][hover.i], 2)}% del monto
                ({pp(res.share[hover.s][hover.i] - res.share_prom[hover.s])} vs su promedio de {nf(res.share_prom[hover.s], 1)}%) ·{' '}
                {money(res.monto[hover.s][hover.i], cur$)} · {res.n[hover.s][hover.i]} acciones
              </div>
            )}
          </div>

          {drill && top && (
            <div className="job-inline" style={{ margin: '1rem 0' }}>
              <div style={{ display: 'flex', gap: '1rem', alignItems: 'center', flexWrap: 'wrap' }}>
                <strong>{drill.sector ?? 'Todo el mercado'} · {drill.periodo}</strong>
                <span className="muted">
                  {money(top.total_sector, cur$)}{drill.sector && <> = {nf(top.total ? top.total_sector / top.total * 100 : 0, 1)}% del mercado</>}
                  {' '}· {top.n_codes} acciones
                </span>
                <button onClick={() => setDrill(null)}>Cerrar</button>
              </div>
              <table style={{ marginTop: 6 }}>
                <thead>
                  <tr><th>#</th><th>Código</th><th>Nombre</th>{!drill.sector && <th>Sector</th>}{subs.length > 1 && <th>Mercado</th>}
                    <th className="num">Monto</th><th className="num">% del {drill.sector ? 'sector' : 'mercado'}</th>
                    {drill.sector && <th className="num">% del mercado</th>}<th className="num">Días</th>
                    <th className="num" title="Día con más monto: si es casi todo el período, revisar el dato">Mayor día</th>
                    <th className="num" title="Días con más de 100 veces el monto normal de la acción">Días atípicos</th></tr>
                </thead>
                <tbody>
                  {top.rows.map((r, i) => (
                    <tr key={r.code}>
                      <td>{i + 1}</td><td className="nowrap"><code>{r.code}</code></td><td>{r.nombre}</td>
                      {!drill.sector && <td className="nowrap">{r.sector}</td>}{subs.length > 1 && <td>{r.bolsa}</td>}
                      <td className="num nowrap">{money(r.monto, cur$)}</td>
                      <td className="num">{r.share_sector !== null ? `${nf(r.share_sector, 1)}%` : '—'}</td>
                      {drill.sector && <td className="num">{r.share_total !== null ? `${nf(r.share_total, 2)}%` : '—'}</td>}
                      <td className="num">{r.dias}</td>
                      <td className="num nowrap" style={r.max_dia > 0.5 * r.monto_total && r.dias > 5 ? { color: '#c92a2a' } : undefined}>
                        {nf(Math.min(100, r.max_dia / r.monto_total * 100), 0)}%</td>
                      <td className="num" title={r.n_atipicos ? `con ellos: ${money(r.monto_total, cur$)}` : undefined}>
                        {r.n_atipicos ? <span style={{ color: '#c92a2a' }}>{r.n_atipicos}{limpio ? ' (fuera)' : ''}</span> : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="muted" style={{ fontSize: '0.8rem', marginBottom: 0 }}>
                «Mayor día» = qué parte del monto (con todos los días) se hizo en un solo día; en rojo si es más de la
                mitad. «Días atípicos» = días con más de 100 veces lo normal de la acción{limpio ? ', que no se suman (casilla «Sin días atípicos»)' : ''}:
                pueden ser un dato malo de EODHD o una operación real (OPA, salida a bolsa).
              </p>
            </div>
          )}

          <h3>Participación en el tiempo (sectores marcados, hasta 7)</h3>
          <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', fontSize: '0.85rem', marginBottom: '0.4rem' }}>
            {res.sectores.map((s) => (
              <label key={s}>
                <input type="checkbox" checked={s in lineSel} onChange={() => toggleLine(s)}
                  disabled={!(s in lineSel) && Object.keys(lineSel).length >= PALETTE.length} />{' '}
                {s in lineSel && <span style={{ display: 'inline-block', width: 12, borderTop: `3px solid ${PALETTE[lineSel[s]]}`, verticalAlign: 'middle', marginRight: 3 }} />}
                {s}
              </label>
            ))}
          </div>
          {Object.keys(lineSeries).length > 0 && (
            <AfpLinesChart meses={res.periodos} series={lineSeries} decimals={1}
              colorOf={(k) => PALETTE[lineSel[k]] ?? '#9c9c9c'} nameOf={(k) => k}
              onPick={(p) => setDrill({ periodo: p, sector: null })} />
          )}

          <h3>Exportar CSV</h3>
          <p>
            <a href={montoExportUrl(ex, { ...q, tabla: 'sector' })}>por sector y {freq === 'anual' ? 'año' : 'mes'}</a>
            {' · '}<a href={montoExportUrl(ex, { ...q, tabla: 'accion' })}>por acción y mes</a>
            <span className="muted"> (con los filtros de arriba)</span>
          </p>
        </>
      )}
      {cur?.built && sel !== null && sel.length === 0 && <p className="muted">Marque al menos un mercado.</p>}
    </div>
  )
}

/** Barras del monto total por período (en la moneda de la bolsa), con tooltip; clic = ver las acciones. */
function TotalBars({ res, cur, onPick }: { res: MontoResumen; cur: string | null; onPick: (p: string) => void }) {
  const [hi, setHi] = useState<number | null>(null)
  const [diario, setDiario] = useState(false)
  const vals = diario ? res.diario.map((v) => v ?? 0) : res.total
  const W = 1100, H = 200, L = 70, R = 10, T = 10, B = 24
  const max = Math.max(1e-9, ...vals)
  const n = vals.length
  const bw = (W - L - R) / n
  const y = (v: number) => T + (1 - v / max) * (H - T - B)
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * max)
  const short = (v: number) => (v >= 1e12 ? `${nf(v / 1e12, 1)} bill.` : v >= 1e9 ? `${nf(v / 1e9, 0)} mil MM` : `${nf(v / 1e6, 0)} MM`)
  const every = n > 60 ? 60 : n > 30 ? 5 : n > 15 ? 2 : 1
  return (
    <div style={{ maxWidth: W, position: 'relative' }}>
      <div style={{ fontSize: '0.85rem', marginBottom: 4 }}>
        <label><input type="radio" checked={!diario} onChange={() => setDiario(false)} /> Total del período</label>{' '}
        <label><input type="radio" checked={diario} onChange={() => setDiario(true)} /> Promedio diario</label>
        <span className="muted"> · en {cur ?? 'moneda local'}, nominal (sin ajustar por inflación)</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }} onMouseLeave={() => setHi(null)}>
        {ticks.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="currentColor" strokeOpacity={v === 0 ? 0.45 : 0.12} />
            <text x={L - 6} y={y(v)} textAnchor="end" dominantBaseline="middle" fontSize={11} fill="currentColor" opacity={0.6}>{short(v)}</text>
          </g>
        ))}
        {vals.map((v, i) => (
          <g key={res.periodos[i]} onMouseEnter={() => setHi(i)} onClick={() => onPick(res.periodos[i])} style={{ cursor: 'pointer' }}>
            <rect x={L + i * bw} y={T} width={bw} height={H - T - B} fill="transparent" />
            <rect x={L + i * bw + Math.min(1, bw * 0.1)} y={y(v)} width={Math.max(1, bw - Math.min(2, bw * 0.2))} height={Math.max(0, y(0) - y(v))}
              rx={bw > 8 ? 2 : 0} fill="#257de0" opacity={hi === null || hi === i ? 1 : 0.55} />
          </g>
        ))}
        {res.periodos.map((p, i) => {
          const show = res.periodos[0].length === 4 ? i % every === 0 : p.endsWith('-01') && Number(p.slice(0, 4)) % (n > 240 ? 5 : n > 120 ? 2 : 1) === 0
          return show ? <text key={p} x={L + i * bw + bw / 2} y={H - 8} textAnchor="middle" fontSize={11} fill="currentColor" opacity={0.6}>{p.slice(0, 4)}</text> : null
        })}
      </svg>
      {hi !== null && (
        <div style={{ position: 'absolute', top: 24, left: `${((L + hi * bw) / W) * 100}%`, transform: hi > n / 2 ? 'translateX(-105%)' : 'translateX(10%)',
          background: 'var(--surface, #fff)', border: '1px solid #ccc', borderRadius: 4, padding: '4px 8px', fontSize: '0.78rem', pointerEvents: 'none', whiteSpace: 'nowrap' }}>
          <strong>{res.periodos[hi]}</strong><br />
          Total: {money(res.total[hi], cur)}<br />
          Promedio diario: {res.diario[hi] !== null ? money(res.diario[hi] as number, cur) : '—'} ({res.dias[hi]} días)<br />
          <span className="muted">clic: acciones con más monto</span>
        </div>
      )}
    </div>
  )
}
