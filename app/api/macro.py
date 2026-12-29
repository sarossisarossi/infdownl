"""Módulo Macro: catálogo, actualización (job macro_update) e historial. El resto de la API llega en la fase 4."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.ingest.macro_catalog import BY_CODE, CATEGORIES, UNAVAILABLE
from app.jobs.runner import submit_job
from app.models import Job, JobStatus, JobType

router = APIRouter(prefix="/macro", tags=["macro"])


class UpdateBody(BaseModel):
    category: str | None = None
    force: bool = False


def _running(db: Session):
    return db.query(Job).filter(Job.type == JobType.macro_update, Job.status.in_([JobStatus.pending, JobStatus.running])).first()


def _submit(db: Session, params: dict) -> dict:
    r = _running(db)
    if r is not None:  # no se solapan dos actualizaciones
        return {"job_id": str(r.id), "already_running": True}
    return {"job_id": str(submit_job(JobType.macro_update, params)), "already_running": False}


@router.get("/categories")
def categories() -> dict:
    return {"categories": CATEGORIES, "unavailable": [{"name": a, "why": b, "substitute": c} for a, b, c in UNAVAILABLE]}


@router.get("/indicators")
def indicators(category: str | None = None, q: str | None = None, db: Session = Depends(get_db)) -> dict:
    sql = ("SELECT i.code, i.name, i.category, i.source, i.source_series_id, i.unit_short, i.frequency_short, i.seasonal_adjustment, "
           "i.vintage_mode, i.note, i.observation_start, i.observation_end, i.last_success_at, i.last_error, "
           "(SELECT count(*) FROM macro.observation o WHERE o.indicator_id = i.id) AS n_rows "
           "FROM macro.indicator i WHERE i.active AND (CAST(:c AS text) IS NULL OR i.category = :c) "
           "AND (CAST(:q AS text) IS NULL OR i.code ILIKE '%' || :q || '%' OR i.name ILIKE '%' || :q || '%') ORDER BY i.category, i.code")
    return {"indicators": [dict(r) for r in db.execute(text(sql), {"c": category, "q": q}).mappings()]}


@router.post("/update")
def update_all(body: UpdateBody | None = None, db: Session = Depends(get_db)) -> dict:
    body = body or UpdateBody()
    if body.category and body.category not in CATEGORIES:
        raise HTTPException(400, f"categoría desconocida: {body.category}")
    return _submit(db, {"category": body.category, "force": body.force})


@router.post("/update/{code}")
def update_one(code: str, force: bool = False, db: Session = Depends(get_db)) -> dict:
    if code not in BY_CODE:
        raise HTTPException(404, f"{code} no está en el catálogo")
    return _submit(db, {"codes": [code], "force": force})


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    """Series atrasadas, sin datos o con error en el último intento."""
    from app.ingest import macro as M
    return {"problems": M.health(db)}


@router.get("/calendar")
def calendar(days: int = 45, back: int = 7, db: Session = Depends(get_db)) -> dict:
    """Publicaciones destacadas y reuniones del FOMC entre hoy−back y hoy+days. Para cada publicación, la última fecha
    pasada y, si FRED ya la anunció, la próxima (si no, queda en null: no se estima)."""
    from datetime import date, timedelta

    from app.ingest.macro_calendar import KEY_RELEASES
    today = date.today()
    lo, hi = today - timedelta(days=back), today + timedelta(days=days)
    rel = db.execute(text(
        "SELECT d.release_id, r.name, d.date FROM macro.release_date d JOIN macro.release r ON r.id = d.release_id "
        "WHERE d.release_id = ANY(:ids) AND d.date BETWEEN :a AND :b ORDER BY d.date"), {"ids": list(KEY_RELEASES), "a": lo, "b": hi}).all()
    events = [{"date": d, "kind": "release", "release_id": rid, "name": KEY_RELEASES[rid], "source_name": nm, "upcoming": d >= today}
              for rid, nm, d in rel]
    for e in db.execute(text("SELECT date, name, note, start_date FROM macro.calendar_event WHERE kind = 'fomc' AND date BETWEEN :a AND :b ORDER BY date"),
                        {"a": lo, "b": hi}).mappings():
        events.append({"date": e["date"], "kind": "fomc", "name": e["name"], "note": e["note"], "start_date": e["start_date"], "upcoming": e["date"] >= today})
    events.sort(key=lambda x: x["date"])
    nxt = {}
    for rid, nm in KEY_RELEASES.items():
        last = db.execute(text("SELECT max(date) FROM macro.release_date WHERE release_id = :r AND date < :t"), {"r": rid, "t": today}).scalar()
        up = db.execute(text("SELECT min(date) FROM macro.release_date WHERE release_id = :r AND date >= :t"), {"r": rid, "t": today}).scalar()
        nxt[rid] = {"name": nm, "last": last, "next": up}
    fomc = db.execute(text("SELECT min(date) FROM macro.calendar_event WHERE kind = 'fomc' AND date >= :t"), {"t": today}).scalar()
    return {"today": today, "events": events, "releases": list(nxt.values()), "next_fomc": fomc,
            "consensus": "No hay consenso de analistas: no existe una fuente gratuita fiable, así que no se muestra."}


@router.get("/update-history")
def update_history(code: str | None = None, limit: int = 200, db: Session = Depends(get_db)) -> dict:
    rows = db.execute(text(
        "SELECT id, job_id, indicator_code, source, mode, started_at, finished_at, obs_start, obs_end, rows_received, rows_new, "
        "rows_revised, rows_closed, rows_conflict, rows_failed, api_calls, status, message FROM macro.update_log "
        "WHERE (CAST(:c AS text) IS NULL OR indicator_code = :c) ORDER BY id DESC LIMIT :n"), {"c": code, "n": min(max(limit, 1), 2000)}).mappings()
    return {"runs": [dict(r) for r in rows]}
