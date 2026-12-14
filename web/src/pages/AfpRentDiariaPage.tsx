import { useEffect, useMemo, useState } from 'react'
import { AfpLinesChart, afpColor } from '../components/AfpLinesChart'
import {
  afpRentDiariaExportUrl, api, FUENTE_COD_LABEL, FUENTE_TITULO, type AfpDiaria, type AfpDiariaControl, type AfpDiariaStats,
  type ControlEstado, type FuenteCod, type FuentePrecio,
} from '../lib/api'
import { afpName, mesLargo } from '../lib/afpRanking'

const IPSA = 'ipsa'
const IPSA_COLOR = '#5f5f5f'
const es = (v: number, d: number) => v.toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })
const signed = (x: number, d: number) => { const r = Number(x.toFixed(d)); return `${r > 0 ? '+' : ''}${es(r === 0 ? 0 : r, d)}` }
const pct = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? '—' : `${signed(v * 100, d)}%`)
const pctU = (v: number | null | undefined, d = 1) => (v === null || v === undefined ? '—' : `${es(v * 100, d)}%`)
const pp = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? '—' : `${signed(v * 100, d)} pp`)
const num = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? '—' : es(v, d))
const tone = (v: number | null | undefined) => (v === null || v === undefined || Math.abs(v) < 5e-5 ? undefined : v > 0 ? '#008a17' : '#c0392b')
const fecha = (d: string) => d.split('-').reverse().join('-')

const ESTADO: Record<ControlEstado, { label: string; cls: string }> = {
  ok: { label: '✓ ok', cls: 'badge badge-succeeded' },
  revisar: { label: '! revisar', cls: 'badge badge-extracted' },
  error: { label: '✗ error', cls: 'badge badge-failed' },
  sin_dato: { label: '– sin dato', cls: 'badge badge-pending' },
  estimado: { label: '~ estimado', cls: 'badge badge-running' },
}
const Estado = ({ e }: { e: ControlEstado }) => <span className={ESTADO[e].cls}>{ESTADO[e].label}</span>

/** Fecha ISO `n` meses (o años) antes de `iso`. */
function atras(iso: string, meses: number): string {
  const d = new Date(`${iso}T12:00:00`)
  d.setMonth(d.getMonth() - meses)
  return d.toISOString().slice(0, 10)
}

const RANGOS: [string, (u: string, p: string) => string][] = [
  ['1M', (u) => atras(u, 1)], ['3M', (u) => atras(u, 3)], ['6M', (u) => atras(u, 6)],
  ['Año actual', (u) => `${u.slice(0, 4)}-01-01`], ['1A', (u) => atras(u, 12)], ['3A', (u) => atras(u, 36)],
  ['5A', (u) => atras(u, 60)], ['Todo', (_u, p) => p],
]

type Col = { k: keyof AfpDiariaStats; label: string; f: (v: number | null) => string; t?: string; color?: boolean }
const COLS: Col[] = [
  { k: 'acumulado', label: 'Acumulado', f: (v) => pct(v), color: true },
  { k: 'anual', label: 'Anual', f: (v) => pct(v), t: 'Anualizado: solo con un año o más de días', color: true },
  { k: 'vol_anual', label: 'Vol. anual', f: (v) => pctU(v) },
  { k: 'max_caida', label: 'Máx. caída', f: (v) => pct(v, 1), color: true },
  { k: 'mejor', label: 'Mejor día', f: (v) => pct(v), color: true },
  { k: 'peor', label: 'Peor día', f: (v) => pct(v), color: true },
  { k: 'corr_ipsa', label: 'Corr. IPSA', f: (v) => num(v, 2), t: 'Correlación de los retornos diarios con el IPSA' },
  { k: 'beta_ipsa', label: 'Beta', f: (v) => num(v, 2), t: 'Beta contra el IPSA' },
  { k: 'te_anual', label: 'Track. error', f: (v) => pctU(v), t: 'Tracking error: desviación anualizada de (retorno diario − IPSA)' },
]

/** AFP → Rentabilidad diaria: la cartera de acciones del mes valorizada cada día, comparativos y validación. */
export function AfpRentDiariaPage({ fuente = 'safp' }: { fuente?: FuentePrecio }) {
  const cierre = fuente === 'cierre'
  const [fondo, setFondo] = useState('A')
  const [rango, setRango] = useState<{ desde: string; hasta: string }>({ desde: '', hasta: '' })
  const [data, setData] = useState<AfpDiaria | null>(null)
  const [vista, setVista] = useState<'acumulada' | 'vs_ipsa'>('acumulada')
  const [conIpsa, setConIpsa] = useState(true)
  const [ctrl, setCtrl] = useState<AfpDiariaControl | null>(null)
  const [cAfp, setCAfp] = useState('total')
  const [soloProblemas, setSoloProblemas] = useState(true)
  const [pesoMin, setPesoMin] = useState(0.005)
  const [verTodo, setVerTodo] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let stale = false
    setError(null)
    setLoading(true)
    api.afpRentDiaria(fondo, rango.desde || undefined, rango.hasta || undefined, fuente)
      .then((d) => { if (!stale) setData(d) })
      .catch((e) => { if (!stale) setError((e as Error).message) })
      .finally(() => { if (!stale) setLoading(false) })
    return () => { stale = true }
  }, [fondo, rango, fuente])

  useEffect(() => {
    let stale = false
    setCtrl(null)
    api.afpRentDiariaControl(fondo, fuente).then((c) => { if (!stale) setCtrl(c) }).catch((e) => { if (!stale) setError((e as Error).message) })
    return () => { stale = true }
  }, [fondo, fuente])

  // acumulado desde el primer día del rango (en %), o diferencia contra el IPSA (en puntos)
  const chart = useMemo(() => {
    if (!data) return null
    const acum = (v: (number | null)[]) => {
      let acc: number | null = null
      return v.map((x) => { if (x === null) return acc === null ? null : (acc - 1) * 100; acc = (acc ?? 1) * (1 + x); return (acc - 1) * 100 })
    }
    const ip = acum(data.ipsa)
    const series: Record<string, (number | null)[]> = {}
    for (const [a, v] of Object.entries(data.afps)) {
      const s = acum(v)
      series[a] = vista === 'acumulada' ? s : s.map((x, i) => (x === null || ip[i] === null ? null : x - (ip[i] as number)))
    }
    if (vista === 'acumulada' && conIpsa) series[IPSA] = ip
    return { fechas: data.fechas, series }
  }, [data, vista, conIpsa])

  const statRows = useMemo(() => {
    if (!data) return []
    const keys = Object.keys(data.stats).filter((k) => k !== IPSA)
    keys.sort((a, b) => (data.stats[b].acumulado ?? -Infinity) - (data.stats[a].acumulado ?? -Infinity))
    return [...keys, IPSA]
  }, [data])

  const filas = useMemo(() => {
    if (!ctrl) return []
    const mal = (e?: ControlEstado) => e === 'revisar' || e === 'error'
    return ctrl.filas.filter((f) => (cAfp === 'todas' || f.afp === cAfp)
      && (!soloProblemas || mal(f.control_mensual) || mal(f.control_eodhd) || mal(f.control_safp) || !f.cobertura_ok)).reverse()
  }, [ctrl, cAfp, soloProblemas])
  const alertas = useMemo(() => (ctrl ? ctrl.alertas.filter((a) => (a.peso_max ?? 0) >= pesoMin).reverse() : []), [ctrl, pesoMin])
  const afpsCtrl = useMemo(() => (ctrl ? [...new Set(ctrl.filas.map((f) => f.afp))].sort((a, b) => (a === 'total' ? -1 : b === 'total' ? 1 : afpName(a).localeCompare(afpName(b)))) : []), [ctrl])
  const LIM = 300

  const btn = { marginRight: 4 }
  return (
    <div className="afp">
      <h2>AFP · Rentabilidad diaria de la cartera de acciones ({FUENTE_TITULO[fuente]})</h2>
      <p className="muted">
        La cartera de acciones nacionales (ACC) de cada AFP al cierre del mes anterior, con <strong>los mismos
        nominales</strong>, valorizada cada día con {cierre ? 'precios de cierre' : 'los precios SAFP'} y con los
        dividendos y eventos el día en que la acción queda ex. Es la rentabilidad mensual de la pestaña
        Rentabilidad ({FUENTE_TITULO[fuente]}), día a día.
        {cierre && <> Precios: cierre del boletín bursátil del día → cierre de EODHD del día → último cierre del boletín
          (aunque sea viejo) → SAFP del día hábil siguiente.</>}
      </p>
      {error && <p className="error-text">{error}</p>}
      <p style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
        <strong>Fondo:</strong>
        {['A', 'B', 'C', 'D', 'E'].map((f) => (
          <button key={f} className={f === fondo ? 'active' : ''} style={btn} onClick={() => setFondo(f)}>{f}</button>
        ))}
        <strong style={{ marginLeft: '1em' }}>Desde</strong>
        <input type="date" value={data?.fechas[0] ?? rango.desde} min={data?.primera} max={data?.ultima}
          onChange={(e) => e.target.value && setRango({ ...rango, desde: e.target.value })} />
        <strong>hasta</strong>
        <input type="date" value={data?.fechas[data.fechas.length - 1] ?? rango.hasta} min={data?.primera} max={data?.ultima}
          onChange={(e) => e.target.value && setRango({ ...rango, hasta: e.target.value })} />
        {data && RANGOS.map(([l, f]) => (
          <button key={l} style={btn} onClick={() => setRango({ desde: f(data.ultima, data.primera), hasta: data.ultima })}>{l}</button>
        ))}
        {loading && <span className="muted">cargando… (la primera vez, o si cambiaron los datos, tarda ~1 min)</span>}
      </p>
      {data && (
        <p className="muted" style={{ fontSize: '0.85rem' }}>
          {cierre ? 'Fechas de mercado (los cierres son del mismo día).' : <>Fechas de mercado: el precio SAFP de cada
            día es el del día hábil anterior (con él se valoriza el fondo al día siguiente), así que el retorno queda en
            el día en que ocurrió y se compara con el IPSA de ese mismo día.</>}
          {' '}Datos del {fecha(data.primera)} al {fecha(data.ultima)}.
          {data.estimado_desde && <> <b>Desde el {fecha(data.estimado_desde)} los días son estimados</b> con la última
            cartera publicada ({fecha(data.ultima_cartera)}), congelada; cuando llegue la cartera siguiente se recalculan.</>}
        </p>
      )}

      {data && chart && (
        <>
          <p style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 4 }}>
            <button className={vista === 'acumulada' ? 'active' : ''} onClick={() => setVista('acumulada')}>Acumulada</button>
            <button className={vista === 'vs_ipsa' ? 'active' : ''} onClick={() => setVista('vs_ipsa')}>Diferencia vs IPSA</button>
            {vista === 'acumulada' && <label><input type="checkbox" checked={conIpsa} onChange={(e) => setConIpsa(e.target.checked)} /> IPSA</label>}
            <span className="muted">
              {vista === 'acumulada'
                ? 'Rentabilidad acumulada desde el primer día del rango (%). Total AFP punteado; IPSA de precio, sin dividendos, en gris.'
                : 'Acumulado de cada AFP menos el acumulado del IPSA (puntos). Sobre 0: le gana al IPSA en el rango.'}
              {data.estimado_desde && data.fechas.includes(data.estimado_desde) && ' La línea vertical marca el inicio de los días estimados.'}
            </span>
          </p>
          <AfpLinesChart meses={chart.fechas} series={chart.series} decimals={vista === 'acumulada' ? 1 : 2}
            mes={data.estimado_desde ?? undefined} suffix={vista === 'acumulada' ? '%' : ' pp'}
            colorOf={(k) => (k === IPSA ? IPSA_COLOR : afpColor(k))} nameOf={(k) => (k === IPSA ? 'IPSA' : afpName(k))} />

          <h3>Estadísticas del rango ({data.fechas.length} días)</h3>
          <div style={{ overflowX: 'auto' }}>
            <table style={{ fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>
              <thead>
                <tr><th>AFP</th>{COLS.map((c) => <th key={c.k} title={c.t} style={{ textAlign: 'right' }}>{c.label}</th>)}
                  <th style={{ textAlign: 'right' }} title="Acumulado menos el del IPSA">vs IPSA</th></tr>
              </thead>
              <tbody>
                {statRows.map((k) => {
                  const s = data.stats[k]
                  const vs = k !== IPSA && s.acumulado !== null && data.stats[IPSA]?.acumulado != null ? s.acumulado - (data.stats[IPSA].acumulado as number) : null
                  return (
                    <tr key={k} style={{ fontWeight: k === 'total' ? 600 : undefined, color: k === IPSA ? '#5f5f5f' : undefined }}>
                      <td>{k === IPSA ? 'IPSA (precio)' : afpName(k)}</td>
                      {COLS.map((c) => (
                        <td key={c.k} style={{ textAlign: 'right', color: c.color ? tone(s[c.k] as number | null) : undefined }}>
                          {k === IPSA && ['corr_ipsa', 'beta_ipsa', 'te_anual'].includes(c.k) ? '' : c.f(s[c.k] as number | null)}
                        </td>
                      ))}
                      <td style={{ textAlign: 'right', color: tone(vs) }}>{k === IPSA ? '' : pp(vs)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p className="muted" style={{ fontSize: '0.8rem' }}>
            Volatilidad y tracking error anualizados con √252. El IPSA de EODHD no incluye dividendos y las carteras sí:
            la comparación favorece a las carteras en el rendimiento por dividendo.
          </p>
        </>
      )}

      <h3 style={{ marginTop: '1.5rem' }}>Validación · Fondo {fondo}</h3>
      <p className="muted" style={{ fontSize: '0.85rem', marginTop: 0 }}>
        <b>Control 1 · contra la mensual:</b> los días del mes encadenados tienen que dar la rentabilidad mensual
        (diferencia hasta {ctrl ? es(ctrl.tol_mensual * 100, 2) : '0,01'} pp: ok; hasta 10 veces eso: revisar). Difieren
        cuando la mensual deja fuera una acción sin precio final.{' '}
        <b>Control 2 · contra EODHD:</b> la misma cartera con los precios de cierre <i>ajustados</i> de EODHD (que
        incluyen dividendos y splits; sirve para revisar los eventos{cierre ? '' : ' y los precios'}). {cierre ? '' : 'Como SAFP no usa precios de cierre, la diferencia normal del mes es ~0,5 pp. '}Ok hasta{' '}
        {ctrl ? es(ctrl.tol_eodhd[0] * 100, 1) : '1,5'} pp, revisar hasta {ctrl ? es(ctrl.tol_eodhd[1] * 100, 1) : '3'} pp.{' '}
        {cierre && <><b>Control 3 · contra precios SAFP:</b> la rentabilidad mensual con precios de cierre menos la de
          precios SAFP, con los mismos umbrales; difieren porque SAFP va un día atrás y no es un cierre, y más en meses
          volátiles.{' '}</>}
        <b>Cobertura:</b> fracción del valor que tuvo precio ese día{cierre ? ' (de cualquiera de las fuentes)' : ' SAFP'} (el resto queda en su último precio);
        bajo {ctrl ? es(ctrl.cob_min * 100, 0) : '95'} % se marca.
      </p>
      {!ctrl && <p className="muted">Cargando validación…</p>}
      {ctrl && (
        <>
          <p style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
            {(['control_mensual', 'control_eodhd', 'control_safp'] as const).filter((k) => ctrl.resumen[k]).map((k) => (
              <span key={k}>
                <b>{k === 'control_mensual' ? 'Control 1' : k === 'control_eodhd' ? 'Control 2' : 'Control 3'}:</b>{' '}
                {(['ok', 'revisar', 'error', 'sin_dato', 'estimado'] as ControlEstado[]).filter((e) => ctrl.resumen[k]?.[e])
                  .map((e) => <span key={e} style={{ marginRight: 6 }}><Estado e={e} /> {ctrl.resumen[k]?.[e]}</span>)}
              </span>
            ))}
            <span className="muted">(meses × AFP, todos los meses con precios diarios)</span>
          </p>
          <p style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <strong>AFP:</strong>
            <select value={cAfp} onChange={(e) => setCAfp(e.target.value)}>
              <option value="todas">todas</option>
              {afpsCtrl.map((a) => <option key={a} value={a}>{afpName(a)}</option>)}
            </select>
            <label><input type="checkbox" checked={soloProblemas} onChange={(e) => setSoloProblemas(e.target.checked)} /> solo meses con algo que revisar</label>
            <span className="muted">{filas.length} meses</span>
          </p>
          <div style={{ overflowX: 'auto', maxHeight: '28rem', overflowY: 'auto' }}>
            <table style={{ fontVariantNumeric: 'tabular-nums', fontSize: '0.85rem', whiteSpace: 'nowrap' }}>
              <thead>
                <tr>
                  <th>Mes</th><th>AFP</th><th style={{ textAlign: 'right' }}>Días</th>
                  <th style={{ textAlign: 'right' }}>Mensual</th><th style={{ textAlign: 'right' }}>Diaria encadenada</th>
                  <th style={{ textAlign: 'right' }}>Dif.</th><th>Control 1</th>
                  <th style={{ textAlign: 'right' }}>Cobertura mín.</th>
                  <th style={{ textAlign: 'right' }}>EODHD</th><th style={{ textAlign: 'right' }}>Dif.</th>
                  <th style={{ textAlign: 'right' }} title="Fracción del valor con precio EODHD, promedio del mes">Cob. EODHD</th>
                  <th>Control 2</th>
                  {cierre && <><th style={{ textAlign: 'right' }}>Mensual SAFP</th><th style={{ textAlign: 'right' }}>Dif.</th><th>Control 3</th>
                    <th title="Fracción del valor, promedio de los días del mes, según de dónde salió el precio">Precios</th></>}
                </tr>
              </thead>
              <tbody>
                {(verTodo ? filas : filas.slice(0, LIM)).map((f) => (
                  <tr key={`${f.afp}|${f.mes}`}>
                    <td title={`${fecha(f.desde)} – ${fecha(f.hasta)} (fechas de mercado)`}>{f.mes === 'estimado' ? 'estimado' : mesLargo(f.mes)}</td>
                    <td>{afpName(f.afp)}</td>
                    <td style={{ textAlign: 'right' }}>{f.dias}</td>
                    <td style={{ textAlign: 'right' }}>{pct(f.mensual)}</td>
                    <td style={{ textAlign: 'right' }}>{pct(f.diaria)}</td>
                    <td style={{ textAlign: 'right' }}>{pp(f.dif_mensual, 3)}</td>
                    <td><Estado e={f.control_mensual} /></td>
                    <td style={{ textAlign: 'right', color: f.cobertura_ok ? undefined : '#b35c00' }}>{pctU(f.cobertura_min)}{f.cobertura_ok ? '' : ' ⚠'}</td>
                    <td style={{ textAlign: 'right' }}>{pct(f.eodhd)}</td>
                    <td style={{ textAlign: 'right' }}>{pp(f.dif_eodhd)}</td>
                    <td style={{ textAlign: 'right' }}>{pctU(f.cobertura_eodhd, 0)}</td>
                    <td><Estado e={f.control_eodhd} /></td>
                    {cierre && <>
                      <td style={{ textAlign: 'right' }}>{pct(f.safp)}</td>
                      <td style={{ textAlign: 'right' }}>{pp(f.dif_safp)}</td>
                      <td>{f.control_safp && <Estado e={f.control_safp} />}</td>
                      <td className="muted" style={{ fontSize: '0.78rem' }}>{f.fuentes ? (Object.keys(FUENTE_COD_LABEL) as FuenteCod[])
                        .filter((k) => (f.fuentes?.[k] ?? 0) >= 0.0005).map((k) => `${FUENTE_COD_LABEL[k]} ${pctU(f.fuentes?.[k], 0)}`).join(' · ') : ''}</td>
                    </>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {filas.length > LIM && !verTodo && <p><button onClick={() => setVerTodo(true)}>Mostrar los {filas.length} meses</button></p>}

          <h4>Acciones con diferencias {cierre ? 'cierre' : 'SAFP'} / EODHD en el mes</h4>
          <p className="muted" style={{ fontSize: '0.85rem', marginTop: 0 }}>
            Acciones del fondo {fondo} cuyo retorno del mes con {cierre ? 'precios de cierre' : 'precios SAFP'} y eventos difiere en más de{' '}
            {es(ctrl.alerta_dif * 100, 0)} pp del retorno con precios ajustados de EODHD. Es lo primero que hay que mirar
            cuando el control 2 marca un mes: {cierre ? 'un cierre malo, ' : 'un precio SAFP malo (se corrige en Precios corregidos), '}un
            dividendo o un evento mal cargado o que falta. Peso máx. = mayor peso de la acción en alguna cartera ese mes.
          </p>
          <p style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <strong>Peso mínimo:</strong>
            <select value={pesoMin} onChange={(e) => setPesoMin(Number(e.target.value))}>
              {[0, 0.001, 0.005, 0.01, 0.02].map((v) => <option key={v} value={v}>{v ? `${es(v * 100, 1)}%` : 'todas'}</option>)}
            </select>
            <span className="muted">{alertas.length} acciones-mes</span>
          </p>
          <div style={{ overflowX: 'auto', maxHeight: '24rem', overflowY: 'auto' }}>
            <table style={{ fontVariantNumeric: 'tabular-nums', fontSize: '0.85rem', whiteSpace: 'nowrap' }}>
              <thead>
                <tr><th>Mes</th><th>Acción</th><th style={{ textAlign: 'right' }}>Retorno {cierre ? 'cierre' : 'SAFP'}</th>
                  <th style={{ textAlign: 'right' }}>Retorno EODHD</th><th style={{ textAlign: 'right' }}>Dif.</th>
                  <th style={{ textAlign: 'right' }}>Peso máx.</th><th style={{ textAlign: 'right' }}>Carteras</th><th>Fondos</th></tr>
              </thead>
              <tbody>
                {alertas.slice(0, LIM).map((a) => (
                  <tr key={`${a.mes}|${a.nemo}`}>
                    <td title={`${fecha(a.fecha_ini)} – ${fecha(a.fecha_fin)}`}>{mesLargo(a.mes)}</td>
                    <td>{a.nemo}</td>
                    <td style={{ textAlign: 'right', color: tone(a.retorno_safp) }}>{pct(a.retorno_safp, 1)}</td>
                    <td style={{ textAlign: 'right', color: tone(a.retorno_eodhd) }}>{pct(a.retorno_eodhd, 1)}</td>
                    <td style={{ textAlign: 'right' }}>{pp(a.dif, 1)}</td>
                    <td style={{ textAlign: 'right' }}>{pctU(a.peso_max, 1)}</td>
                    <td style={{ textAlign: 'right' }}>{a.n_carteras}</td>
                    <td>{a.fondos}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {alertas.length > LIM && <p className="muted">Se muestran las {LIM} más recientes.</p>}
        </>
      )}
      <p>
        <strong>Descargar CSV:</strong>{' '}
        <a href={afpRentDiariaExportUrl(fondo, ';', fuente)}>rentabilidad diaria del fondo {fondo}</a>{' · '}
        <a href={afpRentDiariaExportUrl(undefined, ';', fuente)}>todos los fondos</a>
        <span className="muted"> (por AFP y día: fecha de valorización y de mercado, retorno, cobertura, valor, retorno con
          EODHD, si es estimado{cierre ? ' y fracción del valor por fuente del precio' : ''})</span>
      </p>
    </div>
  )
}
