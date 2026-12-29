"""Catálogo de indicadores del módulo Macro (fuente de verdad de qué se descarga).

Cada entrada: (code, categoría, fuente, id en la fuente, modo de revisiones, nombre, nota).

Fuentes:
- calc:  calculada con otras series (macro.calculation); no se descarga.
- fred:  se baja de FRED/ALFRED a macro.observation.
- eodhd: ya está en eodhd.eod_price (Monedas e índices o bulk US); no se copia, se lee de ahí ("BOLSA:CÓDIGO").
- yahoo: lo que no está ni en FRED ni en EODHD (índice Russell 2000, ^RUT); se guarda en macro.observation.

Modos de revisiones (solo FRED):
- full:    se bajan todos los vintages de ALFRED (series mensuales/trimestrales que se revisan: empleo, IPC, PIB…).
           Permite reconstruir lo que se sabía en cada fecha.
- current: se baja el valor vigente y desde ahí se guarda cada revisión que aparezca (series que revisan toda su
           historia cada semana, como el NFCI, donde los vintages completos serían millones de filas).
- none:    series de mercado diarias que no se revisan (tasas, spreads, petróleo).

Lo que no está disponible gratis (ISM, Conference Board, ventas de casas usadas de NAR completas) está en
UNAVAILABLE con el sustituto usado.
"""
from __future__ import annotations

from dataclasses import dataclass

CATEGORIES = {
    "liquidity": "Política monetaria y liquidez",
    "labor": "Mercado laboral",
    "growth": "Crecimiento y actividad",
    "inflation": "Inflación",
    "rates": "Tasas y condiciones financieras",
    "fiscal": "Política fiscal y deuda",
    "fx": "Monedas y materias primas",
    "equity": "Mercado accionario",
    "reference": "Referencia",
    "analysis": "Análisis (calculados)",
}


@dataclass(frozen=True)
class Entry:
    code: str
    category: str
    source: str
    source_id: str
    vintage: str  # full | current | none
    name: str
    note: str = ""


E = Entry
CATALOG: list[Entry] = [
    # ---- A. Política monetaria y liquidez ---------------------------------------------------------------------------
    E("M2", "liquidity", "fred", "M2SL", "full", "Oferta monetaria M2"),
    E("M1", "liquidity", "fred", "M1SL", "full", "Oferta monetaria M1", "Cambio de definición en mayo-2020 (incluye ahorro): salto en la serie."),
    E("FED_ASSETS", "liquidity", "fred", "WALCL", "full", "Activos totales de la Fed (miércoles)"),
    E("RESERVES", "liquidity", "fred", "WRESBAL", "full", "Reservas bancarias en la Fed (semanal)"),
    E("ON_RRP", "liquidity", "fred", "RRPONTSYD", "none", "Repos reversos overnight (ON RRP)"),
    E("TGA", "liquidity", "fred", "WTREGEN", "full", "Cuenta General del Tesoro (TGA, promedio semanal)"),
    E("TGA_DAILY", "liquidity", "treasury", "dts_tga", "none", "Cuenta General del Tesoro, saldo diario (Daily Treasury Statement)",
      "Saldo de cierre de cada día hábil, millones de USD. La serie de FRED (TGA) es semanal; esta es diaria. Se publica al día hábil siguiente."),
    E("FED_FUNDS", "liquidity", "fred", "DFF", "none", "Tasa efectiva de fondos federales (diaria)"),
    E("IORB", "liquidity", "fred", "IORB", "none", "Interés sobre reservas (IORB)", "Existe desde 29-jul-2021; antes IOER (no incluido)."),
    E("DISCOUNT_RATE", "liquidity", "fred", "DPCREDIT", "none", "Tasa de descuento (crédito primario)"),
    E("MONETARY_BASE", "liquidity", "fred", "BOGMBASE", "full", "Base monetaria"),
    # ---- B. Mercado laboral -----------------------------------------------------------------------------------------
    E("INITIAL_CLAIMS", "labor", "fred", "ICSA", "full", "Solicitudes iniciales de subsidio de desempleo"),
    E("CONT_CLAIMS", "labor", "fred", "CCSA", "full", "Solicitudes continuas de subsidio"),
    E("PAYROLLS", "labor", "fred", "PAYEMS", "full", "Empleo no agrícola (nóminas)"),
    E("UNEMPLOYMENT", "labor", "fred", "UNRATE", "full", "Tasa de desempleo"),
    E("PARTICIPATION", "labor", "fred", "CIVPART", "full", "Tasa de participación laboral"),
    E("HOURLY_EARNINGS", "labor", "fred", "CES0500000003", "full", "Salario por hora promedio (sector privado)"),
    E("WEEKLY_HOURS", "labor", "fred", "AWHAETP", "full", "Horas semanales promedio (sector privado)"),
    E("JOLTS_OPENINGS", "labor", "fred", "JTSJOL", "full", "Vacantes JOLTS"),
    E("JOLTS_QUITS", "labor", "fred", "JTSQUR", "full", "Tasa de renuncias JOLTS"),
    E("ADP", "labor", "fred", "ADPMNUSNERSA", "full", "Empleo privado ADP", "Historia en FRED desde 2010."),
    E("U6", "labor", "fred", "U6RATE", "full", "Desempleo amplio U-6"),
    # ---- C. Crecimiento y actividad ---------------------------------------------------------------------------------
    E("REAL_GDP", "growth", "fred", "GDPC1", "full", "PIB real"),
    E("NOMINAL_GDP", "growth", "fred", "GDP", "full", "PIB nominal"),
    E("GDPNOW", "growth", "fred", "GDPNOW", "full", "GDPNow (Fed de Atlanta)", "Cada vintage es una actualización del nowcast."),
    E("PHILLY_FED", "growth", "fred", "GACDFSA066MSFRBPHI", "full", "Encuesta manufacturera Fed de Filadelfia (actividad general)",
      "Sustituto del ISM manufacturero (el ISM no está en FRED por licencia)."),
    E("EMPIRE_STATE", "growth", "fred", "GACDISA066MSFRBNY", "full", "Encuesta manufacturera Empire State (Fed de Nueva York)",
      "Sustituto del ISM manufacturero."),
    E("DALLAS_FED", "growth", "fred", "BACTSAMFRBDAL", "full", "Encuesta manufacturera Fed de Dallas (actividad general, Texas)",
      "Sustituto del ISM manufacturero. Desde 2004."),
    E("INDUSTRIAL_PROD", "growth", "fred", "INDPRO", "full", "Producción industrial"),
    E("CAPACITY_UTIL", "growth", "fred", "TCU", "full", "Utilización de capacidad"),
    E("RETAIL_SALES", "growth", "fred", "RSAFS", "full", "Ventas minoristas y de alimentos"),
    E("DURABLE_ORDERS", "growth", "fred", "DGORDER", "full", "Pedidos de bienes durables"),
    E("HOUSING_STARTS", "growth", "fred", "HOUST", "full", "Inicio de viviendas"),
    E("BUILDING_PERMITS", "growth", "fred", "PERMIT", "full", "Permisos de construcción"),
    E("EXISTING_HOME_SALES", "growth", "fred", "EXHOSLUSM495S", "current", "Ventas de casas usadas (NAR)",
      "FRED solo publica los últimos 12 meses por licencia de NAR."),
    E("NEW_HOME_SALES", "growth", "fred", "HSN1F", "full", "Ventas de casas nuevas"),
    E("CONSUMER_CONF_OECD", "growth", "fred", "CSCICP03USM665S", "current", "Confianza del consumidor (OCDE)",
      "Sustituto del índice de Conference Board (con licencia). La OCDE dejó de actualizarla en FRED: último dato ene-2024."),
    E("UMICH_SENTIMENT", "growth", "fred", "UMCSENT", "full", "Sentimiento del consumidor (U. de Michigan)"),
    E("LEADING_OECD", "growth", "fred", "USALOLITOAASTSAM", "current", "Indicador adelantado compuesto (OCDE)",
      "Sustituto del Leading Economic Index de Conference Board (con licencia)."),
    # ---- D. Inflación -------------------------------------------------------------------------------------------------
    E("CPI", "inflation", "fred", "CPIAUCSL", "full", "IPC"),
    E("CORE_CPI", "inflation", "fred", "CPILFESL", "full", "IPC subyacente"),
    E("PCE", "inflation", "fred", "PCEPI", "full", "Deflactor PCE"),
    E("CORE_PCE", "inflation", "fred", "PCEPILFE", "full", "Deflactor PCE subyacente"),
    E("PPI", "inflation", "fred", "PPIFIS", "full", "IPP demanda final"),
    E("BREAKEVEN_5Y", "inflation", "fred", "T5YIE", "none", "Inflación implícita a 5 años"),
    E("BREAKEVEN_10Y", "inflation", "fred", "T10YIE", "none", "Inflación implícita a 10 años"),
    E("INFL_5Y5Y", "inflation", "fred", "T5YIFR", "none", "Inflación esperada 5 años en 5 años"),
    E("WTI", "inflation", "fred", "DCOILWTICO", "none", "Petróleo WTI"),
    E("BRENT", "inflation", "fred", "DCOILBRENTEU", "none", "Petróleo Brent"),
    E("NATGAS", "inflation", "fred", "DHHNGSP", "none", "Gas natural Henry Hub"),
    # ---- E. Tasas y condiciones financieras ---------------------------------------------------------------------------
    E("UST_3M", "rates", "fred", "DGS3MO", "none", "Bono del Tesoro 3 meses"),
    E("UST_2Y", "rates", "fred", "DGS2", "none", "Bono del Tesoro 2 años"),
    E("UST_5Y", "rates", "fred", "DGS5", "none", "Bono del Tesoro 5 años"),
    E("UST_10Y", "rates", "fred", "DGS10", "none", "Bono del Tesoro 10 años"),
    E("UST_30Y", "rates", "fred", "DGS30", "none", "Bono del Tesoro 30 años"),
    E("TIPS_10Y", "rates", "fred", "DFII10", "none", "Tasa real TIPS 10 años"),
    E("TIPS_5Y", "rates", "fred", "DFII5", "none", "Tasa real TIPS 5 años"),
    E("SPREAD_10Y2Y", "rates", "fred", "T10Y2Y", "none", "Spread 10 años − 2 años"),
    E("SPREAD_10Y3M", "rates", "fred", "T10Y3M", "none", "Spread 10 años − 3 meses"),
    E("HY_SPREAD", "rates", "fred", "BAMLH0A0HYM2", "none", "Spread high yield (ICE BofA)", "FRED limita la historia de ICE a ~3 años."),
    E("IG_SPREAD", "rates", "fred", "BAMLC0A0CM", "none", "Spread grado de inversión (ICE BofA)", "FRED limita la historia de ICE a ~3 años."),
    E("BAA_SPREAD", "rates", "fred", "BAA10Y", "none", "Spread corporativo Baa (Moody's) − Tesoro 10 años",
      "Historia larga (desde 1986): sustituto de los spreads ICE para series largas y el puntaje de recesión."),
    E("AAA_SPREAD", "rates", "fred", "AAA10Y", "none", "Spread corporativo Aaa (Moody's) − Tesoro 10 años"),
    E("NFCI", "rates", "fred", "NFCI", "current", "Índice de condiciones financieras (Fed de Chicago)", "Revisa toda su historia cada semana."),
    E("SOFR", "rates", "fred", "SOFR", "none", "SOFR", "Existe desde abr-2018."),
    E("VIX", "rates", "eodhd", "INDX:VIX", "none", "VIX"),
    # ---- F. Fiscal ------------------------------------------------------------------------------------------------------
    E("BUDGET_BALANCE", "fiscal", "fred", "MTSDS133FMS", "full", "Superávit/déficit federal mensual"),
    E("FED_DEBT", "fiscal", "fred", "GFDEBTN", "full", "Deuda federal total"),
    E("DEBT_PUBLIC", "fiscal", "fred", "FYGFDPUN", "full", "Deuda federal en manos del público"),
    E("FOREIGN_HOLDINGS", "fiscal", "fred", "FDHBFIN", "full", "Bonos del Tesoro en manos extranjeras"),
    E("INTEREST_EXPENSE", "fiscal", "fred", "A091RC1Q027SBEA", "full", "Pago de intereses del gobierno federal"),
    E("RECEIPTS", "fiscal", "fred", "MTSR133FMS", "full", "Ingresos federales mensuales"),
    E("OUTLAYS", "fiscal", "fred", "MTSO133FMS", "full", "Gastos federales mensuales"),
    # ---- G. Monedas y materias primas (EODHD, ya en la base) -------------------------------------------------------------
    E("DXY", "fx", "eodhd", "INDX:DXY", "none", "Índice dólar DXY"),
    E("EURUSD", "fx", "eodhd", "FOREX:EURUSD", "none", "EUR/USD"),
    E("USDJPY", "fx", "eodhd", "FOREX:USDJPY", "none", "USD/JPY"),
    E("USDCNY", "fx", "eodhd", "FOREX:USDCNY", "none", "USD/CNY"),
    E("USDCHF", "fx", "eodhd", "FOREX:USDCHF", "none", "USD/CHF"),
    E("USDCLP", "fx", "eodhd", "FOREX:USDCLP", "none", "USD/CLP"),
    E("GOLD", "fx", "eodhd", "FOREX:XAUUSD", "none", "Oro (XAU/USD)"),
    E("SILVER", "fx", "eodhd", "FOREX:XAGUSD", "none", "Plata (XAG/USD)"),
    E("COPPER", "fx", "eodhd", "INDX:BCOMHG", "none", "Cobre (Bloomberg Copper Subindex)", "Índice, no precio por libra."),
    # ---- H. Mercado accionario (EODHD) -------------------------------------------------------------------------------------
    E("SP500", "equity", "eodhd", "INDX:GSPC", "none", "S&P 500"),
    E("NASDAQ100", "equity", "eodhd", "INDX:NDX", "none", "Nasdaq 100"),
    E("DOW", "equity", "eodhd", "INDX:DJI", "none", "Dow Jones Industrial"),
    E("RUSSELL2000", "equity", "yahoo", "^RUT", "none", "Russell 2000 (índice)", "De Yahoo: EODHD no tiene el índice (licencia FTSE Russell). Cierre diario."),
    E("RUSSELL2000_ETF", "equity", "eodhd", "US:IWM", "none", "Russell 2000 vía ETF IWM", "Precio del ETF que replica el índice."),
    # ---- Referencia ----------------------------------------------------------------------------------------------------------
    E("NBER_RECESSION", "reference", "fred", "USREC", "current", "Recesiones NBER (1 = en recesión)",
      "Para validar el puntaje de riesgo de recesión; NBER fecha las recesiones con meses de retraso."),
]

# Series calculadas a partir de otras (fuente «calc»): no se descargan; sus valores viven en macro.calculation.
CATALOG += [
    E("NET_LIQUIDITY", "analysis", "calc", "NET_LIQUIDITY", "none", "Liquidez neta (proxy)",
      "Activos de la Fed − TGA − ON RRP, en miles de millones de USD. Es una aproximación analítica, NO una medida oficial de dinero."),
    E("ISM_MFG_PMI", "growth", "calc", "ISM_MFG_PMI", "none", "ISM manufacturero (PMI)",
      "Valor publicado cada mes, del calendario económico de EODHD (desde 2019). 50 = sin cambio. Sin vintages."),
    E("ISM_SERVICES_PMI", "growth", "calc", "ISM_SERVICES_PMI", "none", "ISM de servicios (PMI)",
      "Valor publicado cada mes, del calendario económico de EODHD (desde 2019). 50 = sin cambio. Sin vintages."),
    E("SP500_BREADTH", "equity", "calc", "SP500_BREADTH", "none", "Amplitud del S&P 500: % de miembros sobre su media de 200 días",
      "Con los miembros de cada fecha (EODHD GSPC.INDX). Cálculos: PCT_ABOVE_50, AD_LINE, AD_NET, NEW_HIGHS, NEW_LOWS, NET_HIGHS, COVERAGE, MEMBERS. "
      "Cobertura < 80 % antes de ~2018: faltan precios de empresas que salieron del índice."),
    E("PUT_CALL", "equity", "calc", "PUT_CALL", "none", "Razón put/call de SPY (volumen; cadenas de Yahoo)",
      "Cálculos: SPY_OI, SECTORS_VOL, SECTORS_OI, SPY_VOL_MA5. Captura de las 15:45 NY (volumen parcial del día). No es el put/call total de Cboe. Desde dic-2026."),
    E("SP500_VALUATION", "equity", "calc", "SP500_VALUATION", "none", "S&P 500: P/E forward agregado (fichas de EODHD)",
      "Foto de las fichas fundamentales de los miembros actuales; un punto por cada foto nueva. Cálculos: TRAILING_PE, EARNINGS_YIELD, ERP_NOMINAL, ERP_REAL, "
      "REVISION_30D, REVISION_90D, REVISION_UP_SHARE, BUYBACK_YIELD, DIVIDEND_YIELD, COVERAGE. Historia desde dic-2026."),
    E("REGIONAL_PMI", "analysis", "calc", "REGIONAL_PMI", "none", "Índice manufacturero regional compuesto (sustituto del ISM)",
      "Promedio simple de las encuestas manufactureras de los Fed de Nueva York, Filadelfia y Dallas (índices de difusión, 0 = sin cambio), "
      "exigiendo al menos 2. NO es el ISM (50 = sin cambio) ni está calibrado a él; Richmond y Kansas City no están en FRED."),
    E("DEBT_GDP", "analysis", "calc", "DEBT_GDP", "none", "Deuda federal total / PIB nominal (%)"),
    E("DEBT_PUBLIC_GDP", "analysis", "calc", "DEBT_PUBLIC_GDP", "none", "Deuda federal en manos del público / PIB nominal (%)"),
    E("DEFICIT_GDP", "analysis", "calc", "DEFICIT_GDP", "none", "Déficit fiscal (12 meses) / PIB nominal (%)", "Negativo = déficit."),
    E("INTEREST_RECEIPTS", "analysis", "calc", "INTEREST_RECEIPTS", "none", "Intereses de la deuda / ingresos federales (%)"),
    E("GROWTH_SCORE", "analysis", "calc", "GROWTH_SCORE", "none", "Régimen: puntaje de crecimiento (z)"),
    E("INFLATION_SCORE", "analysis", "calc", "INFLATION_SCORE", "none", "Régimen: puntaje de inflación (z)"),
    E("REGIME", "analysis", "calc", "REGIME", "none", "Régimen económico (1 Goldilocks, 2 Reflación, 3 Estanflación, 4 Recesión)"),
    E("RECESSION_SCORE", "analysis", "calc", "RECESSION_SCORE", "none", "Puntaje de riesgo de recesión (0–100; NO es una probabilidad)"),
]

UNAVAILABLE = [
    ("ISM manufacturero y de servicios (antes de 2019)", "Licencia de ISM; no está en FRED desde 2016 y EODHD parte en 2019", "REGIONAL_PMI (NY, Filadelfia, Dallas), PHILLY_FED, EMPIRE_STATE"),
    ("Consumer Confidence (Conference Board)", "Licencia de Conference Board", "CONSUMER_CONF_OECD"),
    ("Leading Economic Index (Conference Board)", "Licencia de Conference Board", "LEADING_OECD"),
    ("Ventas de casas usadas completas (NAR)", "FRED muestra solo 12 meses", "EXISTING_HOME_SALES (12 meses)"),
    ("Emisión del Tesoro", "Treasury Fiscal Data (fase 5)", "—"),
    ("Put/call del mercado total (Cboe)", "Sin API gratuita fiable", "Put/call de SPY y sectores con las cadenas de Yahoo"),
]

BY_CODE = {e.code: e for e in CATALOG}  # (después de agregar las calculadas)
assert len(BY_CODE) == len(CATALOG), "código repetido en el catálogo"
assert all(e.category in CATEGORIES for e in CATALOG)
assert all(e.vintage in ("full", "current", "none") for e in CATALOG)
