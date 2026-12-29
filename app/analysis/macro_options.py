"""Razón put/call de SPY y de los 11 ETF sectoriales, con las cadenas que se capturan cada día de Yahoo (option_snapshot).

- Solo capturas del mismo día de negociación (fuente yahoo, hora de Nueva York 12:30–16:30: la diaria de las 15:45 y la de
  cierre anticipado de las 12:45). Las reconstrucciones históricas (yahoo_hist) y capturas de otras horas no entran.
- El volumen de las 15:45 cubre el día hasta ~15 minutos antes de esa hora (Yahoo llega con retraso): no es el volumen final.
- Volumen P/C = volumen de puts / volumen de calls, todos los vencimientos; OI P/C igual con open interest (el OI de Yahoo es
  el del cierre anterior). No es el put/call total de Cboe (no es gratuito). La historia empieza el 18-dic-2026.
Se guarda en macro.calculation, indicador PUT_CALL (LEVEL = volumen P/C de SPY).
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.analysis.macro_calc import _write

SECTORS = ["XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY"]
CALCS = {
    "LEVEL": ("SPY: volumen puts / calls", "razón"),
    "SPY_OI": ("SPY: open interest puts / calls", "razón"),
    "SECTORS_VOL": ("11 ETF sectoriales: volumen puts / calls (suma)", "razón"),
    "SECTORS_OI": ("11 ETF sectoriales: open interest puts / calls (suma)", "razón"),
    "SPY_VOL_MA5": ("SPY: volumen puts / calls, media de 5 días", "razón"),
}


def daily(db: Session) -> pd.DataFrame:
    rows = db.execute(text("""
        WITH snap AS (
          SELECT DISTINCT ON (symbol, trade_date) id, symbol, trade_date FROM option_snapshot
          WHERE source = 'yahoo' AND (captured_at AT TIME ZONE 'America/New_York')::date = trade_date
            AND (captured_at AT TIME ZONE 'America/New_York')::time BETWEEN '12:30' AND '16:30'
          ORDER BY symbol, trade_date, captured_at DESC)
        SELECT s.trade_date, s.symbol,
          sum(q.volume) FILTER (WHERE q.type = 'P'), sum(q.volume) FILTER (WHERE q.type = 'C'),
          sum(q.open_interest) FILTER (WHERE q.type = 'P'), sum(q.open_interest) FILTER (WHERE q.type = 'C')
        FROM snap s JOIN option_quote q ON q.snapshot_id = s.id GROUP BY 1, 2""")).all()
    return pd.DataFrame(rows, columns=["date", "symbol", "pv", "cv", "po", "co"])


def ratios(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=list(CALCS))
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    spy = df[df.symbol == "SPY"].set_index("date").sort_index()
    sec = df[df.symbol.isin(SECTORS)].groupby("date")[["pv", "cv", "po", "co"]].sum(min_count=1)
    nsec = df[df.symbol.isin(SECTORS)].groupby("date").size()
    sec = sec[nsec >= len(SECTORS)]  # solo días con los 11 sectores
    div = lambda a, b: (a / b.where(b > 0)).astype(float)  # noqa: E731
    out = pd.DataFrame(index=spy.index.union(sec.index))
    out["LEVEL"] = div(spy["pv"], spy["cv"])
    out["SPY_OI"] = div(spy["po"], spy["co"])
    out["SECTORS_VOL"] = div(sec["pv"], sec["cv"])
    out["SECTORS_OI"] = div(sec["po"], sec["co"])
    out["SPY_VOL_MA5"] = out["LEVEL"].rolling(5, min_periods=5).mean()
    return out


def compute(db: Session, log: Callable[[str], None] = print) -> dict:
    iid = db.execute(text("SELECT id FROM macro.indicator WHERE code = 'PUT_CALL'")).scalar()
    if iid is None:
        return {"error": "sin indicador PUT_CALL"}
    out = ratios(daily(db))
    now = datetime.now(timezone.utc)
    n = sum(_write(db, iid, c, out[c].dropna(), now) for c in CALCS if c in out)
    db.commit()
    log(f"put/call: {len(out)} días, {n} valores")
    return {"days": len(out), "values": n}
