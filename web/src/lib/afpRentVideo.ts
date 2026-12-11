// AFP → Rentabilidad: dibujo en canvas de un mes (para el video) y grabación de la animación.
import { AFP_COLOR } from '../components/AfpLinesChart'
import type { AfpRent, AfpRentPanel, AfpRentRow } from './api'
import { afpName, fmtMM, mesLargo } from './afpRanking'

const es = (v: number, d: number) => v.toLocaleString('es-CL', { minimumFractionDigits: d, maximumFractionDigits: d })
// signo explícito, y sin "-0,0" cuando el valor redondeado es cero
const signed = (x: number, d: number) => { const r = Number(x.toFixed(d)); return `${r > 0 ? '+' : ''}${es(r === 0 ? 0 : r, d)}` }
const pct = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? '—' : `${signed(v * 100, d)}%`)
const pp = (v: number) => `${signed(v * 100, 2)} pp`
const GREEN = '#008a17', RED = '#c0392b', INK = '#191919', MUTED = '#666666', FAINT = '#999999'
const IPSA_COLOR = '#5f5f5f', DEAD = '#9c9c9c'
const tone = (v: number | null | undefined) => (v === null || v === undefined || Math.abs(v) < 5e-5 ? INK : v > 0 ? GREEN : RED)
const FONT = 'system-ui, sans-serif'

export const RV = { panelW: 290, gap: 14, pad: 24, titleH: 70, headH: 70, rowH: 18, chartH: 300, chartGap: 36 }

/** Serie acumulada del gráfico de abajo (en %), desde el primer mes del video. */
export interface RentChart { meses: string[]; series: Record<string, (number | null)[]> }

/** Orden fijo de las AFP en todos los cuadros: las vigentes al final primero (por tamaño), luego las que
 *  desaparecieron, de la más reciente a la más antigua. */
export function ordenFijoRent(frames: AfpRent[]): string[] {
  const ult = new Map<string, { i: number; v: number }>()
  frames.forEach((d, i) => d.afps.forEach((p) => ult.set(p.afp, { i, v: p.valor_ini })))
  return [...ult.entries()].sort(([, a], [, b]) => b.i - a.i || b.v - a.v).map(([a]) => a)
}

/** Escala común de las barras de retorno: percentil 95 de |retorno| de las filas mostradas, redondeado. */
export function escalaRetorno(frames: AfpRent[], pick: (p: AfpRentPanel) => AfpRentRow[]): number {
  const v = frames.flatMap((d) => [...d.afps, d.total].flatMap((p) => pick(p).map((r) => Math.abs(r.retorno ?? 0))))
    .sort((a, b) => a - b)
  const q = v.length ? v[Math.floor(0.95 * (v.length - 1))] : 0.1
  return [0.02, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 1].find((s) => s >= q) ?? 1
}

export function rentCanvasSize(nPanels: number, nRows: number) {
  const { panelW, gap, pad, titleH, headH, rowH, chartH, chartGap } = RV
  const even = (x: number) => Math.ceil(x / 2) * 2
  return {
    width: even(Math.max(1100, pad * 2 + nPanels * panelW + (nPanels - 1) * gap)),
    height: even(pad * 2 + titleH + headH + nRows * rowH + chartGap + chartH),
  }
}

const niceStep = (span: number) => {
  const raw = span / 5
  const p = 10 ** Math.floor(Math.log10(raw))
  return [1, 2, 2.5, 5, 10].map((k) => k * p).find((s) => s >= raw) ?? raw
}

/** Dibuja un mes: título con el IPSA, un panel por AFP (y el total) con sus acciones, y abajo el acumulado
 *  hasta ese mes. `orden` fija el lugar de cada AFP; `rowsOf` da las filas ya ordenadas y recortadas. */
export function drawRentFrame(ctx: CanvasRenderingContext2D, d: AfpRent, opts: {
  orden: string[]; rowsOf: (p: AfpRentPanel) => AfpRentRow[]; escala: number; subtitulo: string
  chart: RentChart; conIpsa: boolean
}) {
  const { panelW, gap, pad, titleH, headH, rowH, chartH } = RV
  const W = ctx.canvas.width, H = ctx.canvas.height
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, W, H)
  ctx.textBaseline = 'middle'
  ctx.textAlign = 'left'

  // título
  ctx.fillStyle = INK
  ctx.font = `600 26px ${FONT}`
  ctx.fillText(`Fondo ${d.fondo} · ${mesLargo(d.mes)}`, pad, pad + 14)
  const tw = ctx.measureText(`Fondo ${d.fondo} · ${mesLargo(d.mes)}`).width
  ctx.font = `600 20px ${FONT}`
  let x = pad + tw + 28
  const tag = (label: string, v: number | null, color = INK) => {
    ctx.fillStyle = MUTED
    ctx.font = `18px ${FONT}`
    ctx.fillText(label, x, pad + 15)
    x += ctx.measureText(label).width + 6
    ctx.fillStyle = v === null ? color : tone(v)
    ctx.font = `600 20px ${FONT}`
    const t = pct(v)
    ctx.fillText(t, x, pad + 15)
    x += ctx.measureText(t).width + 24
  }
  tag('Total AFP', d.total.retorno)
  if (opts.conIpsa) tag('IPSA', d.ipsa?.retorno ?? null)
  ctx.font = `14px ${FONT}`
  ctx.fillStyle = MUTED
  ctx.fillText(opts.subtitulo, pad, pad + 44, W - 2 * pad)

  // paneles
  const porAfp = new Map(d.afps.map((p) => [p.afp, p]))
  const slots: (AfpRentPanel | string)[] = [...opts.orden.map((a) => porAfp.get(a) ?? a), d.total]
  const ipsa = opts.conIpsa ? d.ipsa?.retorno ?? null : null
  const rowsBottom = H - pad - chartH - RV.chartGap
  slots.forEach((p, k) => {
    const x0 = pad + k * (panelW + gap), y0 = pad + titleH
    if (typeof p === 'string') {
      ctx.fillStyle = '#bbbbbb'
      ctx.font = `600 16px ${FONT}`
      ctx.fillText(afpName(p), x0, y0 + 10)
      ctx.font = `11px ${FONT}`
      ctx.fillText('Sin cartera este mes', x0, y0 + 30, panelW)
      return
    }
    if (p.afp === 'total') {
      ctx.fillStyle = '#f3f3f3'
      ctx.fillRect(x0 - 6, y0 - 6, panelW + 12, rowsBottom - y0 + 12)
    }
    ctx.textAlign = 'left'
    ctx.fillStyle = INK
    ctx.font = `600 16px ${FONT}`
    ctx.fillText(afpName(p.afp), x0, y0 + 10)
    ctx.textAlign = 'right'
    ctx.fillStyle = tone(p.retorno)
    ctx.font = `600 18px ${FONT}`
    ctx.fillText(pct(p.retorno), x0 + panelW, y0 + 10)
    ctx.font = `11px ${FONT}`
    if (ipsa !== null && p.retorno !== null) {
      ctx.fillStyle = tone(p.retorno - ipsa)
      ctx.fillText(`vs IPSA ${pp(p.retorno - ipsa)}`, x0 + panelW, y0 + 30)
    }
    ctx.textAlign = 'left'
    ctx.fillStyle = MUTED
    ctx.fillText(`Cartera ${fmtMM(p.valor_ini)} MM$ · ${p.rows.length} acc.`, x0, y0 + 30, panelW - 110)
    ctx.fillText(`Dividendos ${fmtMM(p.dividendos)} MM$`, x0, y0 + 46, panelW)
    // encabezado de columnas
    const rankW = 22, nameW = 72, pesoW = 44, valW = 54
    const barX = x0 + rankW + nameW + pesoW + 6, barW = panelW - rankW - nameW - pesoW - valW - 10
    const mid = barX + barW / 2
    ctx.fillStyle = FAINT
    ctx.font = `10px ${FONT}`
    ctx.fillText('Acción', x0 + rankW, y0 + headH - 8)
    ctx.textAlign = 'right'
    ctx.fillText('Peso', x0 + rankW + nameW + pesoW, y0 + headH - 8)
    ctx.fillText('Retorno', x0 + panelW, y0 + headH - 8)
    ctx.textAlign = 'left'
    const rows = opts.rowsOf(p)
    ctx.font = `12px ${FONT}`
    rows.forEach((r, i) => {
      const y = y0 + headH + i * rowH + rowH / 2
      ctx.fillStyle = FAINT
      ctx.textAlign = 'right'
      ctx.fillText(String(i + 1), x0 + rankW - 4, y)
      ctx.textAlign = 'left'
      ctx.fillStyle = INK
      ctx.fillText(r.nemo, x0 + rankW, y, nameW - 4)
      ctx.textAlign = 'right'
      ctx.fillStyle = MUTED
      ctx.fillText(`${es((r.peso ?? 0) * 100, 1)}%`, x0 + rankW + nameW + pesoW, y)
      if (r.retorno !== null) {
        const frac = Math.min(1, Math.abs(r.retorno) / opts.escala)
        const len = frac * (barW / 2)
        ctx.fillStyle = r.retorno >= 0 ? GREEN : RED
        ctx.globalAlpha = 0.75
        ctx.fillRect(r.retorno >= 0 ? mid : mid - len, y - 5, Math.max(1, len), 10)
        ctx.globalAlpha = 1
        if (frac >= 1) {  // fuera de escala: marca en la punta
          ctx.fillStyle = INK
          ctx.fillRect(r.retorno >= 0 ? mid + len - 2 : mid - len, y - 6, 2, 12)
        }
      }
      ctx.fillStyle = tone(r.retorno)
      ctx.fillText(pct(r.retorno, 1), x0 + panelW, y)
      ctx.textAlign = 'left'
    })
    if (rows.length) {
      ctx.strokeStyle = '#bbbbbb'
      ctx.beginPath()
      ctx.moveTo(mid + 0.5, y0 + headH)
      ctx.lineTo(mid + 0.5, y0 + headH + rows.length * rowH)
      ctx.stroke()
    }
  })

  drawChart(ctx, d.mes, opts.chart, pad, H - pad - chartH, W - 2 * pad, chartH)
}

/** Acumulado desde el primer mes del video hasta el mes actual; ejes fijos para todo el video. */
function drawChart(ctx: CanvasRenderingContext2D, mes: string, ch: RentChart, X: number, Y: number, Wd: number, Ht: number) {
  const L = 52, R = 150, T = 28, B = 26
  const ms = ch.meses, cur = ms.indexOf(mes)
  if (cur < 0) return
  const keys = Object.keys(ch.series).filter((k) => ch.series[k].some((v) => v !== null))
  const vals = keys.flatMap((k) => ch.series[k].filter((v): v is number => v !== null))
  const lo0 = Math.min(0, ...vals), hi0 = Math.max(0, ...vals, 1e-9)
  const step = niceStep(hi0 - lo0 || 1)
  const yMin = Math.floor(lo0 / step) * step, yMax = Math.ceil(hi0 / step) * step
  const x = (i: number) => X + L + (i / Math.max(1, ms.length - 1)) * (Wd - L - R)
  const y = (v: number) => Y + T + (1 - (v - yMin) / (yMax - yMin || 1)) * (Ht - T - B)

  ctx.textAlign = 'left'
  ctx.fillStyle = INK
  ctx.font = `600 15px ${FONT}`
  ctx.fillText(`Rentabilidad acumulada desde ${mesLargo(ms[0])}`, X, Y + 8)
  // ejes
  ctx.font = `11px ${FONT}`
  for (let v = yMin; v <= yMax + step / 2; v += step) {
    ctx.strokeStyle = Math.abs(v) < 1e-9 ? 'rgba(0,0,0,0.45)' : 'rgba(0,0,0,0.12)'
    ctx.beginPath()
    ctx.moveTo(X + L, Math.round(y(v)) + 0.5)
    ctx.lineTo(X + Wd - R, Math.round(y(v)) + 0.5)
    ctx.stroke()
    ctx.fillStyle = MUTED
    ctx.textAlign = 'right'
    ctx.fillText(`${Number(v.toFixed(6)).toLocaleString('es-CL')}%`, X + L - 6, y(v))
  }
  ctx.textAlign = 'center'
  const years = new Set(ms.map((m) => m.slice(0, 4)))
  const every = years.size > 30 ? 5 : years.size > 14 ? 2 : 1
  ms.forEach((m, i) => {
    if (m.endsWith('-01') && Number(m.slice(0, 4)) % every === 0) ctx.fillText(m.slice(0, 4), x(i), Y + Ht - 8)
  })
  // líneas hasta el mes actual
  const colorOf = (k: string) => (k === 'total' ? INK : k === 'ipsa' ? IPSA_COLOR : AFP_COLOR[k] ?? DEAD)
  const nameOf = (k: string) => (k === 'ipsa' ? 'IPSA' : afpName(k))
  ctx.lineWidth = 2
  ctx.lineJoin = 'round'
  for (const k of keys) {
    const s = ch.series[k]
    ctx.strokeStyle = colorOf(k)
    ctx.globalAlpha = colorOf(k) === DEAD ? 0.6 : 1
    ctx.setLineDash(k === 'total' ? [6, 4] : [])
    ctx.beginPath()
    let pen = false
    for (let i = 0; i <= cur; i++) {
      const v = s[i]
      if (v === null) { pen = false; continue }
      if (pen) ctx.lineTo(x(i), y(v)); else ctx.moveTo(x(i), y(v))
      pen = true
    }
    ctx.stroke()
  }
  ctx.setLineDash([])
  ctx.globalAlpha = 1
  ctx.lineWidth = 1
  // punto y etiqueta en el mes actual (separadas al menos 15 px)
  const vivos = keys.filter((k) => ch.series[k][cur] !== null)
  const labels = vivos.map((k) => ({ k, v: ch.series[k][cur] as number, ly: y(ch.series[k][cur] as number) }))
    .sort((a, b) => a.ly - b.ly)
  for (let i = 1; i < labels.length; i++) labels[i].ly = Math.max(labels[i].ly, labels[i - 1].ly + 15)
  const over = labels.length ? labels[labels.length - 1].ly - (Y + Ht - B) : 0
  if (over > 0) labels.forEach((l) => { l.ly -= over })
  ctx.textAlign = 'left'
  ctx.font = `12px ${FONT}`
  for (const l of labels) {
    ctx.fillStyle = colorOf(l.k)
    ctx.beginPath()
    ctx.arc(x(cur), y(l.v), 4, 0, Math.PI * 2)
    ctx.fill()
    ctx.strokeStyle = '#ffffff'
    ctx.lineWidth = 2
    ctx.stroke()
    ctx.lineWidth = 1
    ctx.fillStyle = INK
    const t = `${nameOf(l.k)} ${signed(l.v, 1)}%`
    ctx.fillText(t, Math.min(x(cur) + 10, X + Wd - R + 10), l.ly)
  }
}

/** Graba en video los cuadros dibujados por `draw(i)`; cada uno queda `seg` segundos (el último, el doble).
 *  Devuelve null si se canceló. */
export async function grabarVideo(canvas: HTMLCanvasElement, n: number, draw: (i: number) => void, seg: number,
  progreso: (i: number) => void, cancelado: () => boolean): Promise<{ blob: Blob; ext: string } | null> {
  const mime = ['video/mp4;codecs=avc1.640033', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm']
    .find((t) => MediaRecorder.isTypeSupported(t)) ?? 'video/webm'
  draw(0)
  const rec = new MediaRecorder(canvas.captureStream(30), { mimeType: mime, videoBitsPerSecond: 8_000_000 })
  const chunks: Blob[] = []
  rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data) }
  const stopped = new Promise((res) => { rec.onstop = res })
  rec.start(1000)
  for (let i = 0; i < n && !cancelado(); i++) {
    draw(i)
    progreso(i)
    const hold = seg * 1000 * (i === n - 1 ? 2 : 1)
    const t0 = performance.now()
    // redibuja durante la espera para que el stream tenga cuadros aunque la imagen no cambie
    while (performance.now() - t0 < hold) {
      await new Promise((r) => setTimeout(r, 100))
      draw(i)
    }
  }
  rec.stop()
  await stopped
  if (cancelado()) return null
  return { blob: new Blob(chunks, { type: mime.split(';')[0] }), ext: mime.startsWith('video/mp4') ? 'mp4' : 'webm' }
}
