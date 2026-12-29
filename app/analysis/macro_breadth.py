"""Amplitud de mercado del S&P 500, con los miembros que tenía el índice en cada fecha (sin sesgo de supervivencia en la lista).

Para cada día hábil, sobre los miembros de ese día que tienen precio:
- % sobre su media de 200 y de 50 días (precio ajustado de EODHD; se exigen 200 / 50 precios previos);
- avances, declives y la línea avance-declive (suma acumulada de avances − declives);
- nuevos máximos y mínimos de 52 semanas (252 días hábiles);
- cobertura = miembros con precio / miembros del día. Antes de ~2018 es baja (66–81 %): faltan precios de empresas que
  salieron del índice y la lista de miembros está incompleta antes de ~2012. Los días con cobertura < 80 % quedan marcados.
Se guarda en macro.calculation, indicador SP500_BREADTH (LEVEL = % sobre la media de 200 días).
"""
from __future__ import annotations

import time as _time
from collections.abc import Callable
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.analysis.macro_calc import _write

START = date(1999, 1, 1)
OUT_START = pd.Timestamp("2000-01-03")
MIN_COVERAGE = 0.80

CALCS = {
    "LEVEL": ("% de miembros sobre su media de 200 días", "%"),
    "PCT_ABOVE_50": ("% de miembros sobre su media de 50 días", "%"),
    "ADVANCES": ("Miembros que subieron en el día", "acciones"),
    "DECLINES": ("Miembros que bajaron en el día", "acciones"),
    "AD_NET": ("Avances − declives", "acciones"),
    "AD_LINE": ("Línea avance-declive (suma acumulada desde 2000)", "acciones"),
    "NEW_HIGHS": ("Nuevos máximos de 52 semanas", "acciones"),
    "NEW_LOWS": ("Nuevos mínimos de 52 semanas", "acciones"),
    "NET_HIGHS": ("Nuevos máximos − nuevos mínimos", "acciones"),
    "COVERAGE": ("Cobertura: miembros con precio / miembros del día", "%"),
    "MEMBERS": ("Miembros del índice ese día (según EODHD)", "acciones"),
}


def membership(db: Session, index: dict | None = None) -> pd.DataFrame:
    rows = db.execute(text("SELECT code, start_date, end_date FROM macro.index_member WHERE index_code = 'GSPC' AND removed_at IS NULL")).all()
    return pd.DataFrame(rows, columns=["code", "start", "end"])


def mask(members: pd.DataFrame, dates: pd.DatetimeIndex, codes: list[str]) -> pd.DataFrame:
    """True si el código era miembro ese día (sin fecha de entrada = desde antes del registro; varios períodos se suman)."""
    m = pd.DataFrame(False, index=dates, columns=codes)
    for code, s, e in members.itertuples(index=False):
        if code not in m.columns:
            continue
        lo = pd.Timestamp(s) if s else dates[0]
        hi = pd.Timestamp(e) if e else dates[-1]
        m.loc[(dates >= lo) & (dates <= hi), code] = True
    return m


def breadth(px: pd.DataFrame, member: pd.DataFrame) -> pd.DataFrame:
    """px: precios ajustados (fecha × código); member: misma forma, booleano. Devuelve una columna por cálculo."""
    have = px.notna() & member
    ma200, ma50 = px.rolling(200, min_periods=200).mean(), px.rolling(50, min_periods=50).mean()
    hi252, lo252 = px.rolling(252, min_periods=252).max(), px.rolling(252, min_periods=252).min()
    prev = px.shift(1)
    v200, v50 = have & ma200.notna(), have & ma50.notna()
    vret = have & prev.notna()
    out = pd.DataFrame(index=px.index)
    out["LEVEL"] = ((px > ma200) & v200).sum(axis=1) / v200.sum(axis=1).replace(0, np.nan) * 100
    out["PCT_ABOVE_50"] = ((px > ma50) & v50).sum(axis=1) / v50.sum(axis=1).replace(0, np.nan) * 100
    out["ADVANCES"] = ((px > prev) & vret).sum(axis=1)
    out["DECLINES"] = ((px < prev) & vret).sum(axis=1)
    out["AD_NET"] = out["ADVANCES"] - out["DECLINES"]
    out["NEW_HIGHS"] = ((px >= hi252) & have & hi252.notna()).sum(axis=1)
    out["NEW_LOWS"] = ((px <= lo252) & have & lo252.notna()).sum(axis=1)
    out["NET_HIGHS"] = out["NEW_HIGHS"] - out["NEW_LOWS"]
    out["MEMBERS"] = member.sum(axis=1)
    out["COVERAGE"] = have.sum(axis=1) / out["MEMBERS"].replace(0, np.nan) * 100
    return out


def compute(db: Session, log: Callable[[str], None] = print) -> dict:
    t0 = _time.time()
    mem = membership(db)
    if mem.empty:
        log("amplitud: no hay miembros del S&P 500 cargados")
        return {"error": "sin miembros"}
    codes = sorted(mem.code.unique())
    rows = db.execute(text("SELECT date, code, adjusted_close FROM eodhd.eod_price WHERE exchange_code = 'US' AND code = ANY(:c) AND date >= :d "
                           "AND adjusted_close IS NOT NULL AND adjusted_close > 0"), {"c": codes, "d": START}).all()
    df = pd.DataFrame(rows, columns=["date", "code", "px"])
    df["date"] = pd.to_datetime(df["date"])
    px = df.pivot_table(index="date", columns="code", values="px", aggfunc="last").sort_index()
    px = px[px.notna().sum(axis=1) >= 50]  # días hábiles con datos suficientes
    px = px.reindex(columns=codes)
    member = mask(mem, px.index, codes)
    out = breadth(px, member)
    out = out[out.index >= OUT_START]
    out["AD_LINE"] = out["AD_NET"].cumsum()
    iid = db.execute(text("SELECT id FROM macro.indicator WHERE code = 'SP500_BREADTH'")).scalar()
    if iid is None:
        log("amplitud: falta el indicador SP500_BREADTH (corra la actualización macro)")
        return {"error": "sin indicador"}
    now = datetime.now(timezone.utc)
    n = 0
    for calc in CALCS:
        n += _write(db, iid, calc, out[calc].dropna().astype(float), now)
    db.commit()
    low = int((out["COVERAGE"] < MIN_COVERAGE * 100).sum())
    log(f"amplitud S&P 500: {len(out)} días, {n} valores; {low} días con cobertura < {MIN_COVERAGE:.0%} ({_time.time() - t0:.0f} s)")
    return {"days": len(out), "values": n, "low_coverage_days": low, "first_full": str(out.index[out["COVERAGE"] >= MIN_COVERAGE * 100].min().date())
            if (out["COVERAGE"] >= MIN_COVERAGE * 100).any() else None}
