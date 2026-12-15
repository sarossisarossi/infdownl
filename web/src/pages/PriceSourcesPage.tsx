import { Fragment, useEffect, useState } from 'react'
import { AfpLinesChart } from '../components/AfpLinesChart'
import { api, type RightsIssue, type RightsSide, type SourceNemo, type SourcesCompare } from '../lib/api'
import { fmtNum } from '../lib/priceFormat'

const right = { textAlign: 'right' as const }
const pct = (v: number) => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`
const COLOR: Record<string, string> = { boletin: '#257de0', eodhd: '#f47230' }
const NAME: Record<string, string> = { boletin: 'Boletín', eodhd: 'EODHD' }
type Dia = SourceNemo['dias'][number]

function lado(s: RightsSide | null) {
  if (!s) return <span className="muted">sin precios</span>
  const pctValor = s.valor !== null && s.precio ? ` (${((100 * s.valor) / s.precio).toFixed(0)}% del precio)` : ''
  return (
    <span title={s.detalle ?? ''}>
      <strong style={s.estado === 'revisar' ? { color: '#c0392b' } : undefined}>{s.estado}</strong>
      {s.valor !== null && <> · {fmtNum(s.valor)}{pctValor}</>}
      {(s.estado === 'revisar' || s.estado === 'no aplicado') && <><br /><span className="muted">{s.detalle}</span></>}
    </span>
  )
}

// Emisiones de pago: valor del derecho por acción antigua; las dudosas se anotan a mano.
function Emisiones() {
  const [filas, setFilas] = useState<RightsIssue[] | null>(null)
  const [todas, setTodas] = useState(false)
  const [msg, setMsg] = useState('')
  const cargar = () => api.rightsIssues().then(setFilas).catch((e) => setMsg((e as Error).message))
  useEffect(() => { cargar() }, [])

  const anotar = async (r: RightsIssue) => {
    const texto = window.prompt(`${r.nemo} ${r.fec_lim}: valor del derecho por acción antigua (CLP). Vacío = volver a la fórmula.`, r.valor_manual?.toString() ?? '')
    if (texto === null) return
    const valor = texto.trim() === '' ? null : Number(texto.replace(',', '.'))
    if (valor !== null && !(valor >= 0)) { setMsg(`Valor no válido: ${texto}`); return }
    const note = window.prompt('Motivo', r.nota ?? '')
    if (note === null) return
    try {
      await api.setRightsValue({ nemo: r.nemo, fec_lim: r.fec_lim, descrip: r.descrip, valor_derecho: valor, note })
      setMsg('Guardado. Para verlo en Retornos hay que recalcular.')
      await cargar()
    } catch (e) { setMsg((e as Error).message) }
  }
  const vistas = filas?.filter((r) => todas || [r.boletin, r.afp].some((s) => s?.estado === 'revisar' || s?.estado === 'a mano')) ?? []

  return (
    <>
      <h3>Emisiones de pago</h3>
      <p>
        Valor del derecho = acciones nuevas por antigua × máx(precio al término de la opción − precio de ejercicio, 0),
        sumado en la fecha ex. Si vale más que la acción, no se aplica y queda <strong>por revisar</strong>.
      </p>
      <p><label><input type="checkbox" checked={todas} onChange={(e) => setTodas(e.target.checked)} /> Ver todas (no solo por revisar y a mano)</label></p>
      {msg && <p className="muted">{msg}</p>}
      {!filas && !msg && <p className="muted">Calculando…</p>}
      {filas && (
        <div style={{ maxHeight: '22rem', overflow: 'auto' }}>
          <table>
            <thead><tr><th>Acción</th><th>Fecha límite</th><th>Término</th><th style={right}>Nuevas por antigua</th>
              <th style={right}>Ejercicio CLP</th><th>Boletín</th><th>AFP</th><th></th></tr></thead>
            <tbody>
              {vistas.map((r) => (
                <tr key={`${r.nemo}-${r.fec_lim}-${r.descrip}`}>
                  <td title={r.descrip}>{r.nemo}</td><td>{r.fec_lim}</td><td>{r.fec_pago}</td>
                  <td style={right}>{r.n === null ? '' : r.n.toFixed(4)}</td>
                  <td style={right}>{r.strike === null ? '' : fmtNum(r.strike)}</td>
                  <td>{lado(r.boletin)}</td><td>{lado(r.afp)}</td>
                  <td><button onClick={() => anotar(r)}>Anotar valor</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

// De dónde sale el factor de un día: cierre / precio de referencia, y los eventos de ese día.
function Desglose({ d }: { d: Dia }) {
  const filas = [
    { fuente: 'Boletín', ant: d.bol_ant, ref: d.ref_bol, hoy: d.bol, factor: d.factor_bol },
    { fuente: 'EODHD', ant: d.eod_ant, ref: d.ref_eod, hoy: d.eod, factor: d.factor_eod },
  ]
  const r = d.derechos
  const casos = r ? [
    { nombre: 'El derecho no vale nada', px: 0 },
    { nombre: `Vendidos el primer día (${r.desde})`, px: r.primero },
    { nombre: 'Vendidos al precio medio de todo lo transado', px: r.medio },
    { nombre: `Vendidos el último día (${r.hasta})`, px: r.ultimo },
  ] : []
  return (
    <div style={{ padding: '0.5rem 1rem' }}>
      <table>
        <thead><tr><th>Fuente</th><th style={right}>Cierre anterior</th><th style={right}>Referencia que usa</th>
          <th style={right}>Cierre del día</th><th style={right}>Factor = cierre / referencia</th><th style={right}>Retorno</th></tr></thead>
        <tbody>
          {filas.map((f) => (
            <tr key={f.fuente}>
              <td>{f.fuente}</td><td style={right}>{f.ant === null ? '' : fmtNum(f.ant)}</td>
              <td style={right}>{f.ref === null ? '' : fmtNum(f.ref)}</td><td style={right}>{f.hoy === null ? '' : fmtNum(f.hoy)}</td>
              <td style={right}>{f.factor.toFixed(3)}</td><td style={right}>{pct(f.factor - 1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted">Referencia distinta del cierre anterior = la fuente ajustó el precio anterior (evento o dividendo).</p>
      {d.eventos.map((e) => (
        <p key={e.tipo + e.descrip}><strong>{e.tipo}</strong>: {e.descrip} — {e.aplicado ? `ajustado por nosotros${e.motivo ? ` (${e.motivo})` : ''}` : `no ajustado (${e.motivo})`}</p>
      ))}
      {r && (
        <>
          <p>Cada acción antigua dio derecho a <strong>{fmtNum(r.ratio)}</strong> nuevas; la opción se transó como {r.nemo}.
            Factor de este día según qué se hizo con ese derecho:</p>
          <table>
            <thead><tr><th>Supuesto</th><th style={right}>Precio del derecho</th><th style={right}>Valor por acción antigua</th>
              <th style={right}>Factor</th><th style={right}>Retorno</th></tr></thead>
            <tbody>
              {casos.filter((c) => c.px !== null).map((c) => {
                const valor = r.ratio * (c.px as number)
                const f = (d.bol + valor) / d.bol_ant
                return (
                  <tr key={c.nombre}>
                    <td>{c.nombre}</td><td style={right}>{(c.px as number).toFixed(3)}</td><td style={right}>{fmtNum(valor)}</td>
                    <td style={right}>{f.toFixed(3)}</td><td style={right}><strong>{pct(f - 1)}</strong></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <p className="muted">Valor del derecho sumado como efectivo al cierre de este día, sin reinvertir.</p>
        </>
      )}
    </div>
  )
}

export function PriceSourcesPage() {
  const [umbral, setUmbral] = useState(10)
  const [data, setData] = useState<SourcesCompare | null>(null)
  const [nemo, setNemo] = useState('')
  const [umbralDia, setUmbralDia] = useState(5)
  const [paper, setPaper] = useState<SourceNemo | null>(null)
  const [mes, setMes] = useState('')
  const [abierto, setAbierto] = useState('')
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setData(null)
    api.sourcesCompare(umbral / 100).then(setData).catch((e) => setError((e as Error).message))
  }, [umbral])
  useEffect(() => {
    setPaper(null)
    setError(null)
    if (nemo) api.sourcesNemo(nemo, umbralDia / 100).then(setPaper).catch((e) => setError((e as Error).message))
  }, [nemo, umbralDia])

  const ver = (n: string, m: string) => {
    setNemo(n)
    setMes(m.slice(0, 7))
    document.getElementById('por-papel')?.scrollIntoView({ behavior: 'smooth' })
  }
  const dias = paper?.dias.filter((d) => !mes || d.fecha.startsWith(mes)) ?? []

  return (
    <div>
      <h2>Fuentes de precio</h2>

      <h3>Cómo se elige el precio en Retornos</h3>
      <table>
        <thead><tr><th>Fuente</th><th>Precio de cada día</th><th>Ajustes y dividendos</th><th>Desde</th></tr></thead>
        <tbody>
          <tr><td><strong>Consolidada</strong> (análisis AFP)</td>
            <td>1. Cierre del <strong>boletín</strong>.<br />2. Si no hay, cierre de <strong>EODHD</strong>, solo si difiere hasta 20 % del precio AFP.<br />3. Si no, precio <strong>AFP</strong>. Si AFP difiere más de 20 % del último boletín o EODHD, <strong>se mantiene ese precio</strong> (salvo que entre medio haya un split, canje o división).<br />Si en una acción AFP y boletín casi nunca coinciden, no se usa AFP.</td>
            <td>Nuestros</td><td>2016</td></tr>
          <tr><td>EODHD</td><td>Cierre ajustado de EODHD</td><td>Los de EODHD</td><td>2016</td></tr>
          <tr><td>Boletín</td><td>Cierre del boletín; sin transacciones repite el último</td><td>Nuestros</td><td>2016</td></tr>
          <tr><td>AFP (retornos antiguos)</td><td>Precio SAFP, que es un promedio</td><td>Nuestros</td><td>2001</td></tr>
        </tbody>
      </table>
      <p className="muted">
        La pestaña <strong>AFP › Rentabilidad con precios de cierre</strong> usa otro orden: boletín del día → EODHD
        (cierre sin ajustar) → último boletín anterior → AFP. No aplica la regla del 20 %.
      </p>

      <Emisiones />

      <h3>EODHD contra boletín, por mes</h3>
      <p>
        Mostrar meses cuyos factores difieren más de{' '}
        <input type="number" min={0} step={5} value={umbral} style={{ width: '5em' }}
          onChange={(e) => setUmbral(Math.max(0, Number(e.target.value) || 0))} /> %
      </p>
      <p className="muted">
        Factor = px fin / px ini (precios ajustados con dividendos). Diferencia = factor EODHD / factor boletín − 1.
        {data && <> {data.difieren} de {data.comparados.toLocaleString('es-CL')} meses comparados{data.difieren > data.filas.length ? ` (se muestran ${data.filas.length})` : ''}.</>}
        {' '}Clic en una fila para ver los días.
      </p>
      {!data && !error && <p className="muted">Cargando…</p>}
      {data && (
        <div style={{ maxHeight: '22rem', overflow: 'auto' }}>
          <table>
            <thead>
              <tr><th>Acción</th><th>Mes</th>
                <th style={right}>EODHD px ini</th><th style={right}>EODHD px fin</th><th style={right}>Factor</th>
                <th style={right}>Boletín px ini</th><th style={right}>Boletín px fin</th><th style={right}>Factor</th>
                <th style={right}>Diferencia</th><th style={right}>Días con cambio (boletín)</th></tr>
            </thead>
            <tbody>
              {data.filas.map((f) => (
                <tr key={`${f.nemo}-${f.mes}`} style={{ cursor: 'pointer' }} onClick={() => ver(f.nemo, f.mes)}>
                  <td>{f.nemo}</td><td>{f.mes.slice(0, 7)}</td>
                  <td style={right}>{fmtNum(f.eodhd.px_ini)}</td><td style={right}>{fmtNum(f.eodhd.px_fin)}</td><td style={right}>{f.eodhd.factor.toFixed(3)}</td>
                  <td style={right}>{fmtNum(f.boletin.px_ini)}</td><td style={right}>{fmtNum(f.boletin.px_fin)}</td><td style={right}>{f.boletin.factor.toFixed(3)}</td>
                  <td style={right}><strong>{pct(f.diferencia)}</strong></td><td style={right}>{f.n_cambios_boletin}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h3 id="por-papel">Por papel</h3>
      <p>
        Acción:{' '}
        <select value={nemo} onChange={(e) => { setNemo(e.target.value); setMes('') }}>
          <option value="">— elegir —</option>
          {data?.nemos.map((n) => <option key={n}>{n}</option>)}
        </select>{' '}
        Días que difieren más de{' '}
        <input type="number" min={0} step={1} value={umbralDia} style={{ width: '4em' }}
          onChange={(e) => setUmbralDia(Math.max(0, Number(e.target.value) || 0))} /> %
        {mes && <>{' '}· solo {mes} <button onClick={() => setMes('')}>ver todos</button></>}
      </p>
      {error && <p className="error-text">{error}</p>}
      {nemo && !paper && !error && <p className="muted">Calculando…</p>}
      {paper && (
        <>
          <p className="muted">Precio ajustado con dividendos, base 100 en {paper.fechas[0]}. Si las líneas se separan, ahí cambia el retorno.</p>
          <AfpLinesChart meses={paper.fechas} series={{ boletin: paper.boletin, eodhd: paper.eodhd }} suffix="" decimals={1}
            colorOf={(k) => COLOR[k]} nameOf={(k) => NAME[k]} onPick={(d) => setMes(d.slice(0, 7))} />
          <p className="muted">{dias.length} días {mes ? `en ${mes}` : ''}. «Cierre» es el publicado, sin ajustar; «factor» es precio ajustado de hoy / anterior. Clic en un día para ver de dónde sale.</p>
          <table>
            <thead>
              <tr><th>Día</th><th>Anterior</th>
                <th style={right}>Boletín cierre ant.</th><th style={right}>cierre</th><th style={right}>factor</th>
                <th style={right}>EODHD cierre ant.</th><th style={right}>cierre</th><th style={right}>factor</th>
                <th style={right}>Diferencia</th><th>Explicación</th></tr>
            </thead>
            <tbody>
              {dias.slice(0, 500).map((d) => (
                <Fragment key={d.fecha}>
                <tr style={{ cursor: 'pointer' }} onClick={() => setAbierto(abierto === d.fecha ? '' : d.fecha)}>
                  <td>{abierto === d.fecha ? '▾' : '▸'} {d.fecha}</td><td>{d.fecha_ant}</td>
                  <td style={right}>{fmtNum(d.bol_ant)}</td><td style={right}>{fmtNum(d.bol)}</td><td style={right}>{d.factor_bol.toFixed(3)}</td>
                  <td style={right}>{d.eod_ant === null ? '' : fmtNum(d.eod_ant)}</td><td style={right}>{d.eod === null ? '' : fmtNum(d.eod)}</td><td style={right}>{d.factor_eod.toFixed(3)}</td>
                  <td style={right}><strong>{pct(d.diferencia)}</strong></td><td>{d.explicacion}</td>
                </tr>
                {abierto === d.fecha && <tr><td colSpan={10}><Desglose d={d} /></td></tr>}
                </Fragment>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  )
}
