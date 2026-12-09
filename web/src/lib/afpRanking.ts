// Ranking de acciones por AFP: cálculo de filas (compartido por la pantalla y la exportación) y dibujo en canvas.
import type { AfpRanking, AfpRankingPanel } from './api'

export type Medida = 'monto' | 'pct_fondo' | 'pct_acc' | 'activo_ind' | 'activo_prom'
export type Modo = 'todas' | 'mayores' | 'menores'

export const MEDIDA_LABEL: Record<Medida, string> = {
  monto: 'Monto (millones de $)',
  pct_fondo: '% del fondo',
  pct_acc: '% de la cartera en acciones',
  activo_ind: 'Peso activo vs industria sin ella (pp)',
  activo_prom: 'Peso activo vs promedio de las AFP (pp)',
}
export const isActivo = (m: Medida) => m === 'activo_ind' || m === 'activo_prom'

// Códigos de AFP según el manual de la base (docchist.pdf, nota (a)).
export const AFP_NAMES: Record<string, string> = {
  apo: 'Aporta', arm: 'Armoniza', bsa: 'Bansander', cap: 'Capital', cup: 'Cuprum', fom: 'Fomenta', fut: 'Futuro',
  hab: 'Habitat', mag: 'Magister', mod: 'Modelo', pli: 'PlanVital', prt: 'Protección', prv: 'Provida', qua: 'Qualitas',
  sta: 'Santa María', sum: 'Summa', uni: 'Unión', uno: 'Uno', val: 'Valora',
}
export const afpName = (a: string) => (a === 'total' ? 'Total AFP' : AFP_NAMES[a] ?? a)

const MESES = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
export const mesLargo = (ym: string) => `${MESES[Number(ym.slice(5, 7)) - 1]} ${ym.slice(0, 4)}`
export const fmtMM = (v: number) => (v / 1e6).toLocaleString('es-CL', { maximumFractionDigits: 0 })
export const fmtPct = (v: number) => `${v.toLocaleString('es-CL', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%`
const fmtPp = (v: number) => `${v > 0 ? '+' : ''}${v.toLocaleString('es-CL', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
export const fmtValue = (v: number, m: Medida) => (m === 'monto' ? fmtMM(v) : isActivo(m) ? fmtPp(v) : fmtPct(v))

/** Color estable por acción (sigue a la acción de un gráfico a otro y de un mes a otro). */
export function stockColor(nemo: string): string {
  let h = 0
  for (const ch of nemo) h = (h * 31 + ch.charCodeAt(0)) % 360
  return `hsl(${h} 55% 52%)`
}

export interface Row { nemo: string; emisor: string | null; rank: number; v: number; inversion: number }

/** Filas de un gráfico, ya ordenadas y recortadas según el modo. */
export function panelRows(p: AfpRankingPanel, medida: Medida, modo: Modo, n: number): Row[] {
  let all: Row[]
  if (isActivo(medida)) {
    if (p.afp === 'total' && medida === 'activo_ind') return []
    const key = medida === 'activo_ind' ? 'bench_ind' : 'bench_prom'
    all = [...p.items, ...p.faltantes].map((it) => ({
      nemo: it.nemo, emisor: it.emisor, inversion: it.inversion, rank: 0,
      v: (p.total_acc ? (it.inversion / p.total_acc) * 100 : 0) - (it[key] ?? 0),
    })).sort((a, b) => b.v - a.v)
  } else {
    const den = medida === 'pct_fondo' ? p.total_fondo : medida === 'pct_acc' ? p.total_acc : 1
    all = p.items.map((it) => ({
      nemo: it.nemo, emisor: it.emisor, inversion: it.inversion, rank: 0,
      v: medida === 'monto' ? it.inversion : den ? (it.inversion / den) * 100 : 0,
    }))
  }
  all.forEach((r, i) => { r.rank = i + 1 })
  return modo === 'mayores' ? all.slice(0, n) : modo === 'menores' ? all.slice(-n) : all
}

/** Máximo |valor| para la escala común (en monto, sin el total, que es mucho mayor). */
export function commonScale(d: AfpRanking, medida: Medida, modo: Modo, n: number): number {
  const panels = medida === 'monto' ? d.afps : [...d.afps, d.total]
  return Math.max(1e-9, ...panels.flatMap((p) => panelRows(p, medida, modo, n).map((r) => Math.abs(r.v))))
}

export const panelSubtitle = (p: AfpRankingPanel) =>
  `Fondo ${fmtMM(p.total_fondo)} MM$ · acciones ${fmtMM(p.total_acc)} MM$` +
  (p.total_fondo ? ` (${fmtPct((p.total_acc / p.total_fondo) * 100)})` : '')

export const activoText = (p: AfpRankingPanel) => [
  p.activo_ind !== null ? `vs industria ${fmtPct(p.activo_ind)}` : null,
  p.activo_prom !== null ? `vs promedio ${fmtPct(p.activo_prom)}` : null,
].filter(Boolean).join(' · ')

// ----------------------------------------------------------------------------------- canvas (exportación)
export const LAYOUT = { panelW: 270, gap: 14, pad: 24, titleH: 64, headH: 62, rowH: 19 }

/** Orden fijo de AFP para una animación: las vigentes al final del rango primero (por tamaño en
 *  ese mes) y luego las que desaparecieron, de la más reciente a la más antigua. Así cada AFP
 *  queda en el mismo lugar en todos los cuadros, aunque deje de existir. */
export function ordenFijo(frames: AfpRanking[]): string[] {
  const ult = new Map<string, { i: number; acc: number }>()
  frames.forEach((d, i) => d.afps.forEach((p) => ult.set(p.afp, { i, acc: p.total_acc })))
  return [...ult.entries()].sort(([, a], [, b]) => b.i - a.i || b.acc - a.acc).map(([a]) => a)
}

export function canvasSize(frames: AfpRanking[], medida: Medida, modo: Modo, n: number, orden?: string[]) {
  const panels = orden ? orden.length + 1 : Math.max(...frames.map((d) => d.afps.length + 1))
  const rows = Math.max(1, ...frames.flatMap((d) => [...d.afps, d.total].map((p) => panelRows(p, medida, modo, n).length)))
  const { panelW, gap, pad, titleH, headH, rowH } = LAYOUT
  // dimensiones pares (los códecs de video las piden)
  const even = (x: number) => Math.ceil(x / 2) * 2
  return { width: even(pad * 2 + panels * panelW + (panels - 1) * gap), height: even(pad * 2 + titleH + headH + rows * rowH + 24) }
}

/** Dibuja un mes completo: todos los gráficos con todas sus filas. */
export function drawFrame(ctx: CanvasRenderingContext2D, d: AfpRanking, medida: Medida, modo: Modo, n: number,
  escala: number | null, title: string, orden?: string[]) {
  const { panelW, gap, pad, titleH, headH, rowH } = LAYOUT
  const W = ctx.canvas.width, H = ctx.canvas.height
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, W, H)
  ctx.textBaseline = 'middle'
  ctx.fillStyle = '#191919'
  ctx.font = '600 26px system-ui, sans-serif'
  ctx.fillText(`Fondo ${d.fondo} · ${mesLargo(d.mes)}`, pad, pad + 16)
  ctx.font = '15px system-ui, sans-serif'
  ctx.fillStyle = '#666666'
  ctx.fillText(title, pad, pad + 44)
  const activo = isActivo(medida)
  const porAfp = new Map(d.afps.map((p) => [p.afp, p]))
  const slots: (AfpRankingPanel | string)[] = orden ? orden.map((a) => porAfp.get(a) ?? a) : d.afps
  ;[...slots, d.total].forEach((p, k) => {
    const x0 = pad + k * (panelW + gap), y0 = pad + titleH
    if (typeof p === 'string') {
      // AFP que no existe este mes: conserva su lugar, vacío
      ctx.fillStyle = '#bbbbbb'
      ctx.font = '600 16px system-ui, sans-serif'
      ctx.fillText(afpName(p), x0, y0 + 10)
      ctx.font = '11px system-ui, sans-serif'
      ctx.fillText('Sin cartera este mes', x0, y0 + 30, panelW)
      return
    }
    if (p.afp === 'total') {
      ctx.fillStyle = '#f3f3f3'
      ctx.fillRect(x0 - 6, y0 - 6, panelW + 12, H - y0 - pad + 12)
    }
    ctx.fillStyle = '#191919'
    ctx.font = '600 16px system-ui, sans-serif'
    ctx.fillText(afpName(p.afp), x0, y0 + 10)
    ctx.fillStyle = '#666666'
    ctx.font = '11px system-ui, sans-serif'
    ctx.fillText(panelSubtitle(p), x0, y0 + 30, panelW)
    const act = activoText(p)
    if (act) ctx.fillText(`Inversión activa ${act}`, x0, y0 + 46, panelW)
    const rows = panelRows(p, medida, modo, n)
    const max = (p.afp === 'total' && medida === 'monto') || escala === null
      ? Math.max(1e-9, ...rows.map((r) => Math.abs(r.v))) : escala
    const nameW = 78, rankW = 24, valW = 58
    const barX = x0 + rankW + nameW, barW = panelW - rankW - nameW - valW
    const mid = activo ? barX + barW / 2 : barX
    ctx.font = '12px system-ui, sans-serif'
    rows.forEach((r, i) => {
      const y = y0 + headH + i * rowH + rowH / 2
      ctx.fillStyle = '#999999'
      ctx.textAlign = 'right'
      ctx.fillText(String(r.rank), x0 + rankW - 4, y)
      ctx.textAlign = 'left'
      ctx.fillStyle = '#191919'
      ctx.fillText(r.nemo, x0 + rankW, y, nameW - 4)
      const len = (Math.min(1, Math.abs(r.v) / max)) * (activo ? barW / 2 : barW)
      ctx.fillStyle = stockColor(r.nemo)
      const bx = activo && r.v < 0 ? mid - len : mid
      ctx.fillRect(bx, y - 6, Math.max(1, len), 12)
      ctx.fillStyle = '#191919'
      ctx.textAlign = 'right'
      ctx.fillText(fmtValue(r.v, medida), x0 + panelW, y)
      ctx.textAlign = 'left'
    })
    if (activo && rows.length) {
      ctx.strokeStyle = '#bbbbbb'
      ctx.beginPath()
      ctx.moveTo(mid + 0.5, y0 + headH)
      ctx.lineTo(mid + 0.5, y0 + headH + rows.length * rowH)
      ctx.stroke()
    }
  })
}
