import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, mercadoExportUrl, type Job, type MercadoRow } from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'
import { AfpLinesChart } from '../components/AfpLinesChart'

// Paleta categórica en orden fijo (la misma de las AFP). Cada serie toma el primer color libre al marcarla y lo
// conserva mientras siga marcada: desmarcar otra no repinta las demás.
const PALETTE = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2']
const MAX_CHART = PALETTE.length
const LS_EXTRA = 'mdhub.mercado.extra'
const LS_SEL = 'mdhub.mercado.sel'

const pad = (n: number) => String(n).padStart(2, '0')
const fmtTs = (s: string | null | undefined) => {
  if (!s) return '—'
  const d = new Date(s)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}
const fmtNum = (v: number | null) => {
  if (v === null) return '—'
  const a = Math.abs(v)
  const dec = a >= 1000 ? 2 : a >= 10 ? 3 : a >= 0.1 ? 4 : 6
  return v.toLocaleString('es-CL', { minimumFractionDigits: dec, maximumFractionDigits: dec })
}
const Var = ({ v }: { v: number | null }) =>
  v === null ? <span className="muted">—</span>
    : <span>{v > 0 ? '▲' : v < 0 ? '▼' : ''} {v.toLocaleString('es-CL', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%</span>
const load = <T,>(k: string, d: T): T => { try { return JSON.parse(localStorage.getItem(k) ?? '') as T } catch { return d } }
const yearsAgo = (n: number) => { const d = new Date(); return `${d.getFullYear() - n}-${pad(d.getMonth() + 1)}-01` }

export function EodhdMercadoPage() {
  const [extra, setExtra] = useState<string[]>(() => load(LS_EXTRA, []))
  const [rows, setRows] = useState<MercadoRow[]>([])
  const [lists, setLists] = useState<Record<string, boolean>>({})
  const [sel, setSel] = useState<Record<string, number>>(() => load(LS_SEL, { 'FOREX:USDCLP': 0, 'INDX:DXY': 1 }))
  const [newKey, setNewKey] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const [desde, setDesde] = useState(yearsAgo(5))
  const [modo, setModo] = useState<'var' | 'nivel'>('var')
  const [chart, setChart] = useState<{ meses: string[]; series: Record<string, (number | null)[]> } | null>(null)

  const refresh = useCallback((quiet = false) => {
    api.mercado(extra, quiet).then((r) => { setRows(r.rows); setLists(r.lists); setError(null) })
      .catch((e) => setError((e as Error).message))
  }, [extra])
  useEffect(() => refresh(), [refresh])
  useEffect(() => { localStorage.setItem(LS_EXTRA, JSON.stringify(extra)) }, [extra])
  useEffect(() => { localStorage.setItem(LS_SEL, JSON.stringify(sel)) }, [sel])

  // si quedó una descarga de precios andando (de esta pestaña o de otra), se muestra
  useEffect(() => {
    api.eodhdCurrentJob('eod').then((r) => r.job_id && setJobId(r.job_id)).catch(() => {})
  }, [])
  const running = job?.status === 'pending' || job?.status === 'running'
  useEffect(() => {
    if (!jobId) return
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    const poll = () =>
      api.getJob(jobId)
        .then((j) => {
          if (stop) return
          setJob(j)
          if (j.status === 'pending' || j.status === 'running') timer = setTimeout(poll, 2000)
          else refresh(true)
        })
        .catch(() => { if (!stop) timer = setTimeout(poll, 4000) })
    poll()
    return () => { stop = true; clearTimeout(timer) }
  }, [jobId, refresh])

  const selKeys = useMemo(() => rows.map((r) => r.key).filter((k) => k in sel), [rows, sel])
  const names = useMemo(() => Object.fromEntries(rows.map((r) => [r.key, r.key.split(':')[1]])), [rows])

  useEffect(() => {
    if (!selKeys.length) { setChart(null); return }
    api.mercadoSerie(selKeys, desde || undefined).then(setChart).catch((e) => setError((e as Error).message))
  }, [selKeys.join(','), desde, job?.status]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (k: string) => setSel((s) => {
    if (k in s) { const { [k]: _, ...rest } = s; return rest }
    const used = new Set(Object.values(s))
    const free = PALETTE.findIndex((_, i) => !used.has(i))
    if (free < 0) { setMsg(`El gráfico admite hasta ${MAX_CHART} series a la vez.`); return s }
    return { ...s, [k]: free }
  })

  const download = (keys: string[]) => {
    setMsg(null); setError(null)
    api.mercadoDownload(keys)
      .then((r) => { setJobId(r.job_id); setMsg(`Descarga iniciada: ${r.n_tickers} tickers (1 llamada EODHD cada uno).`) })
      .catch((e) => setError((e as Error).message))
  }

  const addExtra = () => {
    const k = newKey.trim().toUpperCase()
    if (!/^(FOREX|INDX):[A-Z0-9._-]+$/.test(k)) { setError('Formato: FOREX:CÓDIGO o INDX:CÓDIGO (ej. FOREX:CHFCLP, INDX:GSPC)'); return }
    if (rows.some((r) => r.key === k)) { setError(`${k} ya está en la tabla`); return }
    setExtra((e) => [...e, k]); setNewKey(''); setError(null)
  }

  const chartSeries = useMemo(() => {
    if (!chart) return null
    if (modo === 'nivel') return chart.series
    // variación acumulada desde el primer mes con dato de cada serie
    return Object.fromEntries(Object.entries(chart.series).map(([k, vs]) => {
      const base = vs.find((v) => v !== null) ?? null
      return [k, vs.map((v) => (v === null || base === null ? null : (v / base - 1) * 100))]
    }))
  }, [chart, modo])

  const groups = [...new Set(rows.map((r) => r.group))]
  const pct = job && job.progress_total > 0 ? (100 * job.progress_current) / job.progress_total : 0
  const logTail = job?.log ? job.log.trimEnd().split('\n').slice(-8).join('\n') : ''
  const missingLists = Object.entries(lists).filter(([, ok]) => !ok).map(([c]) => c)

  return (
    <div>
      <h2>EODHD — monedas e índices</h2>
      <p className="muted">
        Pares de monedas (bolsa virtual <code>FOREX</code>) e índices (<code>INDX</code>) de EODHD. Los precios se guardan en{' '}
        <code>eodhd.eod_price</code> como cualquier ticker; cada serie cuesta <b>1 llamada</b> y trae la historia completa.
        BRL/CLP y MXN/CLP no existen en EODHD: se <b>calculan</b> cruzando con el dólar en los días comunes. El IPSA es el índice
        de precio (sin dividendos); desde sept. 2026 EODHD sigue la serie bajo el mismo código.
      </p>
      {missingLists.length > 0 && (
        <p className="error-text">Falta bajar la lista de símbolos de {missingLists.join(', ')} (EODHD › Listas) para poder descargar.</p>
      )}
      {error && <p className="error-text">{error}</p>}
      {msg && <p>{msg}</p>}

      <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.75rem' }}>
        <button disabled={running || !rows.length} onClick={() => download(rows.map((r) => r.key))}>
          Actualizar todas ({rows.length})
        </button>
        <button disabled={running || !selKeys.length} onClick={() => download(selKeys)}>
          Actualizar marcadas ({selKeys.length})
        </button>
        <span style={{ marginLeft: '1rem' }}>Agregar serie</span>
        <input value={newKey} placeholder="FOREX:CHFCLP" onChange={(e) => setNewKey(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && addExtra()} style={{ width: '10rem' }} />
        <button onClick={addExtra}>Agregar</button>
        <span className="muted">(el código, tal como aparece en EODHD › Listas)</span>
      </div>

      {job && (
        <div className="job-inline" style={{ marginBottom: '1rem' }}>
          <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center', flexWrap: 'wrap' }}>
            {running && <span className="spinner" title="Descarga en curso" />}
            <strong>Descarga de precios</strong>
            <StatusBadge status={job.status} />
            {job.progress_total > 0 && <span className="muted">{job.progress_current} / {job.progress_total} ({pct.toFixed(0)} %)</span>}
            <span className="muted">inicio {fmtTs(job.started_at ?? job.created_at)}{job.finished_at ? ` · fin ${fmtTs(job.finished_at)}` : ''}</span>
            {running && <button onClick={() => api.eodhdCancel('eod', job.id).catch((e) => setError((e as Error).message))}>Detener</button>}
          </div>
          {logTail && <pre className="log">{logTail}</pre>}
        </div>
      )}

      <table>
        <thead>
          <tr>
            <th title="Mostrar en el gráfico">Gráfico</th><th>Código</th><th>Serie</th>
            <th className="num">Último</th><th>Fecha</th>
            <th className="num">1 día</th><th className="num">1 mes</th><th className="num">Año</th><th className="num">12 meses</th>
            <th>Desde</th><th>Descargada</th><th />
          </tr>
        </thead>
        <tbody>
          {groups.map((g) => [
            <tr key={g}><td colSpan={12}><strong>{g}</strong></td></tr>,
            ...rows.filter((r) => r.group === g).map((r) => (
              <tr key={r.key}>
                <td>
                  <input type="checkbox" checked={r.key in sel} onChange={() => toggle(r.key)} />
                  {r.key in sel && <span style={{ display: 'inline-block', width: 14, borderTop: `3px solid ${PALETTE[sel[r.key]]}`, marginLeft: 4, verticalAlign: 'middle' }} />}
                </td>
                <td className="nowrap"><code>{r.key}</code></td>
                <td style={{ minWidth: '18rem' }}>{r.name}{r.delisted && <span className="muted"> (deslistada)</span>}
                  {!r.in_list && <span className="error-text"> · no está en la lista de EODHD</span>}
                  {r.error && <span className="error-text"> · {r.error}</span>}</td>
                <td className="num">{fmtNum(r.last)}</td>
                <td className="nowrap">{r.last_date ?? '—'}</td>
                <td className="num nowrap"><Var v={r.var_1d} /></td>
                <td className="num nowrap"><Var v={r.var_1m} /></td>
                <td className="num nowrap"><Var v={r.var_ytd} /></td>
                <td className="num nowrap"><Var v={r.var_12m} /></td>
                <td className="nowrap">{r.first_date ?? '—'}</td>
                <td className="nowrap">{r.ok_at ? fmtTs(r.ok_at) : <span className="muted">nunca</span>}</td>
                <td className="nowrap">
                  <button disabled={running || !r.in_list} onClick={() => download([r.key])}>Bajar</button>
                  {extra.includes(r.key) && (
                    <button title="Quitar de la tabla (los precios quedan guardados)"
                      onClick={() => { setExtra((e) => e.filter((k) => k !== r.key)); setSel((s) => { const { [r.key]: _, ...rest } = s; return rest }) }}>
                      Quitar</button>
                  )}
                </td>
              </tr>
            )),
          ])}
        </tbody>
      </table>

      <h3>Gráfico (cierre de fin de mes)</h3>
      <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.5rem' }}>
        <label><input type="radio" checked={modo === 'var'} onChange={() => setModo('var')} /> Variación acumulada (%)</label>
        <label><input type="radio" checked={modo === 'nivel'} onChange={() => setModo('nivel')} /> Nivel</label>
        <label>Desde <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} /></label>
        {[1, 5, 10, 20].map((n) => <button key={n} onClick={() => setDesde(yearsAgo(n))}>{n} años</button>)}
        <button onClick={() => setDesde('')}>Todo</button>
      </div>
      {modo === 'nivel' && selKeys.length > 1 && (
        <p className="muted">En nivel, series de escalas muy distintas (p. ej. USD/CLP y EUR/USD) no se leen bien juntas: use la variación acumulada.</p>
      )}
      {!selKeys.length && <p className="muted">Marque series en la columna «Gráfico».</p>}
      {chart && chartSeries && chart.meses.length > 0 && (
        <AfpLinesChart meses={chart.meses} series={chartSeries} decimals={modo === 'var' ? 1 : 2}
          suffix={modo === 'var' ? '%' : ''} colorOf={(k) => PALETTE[sel[k]] ?? '#9c9c9c'} nameOf={(k) => names[k] ?? k} />
      )}

      <h3>Exportar CSV</h3>
      <p>
        {selKeys.length ? (
          <>
            Series marcadas ({selKeys.join(', ')}), desde {desde || 'el inicio'}:{' '}
            <a href={mercadoExportUrl(selKeys, 'diaria', desde || undefined)}>diario</a>{' · '}
            <a href={mercadoExportUrl(selKeys, 'mensual', desde || undefined)}>fin de mes</a>
          </>
        ) : <span className="muted">Marque series para exportarlas.</span>}
        {' · '}<a href={mercadoExportUrl(rows.map((r) => r.key), 'diaria', desde || undefined)}>todas, diario</a>
      </p>
    </div>
  )
}
