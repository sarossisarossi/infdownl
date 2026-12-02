import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, type EodhdExchange, type EodhdFetch, type EodhdRefreshResult, type EodhdSymbol } from '../lib/api'

const PAGE = 500
const pad = (n: number) => String(n).padStart(2, '0')
const fmtTs = (s: string | null | undefined) => {
  if (!s) return '—'
  const d = new Date(s)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}
const resumen = (r: EodhdRefreshResult) =>
  `${r.n_total} recibidos${r.n_delisted != null ? ` (${r.n_delisted} deslistados)` : ''} · ${r.n_new} nuevos · ${r.n_updated} con cambios · ${r.n_removed} eliminados · ${r.n_reappeared} reaparecidos`

export function EodhdPage() {
  const [exchanges, setExchanges] = useState<EodhdExchange[] | null>(null)
  const [fetches, setFetches] = useState<EodhdFetch[]>([])
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  // filtros de bolsas
  const [exQ, setExQ] = useState('')
  const [exCountry, setExCountry] = useState('')
  const [exRemoved, setExRemoved] = useState(false)
  // bolsa elegida y sus tickers
  const [sel, setSel] = useState<string>('') // '' = todas las bolsas
  const [symQ, setSymQ] = useState('')
  const [symType, setSymType] = useState('')
  const [symRemoved, setSymRemoved] = useState(false)
  const [symStatus, setSymStatus] = useState<'' | 'active' | 'delisted' | 'unknown'>('')
  const [offset, setOffset] = useState(0)
  const [symbols, setSymbols] = useState<{ total: number; rows: EodhdSymbol[]; types: string[] } | null>(null)

  const loadExchanges = useCallback(() => {
    api.eodhdExchanges().then(setExchanges).catch((e) => setError((e as Error).message))
    api.eodhdFetches().then(setFetches).catch(() => {})
  }, [])
  useEffect(() => loadExchanges(), [loadExchanges])

  const loadSymbols = useCallback(() => {
    api
      .eodhdSymbols({ exchange: sel, q: symQ.trim(), type: symType, include_removed: symRemoved, status: symStatus, limit: PAGE, offset })
      .then(setSymbols)
      .catch((e) => setError((e as Error).message))
  }, [sel, symQ, symType, symRemoved, symStatus, offset])
  useEffect(() => {
    const t = setTimeout(loadSymbols, 250) // espera a que termine de escribir
    return () => clearTimeout(t)
  }, [loadSymbols])

  const countries = useMemo(
    () => [...new Set((exchanges ?? []).map((e) => e.country).filter(Boolean) as string[])].sort(),
    [exchanges],
  )
  const shown = useMemo(() => {
    const q = exQ.trim().toLowerCase()
    return (exchanges ?? []).filter(
      (e) =>
        (exRemoved || !e.removed_at) &&
        (!exCountry || e.country === exCountry) &&
        (!q || [e.code, e.name, e.operating_mic, e.country, e.currency].some((v) => v?.toLowerCase().includes(q))),
    )
  }, [exchanges, exQ, exCountry, exRemoved])

  const refreshExchanges = () => {
    setBusy('exchanges'); setError(null); setMsg(null)
    api.eodhdRefreshExchanges()
      .then((r) => { setMsg(`Bolsas actualizadas: ${resumen(r)}`); loadExchanges() })
      .catch((e) => setError((e as Error).message))
      .finally(() => setBusy(null))
  }
  const refreshSymbols = (code: string) => {
    setBusy(code); setError(null); setMsg(null)
    api.eodhdRefreshSymbols(code)
      .then((r) => { setMsg(`Tickers de ${code}: ${resumen(r)}`); loadExchanges(); choose(code) })
      .catch((e) => setError((e as Error).message))
      .finally(() => setBusy(null))
  }
  const choose = (code: string) => { setSel(code); setOffset(0); setSymType(''); setSymbols(null) }
  const withSymbols = (exchanges ?? []).filter((e) => e.n_symbols > 0)
  const selEx = exchanges?.find((e) => e.code === sel)

  return (
    <div>
      <h2>EODHD</h2>
      <p className="muted">
        Listas de EODHD guardadas en el esquema <code>eodhd</code>. Solo se descargan al apretar un botón (cada botón usa
        llamadas de la API). Nada se borra: lo que deja de venir queda con fecha de eliminación y, si vuelve, se reactiva.
      </p>
      {error && <p className="error-text">{error}</p>}
      {msg && <p>{msg}</p>}

      <h3>Bolsas ({shown.length}{exchanges && shown.length !== exchanges.length ? ` de ${exchanges.length}` : ''})</h3>
      <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
        <button onClick={refreshExchanges} disabled={busy !== null}>
          {busy === 'exchanges' ? 'Descargando…' : 'Actualizar bolsas desde EODHD'}
        </button>
        <input placeholder="Filtrar (código, nombre, MIC, país, moneda)" value={exQ} onChange={(e) => setExQ(e.target.value)} style={{ minWidth: '18rem' }} />
        <select value={exCountry} onChange={(e) => setExCountry(e.target.value)}>
          <option value="">Todos los países</option>
          {countries.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <label><input type="checkbox" checked={exRemoved} onChange={(e) => setExRemoved(e.target.checked)} /> incluir eliminadas</label>
      </div>
      {exchanges && exchanges.length === 0 && <p className="muted">Aún no hay bolsas guardadas: aprieta "Actualizar bolsas desde EODHD".</p>}
      {shown.length > 0 && (
        <div className="scroll-box" style={{ maxHeight: '22rem' }}>
          <table>
            <thead>
              <tr>
                <th>Código</th><th /><th>Nombre</th><th>MIC</th><th>País</th><th>Moneda</th>
                <th>Última descarga</th><th>Eliminada</th>
                <th style={{ textAlign: 'right' }}>Tickers</th><th>Tickers bajados</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((e) => (
                <tr key={e.code} title={`Vista por primera vez: ${fmtTs(e.first_seen_at)}`} style={{ background: e.code === sel ? 'var(--border)' : undefined, opacity: e.removed_at ? 0.55 : 1 }}>
                  <td><a href="#" onClick={(ev) => { ev.preventDefault(); choose(e.code) }}><b>{e.code}</b></a></td>
                  <td style={{ whiteSpace: 'nowrap' }}>
                    <button onClick={() => choose(e.code)} disabled={!e.n_symbols} title="Ver los tickers guardados">Ver</button>{' '}
                    <button onClick={() => refreshSymbols(e.code)} disabled={busy !== null} title="Descargar los tickers desde EODHD (1 llamada)">
                      {busy === e.code ? 'Descargando…' : 'Descargar'}
                    </button>
                  </td>
                  <td>{e.name}</td><td>{e.operating_mic}</td><td>{e.country}</td><td>{e.currency}</td>
                  <td className="nowrap">{fmtTs(e.last_seen_at)}</td>
                  <td className="nowrap">{fmtTs(e.removed_at)}</td>
                  <td style={{ textAlign: 'right' }} className="nowrap" title="tickers guardados (de ellos, deslistados)">
                    {e.n_symbols ? <>{e.n_symbols}{e.n_delisted ? <span className="muted"> ({e.n_delisted} desl.)</span> : null}</> : '—'}
                  </td><td className="nowrap">{fmtTs(e.symbols_fetched_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <>
          <h3>
            Tickers {sel ? `de ${sel}${selEx?.name ? ` — ${selEx.name}` : ''}` : 'de todas las bolsas descargadas'} ({symbols?.total ?? '…'})
          </h3>
          <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
            <select value={sel} onChange={(e) => choose(e.target.value)}>
              <option value="">Todas las bolsas ({withSymbols.reduce((a, e) => a + e.n_symbols, 0)})</option>
              {withSymbols.map((e) => <option key={e.code} value={e.code}>{e.code} — {e.name} ({e.n_symbols})</option>)}
            </select>
            {sel && (
              <button onClick={() => refreshSymbols(sel)} disabled={busy !== null}>
                {busy === sel ? 'Descargando…' : `Descargar tickers de ${sel}`}
              </button>
            )}
            <input placeholder="Filtrar (código, nombre, ISIN)" value={symQ} onChange={(e) => { setSymQ(e.target.value); setOffset(0) }} style={{ minWidth: '16rem' }} />
            <select value={symType} onChange={(e) => { setSymType(e.target.value); setOffset(0) }}>
              <option value="">Todos los tipos</option>
              {symbols?.types.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
            <select value={symStatus} onChange={(e) => { setSymStatus(e.target.value as typeof symStatus); setOffset(0) }}>
              <option value="">Vigentes y deslistados</option>
              <option value="active">Solo vigentes</option>
              <option value="delisted">Solo deslistados</option>
              <option value="unknown">Sin dato (bajados antes del flag)</option>
            </select>
            <label><input type="checkbox" checked={symRemoved} onChange={(e) => { setSymRemoved(e.target.checked); setOffset(0) }} /> incluir eliminados</label>
          </div>
          {symbols && symbols.total === 0 && !symQ && !symType && (
            <p className="muted">
              {sel ? `No hay tickers guardados de ${sel}: aprieta "Descargar tickers de ${sel}".`
                : 'Aún no hay tickers guardados: aprieta "Descargar tickers" en una bolsa.'}
            </p>
          )}
          {symbols && symbols.total === 0 && (symQ || symType) && <p className="muted">Ningún ticker coincide con el filtro.</p>}
          {symbols && symbols.rows.length > 0 && (
            <>
              <div className="scroll-box">
              <table>
                <thead>
                  <tr>
                    <th>Bolsa</th><th>Código</th><th>Estado</th><th>Nombre</th><th>Tipo</th><th>Exchange</th><th>Moneda</th><th>ISIN</th>
                    <th>Última descarga</th><th>Eliminado</th>
                  </tr>
                </thead>
                <tbody>
                  {symbols.rows.map((s) => (
                    <tr key={`${s.exchange_code}:${s.code}`} title={`País: ${s.country ?? '—'} · visto por primera vez: ${fmtTs(s.first_seen_at)}`} style={{ opacity: s.removed_at ? 0.55 : 1 }}>
                      <td>{s.exchange_code}</td><td className="nowrap"><b>{s.code}</b></td>
                      <td className="nowrap">{s.delisted === null ? <span className="muted">sin dato</span> : s.delisted ? <span className="error-text">deslistado</span> : 'vigente'}</td><td>{s.name}</td><td>{s.type}</td><td>{s.exchange}</td>
                      <td>{s.currency}</td><td>{s.isin}</td>
                      <td className="nowrap">{fmtTs(s.last_seen_at)}</td>
                      <td className="nowrap">{fmtTs(s.removed_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
              {symbols.total > PAGE && (
                <p>
                  <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>← Anterior</button>{' '}
                  {offset + 1}–{Math.min(offset + PAGE, symbols.total)} de {symbols.total}{' '}
                  <button disabled={offset + PAGE >= symbols.total} onClick={() => setOffset(offset + PAGE)}>Siguiente →</button>
                </p>
              )}
            </>
          )}
      </>

      <h3>Últimas descargas</h3>
      {fetches.length === 0 ? (
        <p className="muted">Sin descargas todavía.</p>
      ) : (
        <table>
          <thead>
            <tr><th>Fecha</th><th>Qué</th><th style={{ textAlign: 'right' }}>Recibidos</th><th style={{ textAlign: 'right' }}>Deslistados</th><th style={{ textAlign: 'right' }}>Nuevos</th>
              <th style={{ textAlign: 'right' }}>Con cambios</th><th style={{ textAlign: 'right' }}>Eliminados</th><th style={{ textAlign: 'right' }}>Reaparecidos</th></tr>
          </thead>
          <tbody>
            {fetches.slice(0, 15).map((f) => (
              <tr key={f.id}>
                <td className="nowrap">{fmtTs(f.fetched_at)}</td><td>{f.kind === 'exchanges' ? 'Bolsas' : `Tickers ${f.exchange_code}`}</td>
                <td style={{ textAlign: 'right' }}>{f.n_total}</td><td style={{ textAlign: 'right' }}>{f.n_delisted ?? '—'}</td><td style={{ textAlign: 'right' }}>{f.n_new}</td>
                <td style={{ textAlign: 'right' }}>{f.n_updated}</td><td style={{ textAlign: 'right' }}>{f.n_removed}</td>
                <td style={{ textAlign: 'right' }}>{f.n_reappeared}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
