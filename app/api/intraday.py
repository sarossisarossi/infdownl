"""Pestañas Intradía: descarga (plan, costo, job), cobertura por ticker y visor de velas."""
import shutil
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal, get_db
from app.ingest import eodhd_intraday as I
from app.jobs.runner import submit_job
from app.models import Job, JobStatus, JobType

router = APIRouter(prefix="/intraday", tags=["intraday"])

# grupos predefinidos (monto diario transado promedio, US$): (intervalo, desde, liquidez mínima, liquidez máxima)
GROUPS = {
    "liquidas_1m": ("1m", None, 1e6, None),  # más de US$ 1 M/día: velas de 1 minuto
    "poco_transadas_5m": ("5m", None, 0.0, 1e6),  # menos de US$ 1 M/día: velas de 5 minutos
}


class PlanIn(BaseModel):
    interval: str = "1m"
    start: date | None = None  # por omisión: 5 años atrás (1m) o desde 2020-10 (5m, 1h)
    end: date | None = None
    min_liq: float = 1e6
    max_liq: float | None = None
    codes: list[str] | None = None  # tickers elegidos (ignora la liquidez)
    limit_tickers: int | None = None
    daily_cap: int | None = None  # tope de llamadas por día GMT; None = el de la configuración; 0 = sin tope


def _args(b: PlanIn) -> dict:
    if b.interval not in I.INTERVALS:
        raise HTTPException(400, f"intervalo: {', '.join(I.INTERVALS)}")
    today = date.today()
    start = b.start or (max(I.MIN_DATE[b.interval], date(today.year - 5, today.month, min(today.day, 28))))
    end = b.end or today
    if start > end:
        raise HTTPException(400, "la fecha inicial es posterior a la final")
    return dict(interval=b.interval, start=start, end=end, min_liq=b.min_liq, max_liq=b.max_liq, codes=b.codes,
                limit_tickers=b.limit_tickers)


def _running(db: Session):
    return db.query(Job).filter(Job.type == JobType.intraday, Job.status.in_([JobStatus.pending, JobStatus.running])).first()


@router.get("/status")
def status(db: Session = Depends(get_db)) -> dict:
    d = I.base_dir()
    d.mkdir(parents=True, exist_ok=True)
    du = shutil.disk_usage(d)
    rows = db.execute(text(
        "SELECT interval, status, count(*), coalesce(sum(n_rows), 0), count(DISTINCT code), coalesce(sum(calls), 0), "
        "max(fetched_at) FROM eodhd.intraday_window GROUP BY 1, 2 ORDER BY 1, 2")).all()
    quota = None
    try:
        from app.ingest.eodhd_bulk import user_quota
        quota = user_quota()
    except Exception as e:  # sin red o token: el resto de la pantalla sirve igual
        quota = {"error": type(e).__name__}
    return {"dir": str(d), "disk_free_gb": round(du.free / 1e9, 1), "disk_total_gb": round(du.total / 1e9, 1),
            "windows": [{"interval": r[0], "status": r[1], "windows": r[2], "rows": int(r[3]), "tickers": r[4],
                         "calls": int(r[5]), "last": r[6]} for r in rows], "quota": quota,
            "groups": {k: {"interval": v[0], "min_liq": v[2], "max_liq": v[3]} for k, v in GROUPS.items()},
            "cost": I.COST, "spans": I.SPAN, "daily_cap": get_settings().intraday_daily_cap,
            "used_today": I.used_today(SessionLocal)}


@router.post("/plan")
def plan(body: PlanIn, db: Session = Depends(get_db)) -> dict:
    """Qué falta por pedir, con el costo en llamadas, los días de cuota y el tamaño estimado. No gasta cuota."""
    a = _args(body)
    p = I.plan(db, **a)
    p.pop("items")
    p.update(start=a["start"], end=a["end"])
    q = None
    try:
        from app.ingest.eodhd_bulk import user_quota
        q = user_quota()
    except Exception:
        pass
    daily = (q["daily_limit"] - 10_000) if q and q.get("daily_limit") else 90_000
    cap = get_settings().intraday_daily_cap if body.daily_cap is None else body.daily_cap
    if cap > 0:
        daily = min(daily, cap)
    p["daily_cap"] = cap
    p["days_of_quota"] = round(p["calls"] / daily, 1) if daily > 0 else None
    p["remaining"] = q["remaining"] if q else None
    return p


@router.post("/download")
def download(body: PlanIn, db: Session = Depends(get_db)):
    run = _running(db)
    if run:
        raise HTTPException(409, f"ya hay una descarga intradía en curso (job {run.id})")
    a = _args(body)
    p = I.plan(db, **a)
    if not p["windows"]:
        raise HTTPException(400, "no hay nada por pedir: todo lo de ese rango ya está descargado")
    params = {"interval": a["interval"], "start": a["start"].isoformat(), "end": a["end"].isoformat(),
              "min_liq": a["min_liq"], "max_liq": a["max_liq"], "codes": a["codes"], "limit_tickers": a["limit_tickers"],
              "exchange_code": "US", "daily_cap": body.daily_cap}
    return {"job_id": str(submit_job(JobType.intraday, params)), "windows": p["windows"], "tickers": p["tickers"],
            "calls": p["calls"]}


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None or job.type != JobType.intraday:
        raise HTTPException(404, "job no encontrado")
    if job.status not in (JobStatus.pending, JobStatus.running):
        raise HTTPException(400, f"el job ya terminó ({job.status.value})")
    job.status = JobStatus.cancelled
    db.commit()
    return {"ok": True}


@router.get("/current-job")
def current_job(db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.type == JobType.intraday).order_by(Job.created_at.desc()).first()
    return {"job_id": str(job.id) if job else None}


@router.get("/coverage")
def coverage(interval: str = "1m", q: str = "", problem: str = "", limit: int = Query(200, ge=1, le=1000),
             offset: int = Query(0, ge=0), db: Session = Depends(get_db)) -> dict:
    """Por ticker: ventanas pedidas, con datos, vacías y con error, velas y primer/último día. `problem`: error | empty."""
    if interval not in I.INTERVALS:
        raise HTTPException(400, f"intervalo: {', '.join(I.INTERVALS)}")
    having = {"error": "HAVING count(*) FILTER (WHERE status = 'error') > 0",
              "empty": "HAVING count(*) FILTER (WHERE status = 'done') = 0 AND count(*) FILTER (WHERE status = 'empty') > 0",
              "": ""}.get(problem)
    if having is None:
        raise HTTPException(400, "problem: error o empty")
    base = ("FROM eodhd.intraday_window w WHERE w.exchange_code = 'US' AND w.interval = :i AND (w.code ILIKE :q) "
            f"GROUP BY w.code {having}")
    prm = {"i": interval, "q": f"%{q.strip()}%", "lim": limit, "off": offset}
    total = db.execute(text(f"SELECT count(*) FROM (SELECT 1 {base}) z"), prm).scalar()
    rows = db.execute(text(
        "SELECT w.code, count(*) FILTER (WHERE status = 'done'), count(*) FILTER (WHERE status = 'empty'), "
        "count(*) FILTER (WHERE status = 'error'), coalesce(sum(n_rows), 0), "
        "min(from_date) FILTER (WHERE status = 'done'), max(req_to) FILTER (WHERE status = 'done'), max(fetched_at), "
        f"max(error) FILTER (WHERE status = 'error') {base} ORDER BY 5 DESC, 1 LIMIT :lim OFFSET :off"), prm).all()
    keys = ["code", "done", "empty", "error", "rows", "first", "last", "fetched_at", "error_text"]
    return {"total": total, "rows": [dict(zip(keys, r)) for r in rows]}


@router.get("/series")
def series(code: str, interval: str = "1m", start: date | None = None, end: date | None = None, rule: str = "auto",
           adjust: bool = False, max_bars: int = Query(1500, ge=100, le=5000), db: Session = Depends(get_db)) -> dict:
    """Velas guardadas de un ticker. `rule`: auto | 1m | 5m | 15m | 1h | 1d (auto agrega hasta caber en `max_bars`)."""
    code = code.strip().upper()
    have = I.stored_intervals(code)
    if interval not in I.INTERVALS or interval not in have:
        raise HTTPException(404, f"{code} no tiene velas de {interval} guardadas" +
                            (f" (hay: {', '.join(have)})" if have else ""))
    if rule != "auto" and rule not in I.RULES:
        raise HTTPException(400, f"rule: auto, {', '.join(I.RULES)}")
    end = end or date.today()
    start = start or (end - timedelta(days=5))
    if start > end:
        raise HTTPException(400, "la fecha inicial es posterior a la final")
    t0 = int(datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc).timestamp())
    t1 = int(datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc).timestamp()) - 1
    df = I.read_bars(interval, code, t0, t1)
    if adjust and not df.empty:
        sp = [(r[0], r[1], r[2]) for r in db.execute(text(
            "SELECT date, ratio_new, ratio_old FROM eodhd.split WHERE exchange_code = 'US' AND code = :c AND "
            "removed_at IS NULL AND date > :d0 ORDER BY date"), {"c": code, "d0": start})]
        df = I.adjust_splits(df, sp)
    order = ["1m", "5m", "15m", "1h", "1d"]
    if rule == "auto":
        rule = interval
        while len(df) > max_bars and order.index(rule) < len(order) - 1:
            rule = order[order.index(rule) + 1]
            df = I.resample(df, rule)
    elif rule != interval:
        df = I.resample(df, rule)
    if len(df) > max_bars:
        df = df.iloc[-max_bars:]
    return {"code": code, "interval": interval, "shown": rule, "adjusted": adjust, "intervals": have, "n": len(df),
            "t": df["ts"].tolist(), "o": df["open"].tolist(), "h": df["high"].tolist(), "l": df["low"].tolist(),
            "c": df["close"].tolist(), "v": df["volume"].tolist()}
