"""Sondeo intradía de las cadenas de Yahoo (cada 15 minutos, días hábiles de NYSE).

No guarda cadenas completas: por símbolo y vencimiento guarda totales de OI y volumen (calls/puts), el precio del
subyacente y una huella del OI de cada contrato. Sirve para saber a qué hora Yahoo actualiza el OI (la huella
cambia) y cómo se acumula el volumen en el día, sin guardar cientos de miles de filas diarias.
"""
import hashlib
import logging
from collections.abc import Callable
from datetime import datetime, timezone

import exchange_calendars as xcals
import pandas as pd
from datetime import timedelta

from sqlalchemy import delete, insert
from sqlalchemy.orm import Session

from app.ingest.options_yahoo import NY, SYMBOLS, fetch_chain
from app.models import OptionIntradayQuote, OptionIntradaySnapshot, OptionProbe

log = logging.getLogger(__name__)


def aggregate(rows: list[dict], price: float | None, symbol: str, at: datetime) -> list[dict]:
    """Una fila por vencimiento con totales y huella del OI."""
    by: dict = {}
    for r in rows:
        by.setdefault(r["expiration"], []).append(r)
    out = []
    for exp, rs in sorted(by.items()):
        oi = {"C": 0, "P": 0}
        vol = {"C": 0, "P": 0}
        for r in rs:
            oi[r["type"]] += r["open_interest"] or 0
            vol[r["type"]] += r["volume"] or 0
        h = hashlib.md5(";".join(f"{r['contract']}:{r['open_interest'] or 0}" for r in sorted(rs, key=lambda x: x["contract"])).encode()).hexdigest()[:16]
        out.append({"captured_at": at, "symbol": symbol, "expiration": exp, "underlying_price": price, "n_contracts": len(rs),
                    "oi_calls": oi["C"], "oi_puts": oi["P"], "vol_calls": vol["C"], "vol_puts": vol["P"], "oi_hash": h})
    return out


def is_session_now(now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return bool(xcals.get_calendar("XNYS").is_session(pd.Timestamp(now.astimezone(NY).date())))


RETENTION_DAYS = 30


def in_market_window(now: datetime | None = None) -> bool:
    """¿La hora está entre la apertura y 2 minutos después del cierre de NYSE (cierres anticipados incluidos)?"""
    now = now or datetime.now(timezone.utc)
    cal = xcals.get_calendar("XNYS")
    day = pd.Timestamp(now.astimezone(NY).date())
    if not cal.is_session(day):
        return False
    return cal.session_open(day).to_pydatetime() <= now <= cal.session_close(day).to_pydatetime() + timedelta(minutes=2)


def save_intraday(db: Session, symbol: str, price: float | None, rows: list[dict], at: datetime) -> int:
    """Guarda la cadena completa de la pasada (sin open/high/low ni el símbolo del contrato)."""
    if not rows:
        return 0
    snap = OptionIntradaySnapshot(captured_at=at, symbol=symbol, underlying_price=price, n_contracts=len(rows))
    db.add(snap)
    db.flush()
    keys = ("expiration", "type", "strike", "bid", "ask", "last", "iv", "volume", "open_interest", "last_trade_at")
    db.execute(insert(OptionIntradayQuote), [{"snapshot_id": snap.id, **{k: r[k] for k in keys}} for r in rows])
    return len(rows)


def purge_intraday(db: Session, now: datetime | None = None, days: int = RETENTION_DAYS) -> int:
    """Borra las pasadas intradía de más de `days` días (solo option_intraday_*; las fotos diarias no se tocan)."""
    cut = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    ids = [r[0] for r in db.execute(
        OptionIntradaySnapshot.__table__.select().with_only_columns(OptionIntradaySnapshot.id).where(OptionIntradaySnapshot.captured_at < cut))]
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        db.execute(delete(OptionIntradayQuote).where(OptionIntradayQuote.snapshot_id.in_(part)))
        db.execute(delete(OptionIntradaySnapshot).where(OptionIntradaySnapshot.id.in_(part)))
        db.commit()
    return len(ids)


def run_probe(db: Session, symbols: list[str] | None = None, fetch: Callable = fetch_chain, now: datetime | None = None,
              only_sessions: bool = True) -> dict:
    """Un sondeo de todos los símbolos. Un símbolo que falla no detiene a los demás."""
    at = now or datetime.now(timezone.utc)
    if only_sessions and not is_session_now(at):
        return {"saved": [], "failed": [], "skipped": "no es día hábil"}
    saved, failed = [], []
    full = in_market_window(at)  # cadena completa solo con el mercado abierto; fuera de horario, solo totales
    for s in symbols or SYMBOLS:
        try:
            price, rows = fetch(s)
            t = datetime.now(timezone.utc)
            recs = aggregate(rows, price, s, t)
            if not recs:
                failed.append(s)
                continue
            db.execute(insert(OptionProbe), recs)
            if full:
                save_intraday(db, s, price, rows, t)
            db.commit()
            saved.append(s)
        except Exception as e:  # noqa: BLE001
            db.rollback()
            failed.append(s)
            log.warning("sondeo %s: %s %s", s, type(e).__name__, str(e)[:150])
    return {"saved": saved, "failed": failed}
