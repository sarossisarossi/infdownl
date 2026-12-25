"""Intradía › Calidad: detecta saltos sospechosos en las velas guardadas y los registra en eodhd.intraday_anomaly.

Paso 1 (solo detectar y mostrar): no modifica ni borra velas; lo descargado queda tal cual llega. Un «salto» es un
cambio de más de `jump` (5 %) entre dos velas seguidas del mismo día (de Nueva York). Tipos:
  - fuera_de_escala: el precio (o el anterior) está a más de `off` (30 %) del cierre diario de ese día → error casi seguro;
  - pico: el salto se deshace en la vela siguiente (operación suelta o precio malo);
  - salto_nivel: el salto se mantiene (noticia, apertura de las 9:30, o un split sin ajustar).
El rebote de un pico no se registra aparte: queda cubierto por su entrada.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timezone

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ingest import eodhd_intraday as I

JUMP = 0.05
OFF_SCALE = 0.30
REVERT = 0.7  # la vela siguiente deshace al menos 70 % del salto
NY = "America/New_York"
KINDS = ("fuera_de_escala", "pico", "salto_nivel")
SECS = {"1m": 60, "5m": 300, "1h": 3600}


def session_of(minute: int) -> str:
    """Sesión según el minuto del día en Nueva York: pre < 9:30, regular hasta las 16:00, luego post."""
    return "pre" if minute < 570 else ("regular" if minute < 960 else "post")


def detect(df: pd.DataFrame, eod: dict[date, float], interval: str = "1m", jump: float = JUMP,
           off: float = OFF_SCALE) -> pd.DataFrame:
    """Saltos de un ticker. `df`: velas (ts, open, high, low, close, volume); `eod`: {día: cierre diario sin ajustar}."""
    cols = ["ts", "day", "kind", "session", "ret", "price_prev", "price", "eod_close", "volume"]
    if df.empty or len(df) < 3:
        return pd.DataFrame(columns=cols)
    d = df.sort_values("ts").reset_index(drop=True)
    et = pd.to_datetime(d["ts"], unit="s", utc=True).dt.tz_convert(NY)
    d["day"] = et.dt.date
    d["minute"] = et.dt.hour * 60 + et.dt.minute
    d["prev"] = d["close"].shift()
    same = (d["day"] == d["day"].shift()) & (d["ts"].diff() <= 5 * SECS[interval])
    d["r"] = (d["close"] / d["prev"]).apply(lambda x: math.log(x) if x and x > 0 else float("nan"))
    d["rn"] = d["r"].shift(-1)
    d["eod"] = d["day"].map(eod)
    flag = same & (d["r"].abs() > jump)
    # el rebote de un pico ya registrado no se registra otra vez
    rev_next = (d["rn"] * d["r"] < 0) & (d["rn"].abs() >= REVERT * d["r"].abs())
    is_exit = flag.shift(fill_value=False) & rev_next.shift(fill_value=False) & (d["r"] * d["r"].shift() < 0)
    keep = flag & ~is_exit
    x = d[keep].copy()
    if x.empty:
        return pd.DataFrame(columns=cols)

    def far(p, e):
        return e is not None and e == e and e > 0 and p > 0 and abs(math.log(p / e)) > off

    x["kind"] = [
        "fuera_de_escala" if (far(p, e) or far(q, e)) else ("pico" if rv else "salto_nivel")
        for p, q, e, rv in zip(x["close"], x["prev"], x["eod"], rev_next[keep])
    ]
    x["session"] = x["minute"].map(session_of)
    x = x.rename(columns={"prev": "price_prev", "close": "price", "r": "ret", "eod": "eod_close"})
    return x[cols].reset_index(drop=True)


def eod_closes(db: Session, code: str, d0: date, exchange: str = "US") -> dict[date, float]:
    rows = db.execute(text("SELECT date, close FROM eodhd.eod_price WHERE exchange_code = :ex AND code = :c AND "
                           "date >= :d"), {"ex": exchange, "c": code, "d": d0})
    return {r[0]: float(r[1]) for r in rows if r[1] is not None}


_UPSERT = """
INSERT INTO eodhd.intraday_anomaly AS a (exchange_code, code, interval, ts, day, kind, session, ret, price_prev, price,
    eod_close, volume, detected_at, status)
VALUES (:ex, :code, :iv, :ts, :day, :kind, :session, :ret, :pp, :p, :eod, :vol, :now, 'nuevo')
ON CONFLICT (exchange_code, code, interval, ts) DO UPDATE SET
    day = EXCLUDED.day, kind = EXCLUDED.kind, session = EXCLUDED.session, ret = EXCLUDED.ret,
    price_prev = EXCLUDED.price_prev, price = EXCLUDED.price, eod_close = EXCLUDED.eod_close,
    volume = EXCLUDED.volume, detected_at = EXCLUDED.detected_at
"""


def save(db: Session, code: str, interval: str, found: pd.DataFrame, exchange: str = "US") -> int:
    """Guarda lo detectado. Si ya estaba, actualiza los valores y conserva el estado y la nota que puso el usuario."""
    now = datetime.now(timezone.utc)
    n = 0
    for r in found.itertuples(index=False):
        db.execute(text(_UPSERT), {
            "ex": exchange, "code": code, "iv": interval, "ts": int(r.ts), "day": r.day, "kind": r.kind,
            "session": r.session, "ret": float(r.ret), "pp": float(r.price_prev), "p": float(r.price),
            "eod": None if r.eod_close != r.eod_close else float(r.eod_close), "vol": int(r.volume), "now": now})
        n += 1
    db.commit()
    return n


@dataclass
class ScanStats:
    tickers: int = 0
    found: int = 0
    skipped: int = 0


def scan(db: Session, codes: list[str], interval: str = "1m", start: date | None = None, jump: float = JUMP,
         off: float = OFF_SCALE, log=print, stop=None, progress=None, base=None) -> ScanStats:
    st = ScanStats()
    start = start or date(2000, 1, 1)
    t0 = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp())
    t1 = int(datetime.now(timezone.utc).timestamp())
    for i, code in enumerate(codes):
        if stop is not None and stop():
            log("detenido por el usuario")
            break
        df = I.read_bars(interval, code, t0, t1, base)
        if df.empty:
            st.skipped += 1
            continue
        found = detect(df, eod_closes(db, code, start), interval, jump, off)
        st.found += save(db, code, interval, found)
        st.tickers += 1
        if progress:
            progress(i + 1, len(codes))
        if (i + 1) % 25 == 0:
            log(f"{i + 1}/{len(codes)} tickers · {st.found} saltos registrados")
    return st
