import { useEffect, useMemo, useState } from 'react'
import { api, type MonthlyReturn, type ReturnsSummary } from '../lib/api'
import { fmtNum } from '../lib/priceFormat'

type View = 'nemo' | 'anio' | 'mes' | 'extremos'

const MESES = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
const pct = (v: number | null | undefined, digits = 1) =>
  v === null || v === undefined ? '' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(digits)}%`
const right = { textAlign: 'right' as const }

// Fondo según el retorno: verde si sube, rojo si baja; satura en ±20 %.
function heat(v: number | null | undefined): React.CSSProperties {
  if (v === null || v === undefined) return right
  const a = Math.min(Math.abs(v) / 0.2, 1) * 0.45
  return { ...right, background: v >= 0 ? `rgba(34,160,90,${a})` : `rgba(210,60,60,${a})` }
}

const frozenTitle = (r: MonthlyReturn) =>
  `${r.fecha_ini} → ${r.fecha_fin}\nprecio ajustado ${fmtNum(r.precio_ini)} → ${fmtNum(r.precio_fin)}\n` +
  `${r.n_dias} días con precio, ${r.n_cambios} con cambio${r.origen && r.origen !== r.nemo ? `\nprecio de ${r.origen}` : ''}`

export function ReturnsPage({ onOpen }: { onOpen: (nemo: string) => void }) {
  const [summary, setSummary] = useState<ReturnsSummary | null>(null)
  const [view, setView] = useState<View>('nemo')
  const [nemo, setNemo] = useState('')
  const [mes, setMes] = useState('')
  const [anio, setAnio] = useState(0)
  const [umbral, setUmbral] = useState(50)
  const [soloCambios, setSoloCambios] = useState(true)
  const [rows, setRows] = useState<MonthlyReturn[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)

  const loadSummary = () =>
    api.returnsSummary().then((s) => {
      setSummary(s)
      setNemo((n) => n || s.nemos[0] || '')
      setMes((m) => m || s.meses[0] || '')
      setAnio((y) => y || Number(s.meses[0]?.slice(0, 4)) || 0)
    }).catch((e) => setError((e as Error).message))
  useEffect(() => { loadSummary() }, [])

  useEffect(() => {
    setError(null)
    setRows(null)
    const p = view === 'nemo' ? (nemo ? api.returnsByNemo(nemo) : null)
      : view === 'anio' ? (anio ? api.returnsByYear(anio) : null)
      : view === 'mes' ? (mes ? api.returnsByMonth(mes) : null)
      : api.returnsExtremes(umbral / 100, soloCambios)
    p?.then(setRows).catch((e) => setError((e as Error).message))
  }, [view, nemo, anio, mes, umbral, soloCambios])

  const rebuild = () => {
    setMsg('recalculando… (unos 30 s; el detalle queda en Jobs)')
    api.returnsRebuild().then(() => setTimeout(() => { loadSummary(); setMsg(null) }, 40000))
      .catch((e) => { setError((e as Error).message); setMsg(null) })
  }

  return (
    <div>
      <h2>Retornos mensuales</h2>
      <p className="muted">
        Retorno total de cada acción SAFP: precio ajustado por acciones corporativas y con los dividendos reinvertidos (serie
        Price + CA), cierre a cierre de mes. Una serie por papel (los nombres antiguos quedan dentro del vigente) y solo meses
        cerrados. Se recalcula sola los días 1 a 5 de cada mes a las 07:30, después de la descarga SAFP.
      </p>
      {summary && (
        <p className="muted">
          {summary.nemos.length} acciones · {summary.filas.toLocaleString('es-CL')} meses
          {summary.meses.length > 0 && <> · {summary.meses[summary.meses.length - 1].slice(0, 7)} a {summary.meses[0].slice(0, 7)}</>}
          {summary.computed_at && <> · calculado {summary.computed_at.slice(0, 16).replace('T', ' ')}</>}
          {summary.next_run && <> · próximo {summary.next_run.slice(0, 16).replace('T', ' ')}</>}
          {' '}<button onClick={rebuild} disabled={msg !== null}>Recalcular ahora</button> {msg}
        </p>
      )}

      <nav className="tabs">
        <button className={view === 'nemo' ? 'active' : ''} onClick={() => setView('nemo')}>Por acción</button>
        <button className={view === 'anio' ? 'active' : ''} onClick={() => setView('anio')}>Por año</button>
        <button className={view === 'mes' ? 'active' : ''} onClick={() => setView('mes')}>Por mes</button>
        <button className={view === 'extremos' ? 'active' : ''} onClick={() => setView('extremos')}>Extremos</button>
      </nav>

      {view === 'nemo' && summary && (
        <p>
          Acción:{' '}
          <select value={nemo} onChange={(e) => setNemo(e.target.value)}>
            {summary.nemos.map((n) => <option key={n}>{n}</option>)}
          </select>{' '}
          <a href="#" onClick={(e) => { e.preventDefault(); onOpen(nemo) }}>ver en Price + CA</a>
        </p>
      )}
      {view === 'anio' && summary && (
        <p>
          Año:{' '}
          <select value={anio} onChange={(e) => setAnio(Number(e.target.value))}>
            {[...new Set(summary.meses.map((m) => Number(m.slice(0, 4))))].map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
        </p>
      )}
      {view === 'mes' && summary && (
        <p>
          Mes:{' '}
          <select value={mes} onChange={(e) => setMes(e.target.value)}>
            {summary.meses.map((m) => <option key={m} value={m}>{m.slice(0, 7)}</option>)}
          </select>
        </p>
      )}
      {view === 'extremos' && (
        <p>
          |retorno| ≥{' '}
          <input type="number" min={1} step={5} value={umbral} style={{ width: '5em' }}
            onChange={(e) => setUmbral(Math.max(1, Number(e.target.value) || 1))} /> %{' '}
          <label>
            <input type="checkbox" checked={soloCambios} onChange={(e) => setSoloCambios(e.target.checked)} />
            {' '}omitir meses con precio congelado
          </label>
        </p>
      )}

      {error && <p className="error-text">{error}</p>}
      {rows === null && !error && <p className="muted">Cargando…</p>}
      {rows && view === 'nemo' && <ByNemo rows={rows} />}
      {rows && view === 'anio' && <ByYear rows={rows} year={anio} onOpen={onOpen} />}
      {rows && (view === 'mes' || view === 'extremos') && <ListTable rows={rows} onOpen={onOpen} showMes={view === 'extremos'} />}
    </div>
  )
}

// Año × mes, con el retorno compuesto del año (solo meses con dato).
function ByNemo({ rows }: { rows: MonthlyReturn[] }) {
  const byYear = useMemo(() => {
    const m = new Map<number, (MonthlyReturn | undefined)[]>()
    for (const r of rows) {
      const y = Number(r.mes.slice(0, 4))
      if (!m.has(y)) m.set(y, Array(12).fill(undefined))
      m.get(y)![Number(r.mes.slice(5, 7)) - 1] = r
    }
    return [...m.entries()].sort((a, b) => b[0] - a[0])
  }, [rows])
  const total = rows.reduce((acc, r) => acc * (1 + r.retorno_total), 1) - 1
  return (
    <>
      <p className="muted">
        {rows.length} meses · retorno acumulado {pct(total)} · pasa el mouse por una celda para ver precios y días;
        celdas en cursiva = precio congelado todo el mes.
      </p>
      <table>
        <thead>
          <tr><th>Año</th>{MESES.map((m) => <th key={m} style={right}>{m}</th>)}<th style={right}>Año</th></tr>
        </thead>
        <tbody>
          {byYear.map(([y, months]) => {
            const yr = months.reduce((acc, r) => acc * (1 + (r?.retorno_total ?? 0)), 1) - 1
            return (
              <tr key={y}>
                <td>{y}</td>
                {months.map((r, i) => (
                  <td key={i} title={r ? frozenTitle(r) : ''}
                    style={{ ...heat(r?.retorno_total), fontStyle: r && r.n_cambios === 0 ? 'italic' : undefined }}>
                    {pct(r?.retorno_total)}
                  </td>
                ))}
                <td style={{ ...heat(yr), fontWeight: 600 }}>{pct(yr)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </>
  )
}

// Acción × mes del año elegido: siempre 12 meses (vacío si no hay dato) + retorno del año.
function ByYear({ rows, year, onOpen }: { rows: MonthlyReturn[]; year: number; onOpen: (n: string) => void }) {
  const byNemo = useMemo(() => {
    const m = new Map<string, (MonthlyReturn | undefined)[]>()
    for (const r of rows) {
      if (!m.has(r.nemo)) m.set(r.nemo, Array(12).fill(undefined))
      m.get(r.nemo)![Number(r.mes.slice(5, 7)) - 1] = r
    }
    return [...m.entries()]
  }, [rows])
  const [verQuietas, setVerQuietas] = useState(false)
  // sin variación en el año: ningún mes tuvo un día con cambio de precio (precio congelado todo el año)
  const quieta = (months: (MonthlyReturn | undefined)[]) => months.every((r) => !r || r.n_cambios === 0)
  const nQuietas = byNemo.filter(([, ms]) => quieta(ms)).length
  const visibles = verQuietas ? byNemo : byNemo.filter(([, ms]) => !quieta(ms))
  if (byNemo.length === 0) return <p className="muted">Sin datos para {year}.</p>
  return (
    <>
      <p className="muted">
        {visibles.length} acciones en {year}
        {nQuietas > 0 && <> ({nQuietas} sin variación en el año {verQuietas ? 'incluidas' : 'ocultas'}{' '}
          <label><input type="checkbox" checked={verQuietas} onChange={(e) => setVerQuietas(e.target.checked)} /> mostrarlas</label>)</>}
        {' '}· el retorno del año compone solo los meses con dato (* = año incompleto) · cursiva = precio congelado todo el mes.
      </p>
      <table>
        <thead>
          <tr><th>Acción</th>{MESES.map((m) => <th key={m} style={right}>{m}</th>)}<th style={right}>{year}</th></tr>
        </thead>
        <tbody>
          {visibles.map(([n, months]) => {
            const yr = months.reduce((acc, r) => acc * (1 + (r?.retorno_total ?? 0)), 1) - 1
            const incompleto = months.some((r) => !r)
            return (
              <tr key={n}>
                <td><a href="#" onClick={(e) => { e.preventDefault(); onOpen(n) }}>{n}</a></td>
                {months.map((r, i) => (
                  <td key={i} title={r ? frozenTitle(r) : ''}
                    style={{ ...heat(r?.retorno_total), fontStyle: r && r.n_cambios === 0 ? 'italic' : undefined }}>
                    {pct(r?.retorno_total)}
                  </td>
                ))}
                <td style={{ ...heat(yr), fontWeight: 600 }}>{pct(yr)}{incompleto ? '*' : ''}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </>
  )
}

function ListTable({ rows, onOpen, showMes }: { rows: MonthlyReturn[]; onOpen: (n: string) => void; showMes: boolean }) {
  if (rows.length === 0) return <p className="muted">Sin filas.</p>
  return (
    <>
      <p className="muted">{rows.length} filas{rows.length === 2000 ? ' (máximo; sube el umbral)' : ''}</p>
      <table>
        <thead>
          <tr>
            <th>Acción</th>{showMes && <th>Mes</th>}<th style={right}>Retorno</th><th>Desde</th><th>Hasta</th>
            <th style={right}>Precio aj. inicio</th><th style={right}>Precio aj. fin</th>
            <th style={right}>Días</th><th style={right}>Días con cambio</th><th>Origen</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.nemo}-${r.mes}`}>
              <td><a href="#" onClick={(e) => { e.preventDefault(); onOpen(r.nemo) }}>{r.nemo}</a></td>
              {showMes && <td>{r.mes.slice(0, 7)}</td>}
              <td style={heat(r.retorno_total)}>{pct(r.retorno_total)}</td>
              <td>{r.fecha_ini}</td>
              <td>{r.fecha_fin}</td>
              <td style={right}>{fmtNum(r.precio_ini)}</td>
              <td style={right}>{fmtNum(r.precio_fin)}</td>
              <td style={right}>{r.n_dias}</td>
              <td style={right}>{r.n_cambios}</td>
              <td>{r.origen && r.origen !== r.nemo ? r.origen : ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}
