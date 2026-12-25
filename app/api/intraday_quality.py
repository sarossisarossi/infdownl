"""Intradía › Calidad: saltos sospechosos de las velas guardadas (lista, contexto de 3 días, estado y revisión)."""
from datetime import date, datetime, timedelta, timezone

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.ingest import eodhd_intraday as I
from app.ingest import intraday_quality as Q
from app.jobs.runner import submit_job
from app.models import Job, JobStatus, JobType

router = APIRouter(prefix="/intraday/quality", tags=["intraday"])
STATUSES = ("nuevo", "reportado", "descartado")


class ScanIn(BaseModel):
    interval: str = "1m"
    codes: list[str] | None = None
    limit: int | None = None
    start: date | None = None
    jump: float = Q.JUMP
    off: float = Q.OFF_SCALE


def _running(db: Session):
    return db.query(Job).filter(Job.type == JobType.intraday_quality,
                                Job.status.in_([JobStatus.pending, JobStatus.running])).first()


@router.post("/scan")
def scan(body: ScanIn, db: Session = Depends(get_db)) -> dict:
    if body.interval not in I.INTERVALS:
        raise HTTPException(400, f"intervalo: {', '.join(I.INTERVALS)}")
    if not (0 < body.jump < 1 and 0 < body.off < 5):
        raise HTTPException(400, "jump y off son fracciones (0,05 = 5 %)")
    run = _running(db)
    if run:
        raise HTTPException(409, f"ya hay una revisión en curso (job {run.id})")
    codes = [c.strip().upper() for c in body.codes if c.strip()] if body.codes else None
    params = {"interval": body.interval, "codes": codes, "limit": body.limit,
              "start": body.start.isoformat() if body.start else None, "jump": body.jump, "off": body.off}
    return {"job_id": str(submit_job(JobType.intraday_quality, params))}


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None or job.type != JobType.intraday_quality:
        raise HTTPException(404, "job no encontrado")
    if job.status not in (JobStatus.pending, JobStatus.running):
        raise HTTPException(400, f"el job ya terminó ({job.status.value})")
    job.status = JobStatus.cancelled
    db.commit()
    return {"ok": True}


@router.get("/current-job")
def current_job(db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.type == JobType.intraday_quality).order_by(Job.created_at.desc()).first()
    return {"job_id": str(job.id) if job else None}


@router.get("/summary")
def summary(db: Session = Depends(get_db)) -> dict:
    rows = db.execute(text("SELECT kind, session, status, count(*) FROM eodhd.intraday_anomaly GROUP BY 1, 2, 3")).all()
    return {"total": sum(r[3] for r in rows),
            "rows": [{"kind": r[0], "session": r[1], "status": r[2], "n": r[3]} for r in rows],
            "tickers": db.execute(text("SELECT count(DISTINCT code) FROM eodhd.intraday_anomaly")).scalar()}


def _where(kind, session, status, code, min_ret):
    w, p = ["1 = 1"], {}
    for col, val in (("kind", kind), ("session", session), ("status", status)):
        if val:
            w.append(f"{col} = :{col}")
            p[col] = val
    if code:
        w.append("code = :code")
        p["code"] = code.strip().upper()
    if min_ret:
        w.append("abs(ret) >= :mr")
        p["mr"] = min_ret
    return " AND ".join(w), p


@router.get("/list")
def list_(kind: str = "", session: str = "", status: str = "", code: str = "", min_ret: float = 0.0,
          order: str = "ret", limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
          db: Session = Depends(get_db)) -> dict:
    w, p = _where(kind, session, status, code, min_ret)
    order_sql = {"ret": "abs(ret) DESC", "reciente": "ts DESC", "volumen": "volume DESC", "ticker": "code, ts"}.get(order)
    if order_sql is None:
        raise HTTPException(400, "order: ret, reciente, volumen, ticker")
    total = db.execute(text(f"SELECT count(*) FROM eodhd.intraday_anomaly WHERE {w}"), p).scalar()
    rows = db.execute(text(
        f"SELECT code, interval, ts, day, kind, session, ret, price_prev, price, eod_close, volume, status, note "
        f"FROM eodhd.intraday_anomaly WHERE {w} ORDER BY {order_sql} LIMIT :l OFFSET :o"), {**p, "l": limit, "o": offset}).all()
    return {"total": total, "rows": [
        {"code": r[0], "interval": r[1], "ts": r[2], "day": r[3], "kind": r[4], "session": r[5], "ret": r[6],
         "price_prev": r[7], "price": r[8], "eod_close": r[9], "volume": r[10], "status": r[11], "note": r[12]}
        for r in rows]}


@router.get("/context")
def context(code: str, ts: int, interval: str = "1m", db: Session = Depends(get_db)) -> dict:
    """Las velas del día anterior, del día del salto y del día siguiente (con velas guardadas), con el cierre diario y
    los otros saltos registrados esos días, para revisarlos uno por uno."""
    code = code.strip().upper()
    if interval not in I.stored_intervals(code):
        raise HTTPException(404, f"{code} no tiene velas de {interval} guardadas")
    when = datetime.fromtimestamp(ts, timezone.utc)
    t0 = int((when - timedelta(days=9)).timestamp())
    t1 = int((when + timedelta(days=9)).timestamp())
    df = I.read_bars(interval, code, t0, t1)
    if df.empty:
        raise HTTPException(404, "sin velas cerca de esa fecha")
    et = pd.to_datetime(df["ts"], unit="s", utc=True).dt.tz_convert(Q.NY)
    df["day"] = et.dt.date
    df["minute"] = et.dt.hour * 60 + et.dt.minute
    day = pd.Timestamp(when).tz_convert(Q.NY).date()
    days = sorted(df["day"].unique())
    prev = [d for d in days if d < day][-1:]
    nxt = [d for d in days if d > day][:1]
    picked = prev + ([day] if day in days else []) + nxt
    eod = {r[0]: (float(r[1]), float(r[2]) if r[2] is not None else None) for r in db.execute(text(
        "SELECT date, close, volume FROM eodhd.eod_price WHERE exchange_code = 'US' AND code = :c AND date = ANY(:d)"),
        {"c": code, "d": picked})}
    an = db.execute(text("SELECT ts, kind, ret, status FROM eodhd.intraday_anomaly WHERE exchange_code = 'US' AND "
                         "code = :c AND interval = :i AND day = ANY(:d)"), {"c": code, "i": interval, "d": picked}).all()
    out = []
    for d in picked:
        g = df[df["day"] == d]
        out.append({"day": d, "role": "salto" if d == day else ("anterior" if d < day else "siguiente"), "n": len(g),
                    "t": g["ts"].tolist(), "minute": g["minute"].tolist(), "c": g["close"].tolist(), "h": g["high"].tolist(),
                    "l": g["low"].tolist(), "v": g["volume"].tolist(), "eod_close": eod.get(d, (None, None))[0],
                    "eod_volume": eod.get(d, (None, None))[1], "volume_1m": int(g["volume"].sum()),
                    "anomalies": [{"ts": a[0], "kind": a[1], "ret": a[2], "status": a[3]} for a in an
                                  if a[0] in set(g["ts"])]})
    return {"code": code, "interval": interval, "ts": ts, "day": day, "days": out}


class StatusIn(BaseModel):
    code: str
    interval: str = "1m"
    ts: int
    status: str
    note: str | None = None


@router.post("/status")
def set_status(body: StatusIn, db: Session = Depends(get_db)) -> dict:
    """Marca un salto como reportado o descartado (y su nota). No toca las velas."""
    if body.status not in STATUSES:
        raise HTTPException(400, f"status: {', '.join(STATUSES)}")
    n = db.execute(text("UPDATE eodhd.intraday_anomaly SET status = :s, note = :n WHERE exchange_code = 'US' AND "
                        "code = :c AND interval = :i AND ts = :t"),
                   {"s": body.status, "n": body.note, "c": body.code.strip().upper(), "i": body.interval, "t": body.ts}).rowcount
    db.commit()
    if not n:
        raise HTTPException(404, "salto no encontrado")
    return {"ok": True}
