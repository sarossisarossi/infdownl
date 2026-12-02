// Validadores de la carga manual. Espejo de app/store/manual_validation.py: el backend
// siempre vuelve a validar, esto solo da el mensaje antes de enviar.

/** Número con coma o punto decimal y SIN separador de miles. Devuelve null si no es válido. */
export function parseDecimalStrict(v: string): number | null {
  const s = v.trim()
  if (!/^\d+([.,]\d+)?$/.test(s)) return null
  const n = Number(s.replace(',', '.'))
  return Number.isFinite(n) ? n : null
}

const NEMO_RE = /^[A-Z0-9][A-Z0-9_.-]*$/
const CURRENCY_RE = /^[A-Z]{2,4}$/
const MIN_DATE = '1900-01-01'
const MAX_DATE = '2100-12-31'
export const OTHER_ASSET_TYPES = ['exchange_other', 'spinoff', 'merger']

export function normalizeNemo(raw: string): string {
  return raw.trim().toUpperCase().replace(/[ _]+/g, '_')
}

export function nemoError(raw: string, what = 'Ticker'): string | null {
  const n = normalizeNemo(raw)
  if (!n) return `${what}: es obligatorio`
  if (n.length > 30) return `${what} '${n}': máximo 30 caracteres`
  if (!NEMO_RE.test(n)) return `${what} '${n}': solo letras, números, guion, punto y guion bajo`
  return null
}

export function currencyError(raw: string): string | null {
  const c = raw.trim().toUpperCase()
  if (!c) return null
  return CURRENCY_RE.test(c) ? null : `Moneda '${raw}': use un código de 2 a 4 letras (CLP, USD, EUR, UF)`
}

/** Montos opcionales: vacío es válido. */
export function amountError(raw: string, what: string): string | null {
  if (!raw.trim()) return null
  return parseDecimalStrict(raw) === null
    ? `${what}: número con coma o punto decimal, sin separador de miles ni signo`
    : null
}

export function datesError(fecLim: string, fecPago: string): string | null {
  if (!fecLim) return 'fec_lim: es obligatoria'
  if (fecLim < MIN_DATE || fecLim > MAX_DATE) return 'fec_lim: fuera del rango 1900-2100'
  if (fecPago) {
    if (fecPago < MIN_DATE || fecPago > MAX_DATE) return 'fec_pago: fuera del rango 1900-2100'
    if (fecPago < fecLim) return 'fec_pago es anterior a fec_lim'
  }
  return null
}

export interface LegInput {
  counterparty: string
  ratioNew: string
  ratioOld: string
}

/** Todos los problemas del formulario de acción corporativa (lista vacía = válido). */
export function actionProblems(f: {
  nemo: string
  actionType: string
  descrip: string
  fecLim: string
  fecPago: string
  legs: LegInput[]
}): string[] {
  const out: string[] = []
  const e0 = nemoError(f.nemo, 'Ticker origen')
  if (e0) out.push(e0)
  if (!f.descrip.trim()) out.push('Descripción: es obligatoria')
  else if (f.descrip.trim().length > 200) out.push('Descripción: máximo 200 caracteres')
  const de = datesError(f.fecLim, f.fecPago)
  if (de) out.push(de)
  const origin = normalizeNemo(f.nemo)
  const seen = new Set<string>()
  f.legs.forEach((l, i) => {
    const n = `Serie ${i + 1}`
    const ce = nemoError(l.counterparty, `${n}: contraparte`)
    if (ce) out.push(ce)
    else {
      const cp = normalizeNemo(l.counterparty)
      if (OTHER_ASSET_TYPES.includes(f.actionType) && cp === origin)
        out.push(`${n}: la contraparte no puede ser el mismo ticker en '${f.actionType}'`)
      if (seen.has(cp)) out.push(`${n}: la contraparte ${cp} está repetida`)
      seen.add(cp)
    }
    const rn = parseDecimalStrict(l.ratioNew)
    const ro = parseDecimalStrict(l.ratioOld)
    if (rn === null || rn <= 0) out.push(`${n}: ratio nuevo debe ser un número mayor que 0`)
    if (ro === null || ro <= 0) out.push(`${n}: ratio anterior debe ser un número mayor que 0`)
  })
  return out
}

/** Problemas del formulario de dividendo. */
export function dividendProblems(f: {
  nemo: string
  known: string[]
  descrip: string
  fecLim: string
  fecPago: string
  declaredAmount: string
  currency: string
  paidAmount: string
}): string[] {
  const out: string[] = []
  const e0 = nemoError(f.nemo)
  if (e0) out.push(e0)
  else if (!f.known.map(normalizeNemo).includes(normalizeNemo(f.nemo)))
    out.push(`Ticker '${normalizeNemo(f.nemo)}' no existe: créelo primero en "Crear ticker"`)
  if (!f.descrip.trim()) out.push('Descripción: es obligatoria')
  const de = datesError(f.fecLim, f.fecPago)
  if (de) out.push(de)
  const a1 = amountError(f.declaredAmount, 'Monto declarado')
  if (a1) out.push(a1)
  const a2 = amountError(f.paidAmount, 'Monto pagado (CLP)')
  if (a2) out.push(a2)
  const ce = currencyError(f.currency)
  if (ce) out.push(ce)
  if (f.declaredAmount.trim() && !f.currency.trim()) out.push('Monto declarado: indique también la moneda')
  if (!f.declaredAmount.trim() && !f.paidAmount.trim()) out.push('Indique al menos un monto (declarado o pagado)')
  return out
}
