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


@router.get("/update-history")
def update_history(code: str | None = None, limit: int = 200, db: Session = Depends(get_db)) -> dict:
    rows = db.execute(text(
        "SELECT id, job_id, indicator_code, source, mode, started_at, finished_at, obs_start, obs_end, rows_received, rows_new, "
        "rows_revised, rows_closed, rows_conflict, rows_failed, api_calls, status, message FROM macro.update_log "
        "WHERE (CAST(:c AS text) IS NULL OR indicator_code = :c) ORDER BY id DESC LIMIT :n"), {"c": code, "n": min(max(limit, 1), 2000)}).mappings()
    return {"runs": [dict(r) for r in rows]}
