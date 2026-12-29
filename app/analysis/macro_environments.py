"""Entornos macro por sector y estilo: cómo les fue, en promedio, el mes SIGUIENTE a cada régimen y a cada nivel de riesgo de
recesión. Descriptivo, no es una recomendación ni una predicción.

- El régimen y el puntaje de recesión de un cierre de mes son los «punto en el tiempo» (variante aproximada, REGIME / RECESSION_SCORE
  LEVEL): lo que se sabía ese día. El retorno que se mide es el del mes calendario siguiente, así que no hay información futura.
- Retorno = precio ajustado de EODHD (incluye dividendos) del último día hábil del mes. Exceso = retorno del activo − retorno de SPY.
- Por cada activo y régimen: meses, exceso promedio mensual, % de meses con exceso positivo y estadístico t (media / error
  estándar). Con pocos meses (p. ej. Reflación o Estanflación) el promedio es poco confiable: se informa n.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

ASSETS = {
    "XLB": ("Materiales", "sector"), "XLC": ("Comunicaciones", "sector"), "XLE": ("Energía", "sector"), "XLF": ("Financiero", "sector"),
    "XLI": ("Industrial", "sector"), "XLK": ("Tecnología", "sector"), "XLP": ("Consumo básico", "sector"), "XLRE": ("Inmobiliario", "sector"),
    "XLU": ("Servicios públicos", "sector"), "XLV": ("Salud", "sector"), "XLY": ("Consumo discrecional", "sector"),
    "IWM": ("Empresas pequeñas (Russell 2000)", "estilo"), "IWD": ("Valor (Russell 1000 Value)", "estilo"), "IWF": ("Crecimiento (Russell 1000 Growth)", "estilo"),
    "RSP": ("S&P 500 igual ponderado", "estilo"), "MTUM": ("Momentum", "estilo"), "USMV": ("Baja volatilidad", "estilo"), "QUAL": ("Calidad", "estilo"),
    "TLT": ("Bonos del Tesoro 20+ años", "otro"), "GLD": ("Oro", "otro"),
}
REGIMES = {1: "Goldilocks", 2: "Reflación", 3: "Estanflación", 4: "Recesión"}
REC_BUCKETS = [(0, 25, "bajo (< 25)"), (25, 50, "medio (25–50)"), (50, 101, "alto (≥ 50)")]


def monthly_returns(db: Session, codes: list[str]) -> pd.DataFrame:
    rows = db.execute(text("SELECT code, date, adjusted_close FROM eodhd.eod_price WHERE exchange_code = 'US' AND code = ANY(:c) "
                           "AND adjusted_close > 0 ORDER BY date"), {"c": codes}).all()
    df = pd.DataFrame(rows, columns=["code", "date", "px"])
    df["date"] = pd.to_datetime(df["date"])
    px = df.pivot_table(index="date", columns="code", values="px", aggfunc="last")
    m = px.groupby(px.index.to_period("M")).last()
    r = m.pct_change(fill_method=None) * 100
    r.index = r.index.to_timestamp()  # índice = mes del retorno (inicio de mes)
    return r


def signals(db: Session, ind: str) -> pd.Series:
    rows = db.execute(text("SELECT c.observation_date, c.value FROM macro.calculation c JOIN macro.indicator i ON i.id = c.indicator_id "
                           "WHERE i.code = :i AND c.calculation_code = 'LEVEL' AND c.calculation_version = 1 ORDER BY 1"), {"i": ind}).all()
    s = pd.Series([r[1] for r in rows], index=pd.DatetimeIndex([r[0] for r in rows]), dtype=float)
    s = s[s.index.is_month_end]  # solo cierres de mes (no el día de hoy)
    s.index = (s.index.to_period("M") + 1).to_timestamp()  # se aplica al mes siguiente
    return s


def stats(x: pd.Series) -> dict:
    x = x.dropna()
    n = len(x)
    if n == 0:
        return {"n": 0}
    sd = x.std(ddof=1) if n > 1 else np.nan
    return {"n": n, "mean": float(x.mean()), "hit": float((x > 0).mean() * 100),
            "t": float(x.mean() / (sd / np.sqrt(n))) if n > 2 and sd > 0 else None}


def table(rets: pd.DataFrame, groups: pd.Series, labels: dict) -> list[dict]:
    exc = rets.sub(rets["SPY"], axis=0)
    out = []
    for code, (name, kind) in ASSETS.items():
        if code not in rets:
            continue
        row = {"code": code, "name": name, "kind": kind, "by": {}}
        for g, lab in labels.items():
            idx = groups[groups == g].index
            row["by"][lab] = stats(exc.loc[exc.index.intersection(idx), code])
        row["all"] = stats(exc[code].loc[exc.index.intersection(groups.index)])
        out.append(row)
    return out


def compute(db: Session, log: Callable[[str], None] = print) -> dict:
    rets = monthly_returns(db, ["SPY", *ASSETS])
    reg = signals(db, "REGIME")
    rec = signals(db, "RECESSION_SCORE")
    if reg.empty or rets.empty:
        return {"error": "sin régimen o sin precios"}
    reg = reg.reindex(rets.index).dropna().astype(int)
    recb = rec.reindex(rets.index).dropna().apply(lambda v: next(i for i, (a, b, _) in enumerate(REC_BUCKETS) if a <= v < b))
    spy = {lab: stats(rets["SPY"].loc[rets.index.intersection(reg[reg == g].index)]) for g, lab in REGIMES.items()}
    payload = {
        "computed_at": datetime.now(timezone.utc).isoformat(), "first_month": str(reg.index.min().date()), "last_month": str(reg.index.max().date()),
        "regime_months": {lab: int((reg == g).sum()) for g, lab in REGIMES.items()},
        "spy_by_regime": spy,
        "by_regime": table(rets, reg, REGIMES),
        "by_recession": table(rets, recb, {i: lab for i, (_, _, lab) in enumerate(REC_BUCKETS)}),
        "method": "Retorno del mes siguiente a cada cierre de mes, en exceso sobre SPY (precios ajustados de EODHD); régimen y riesgo de recesión punto "
                  "en el tiempo (variante aproximada). Promedios históricos descriptivos: no son predicciones ni recomendaciones.",
    }
    db.execute(text("INSERT INTO macro.analysis_result (code, version, computed_at, payload) VALUES ('environments', 1, now(), CAST(:p AS json)) "
                    "ON CONFLICT (code) DO UPDATE SET computed_at = EXCLUDED.computed_at, payload = EXCLUDED.payload"),
               {"p": __import__("json").dumps(payload, default=str)})
    db.commit()
    log(f"entornos por sector/estilo: {payload['first_month']} a {payload['last_month']}, meses por régimen {payload['regime_months']}")
    return payload
