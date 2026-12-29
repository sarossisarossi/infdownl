"""Valoración agregada del S&P 500 con las fichas fundamentales de EODHD de sus miembros actuales (eodhd.fund_snapshot).

Es una FOTO: EODHD entrega las métricas vigentes al bajar cada ficha (las fichas actuales se bajaron entre ciertas fechas,
se informa el rango). La historia se arma guardando un punto por cada foto nueva (observation_date = fecha de la ficha más
reciente). Agregados (ponderados por capitalización, como el índice):
- P/E forward = Σ capitalización / Σ (capitalización / ForwardPE), solo con ForwardPE > 0 (las empresas con pérdida esperada
  quedan fuera y se informa cuántas); P/E trailing igual con TrailingPE.
- Rendimiento de utilidades forward = 1 / P/E forward; prima de riesgo (ERP) = ese rendimiento − tasa del Tesoro a 10 años
  (nominal) y − TIPS a 10 años (real). Es una aproximación simple, no un modelo de flujos descontados.
- Revisiones: cambio de la estimación de utilidad por acción del próximo año fiscal (earnings_trend +1y) frente a hace 30 y 90
  días, ponderado por las utilidades estimadas; y proporción de revisiones al alza en 30 días.
- Empresas con dos clases de acciones (GOOG/GOOGL, FOX/FOXA, NWS/NWSA) cuentan una sola vez (mismo CIK).
- Recompras: suma de los últimos 4 trimestres de stock_repurchase (flujo de caja) / capitalización; dividendos: DividendYield.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.analysis import macro_data as D
from app.analysis.macro_calc import _write

CALCS = {
    "LEVEL": ("P/E forward agregado (ponderado por capitalización)", "veces"),
    "TRAILING_PE": ("P/E de los últimos 12 meses agregado", "veces"),
    "EARNINGS_YIELD": ("Rendimiento de utilidades forward (1 / P/E forward)", "%"),
    "ERP_NOMINAL": ("Prima de riesgo: rendimiento de utilidades forward − Tesoro 10 años", "pp"),
    "ERP_REAL": ("Prima de riesgo: rendimiento de utilidades forward − TIPS 10 años", "pp"),
    "REVISION_30D": ("Revisión de la utilidad estimada del próximo año en 30 días", "%"),
    "REVISION_90D": ("Revisión de la utilidad estimada del próximo año en 90 días", "%"),
    "REVISION_UP_SHARE": ("Revisiones al alza / total de revisiones en 30 días", "%"),
    "BUYBACK_YIELD": ("Recompras de los últimos 12 meses / capitalización", "%"),
    "DIVIDEND_YIELD": ("Rendimiento por dividendo ponderado", "%"),
    "COVERAGE": ("Capitalización con P/E forward positivo / capitalización total", "%"),
}


def _f(x):
    try:
        v = float(x)
        return v if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def next_year_trend(et) -> dict | None:
    """Entrada +1y más reciente del earnings_trend de EODHD."""
    if not isinstance(et, dict):
        return None
    rows = [v for k, v in et.items() if isinstance(v, dict) and v.get("period") == "+1y"]
    return max(rows, key=lambda v: v.get("date") or "") if rows else None


def companies(db: Session) -> pd.DataFrame:
    rows = db.execute(text("""
        SELECT DISTINCT ON (coalesce(g.cik, s.code)) s.code, s.valuation, s.highlights, s.earnings_trend, s.fetched_at
        FROM eodhd.fund_snapshot s JOIN macro.index_member m ON m.code = s.code AND m.index_code = 'GSPC'
        LEFT JOIN eodhd.fund_general g ON g.exchange_code = s.exchange_code AND g.code = s.code
        WHERE s.exchange_code = 'US' AND m.end_date IS NULL AND m.removed_at IS NULL
        ORDER BY coalesce(g.cik, s.code), s.code""")).all()  # una fila por empresa: GOOG/GOOGL, FOX/FOXA… traen la capitalización total
    bb = dict(db.execute(text("""
        SELECT code, sum(stock_repurchase) FROM (
          SELECT code, stock_repurchase, row_number() OVER (PARTITION BY code ORDER BY period_end DESC) AS rn, period_end
          FROM eodhd.fund_statement WHERE exchange_code = 'US' AND statement = 'cash_flow' AND period_type = 'quarterly' AND removed_at IS NULL
            AND period_end >= current_date - 480) x
        WHERE rn <= 4 GROUP BY code HAVING count(*) = 4""")).all())
    out = []
    for code, val, hi, et, at in rows:
        val, hi = val or {}, hi or {}
        t = next_year_trend(et) or {}
        out.append({"code": code, "fetched": at, "mcap": _f(hi.get("MarketCapitalization")), "fpe": _f(val.get("ForwardPE")),
                    "tpe": _f(val.get("TrailingPE")), "dy": _f(hi.get("DividendYield")),
                    "eps": _f(t.get("epsTrendCurrent")), "eps30": _f(t.get("epsTrend30daysAgo")), "eps90": _f(t.get("epsTrend90daysAgo")),
                    "up30": _f(t.get("epsRevisionsUpLast30days")), "down30": _f(t.get("epsRevisionsDownLast30days")),
                    "buyback": _f(bb.get(code))})
    return pd.DataFrame(out)


def aggregate(df: pd.DataFrame, ust10: float | None, tips10: float | None) -> dict:
    d = df[df.mcap.notna() & (df.mcap > 0)]
    tot = d.mcap.sum()
    f = d[d.fpe.notna() & (d.fpe > 0)]
    t = d[d.tpe.notna() & (d.tpe > 0)]
    fpe = f.mcap.sum() / (f.mcap / f.fpe).sum() if len(f) else None
    tpe = t.mcap.sum() / (t.mcap / t.tpe).sum() if len(t) else None
    ey = 100.0 / fpe if fpe else None
    # revisiones ponderadas por utilidad estimada (capitalización / P/E forward ~ utilidad)
    r = f[f.eps.notna() & f.eps30.notna() & f.eps90.notna() & (f.eps30.abs() > 0) & (f.eps90.abs() > 0)]
    w = r.mcap / r.fpe
    rev30 = float((w * (r.eps / r.eps30 - 1)).sum() / w.sum() * 100) if len(r) else None
    rev90 = float((w * (r.eps / r.eps90 - 1)).sum() / w.sum() * 100) if len(r) else None
    up, down = d.up30.fillna(0).sum(), d.down30.fillna(0).sum()
    b = d[d.buyback.notna()]
    dy = d[d.dy.notna()]
    return {
        "LEVEL": fpe, "TRAILING_PE": tpe, "EARNINGS_YIELD": ey,
        "ERP_NOMINAL": ey - ust10 if ey is not None and ust10 is not None else None,
        "ERP_REAL": ey - tips10 if ey is not None and tips10 is not None else None,
        "REVISION_30D": rev30, "REVISION_90D": rev90, "REVISION_UP_SHARE": float(up / (up + down) * 100) if up + down else None,
        "BUYBACK_YIELD": float(-b.buyback.sum() / b.mcap.sum() * 100) if len(b) else None,
        "DIVIDEND_YIELD": float((dy.mcap * dy.dy).sum() / dy.mcap.sum() * 100) if len(dy) else None,
        "COVERAGE": float(f.mcap.sum() / tot * 100) if tot else None,
        "_n": int(len(d)), "_n_negative_or_missing_fpe": int(len(d) - len(f)), "_n_revisions": int(len(r)), "_n_buyback": int(len(b)),
        "_ust10": ust10, "_tips10": tips10,
    }


def compute(db: Session, log: Callable[[str], None] = print) -> dict:
    iid = db.execute(text("SELECT id FROM macro.indicator WHERE code = 'SP500_VALUATION'")).scalar()
    if iid is None:
        return {"error": "sin indicador SP500_VALUATION"}
    df = companies(db)
    if df.empty:
        log("valoración: sin fichas de miembros del S&P 500")
        return {"error": "sin fichas"}
    asof = max(df.fetched).date()
    ust = D.load(db, "UST_10Y").asof(asof)
    tips = D.load(db, "TIPS_10Y").asof(asof)
    agg = aggregate(df, float(ust.iloc[-1]) if len(ust) else None, float(tips.iloc[-1]) if len(tips) else None)
    now = datetime.now(timezone.utc)
    ts = pd.Timestamp(asof)
    n = sum(_write(db, iid, c, pd.Series({ts: agg[c]}, dtype=float), now) for c in CALCS if agg.get(c) is not None)
    agg.update(_asof=str(asof), _first_fetch=str(min(df.fetched).date()))
    db.execute(text("INSERT INTO macro.analysis_result (code, version, computed_at, payload) VALUES ('sp500_valuation', 1, :t, CAST(:p AS json)) "
                    "ON CONFLICT (code) DO UPDATE SET computed_at = EXCLUDED.computed_at, payload = EXCLUDED.payload"),
               {"t": now, "p": __import__("json").dumps(agg, default=str)})
    db.commit()
    log(f"valoración S&P 500 al {asof}: P/E forward {agg['LEVEL']:.1f}, ERP {agg['ERP_NOMINAL'] or float('nan'):.2f} pp ({n} valores)")
    return agg
