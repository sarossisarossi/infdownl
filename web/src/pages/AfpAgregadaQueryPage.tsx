import { useEffect, useMemo, useState } from 'react'
import { api, type AfpCuadro, type AfpSerie, type AfpSerieQuery } from '../lib/api'

const MESES = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
const MEDIDA_LABEL: Record<string, string> = {
  monto_dolares: 'Millones de US$', monto_pesos: 'Millones de $', porcentaje: 'Porcentaje',
  porcentaje_sobre_emisor: '% sobre el emisor', porcentaje_sobre_extranjero: '% de la inversión extranjera',
  tasa_interes: 'Tasa de valoración (%)', plazo: 'Plazo promedio',
}
const right = { textAlign: 'right' as const }
const mesLargo = (ym: string) => `${MESES[Number(ym.slice(5, 7)) - 1]} ${ym.slice(0, 4)}`
const mesCorto = (ym: string) => `${MESES[Number(ym.slice(5, 7)) - 1]} ${ym.slice(2, 4)}`
const fmt = (v: number | undefined) => (v === undefined ? '' : v.toLocaleString('es-CL', { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
const isMonto = (m: string) => m.startsWith('monto')

/** Meses 'YYYY-MM' de lo a hi, ambos incluidos. */
function monthRange(lo: string, hi: string): string[] {
  const out: string[] = []
  let y = Number(lo.slice(0, 4)), m = Number(lo.slice(5, 7))
  while (`${y}-${String(m).padStart(2, '0')}` <= hi) {
    out.push(`${y}-${String(m).padStart(2, '0')}`)
    if (++m > 12) { m = 1; y++ }
  }
  return out
}

function toggle(list: string[], v: string): string[] {
  return list.includes(v) ? list.filter((x) => x !== v) : [...list, v]
}

function serieCsv(s: AfpSerie, oneMonth: boolean): string {
  const num = (v: number | undefined) => (v === undefined ? '' : String(v).replace('.', ','))
  const q = (t: string) => `"${t.replace(/"/g, '""')}"`
  const lines: string[] = []
  if (oneMonth) {
    const m = s.months[0]
    const byLabel = groupByLabel(s)
    lines.push(['Glosa', ...s.columnas].join(';'))
    for (const [et, cols] of byLabel) lines.push([q(et), ...s.columnas.map((c) => num(cols[c]?.[m]))].join(';'))
  } else {
    lines.push(['Glosa', 'Columna', ...s.months].join(';'))
    for (const r of s.rows) lines.push([q(r.etiqueta), r.columna, ...s.months.map((m) => num(r.values[m]))].join(';'))
  }
  return '﻿' + lines.join('\n')
}

/** etiqueta → columna → valores por mes, en el orden en que vienen las filas. */
function groupByLabel(s: AfpSerie): Map<string, Record<string, Record<string, number>>> {
  const out = new Map<string, Record<string, Record<string, number>>>()
  for (const r of s.rows) {
    if (!out.has(r.etiqueta)) out.set(r.etiqueta, {})
    out.get(r.etiqueta)![r.columna] = r.values
  }
  return out
}

/** AFP → Consultar agregada: un cuadro de la cartera agregada (spensiones.cl) por mes. */
export function AfpAgregadaQueryPage() {
  const [cuadros, setCuadros] = useState<AfpCuadro[] | null>(null)
  const [tema, setTema] = useState<number>(9)
  const [seccion, setSeccion] = useState('')
  const [medida, setMedida] = useState('')
  const [columnas, setColumnas] = useState<string[]>(['TOTAL'])
  const [desde, setDesde] = useState('')
  const [hasta, setHasta] = useState('')
  const [texto, setTexto] = useState('')
  const [res, setRes] = useState<AfpSerie | null>(null)
  const [applied, setApplied] = useState<AfpSerieQuery | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const info = cuadros?.find((c) => c.tema === tema) ?? null
  const months = useMemo(() => (info ? monthRange(info.desde, info.hasta) : []), [info])

  useEffect(() => {
    api.afpCuadros().then(setCuadros).catch((e) => setError((e as Error).message))
  }, [])

  // al cambiar de cuadro: valores por defecto válidos para ese cuadro
  useEffect(() => {
    if (!info) return
    setSeccion(info.secciones[0]?.value ?? '')
    setMedida(info.medidas[0] ?? '')
    setColumnas(info.columnas.includes('TOTAL') ? ['TOTAL'] : [])
    setDesde((d) => (d && d >= info.desde && d <= info.hasta ? d : months[Math.max(0, months.length - 12)]))
    setHasta((h) => (h && h >= info.desde && h <= info.hasta ? h : info.hasta))
    setRes(null)
  }, [info, months])

  const run = () => {
    if (!info) return
    const q: AfpSerieQuery = {
      tema, seccion, medida: medida || null, columnas, desde: desde || null, hasta: hasta || null,
      texto: texto.trim() || null,
    }
    setError(null)
    setLoading(true)
    api.afpSerie(q).then((r) => { setRes(r); setApplied(q) }).catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false))
  }

  const title = (q: AfpSerieQuery, s: AfpSerie) => {
    const sec = info?.secciones.find((x) => x.value === q.seccion)
    const per = !q.desde || q.desde === q.hasta ? mesLargo(q.hasta ?? s.months[s.months.length - 1]) : `${mesLargo(q.desde)} – ${mesLargo(q.hasta ?? '')}`
    return [
      `Cuadro ${s.tema}`,
      q.texto ? `“${q.texto}”` : null,
      info && info.secciones.length > 1 ? sec?.label : null,
      MEDIDA_LABEL[s.medida] ?? s.medida,
      q.columnas.length === 0 ? 'todas las columnas' : q.columnas.join(', '),
      per,
    ].filter(Boolean).join(' · ')
  }

  const oneMonth = res !== null && res.months.length === 1
  const download = () => {
    if (!res) return
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([serieCsv(res, oneMonth)], { type: 'text/csv;charset=utf-8' }))
    a.download = `cartera_agregada_cuadro${res.tema}.csv`
    a.click()
    URL.revokeObjectURL(a.href)
  }
  const btn = { marginRight: 4, marginBottom: 4 }

  return (
    <div className="afp">
      <h2>AFP · Consultar cartera agregada</h2>
      <p className="muted">
        Cuadros de la cartera agregada de los fondos de pensiones (Superintendencia de Pensiones, desde 2008/09), tal
        como se bajan en ConsolidaAfp. Un mes: el cuadro con sus columnas. Varios meses: una fila por glosa y columna,
        con los meses en las columnas.
      </p>
      {error && <p className="error-text">{error}</p>}
      {cuadros && info && (
        <>
          <p>
            <strong>Cuadro:</strong>{' '}
            <select value={tema} onChange={(e) => setTema(Number(e.target.value))} style={{ maxWidth: '60em' }}>
              {cuadros.map((c) => (
                <option key={c.tema} value={c.tema}>
                  {c.tema} · {c.titulo}{c.desde > '2008-09' ? ` (desde ${c.desde})` : ''}
                </option>
              ))}
            </select>
          </p>
          <p>
            {info.secciones.length > 1 && (
              <>
                <strong>Sección:</strong>{' '}
                <select value={seccion} onChange={(e) => setSeccion(e.target.value)}>
                  {info.secciones.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                </select>{' '}
              </>
            )}
            <strong>Medida:</strong>{' '}
            <select value={medida} onChange={(e) => setMedida(e.target.value)}>
              {info.medidas.map((m) => <option key={m} value={m}>{MEDIDA_LABEL[m] ?? m}</option>)}
            </select>
          </p>
          <div style={{ marginBottom: '0.5rem' }}>
            <strong>Columnas:</strong>{' '}
            <button className={columnas.length === 0 ? 'active' : ''} style={btn} onClick={() => setColumnas([])}>Todas</button>
            {info.columnas.map((c) => (
              <button key={c} className={columnas.includes(c) ? 'active' : ''} style={btn}
                onClick={() => setColumnas(toggle(columnas, c))}>{c}</button>
            ))}
            <span className="muted">ninguna marcada = todas · algunas medidas solo existen en TOTAL</span>
          </div>
          <p>
            <strong>Desde:</strong>{' '}
            <select value={desde} onChange={(e) => setDesde(e.target.value)}>
              {months.map((m) => <option key={m} value={m}>{mesLargo(m)}</option>)}
            </select>{' '}
            <strong>Hasta:</strong>{' '}
            <select value={hasta} onChange={(e) => setHasta(e.target.value)}>
              {months.map((m) => <option key={m} value={m}>{mesLargo(m)}</option>)}
            </select>{' '}
            <button onClick={() => setDesde(hasta)} title="Desde = Hasta">Solo un mes</button>{' '}
            <button onClick={() => { setDesde(info.desde); setHasta(info.hasta) }}>Todo</button>
          </p>
          <p>
            <strong>Glosa o nemotécnico contiene:</strong>{' '}
            <input value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="falabella"
              onKeyDown={(e) => e.key === 'Enter' && run()} />{' '}
            <button onClick={run} disabled={loading}>{loading ? 'Consultando…' : 'Consultar'}</button>{' '}
            <span className="muted">Actualizado hasta {info.hasta} · {info.meses} meses</span>
          </p>
        </>
      )}

      {res && applied && (
        <>
          <h2 style={{ marginTop: '1.5rem' }}>{title(applied, res)}</h2>
          <p className="muted">
            {res.titulo}{res.subtitulo ? ` · ${res.subtitulo}` : ''}
          </p>
          {res.rows.length === 0 && <p className="muted">No hay datos con estos filtros.</p>}
          {res.rows.length > 0 && (
            <p>
              <button onClick={download}>Descargar esta tabla (CSV)</button>{' '}
              {res.truncated && <span className="error-text">Se muestran {res.rows.length} de {res.n_rows} filas: acota con el texto o las columnas.</span>}
            </p>
          )}
          {res.rows.length > 0 && oneMonth && (
            <div className="scroll-box">
              <table>
                <thead>
                  <tr><th>Glosa</th>{res.columnas.map((c) => <th key={c} style={right}>{c}</th>)}</tr>
                </thead>
                <tbody>
                  {[...groupByLabel(res)].map(([et, cols]) => (
                    <tr key={et}>
                      <td>{et}</td>
                      {res.columnas.map((c) => <td key={c} style={right} className="nowrap">{fmt(cols[c]?.[res.months[0]])}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {res.rows.length > 0 && !oneMonth && (
            <div className="scroll-box">
              <table>
                <thead>
                  <tr>
                    <th>Glosa</th>
                    {res.columnas.length > 1 && <th>Columna</th>}
                    {res.months.map((m) => <th key={m} style={right} className="nowrap">{mesCorto(m)}</th>)}
                    {isMonto(res.medida) && <th style={right}>Variación</th>}
                  </tr>
                </thead>
                <tbody>
                  {res.rows.map((r) => {
                    const a = r.values[res.months[0]], b = r.values[res.months[res.months.length - 1]]
                    return (
                      <tr key={`${r.etiqueta}|${r.columna}`}>
                        <td>{r.etiqueta}</td>
                        {res.columnas.length > 1 && <td>{r.columna}</td>}
                        {res.months.map((m) => <td key={m} style={right} className="nowrap">{fmt(r.values[m])}</td>)}
                        {isMonto(res.medida) && (
                          <td style={right} className="nowrap">
                            {a && b !== undefined ? `${b >= a ? '+' : ''}${(((b - a) / Math.abs(a)) * 100).toFixed(1)}%` : '—'}
                          </td>
                        )}
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          {res.rows.length > 0 && !oneMonth && isMonto(res.medida) && (
            <p className="muted">Variación: del primer al último mes del período. Celda vacía = ese mes no aparece en el cuadro.</p>
          )}
        </>
      )}
    </div>
  )
}
