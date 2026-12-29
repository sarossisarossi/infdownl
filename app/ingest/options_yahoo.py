"""Cadenas de opciones de SPY y los 11 ETF sectoriales del S&P, desde Yahoo (el plan EODHD no incluye opciones).

Se guarda una foto por símbolo y día hábil de NYSE. Una foto ya guardada no se pisa ni se borra: si hay que
completar algo, solo se agregan los símbolos que faltan. Yahoo no entrega cadenas de días pasados; las fotos con
source `yahoo_hist` se reconstruyeron con la historia por contrato (solo contratos transados y aún listados).
"""
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import pandas as pd
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.models import OptionQuote, OptionSnapshot

SYMBOLS = ["SPY", "XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY"]
NAMES = {"SPY": "S&P 500", "XLB": "Materiales", "XLC": "Comunicaciones", "XLE": "Energía", "XLF": "Financiero",
         "XLI": "Industrial", "XLK": "Tecnología", "XLP": "Consumo básico", "XLRE": "Inmobiliario",
         "XLU": "Servicios públicos", "XLV": "Salud", "XLY": "Consumo discrecional"}
NY = ZoneInfo("America/New_York")
BEFORE_CLOSE = timedelta(minutes=20)  # desde aquí la foto ya vale como la del día (bid/ask todavía vivos)


def target_session(now: datetime | None = None) -> date | None:
    """Día hábil al que corresponde una foto tomada ahora. None si el mercado está abierto y falta para el cierre."""
    now = now or datetime.now(timezone.utc)
    cal = xcals.get_calendar("XNYS")
    today = now.astimezone(NY).date()
    for s in reversed(cal.sessions_in_range(pd.Timestamp(today - timedelta(days=12)), pd.Timestamp(today))):
        if cal.session_open(s) <= now:
            return None if now < cal.session_close(s) - BEFORE_CLOSE else s.date()
    return None


def early_close_today(now: datetime | None = None) -> bool:
    """¿Hoy (hora de Nueva York) la bolsa cierra antes de las 15:40? Ese día la foto de las 15:45 llegaría tarde."""
    now = now or datetime.now(timezone.utc)
    cal = xcals.get_calendar("XNYS")
    today = now.astimezone(NY).date()
    if not cal.is_session(pd.Timestamp(today)):
        return False
    close = cal.session_close(pd.Timestamp(today)).to_pydatetime().astimezone(NY)
    return (close.hour, close.minute) < (15, 40)


def _num(v):
    return None if v is None or pd.isna(v) else float(v)


def _int(v):
    return None if v is None or pd.isna(v) else int(v)


def _ts(v):
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return None
    return pd.Timestamp(v).to_pydatetime()


def quote_rows(df: pd.DataFrame) -> list[dict]:
    """Filas de option_quote desde una tabla con los nombres de columna de Yahoo (más expiration y type)."""
    out = []
    for r in df.drop_duplicates("contractSymbol").to_dict("records"):
        out.append(dict(
            contract=r["contractSymbol"], expiration=date.fromisoformat(str(r["expiration"])[:10]), type=r["type"],
            strike=float(r["strike"]), open=_num(r.get("open")), high=_num(r.get("high")), low=_num(r.get("low")),
            last=_num(r.get("lastPrice", r.get("close"))), bid=_num(r.get("bid")), ask=_num(r.get("ask")),
            volume=_int(r.get("volume")), open_interest=_int(r.get("openInterest")),
            iv=_num(r.get("impliedVolatility")), last_trade_at=_ts(r.get("lastTradeDate"))))
    return out


def save_snapshot(db: Session, trade_date: date, symbol: str, source: str, price: float | None,
                  rows: list[dict]) -> int:
    """Guarda la foto si no existe; devuelve las filas escritas (0 si ya estaba o viene vacía)."""
    exists = db.scalar(select(OptionSnapshot.id).where(
        OptionSnapshot.trade_date == trade_date, OptionSnapshot.symbol == symbol, OptionSnapshot.source == source))
    if exists or not rows:
        return 0
    snap = OptionSnapshot(trade_date=trade_date, symbol=symbol, source=source, underlying_price=price,
                          n_contracts=len(rows), captured_at=datetime.now(timezone.utc))
    db.add(snap)
    db.flush()
    db.execute(insert(OptionQuote), [{**r, "snapshot_id": snap.id} for r in rows])
    db.commit()
    return len(rows)


def _retry(f, n: int = 4):
    for i in range(n):
        try:
            return f()
        except Exception:
            if i == n - 1:
                raise
            time.sleep(5 * (i + 1))


def fetch_chain(symbol: str) -> tuple[float | None, list[dict]]:
    """Cadena completa vigente. Si falla un solo vencimiento, falla entera (no se guardan fotos a medias)."""
    import yfinance as yf

    t = yf.Ticker(symbol)
    frames, price = [], None
    for exp in _retry(lambda: t.options):
        ch = _retry(lambda: t.option_chain(exp))
        price = (getattr(ch, "underlying", None) or {}).get("regularMarketPrice", price)
        frames += [df.assign(expiration=exp, type=k) for k, df in (("C", ch.calls), ("P", ch.puts)) if len(df)]
        time.sleep(0.2)
    return price, quote_rows(pd.concat(frames, ignore_index=True)) if frames else []


def capture(db: Session, symbols: list[str] | None = None, log: Callable[[str], None] = print,
            progress: Callable[[int, int], None] = lambda a, b: None, fetch=fetch_chain) -> dict:
    day = target_session()
    if day is None:
        log("el mercado está abierto y falta para el cierre: no se guarda nada")
        return {"date": None, "saved": [], "failed": []}
    symbols = symbols or SYMBOLS
    have = set(db.scalars(select(OptionSnapshot.symbol).where(
        OptionSnapshot.trade_date == day, OptionSnapshot.source == "yahoo")))
    saved, failed = [], []
    for i, s in enumerate(symbols, 1):
        if s not in have:
            try:
                price, rows = fetch(s)
                n = save_snapshot(db, day, s, "yahoo", price, rows)
                if n:
                    saved.append(s)
                    log(f"{s} {day}: {n} contratos")
                else:
                    failed.append(s)
                    log(f"{s} {day}: Yahoo no entregó contratos")
            except Exception as e:
                db.rollback()
                failed.append(s)
                log(f"{s} {day}: ERROR {type(e).__name__}: {str(e)[:150]}")
        progress(i, len(symbols))
    return {"date": day, "saved": saved, "failed": failed}


def load_files(db: Session, folder: Path, symbols: list[str] | None = None, log: Callable[[str], None] = print) -> int:
    """Carga los CSV de una descarga hecha a mano (cadena completa de un día y transados de días anteriores)."""
    px = pd.read_csv(folder / "subyacentes.csv", index_col=0)
    total = 0
    for path in sorted(folder.glob("cadena_*.csv.gz")):
        day = path.name[len("cadena_"):][:10]
        source = "yahoo_hist" if "transados" in path.name else "yahoo"
        df = pd.read_csv(path)
        for s, g in df.groupby("symbol"):
            if symbols and s not in symbols:
                continue
            n = save_snapshot(db, date.fromisoformat(day), s, source, float(px.loc[day, s]), quote_rows(g))
            total += n
            log(f"{s} {day} ({source}): {n} filas")
    return total


def backfill_hist(db: Session, days: list[date], symbols: list[str] | None = None,
                  log: Callable[[str], None] = print) -> int:
    """Reconstruye fotos de días pasados con la historia diaria por contrato de Yahoo.

    Parte de los contratos de la última cadena completa guardada de cada símbolo, así que solo recupera los que siguen
    listados y se transaron ese día. No toca fotos ya guardadas (una `yahoo` completa del mismo día las reemplaza en
    las consultas)."""
    import yfinance as yf

    symbols = symbols or SYMBOLS
    lo, hi = min(days), max(days) + timedelta(days=1)
    px = yf.download(symbols, start=lo.isoformat(), end=hi.isoformat(), progress=False, auto_adjust=False)["Close"]
    px.index = px.index.strftime("%Y-%m-%d")
    want = {d.isoformat() for d in days}
    total = 0
    for s in symbols:
        last = db.execute(select(OptionSnapshot.id).where(OptionSnapshot.symbol == s, OptionSnapshot.source == "yahoo")
                          .order_by(OptionSnapshot.trade_date.desc()).limit(1)).scalar()
        if last is None:
            log(f"{s}: no hay cadena completa guardada de dónde sacar los contratos")
            continue
        meta = pd.DataFrame(db.execute(select(OptionQuote.contract, OptionQuote.expiration, OptionQuote.type,
                                              OptionQuote.strike).where(OptionQuote.snapshot_id == last)).all(),
                            columns=["contractSymbol", "expiration", "type", "strike"]).set_index("contractSymbol")
        rows = []
        ids = list(meta.index)
        for i in range(0, len(ids), 200):
            b = ids[i:i + 200]
            d = _retry(lambda: yf.download(b, start=lo.isoformat(), end=hi.isoformat(), group_by="ticker", threads=8,
                                           progress=False, auto_adjust=False))
            for c in b:
                if c not in d.columns.get_level_values(0):
                    continue
                for day, r in d[c].dropna(subset=["Close"]).iterrows():
                    if day.strftime("%Y-%m-%d") in want:
                        rows.append((day.strftime("%Y-%m-%d"), c, r.Open, r.High, r.Low, r.Close, r.Volume))
            time.sleep(1)
        h = pd.DataFrame(rows, columns="date contractSymbol open high low close volume".split()).join(meta, on="contractSymbol")
        for day, g in h.groupby("date"):
            n = save_snapshot(db, date.fromisoformat(day), s, "yahoo_hist", float(px.loc[day, s]), quote_rows(g))
            total += n
            log(f"{s} {day}: {n} contratos")
    return total
