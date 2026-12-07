import { useEffect, useState } from 'react'
import { afpExportUrl, api, type AfpFilters, type AfpPivot, type AfpPivotRows, type AfpPivotValue, type AfpQueryResult, type AfpValues } from '../lib/api'
import { fmtNum } from '../lib/priceFormat'

const EMPTY: AfpFilters = { afp: [], fondo: [], instrumento: [], fecha: '', texto: '' }
const DEFAULT_INSTR = 'ACC'
const MESES = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
// Códigos de AFP según el manual de la base (docchist.pdf, nota (a)).
const AFP_NAMES: Record<string, string> = {
  apo: 'Aporta', arm: 'Armoniza', bsa: 'Bansander', cap: 'Capital', cup: 'Cuprum', fom: 'Fomenta', fut: 'Futuro',
  hab: 'Habitat', mag: 'Magister', mod: 'Modelo', pli: 'PlanVital', prt: 'Protección', prv: 'Provida', qua: 'Qualitas',
  sta: 'Santa María', sum: 'Summa', uni: 'Unión', uno: 'Uno', val: 'Valora',
}
const right = { textAlign: 'right' as const }
const fmtInt = (n: number) => n.toLocaleString('es-CL')
const fmtMM = (n: number | null | undefined) =>
  n === null || n === undefined ? '—' : (n / 1e6).toLocaleString('es-CL', { maximumFractionDigits: 0 })

function toggle(list: string[], v: string): string[] {
  return list.includes(v) ? list.filter((x) => x !== v) : [...list, v]
}

/** Botones de selección múltiple: ninguno marcado = todos. */
function Chips({ label, all, value, onChange, names }: {
  label: string; all: string[]; value: string[]; onChange: (v: string[]) => void; names?: Record<string, string>
}) {
  const btn = { marginRight: 4, marginBottom: 4 }
  return (
    <div style={{ marginBottom: '0.5rem' }}>
      <strong>{label}:</strong>{' '}
      <button className={value.length === 0 ? 'active' : ''} style={btn} onClick={() => onChange([])}>Todos</button>
      {all.map((v) => (
        <button key={v} className={value.includes(v) ? 'active' : ''} style={btn} title={v}
          onClick={() => onChange(toggle(value, v))}>{names?.[v] ?? v}</button>
      ))}
      <span className="muted">{value.length === 0 ? 'todos' : `${value.length} elegido${value.length > 1 ? 's' : ''}`} · se pueden marcar varios</span>
    </div>
  )
}

const ROWS_LABEL: Record<AfpPivotRows, string> = { afp: 'AFP', fondo: 'Fondo', afp_fondo: 'AFP y fondo', nemo: 'Nemotécnico' }
const VALUE_LABEL: Record<AfpPivotValue, string> = {
  inversion: 'Inversión (millones de $)', unidades: 'Unidades', precio: 'Precio (promedio)',
}
const fmtCell = (v: number | null | undefined, kind: AfpPivotValue) =>
  v === null || v === undefined ? '' : kind === 'inversion' ? fmtMM(v)
    : kind === 'unidades' ? Math.round(v).toLocaleString('es-CL') : v.toLocaleString('es-CL', { maximumFractionDigits: 2 })
const pctChange = (a: number | null | undefined, b: number | null | undefined) =>
  a && b !== null && b !== undefined ? `${b >= a ? '+' : ''}${(((b - a) / a) * 100).toFixed(1)}%` : '—'
const mesCorto = (ym: string) => `${MESES[Number(ym.slice(5, 7)) - 1]} ${ym.slice(2, 4)}`

/** Año + mes (el mes «Todos» = el año completo). */
function YearMonth({ label, years, fechas, anio, mes, onChange }: {
  label: string; years: string[]; fechas: string[]; anio: string; mes: string; onChange: (anio: string, mes: string) => void
}) {
  const months = anio ? [...new Set(fechas.filter((d) => d.startsWith(anio)).map((d) => d.slice(5, 7)))] : []
  return (
    <>
      <strong>{label}:</strong>{' '}
      <select value={anio} onChange={(e) => {
        const y = e.target.value
        onChange(y, y && fechas.some((d) => d.startsWith(`${y}-${mes}`)) ? mes : '')
      }}>
        <option value="">—</option>
        {years.map((y) => <option key={y} value={y}>{y}</option>)}
      </select>{' '}
      <select value={mes} onChange={(e) => onChange(anio, e.target.value)} disabled={!anio}>
        <option value="">Todos</option>
        {months.map((m) => <option key={m} value={m}>{MESES[Number(m) - 1]}</option>)}
      </select>{' '}
    </>
  )
}

/** Período escrito para el título: '2025-07..2026-06' → 'Jul 2025 – Jun 2026'. */
function periodLabel(fecha: string): string {
  if (!fecha) return 'todas las fechas'
  const one = (t: string) => (t.length === 7 ? `${MESES[Number(t.slice(5, 7)) - 1]} ${t.slice(0, 4)}` : t)
  const [lo, hi] = fecha.split('..')
  return !hi || lo === hi ? one(lo) : `${one(lo)} – ${one(hi)}`
}

/** Título con lo consultado, p. ej. «“falabella” · ACC · todas las AFP · todos los fondos · Jul 2025 – Jun 2026». */
function queryTitle(q: AfpFilters): string {
  const list = (v: string[], all: string, name?: (x: string) => string) =>
    v.length === 0 ? all : v.map((x) => (name ? name(x) : x)).join(', ')
  return [
    q.texto.trim() ? `“${q.texto.trim()}”` : null,
    list(q.instrumento, 'todos los instrumentos'),
    list(q.afp, 'todas las AFP', (x) => AFP_NAMES[x] ?? x),
    q.fondo.length === 0 ? 'todos los fondos' : `fondo ${q.fondo.join(', ')}`,
    periodLabel(q.fecha),
  ].filter(Boolean).join(' · ')
}

function pivotCsv(p: AfpPivot, kind: AfpPivotValue): string {
  const num = (v: number | null | undefined) => (v === null || v === undefined ? '' : String(v).replace('.', ','))
  const lines = [[...p.dims, ...p.months].join(';')]
  for (const r of p.rows) lines.push([...r.key.map((k) => k ?? ''), ...p.months.map((m) => num(r.values[m]))].join(';'))
  if (kind !== 'precio') lines.push(['Total', ...p.dims.slice(1).map(() => ''), ...p.months.map((m) => num(p.total[m]))].join(';'))
  return '\ufeff' + lines.join('\n')
}

/** AFP → Consultar: filtra consolidado_afp.parquet, muestra un resumen y las primeras filas, y descarga el CSV. */
export function AfpQueryPage() {
  const [values, setValues] = useState<AfpValues | null>(null)
  const [f, setF] = useState<AfpFilters>(EMPTY)
  const [instr, setInstr] = useState(DEFAULT_INSTR)
  const [desde, setDesde] = useState({ anio: '', mes: '' })
  const [hasta, setHasta] = useState({ anio: '', mes: '' })
  const [rowsDim, setRowsDim] = useState<AfpPivotRows>('afp')
  const [valueKind, setValueKind] = useState<AfpPivotValue>('inversion')
  const [piv, setPiv] = useState<AfpPivot | null>(null)
  const [pivKind, setPivKind] = useState<AfpPivotValue>('inversion')
  const [res, setRes] = useState<AfpQueryResult | null>(null)
  const [applied, setApplied] = useState<AfpFilters | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.afpValues().then((v) => {
      setValues(v)
      const last = v.fechas[v.fechas.length - 1]
      if (last) {
        // por defecto, los últimos 12 meses con datos
        const meses = [...new Set(v.fechas.map((d) => d.slice(0, 7)))]
        const first = meses[Math.max(0, meses.length - 12)]
        setDesde({ anio: first.slice(0, 4), mes: first.slice(5, 7) })
        setHasta({ anio: last.slice(0, 4), mes: last.slice(5, 7) })
      }
      if (!v.instrumento.includes(DEFAULT_INSTR)) setInstr('')
    }).catch((e) => setError((e as Error).message))
  }, [])

  const bound = (b: { anio: string; mes: string }) => (b.anio ? (b.mes ? `${b.anio}-${b.mes}` : b.anio) : '')
  const periodo = () => {
    const lo = bound(desde), hi = bound(hasta)
    if (!lo && !hi) return ''
    const fs = values?.fechas ?? []
    return `${lo || fs[0]?.slice(0, 4)}..${hi || fs[fs.length - 1]?.slice(0, 7)}`
  }
  const withInstr = (x: AfpFilters): AfpFilters => ({ ...x, instrumento: instr ? [instr] : [], fecha: periodo() })

  const run = () => {
    const q = withInstr(f)
    setError(null)
    setRes(null)
    setPiv(null)
    const kind = valueKind
    Promise.all([api.afpQuery(q), api.afpPivot(q, rowsDim, kind)])
      .then(([r, p]) => { setRes(r); setPiv(p); setPivKind(kind); setApplied(q) })
      .catch((e) => setError((e as Error).message))
  }

  const years = values ? [...new Set(values.fechas.map((d) => d.slice(0, 4)))].reverse() : []
  const lastDate = values?.fechas[values.fechas.length - 1]
  const pivName = (dim: string, v: string | null) => (dim === 'afp' && v ? AFP_NAMES[v] ?? v : v ?? '')
  const downloadPivot = () => {
    if (!piv) return
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([pivotCsv(piv, pivKind)], { type: 'text/csv;charset=utf-8' }))
    a.download = `afp_por_mes_${pivKind}.csv`
    a.click()
    URL.revokeObjectURL(a.href)
  }
  const tooBig = res !== null && res.rows > res.excel_limit

  return (
    <div>
      <h2>AFP · Consultar</h2>
      <p className="muted">
        Carteras de los fondos de pensiones (consolidado_afp.parquet). Los filtros se combinan con Y; dentro de un mismo
        filtro, con O. «Todos» = sin filtro.
      </p>
      {error && <p className="error-text">{error}</p>}
      {values && (
        <>
          <Chips label="AFP" all={values.afp} value={f.afp} names={AFP_NAMES} onChange={(afp) => setF({ ...f, afp })} />
          <Chips label="Fondo" all={values.fondo} value={f.fondo} onChange={(fondo) => setF({ ...f, fondo })} />
          <p>
            <strong>Tipo instrumento:</strong>{' '}
            <select value={instr} onChange={(e) => setInstr(e.target.value)}>
              <option value="">Todos</option>
              {values.instrumento.map((v) => <option key={v} value={v}>{v}</option>)}
            </select>{' '}
          </p>
          <p>
            <YearMonth label="Desde" years={years} fechas={values.fechas} anio={desde.anio} mes={desde.mes}
              onChange={(anio, mes) => setDesde({ anio, mes })} />
            <span style={{ marginLeft: '1em' }} />
            <YearMonth label="Hasta" years={years} fechas={values.fechas} anio={hasta.anio} mes={hasta.mes}
              onChange={(anio, mes) => setHasta({ anio, mes })} />
            <span className="muted">«—» = sin límite · para un solo mes, el mismo en ambos</span>
          </p>
          <p>
            <strong>Tabla por mes · filas:</strong>{' '}
            <select value={rowsDim} onChange={(e) => setRowsDim(e.target.value as AfpPivotRows)}>
              {(Object.keys(ROWS_LABEL) as AfpPivotRows[]).map((k) => <option key={k} value={k}>{ROWS_LABEL[k]}</option>)}
            </select>{' '}
            <strong>valor:</strong>{' '}
            <select value={valueKind} onChange={(e) => setValueKind(e.target.value as AfpPivotValue)}>
              {(Object.keys(VALUE_LABEL) as AfpPivotValue[]).map((k) => <option key={k} value={k}>{VALUE_LABEL[k]}</option>)}
            </select>
          </p>
          <p>
            <strong>Nemotécnico o emisor contiene:</strong>{' '}
            <input value={f.texto} onChange={(e) => setF({ ...f, texto: e.target.value })} placeholder="falabella"
              onKeyDown={(e) => e.key === 'Enter' && run()} />{' '}
            <button onClick={run}>Consultar</button>{' '}
            <button onClick={() => {
              setF(EMPTY); setInstr(DEFAULT_INSTR); setDesde({ anio: '', mes: '' }); setHasta({ anio: '', mes: '' })
              setRes(null); setPiv(null)
            }}>Limpiar</button>{' '}
            {lastDate && <span className="muted">Actualizado hasta {lastDate.slice(0, 7)}</span>}
          </p>
        </>
      )}

      {res && applied && (
        <>
          <h2 style={{ marginTop: '1.5rem' }}>{queryTitle(applied)}</h2>
          {res.months.length > 0 && (() => {
            const first = res.months[0], last = res.months[res.months.length - 1]
            const n = res.months.length
            return (
              <div className="stat-tiles">
                <div className="stat-tile">
                  <div className="stat-value">{fmtMM(res.inversion_last)}</div>
                  <div className="stat-label muted">inversión a {mesCorto(last)} (millones de $)</div>
                </div>
                <div className="stat-tile">
                  <div className="stat-value">{fmtMM(res.inversion_avg)}</div>
                  <div className="stat-label muted">promedio mensual, {n} {n === 1 ? 'mes' : 'meses'} (millones de $)</div>
                </div>
                {n > 1 && (
                  <div className="stat-tile">
                    <div className="stat-value">{pctChange(res.inversion_first, res.inversion_last)}</div>
                    <div className="stat-label muted">variación {mesCorto(first)} → {mesCorto(last)} ({fmtMM(res.inversion_first)} MM al inicio)</div>
                  </div>
                )}
                <div className="stat-tile">
                  <div className="stat-value">{fmtInt(res.rows)}</div>
                  <div className="stat-label muted">filas (posiciones AFP × fondo × instrumento × mes)</div>
                </div>
              </div>
            )
          })()}
          {res.rows === 0 && <p className="muted">No hay datos con estos filtros.</p>}
          {res.rows > 0 && (
            <p>
              <a href={afpExportUrl(applied)} download>Descargar CSV ({fmtInt(res.rows)} filas, todas las columnas)</a>
              {tooBig && <span className="error-text"> · supera el límite de Excel ({fmtInt(res.excel_limit)} filas): Excel no lo abrirá completo</span>}
            </p>
          )}
          {piv && piv.months.length > 0 && (
            <>
              <h3>
                {VALUE_LABEL[pivKind]} por mes{' '}
                <button onClick={downloadPivot} style={{ fontSize: '0.8rem' }}>Descargar esta tabla (CSV)</button>
              </h3>
              {piv.truncated > 0 && (
                <p className="muted">Se muestran las {piv.rows.length} filas con más valor en el último mes; faltan {fmtInt(piv.truncated)}. Acota los filtros.</p>
              )}
              {pivKind === 'unidades' && rowsDim !== 'nemo' && (
                <p className="muted">Ojo: las unidades suman instrumentos distintos; tienen sentido si el filtro deja un solo nemotécnico.</p>
              )}
              <div className="scroll-box">
                <table>
                  <thead>
                    <tr>
                      {piv.dims.map((d) => <th key={d}>{d === 'afp' ? 'AFP' : d === 'tipo_de_fondo' ? 'Fondo' : d === 'nombre_del_emisor' ? 'Emisor' : 'Nemotécnico'}</th>)}
                      {piv.months.map((m) => <th key={m} style={right} className="nowrap">{mesCorto(m)}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {piv.rows.map((r) => (
                      <tr key={r.key.join('|')}>
                        {r.key.map((k, i) => <td key={i} className="nowrap">{pivName(piv.dims[i], k)}</td>)}
                        {piv.months.map((m) => <td key={m} style={right} className="nowrap">{fmtCell(r.values[m], pivKind)}</td>)}
                      </tr>
                    ))}
                    {pivKind !== 'precio' && piv.rows.length > 1 && (
                      <tr>
                        <td colSpan={piv.dims.length}><strong>Total</strong></td>
                        {piv.months.map((m) => <td key={m} style={right} className="nowrap"><strong>{fmtCell(piv.total[m], pivKind)}</strong></td>)}
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {res.by_afp.length > 1 && (
            <>
              <h3>Por AFP (millones de $)</h3>
              <table>
                <thead>
                  <tr>
                    <th>AFP</th><th style={right}>A {mesCorto(res.months[res.months.length - 1])}</th>
                    <th style={right}>% del total</th><th style={right}>Promedio mensual</th>
                    {res.months.length > 1 && <th style={right}>Variación desde {mesCorto(res.months[0])}</th>}
                    <th style={right}>Filas</th>
                  </tr>
                </thead>
                <tbody>
                  {res.by_afp.map((r) => (
                    <tr key={r.afp}>
                      <td>{AFP_NAMES[r.afp] ?? r.afp}</td>
                      <td style={right}>{r.inversion_last === null ? '—' : fmtMM(r.inversion_last)}</td>
                      <td style={right}>{r.inversion_last && res.inversion_last ? `${((r.inversion_last / res.inversion_last) * 100).toFixed(1)}%` : '—'}</td>
                      <td style={right}>{fmtMM(r.inversion_avg)}</td>
                      {res.months.length > 1 && <td style={right}>{pctChange(r.inversion_first, r.inversion_last)}</td>}
                      <td style={right}>{fmtInt(r.filas)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="muted">«—» = sin posición ese mes. El promedio cuenta como 0 los meses sin posición.</p>
            </>
          )}
          {res.preview.length > 0 && (
            <>
              <h3>Primeras {res.preview.length} filas</h3>
              <div className="scroll-box">
                <table>
                  <thead>
                    <tr>
                      <th>Fecha</th><th>AFP</th><th>Fondo</th><th>Instr.</th><th>Nemotécnico</th><th>Emisor</th><th>Nac.</th>
                      <th>Moneda</th><th style={right}>Unidades</th><th style={right}>Precio</th><th style={right}>Inversión</th><th>Grupo</th>
                    </tr>
                  </thead>
                  <tbody>
                    {res.preview.map((r, i) => (
                      <tr key={i}>
                        <td className="nowrap">{r.fecha}</td><td>{r.afp}</td><td>{r.tipo_de_fondo}</td><td>{r.tipo_de_instrumento}</td>
                        <td>{r.nemotecnico_del_instrumento}</td><td>{r.nombre_del_emisor}</td><td>{r.nacionalidad_del_emisor}</td>
                        <td>{r.unidad_de_reajuste_de_moneda}</td><td style={right}>{fmtNum(r.unidades)}</td>
                        <td style={right}>{fmtNum(r.precio)}</td><td style={right}>{fmtNum(r.inversion)}</td><td>{r.grupo_economico}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </>
      )}
    </div>
  )
}
