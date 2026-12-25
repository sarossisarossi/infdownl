"""Pestañas Opciones: fotos guardadas, resumen por símbolo y cadena por vencimiento."""
from datetime import date

import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.ingest import options_yahoo as O
from app.jobs.runner import submit_job
from app.models import Job, JobStatus, JobType

router = APIRouter(prefix="/options", tags=["options"])

# la foto preferida de cada símbolo y día: la cadena completa; si no hay, la reconstruida (solo transados)
BEST = """SELECT DISTINCT ON (trade_date, symbol) * FROM option_snapshot
          ORDER BY trade_date, symbol, (source = 'yahoo') DESC"""


@router.get("/status")
def status(db: Session = Depends(get_db)) -> dict:
    dates = db.execute(text(
        f"SELECT trade_date, count(*), sum(n_contracts), bool_and(source = 'yahoo'), max(captured_at) "
        f"FROM ({BEST}) s GROUP BY 1 ORDER BY 1 DESC")).all()
    target = O.target_session()
    return {"symbols": [{"symbol": s, "name": O.NAMES[s]} for s in O.SYMBOLS],
            "dates": [{"date": d, "symbols": n, "contracts": int(c), "complete": ok, "captured_at": at}
                      for d, n, c, ok, at in dates],
            "auto": get_settings().options_auto, "cron": get_settings().options_cron, "target": target}


@router.post("/capture")
def capture(db: Session = Depends(get_db)) -> dict:
    if O.target_session() is None:
        raise HTTPException(409, "El mercado está abierto: la foto del día se puede tomar desde 20 minutos antes del cierre.")
    running = db.query(Job).filter(Job.type == JobType.options_snapshot,
                                   Job.status.in_([JobStatus.pending, JobStatus.running])).first()
    return {"job_id": str(running.id if running else submit_job(JobType.options_snapshot))}


# IV "en el dinero": primer vencimiento a 20 días o más, strike más cercano al precio, promedio call y put
_SUMMARY = f"""
WITH s AS (SELECT * FROM ({BEST}) x WHERE trade_date = :d),
tot AS (
  SELECT q.snapshot_id,
         sum(volume) FILTER (WHERE type = 'C') call_vol, sum(volume) FILTER (WHERE type = 'P') put_vol,
         sum(open_interest) FILTER (WHERE type = 'C') call_oi, sum(open_interest) FILTER (WHERE type = 'P') put_oi,
         avg((ask > 0)::int) bidask_share
  FROM option_quote q JOIN s ON s.id = q.snapshot_id GROUP BY 1),
atm AS (
  SELECT DISTINCT ON (q.snapshot_id, q.type) q.snapshot_id, q.type, q.iv
  FROM option_quote q JOIN s ON s.id = q.snapshot_id
  WHERE q.iv > 0.01 AND q.ask > 0 AND q.expiration >= s.trade_date + 20
  ORDER BY q.snapshot_id, q.type, q.expiration, abs(q.strike - s.underlying_price))
SELECT s.symbol, s.source, s.underlying_price, s.n_contracts, tot.call_vol, tot.put_vol, tot.call_oi, tot.put_oi,
       tot.bidask_share, (SELECT avg(iv) FROM atm WHERE atm.snapshot_id = s.id) atm_iv
FROM s JOIN tot ON tot.snapshot_id = s.id ORDER BY (s.symbol <> 'SPY'), s.symbol
"""


@router.get("/summary")
def summary(day: date, db: Session = Depends(get_db)) -> list[dict]:
    out = []
    for r in db.execute(text(_SUMMARY), {"d": day}).mappings():
        x = {k: (float(v) if k not in ("symbol", "source") and v is not None else v) for k, v in r.items()}
        if (x["bidask_share"] or 0) < 0.5:  # casi sin bid/ask: la IV de Yahoo no sirve
            x["atm_iv"] = None
        x["name"] = O.NAMES.get(x["symbol"], x["symbol"])
        out.append(x)
    return out


@router.get("/expirations")
def expirations(symbol: str, day: date, db: Session = Depends(get_db)) -> list[dict]:
    rows = db.execute(text(
        f"SELECT q.expiration, count(*), sum(volume), sum(open_interest) FROM ({BEST}) s "
        "JOIN option_quote q ON q.snapshot_id = s.id WHERE s.symbol = :s AND s.trade_date = :d "
        "GROUP BY 1 ORDER BY 1"), {"s": symbol, "d": day}).all()
    return [{"expiration": e, "contracts": n, "volume": None if v is None else int(v),
             "open_interest": None if oi is None else int(oi)} for e, n, v, oi in rows]


@router.get("/chain")
def chain(symbol: str, day: date, expiration: date, db: Session = Depends(get_db)) -> dict:
    snap = db.execute(text(f"SELECT * FROM ({BEST}) s WHERE symbol = :s AND trade_date = :d"),
                      {"s": symbol, "d": day}).mappings().first()
    if snap is None:
        return {"source": None, "price": None, "rows": []}
    rows = db.execute(text(
        "SELECT type, strike, last, bid, ask, volume, open_interest, iv, last_trade_at FROM option_quote "
        "WHERE snapshot_id = :i AND expiration = :e ORDER BY strike, type"),
        {"i": snap["id"], "e": expiration}).mappings().all()
    return {"source": snap["source"], "price": snap["underlying_price"], "rows": [dict(r) for r in rows]}


@router.get("/density")
def density(symbol: str, expiration: date, days: str, db: Session = Depends(get_db)) -> list[dict]:
    """Distribución implícita de un vencimiento en cada fecha pedida (`days`: fechas ISO separadas por coma)."""
    from app.analysis.options_density import density as calc

    out = []
    for d in days.split(","):
        day = date.fromisoformat(d)
        snap = db.execute(text(f"SELECT * FROM ({BEST}) s WHERE symbol = :s AND trade_date = :d"),
                          {"s": symbol, "d": day}).mappings().first()
        if snap is None or snap["underlying_price"] is None:
            out.append({"date": d, "error": "no hay foto guardada de ese día"})
            continue
        rows = db.execute(text(
            "SELECT type, strike, bid, ask, last, last_trade_at FROM option_quote "
            "WHERE snapshot_id = :i AND expiration = :e"), {"i": snap["id"], "e": expiration}).mappings().all()
        r = calc([dict(x) for x in rows], day, expiration, float(snap["underlying_price"]),
                 trust_last=snap["source"] == "yahoo_hist")
        out.append({"date": d, "source": snap["source"], **r})
    return out


CSV_FIELDS = [("open_interest", "oi"), ("volume", "volumen"), ("iv", "iv"), ("bid", "bid"), ("ask", "ask"), ("last", "ultimo")]


@router.get("/chain/export")
def chain_export(symbol: str, day: date, expiration: date, compare: date | None = None,
                 sep: str = Query(";", pattern="^[;,]$"), db: Session = Depends(get_db)):
    """CSV de la cadena completa de un vencimiento (todos los strikes): calls | strike | puts. Con `compare`, agrega
    las mismas columnas de esa fecha (sufijo _cmp). Coma decimal si sep=';'. La IV va en blanco si no hay bid/ask."""
    now, prev = chain(symbol, day, expiration, db), (chain(symbol, compare, expiration, db) if compare else None)
    if not now["rows"]:
        raise HTTPException(404, "no hay contratos de ese vencimiento en esa fecha")
    fmt = (lambda v: "" if v is None else str(round(v, 6)).replace(".", ",")) if sep == ";" else \
          (lambda v: "" if v is None else str(round(v, 6)))
    def cell(q, f):
        if q is None:
            return ""
        v = q[f]
        if f == "iv" and not (q["ask"] and v and v > 0.01):  # sin bid/ask la IV de Yahoo no sirve
            v = None
        return fmt(v) if isinstance(v, float) else ("" if v is None else v)
    def block(c):
        by = {(q["type"], q["strike"]): q for q in c["rows"]} if c else {}
        return by
    a, b = block(now), block(prev)
    strikes = sorted({k for _, k in a} | {k for _, k in b})
    head = ["simbolo", "fecha", "vencimiento", "fuente", "precio_subyacente", "strike"]
    for suf in ([""] + (["_cmp"] if prev else [])):
        head += [f"call_{n}{suf}" for _, n in CSV_FIELDS] + [f"put_{n}{suf}" for _, n in CSV_FIELDS]
    if prev:
        head += ["fecha_cmp", "fuente_cmp", "precio_subyacente_cmp"]
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=sep)
    w.writerow(head)
    for k in strikes:
        row = [symbol, day.isoformat(), expiration.isoformat(), now["source"], fmt(now["price"]), fmt(k)]
        for src in ([a] + ([b] if prev else [])):
            row += [cell(src.get(("C", k)), f) for f, _ in CSV_FIELDS] + [cell(src.get(("P", k)), f) for f, _ in CSV_FIELDS]
        if prev:
            row += [compare.isoformat(), prev["source"] or "", fmt(prev["price"])]
        w.writerow(row)
    name = f"opciones_{symbol}_{expiration.isoformat()}_{day.isoformat()}.csv"
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
