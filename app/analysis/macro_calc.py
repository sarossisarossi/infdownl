"""Cálculos derivados del módulo Macro (variaciones, medias, liquidez neta, razones fiscales, retornos de mercado).

Se guardan en macro.calculation con su calculation_version, separados de las observaciones crudas. Reproducibles: cada
cálculo es una función pura de series. Estos cálculos usan el valor vigente hoy de cada serie (descriptivo). Para
simulaciones históricas (régimen, riesgo de recesión) se usa macro_data.Vintage.asof, que respeta la fecha de
publicación y las revisiones.

Versión 1.
"""
from __future__ import annotations

import time as _time
from collections.abc import Callable
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
from psycopg2.extras import execute_values
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.analysis import macro_data as D
from app.ingest.macro_catalog import BY_CODE

VERSION = 1


def lag_days(s: pd.Series, days: int) -> pd.Series:
    """Valor de la serie `days` días antes de cada fecha (último dato conocido hasta entonces)."""
    if s.empty:
        return s
    idx = pd.DatetimeIndex(s.index).astype("datetime64[ns]")
    left = pd.DataFrame({"t": idx - pd.Timedelta(days=days)}).reset_index(drop=True)
    right = pd.DataFrame({"t": idx, "v": s.values})
    m = pd.merge_asof(left, right, on="t", direction="backward")
    return pd.Series(m["v"].values, index=s.index)


def chg_days(s: pd.Series, days: int) -> pd.Series:
    return (s - lag_days(s, days)).dropna()


def pct_days(s: pd.Series, days: int) -> pd.Series:
    return ((s / lag_days(s, days) - 1.0) * 100.0).dropna()


def annualized(s: pd.Series, periods: int, per_year: int) -> pd.Series:
    return (((s / s.shift(periods)) ** (per_year / periods) - 1.0) * 100.0).dropna()


def yoy(s: pd.Series, n: int = 12) -> pd.Series:
    return D.yoy(s, n).dropna()


def mom(s: pd.Series) -> pd.Series:
    return ((s / s.shift(1) - 1.0) * 100.0).dropna()


def sahm(u: pd.Series) -> pd.Series:
    """Regla de Sahm: promedio móvil de 3 meses del desempleo menos su mínimo de los 12 meses anteriores (pp)."""
    ma = u.rolling(3).mean()
    return (ma - ma.shift(1).rolling(12).min()).dropna()


def month_end_returns(s: pd.Series, months: int) -> pd.Series:
    m = D.monthly(s, "last")
    return ((m / m.shift(months) - 1.0) * 100.0).dropna()


def net_liquidity(assets_mn: pd.Series, tga_mn: pd.Series, rrp_bn: pd.Series) -> pd.Series:
    """Liquidez neta en miles de millones de USD: activos de la Fed (miércoles) − TGA − ON RRP del mismo día.
    Proxy analítico, no una medida oficial."""
    idx = assets_mn.index
    tga = tga_mn.reindex(idx, method="nearest", tolerance=pd.Timedelta(days=3))
    rrp = rrp_bn.reindex(idx, method="ffill", tolerance=pd.Timedelta(days=10))
    if len(rrp_bn):
        rrp[idx < rrp_bn.index.min()] = 0.0  # el programa empezó en 2013: antes no había RRP. Un hueco posterior NO es cero.
    return (assets_mn / 1000.0 - tga / 1000.0 - rrp).dropna()


def ratio_quarterly(num_mn: pd.Series, gdp_bn: pd.Series) -> pd.Series:
    """num (millones) / PIB nominal anualizado (miles de millones) en la misma fecha de trimestre, en %."""
    df = pd.concat([num_mn, gdp_bn], axis=1, keys=["n", "g"]).dropna()
    return (df["n"] / (df["g"] * 1000.0) * 100.0)


def deficit_gdp(balance_mn: pd.Series, gdp_bn: pd.Series) -> pd.Series:
    r12 = balance_mn.rolling(12).sum().dropna()
    g = gdp_bn.reindex(r12.index, method="ffill")
    return (r12 / (g * 1000.0) * 100.0).dropna()


def interest_receipts(interest_bn: pd.Series, receipts_mn: pd.Series) -> pd.Series:
    r12 = (receipts_mn.rolling(12).sum() / 1000.0).dropna()  # miles de millones
    r = r12.reindex(interest_bn.index + pd.DateOffset(months=2), method="ffill")
    r.index = interest_bn.index
    return (interest_bn / r * 100.0).dropna()


# (indicador, código de cálculo, descripción, unidad, función(S) -> Serie). S[codigo] = serie vigente.
Spec = tuple[str, str, str, str, Callable[[Callable[[str], pd.Series]], pd.Series]]


def regional_pmi(*series: pd.Series, min_n: int = 2) -> pd.Series:
    """Promedio simple, mes a mes, de las encuestas manufactureras regionales disponibles (mínimo `min_n`). Son índices de
    difusión comparables en escala (0 = sin cambio); no se normalizan, así no hay información del futuro en el cálculo."""
    m = [D.monthly(s, "last") for s in series if len(s)]
    if not m:
        return pd.Series(dtype=float)
    df = pd.concat(m, axis=1)
    return df.mean(axis=1)[df.count(axis=1) >= min_n].dropna()


def tga_level(daily: pd.Series, weekly_avg: pd.Series) -> pd.Series:
    """TGA para restar a los activos de la Fed (saldo del miércoles): saldo diario del Tesoro desde oct-2005; antes, el
    promedio semanal de FRED (WTREGEN), que es lo único disponible."""
    if daily.empty:
        return weekly_avg
    return pd.concat([weekly_avg[weekly_avg.index < daily.index.min()], daily]).sort_index()


def specs() -> list[Spec]:
    L: list[Spec] = []

    def add(ind, code, desc, unit, fn):
        L.append((ind, code, desc, unit, fn))

    # A. Liquidez
    add("M2", "YOY", "Variación anual de M2", "%", lambda S: yoy(S("M2")))
    add("M2", "MOM", "Variación mensual de M2", "%", lambda S: mom(S("M2")))
    add("FED_ASSETS", "YOY", "Variación anual de los activos de la Fed", "%", lambda S: pct_days(S("FED_ASSETS"), 364))
    add("RESERVES", "CHG_4W", "Cambio de las reservas bancarias en 4 semanas", "millones USD", lambda S: S("RESERVES").diff(4).dropna())
    add("ON_RRP", "CHG_4W", "Cambio del ON RRP en 28 días", "miles de millones USD", lambda S: chg_days(S("ON_RRP"), 28))
    add("TGA", "CHG_4W", "Cambio de la TGA en 4 semanas", "millones USD", lambda S: S("TGA").diff(4).dropna())
    add("NET_LIQUIDITY", "LEVEL", "Liquidez neta = activos Fed (miércoles) − TGA del mismo día − ON RRP (proxy)", "miles de millones USD",
        lambda S: net_liquidity(S("FED_ASSETS"), tga_level(S("TGA_DAILY"), S("TGA")), S("ON_RRP")))
    add("NET_LIQUIDITY", "CHG_4W", "Cambio de la liquidez neta en 4 semanas", "miles de millones USD",
        lambda S: net_liquidity(S("FED_ASSETS"), tga_level(S("TGA_DAILY"), S("TGA")), S("ON_RRP")).diff(4).dropna())
    add("NET_LIQUIDITY", "YOY", "Variación anual de la liquidez neta", "%",
        lambda S: pct_days(net_liquidity(S("FED_ASSETS"), tga_level(S("TGA_DAILY"), S("TGA")), S("ON_RRP")), 364))
    add("REGIONAL_PMI", "LEVEL", "Índice manufacturero regional compuesto (NY, Filadelfia, Dallas): sustituto del ISM, no calibrado a él", "índice de difusión",
        lambda S: regional_pmi(S("EMPIRE_STATE"), S("PHILLY_FED"), S("DALLAS_FED")))
    add("REGIONAL_PMI", "MA3", "Índice manufacturero regional compuesto, media de 3 meses", "índice de difusión",
        lambda S: regional_pmi(S("EMPIRE_STATE"), S("PHILLY_FED"), S("DALLAS_FED")).rolling(3).mean().dropna())
    # B. Laboral
    add("INITIAL_CLAIMS", "MA4", "Solicitudes iniciales, media de 4 semanas", "personas", lambda S: S("INITIAL_CLAIMS").rolling(4).mean().dropna())
    add("CONT_CLAIMS", "MA4", "Solicitudes continuas, media de 4 semanas", "personas", lambda S: S("CONT_CLAIMS").rolling(4).mean().dropna())
    add("PAYROLLS", "MOM_CHG", "Empleos agregados en el mes", "miles", lambda S: S("PAYROLLS").diff().dropna())
    add("PAYROLLS", "MA3_CHG", "Empleos agregados, media de 3 meses", "miles", lambda S: S("PAYROLLS").diff().rolling(3).mean().dropna())
    add("PAYROLLS", "YOY", "Variación anual del empleo", "%", lambda S: yoy(S("PAYROLLS")))
    add("PAYROLLS", "MOMENTUM", "Momentum del empleo: media 3 meses menos media 12 meses de empleos agregados", "miles",
        lambda S: (S("PAYROLLS").diff().rolling(3).mean() - S("PAYROLLS").diff().rolling(12).mean()).dropna())
    add("UNEMPLOYMENT", "CHG_3M", "Cambio del desempleo en 3 meses", "pp", lambda S: S("UNEMPLOYMENT").diff(3).dropna())
    add("UNEMPLOYMENT", "SAHM", "Regla de Sahm (pp; ≥ 0,5 señala recesión)", "pp", lambda S: sahm(S("UNEMPLOYMENT")))
    add("HOURLY_EARNINGS", "YOY", "Variación anual del salario por hora", "%", lambda S: yoy(S("HOURLY_EARNINGS")))
    add("HOURLY_EARNINGS", "MOM", "Variación mensual del salario por hora", "%", lambda S: mom(S("HOURLY_EARNINGS")))
    # C. Crecimiento
    add("REAL_GDP", "QOQ_ANN", "PIB real, variación trimestral anualizada", "%", lambda S: annualized(S("REAL_GDP"), 1, 4))
    add("REAL_GDP", "YOY", "PIB real, variación anual", "%", lambda S: yoy(S("REAL_GDP"), 4))
    add("NOMINAL_GDP", "YOY", "PIB nominal, variación anual", "%", lambda S: yoy(S("NOMINAL_GDP"), 4))
    add("PHILLY_FED", "CHG_3M", "Fed de Filadelfia: cambio en 3 meses", "puntos", lambda S: S("PHILLY_FED").diff(3).dropna())
    add("EMPIRE_STATE", "CHG_3M", "Empire State: cambio en 3 meses", "puntos", lambda S: S("EMPIRE_STATE").diff(3).dropna())
    for code, nm in (("INDUSTRIAL_PROD", "Producción industrial"), ("RETAIL_SALES", "Ventas minoristas"), ("HOUSING_STARTS", "Inicio de viviendas"),
                     ("BUILDING_PERMITS", "Permisos de construcción"), ("NEW_HOME_SALES", "Ventas de casas nuevas"), ("DURABLE_ORDERS", "Bienes durables")):
        add(code, "YOY", f"{nm}, variación anual", "%", lambda S, c=code: yoy(S(c)))
    add("INDUSTRIAL_PROD", "MOM", "Producción industrial, variación mensual", "%", lambda S: mom(S("INDUSTRIAL_PROD")))
    add("RETAIL_SALES", "MOM", "Ventas minoristas, variación mensual", "%", lambda S: mom(S("RETAIL_SALES")))
    # D. Inflación
    for code, nm in (("CPI", "IPC"), ("CORE_CPI", "IPC subyacente"), ("PCE", "PCE"), ("CORE_PCE", "PCE subyacente")):
        add(code, "YOY", f"{nm}, variación anual", "%", lambda S, c=code: yoy(S(c)))
        add(code, "MOM", f"{nm}, variación mensual", "%", lambda S, c=code: mom(S(c)))
        add(code, "ANN_3M", f"{nm}, variación de 3 meses anualizada (momentum)", "%", lambda S, c=code: annualized(S(c), 3, 12))
    add("PPI", "YOY", "IPP, variación anual", "%", lambda S: yoy(S("PPI")))
    for code, nm in (("BREAKEVEN_5Y", "Inflación implícita 5 años"), ("BREAKEVEN_10Y", "Inflación implícita 10 años"), ("INFL_5Y5Y", "Inflación 5a5a")):
        add(code, "CHG_3M", f"{nm}: cambio en 3 meses", "pp", lambda S, c=code: chg_days(S(c), 91))
    for code, nm in (("WTI", "WTI"), ("BRENT", "Brent"), ("NATGAS", "Gas natural")):
        add(code, "YOY", f"{nm}, variación anual", "%", lambda S, c=code: pct_days(S(c), 364))
    # E. Tasas
    for code, nm in (("UST_2Y", "Bono 2 años"), ("UST_10Y", "Bono 10 años"), ("TIPS_10Y", "Tasa real 10 años"), ("TIPS_5Y", "Tasa real 5 años"),
                     ("HY_SPREAD", "Spread high yield"), ("IG_SPREAD", "Spread grado de inversión"), ("BAA_SPREAD", "Spread Baa (Moody's)")):
        add(code, "CHG_3M", f"{nm}: cambio en 3 meses", "pp", lambda S, c=code: chg_days(S(c), 91))
    add("NFCI", "CHG_13W", "Condiciones financieras: cambio en 13 semanas (positivo = más estrictas)", "índice", lambda S: S("NFCI").diff(13).dropna())
    # F. Fiscal
    add("DEBT_GDP", "LEVEL", "Deuda federal total / PIB nominal", "%", lambda S: ratio_quarterly(S("FED_DEBT"), S("NOMINAL_GDP")))
    add("DEBT_PUBLIC_GDP", "LEVEL", "Deuda en manos del público / PIB nominal", "%", lambda S: ratio_quarterly(S("DEBT_PUBLIC"), S("NOMINAL_GDP")))
    add("DEFICIT_GDP", "LEVEL", "Resultado fiscal de 12 meses / PIB nominal (negativo = déficit)", "%", lambda S: deficit_gdp(S("BUDGET_BALANCE"), S("NOMINAL_GDP")))
    add("INTEREST_RECEIPTS", "LEVEL", "Intereses de la deuda / ingresos federales", "%", lambda S: interest_receipts(S("INTEREST_EXPENSE"), S("RECEIPTS")))
    add("INTEREST_EXPENSE", "YOY", "Intereses de la deuda, variación anual", "%", lambda S: yoy(S("INTEREST_EXPENSE"), 4))
    add("TGA", "YOY", "TGA, variación anual", "%", lambda S: pct_days(S("TGA"), 364))
    add("FOREIGN_HOLDINGS", "YOY", "Bonos en manos extranjeras, variación anual", "%", lambda S: yoy(S("FOREIGN_HOLDINGS"), 4))
    # G/H. Mercado (cierres de fin de mes)
    for code in ("DXY", "EURUSD", "USDJPY", "USDCNY", "USDCHF", "USDCLP", "GOLD", "SILVER", "COPPER", "BRENT", "WTI", "SP500", "NASDAQ100", "DOW", "RUSSELL2000"):
        for m, nm in ((1, "1 mes"), (3, "3 meses"), (12, "12 meses")):
            add(code, f"RET_{m}M", f"Retorno a {nm} (cierres de fin de mes)", "%", lambda S, c=code, m=m: month_end_returns(S(c), m))
    return L


def _write(db: Session, ind_id: int, calc: str, s: pd.Series, now: datetime) -> int:
    s = s[np.isfinite(s.values)]
    if s.empty:
        return 0
    rows = [(ind_id, calc, VERSION, d.date(), float(v), now) for d, v in s.items()]
    cur = db.connection().connection.cursor()
    try:
        execute_values(cur, "INSERT INTO macro.calculation (indicator_id, calculation_code, calculation_version, observation_date, value, computed_at) "
                            "VALUES %s ON CONFLICT (indicator_id, calculation_code, calculation_version, observation_date) "
                            "DO UPDATE SET value = EXCLUDED.value, computed_at = EXCLUDED.computed_at", rows, page_size=5000)
    finally:
        cur.close()
    return len(rows)


def compute_all(db: Session, log: Callable[[str], None] = print, only: set[str] | None = None) -> dict:
    """Recalcula todos los cálculos derivados (idempotente: reemplaza los valores de la versión actual)."""
    cache: dict[str, pd.Series] = {}

    def S(code: str) -> pd.Series:
        if code not in cache:
            if BY_CODE[code].source == "calc":
                rows = db.execute(text("SELECT observation_date, value FROM macro.calculation c JOIN macro.indicator i ON i.id = c.indicator_id "
                                       "WHERE i.code = :c AND c.calculation_code = 'LEVEL' AND c.calculation_version = :v ORDER BY 1"), {"c": code, "v": VERSION}).all()
                cache[code] = pd.Series([r[1] for r in rows], index=pd.DatetimeIndex([r[0] for r in rows]), dtype=float)
            else:
                cache[code] = D.load(db, code).asof(None)
        return cache[code]

    ids = {c: i for c, i in db.execute(text("SELECT code, id FROM macro.indicator"))}
    now = datetime.now(timezone.utc)
    out = {"calcs": 0, "rows": 0, "errors": []}
    t0 = _time.time()
    # primero las que alimentan a otras (liquidez neta y razones fiscales), luego el resto
    order = sorted(specs(), key=lambda x: 0 if x[1] == "LEVEL" else 1)
    for ind, calc, desc, unit, fn in order:
        if only and ind not in only:
            continue
        if ind not in ids:
            out["errors"].append(f"{ind}: sin indicador en la base (corra la actualización macro primero)")
            continue
        try:
            s = fn(S)
            if BY_CODE[ind].source == "calc" and calc == "LEVEL":
                cache.pop(ind, None)
            n = _write(db, ids[ind], calc, s, now)
            db.commit()
            if BY_CODE[ind].source == "calc" and calc == "LEVEL":
                cache.pop(ind, None)
            out["calcs"] += 1
            out["rows"] += n
        except Exception as e:  # noqa: BLE001 -- un cálculo que falla no detiene a los demás
            db.rollback()
            out["errors"].append(f"{ind}.{calc}: {type(e).__name__}: {str(e)[:150]}")
    log(f"cálculos: {out['calcs']} recalculados, {out['rows']} valores, {len(out['errors'])} con error ({_time.time() - t0:.0f} s)")
    for e in out["errors"]:
        log(f"  ERROR {e}")
    return out


def meta() -> dict[tuple[str, str], tuple[str, str]]:
    return {(i, c): (d, u) for i, c, d, u, _ in specs()}
