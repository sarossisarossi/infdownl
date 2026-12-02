import { describe, expect, it } from 'vitest'
import {
  actionProblems,
  amountError,
  currencyError,
  datesError,
  dividendProblems,
  nemoError,
  normalizeNemo,
  parseDecimalStrict,
} from './manualValidation'

describe('parseDecimalStrict', () => {
  it('acepta coma o punto decimal', () => {
    expect(parseDecimalStrict('0,1285300832')).toBe(0.1285300832)
    expect(parseDecimalStrict('0.002775915')).toBe(0.002775915)
    expect(parseDecimalStrict(' 99999 ')).toBe(99999)
    expect(parseDecimalStrict('1')).toBe(1)
  })
  it('rechaza separador de miles, signos, vacío y texto', () => {
    for (const bad of ['1.234,5', '1,234.5', '1.234.567', '1,2,3', '', ' ', '-1', '+1', '1e3', 'abc', '1,', ',5', 'NaN', 'Infinity'])
      expect(parseDecimalStrict(bad), bad).toBeNull()
  })
})

describe('nemo', () => {
  it('normaliza como el backend', () => {
    expect(normalizeNemo(' chile-s ')).toBe('CHILE-S')
    expect(normalizeNemo('SM-CHILE B')).toBe('SM-CHILE_B')
  })
  it('valida', () => {
    expect(nemoError('CHILE-T')).toBeNull()
    for (const bad of ['', '  ', '-X', 'CH$', 'CHILÉ', 'A'.repeat(31)]) expect(nemoError(bad), bad).not.toBeNull()
  })
})

describe('moneda, montos y fechas', () => {
  it('moneda', () => {
    expect(currencyError('')).toBeNull()
    expect(currencyError('usd')).toBeNull()
    expect(currencyError('US$')).not.toBeNull()
  })
  it('monto opcional', () => {
    expect(amountError('', 'm')).toBeNull()
    expect(amountError('0,5', 'm')).toBeNull()
    expect(amountError('1.000,5', 'm')).not.toBeNull()
  })
  it('fechas', () => {
    expect(datesError('2013-01-03', '')).toBeNull()
    expect(datesError('2012-11-29', '2013-01-03')).toBeNull()
    expect(datesError('2013-01-03', '2012-11-29')).toContain('anterior')
    expect(datesError('', '')).not.toBeNull()
    expect(datesError('1800-01-01', '')).not.toBeNull()
  })
})

const action = (over = {}) => ({
  nemo: 'CHILE-S', actionType: 'exchange_other', descrip: 'CONVERSION', fecLim: '2013-01-03', fecPago: '',
  legs: [{ counterparty: 'CHILE', ratioNew: '1', ratioOld: '1' }], ...over,
})

describe('actionProblems', () => {
  it('válido', () => expect(actionProblems(action())).toEqual([]))
  it('dos series válidas', () =>
    expect(actionProblems(action({ nemo: 'HF', legs: [
      { counterparty: 'HF-A', ratioNew: '1', ratioOld: '1' },
      { counterparty: 'HF-B', ratioNew: '99999', ratioOld: '1' },
    ] }))).toEqual([]))
  it('contraparte igual al origen en canje', () =>
    expect(actionProblems(action({ legs: [{ counterparty: 'chile-s', ratioNew: '1', ratioOld: '1' }] }))[0]).toContain('mismo ticker'))
  it('split sí puede apuntar al mismo ticker', () =>
    expect(actionProblems(action({ actionType: 'forward_split', legs: [{ counterparty: 'CHILE-S', ratioNew: '10', ratioOld: '1' }] }))).toEqual([]))
  it('ratio inválido, cero y con miles', () => {
    for (const r of ['0', 'x', '1.000,5', ''])
      expect(actionProblems(action({ legs: [{ counterparty: 'CHILE', ratioNew: r, ratioOld: '1' }] })).length, r).toBeGreaterThan(0)
  })
  it('contraparte repetida y fecha de pago anterior', () => {
    const p = actionProblems(action({ fecPago: '2012-01-01', legs: [
      { counterparty: 'CHILE', ratioNew: '1', ratioOld: '1' },
      { counterparty: 'chile', ratioNew: '2', ratioOld: '1' },
    ] }))
    expect(p.some((x) => x.includes('repetida'))).toBe(true)
    expect(p.some((x) => x.includes('anterior'))).toBe(true)
  })
})

const div = (over = {}) => ({
  nemo: 'CHILE', known: ['CHILE'], descrip: 'DIV', fecLim: '2000-01-01', fecPago: '',
  declaredAmount: '', currency: 'CLP', paidAmount: '1,5', ...over,
})

describe('dividendProblems', () => {
  it('válido', () => expect(dividendProblems(div())).toEqual([]))
  it('ticker inexistente', () => expect(dividendProblems(div({ nemo: 'NOEXISTE' }))[0]).toContain('no existe'))
  it('monto declarado exige moneda', () =>
    expect(dividendProblems(div({ declaredAmount: '0,01', currency: '' }))).toContain('Monto declarado: indique también la moneda'))
  it('requiere algún monto', () => expect(dividendProblems(div({ paidAmount: '' })).length).toBeGreaterThan(0))
  it('monto con miles', () => expect(dividendProblems(div({ paidAmount: '1.234,5' })).length).toBeGreaterThan(0))
})
