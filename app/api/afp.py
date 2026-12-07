"""Pestañas AFP: Consolidar (estado de los archivos chistAFP* y job de consolidación) y Consultar (filtros sobre
consolidado_afp.parquet, vista previa y descarga CSV). Solo lectura sobre los archivos de origen."""
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.afp import service
from app.api.schemas import JobOut
from app.db import get_db
from app.jobs.runner import submit_job
from app.models import Job, JobStatus, JobType

router = APIRouter(prefix="/afp", tags=["afp"])


@router.get("/status")
def afp_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    out = service.status()
    last = db.query(Job).filter(Job.type == JobType.afp_consolidate).order_by(Job.created_at.desc()).first()
    out["last_job"] = JobOut.model_validate(last).model_dump(mode="json") if last else None
    out["running"] = bool(last and last.status in (JobStatus.pending, JobStatus.running))
    return out


class ConsolidateIn(BaseModel):
    rebuild: bool = False
    allow_overlap: bool = False


@router.post("/consolidate")
def afp_consolidate(body: ConsolidateIn, db: Session = Depends(get_db)):
    running = db.query(Job).filter(Job.type == JobType.afp_consolidate,
                                   Job.status.in_([JobStatus.pending, JobStatus.running])).first()
    if running:
        raise HTTPException(409, f"ya hay una consolidación en curso (job {running.id})")
    return {"job_id": submit_job(JobType.afp_consolidate, body.model_dump())}


def _or_404(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except service.FilterError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/values")
def afp_values() -> dict[str, list[str]]:
    return _or_404(service.values)


class QueryIn(BaseModel):
    afp: list[str] = []
    fondo: list[str] = []
    instrumento: list[str] = []
    fecha: str | None = None  # 2022 · 2022-10 · 2022-01..2022-06 · varios separados por ;
    texto: str | None = None  # nemotécnico o nombre del emisor contiene…
    limit: int = 200


@router.post("/query")
def afp_query(body: QueryIn) -> dict[str, Any]:
    return _or_404(service.query, body.afp, body.fondo, body.instrumento, body.fecha, body.texto,
                   max(1, min(body.limit, 2000)))


class PivotIn(QueryIn):
    rows: str = "afp"  # afp · fondo · afp_fondo · nemo
    value: str = "inversion"  # inversion · unidades · precio


@router.post("/pivot")
def afp_pivot(body: PivotIn) -> dict[str, Any]:
    return _or_404(service.pivot, body.afp, body.fondo, body.instrumento, body.fecha, body.texto, body.rows, body.value)


@router.get("/export")
def afp_export(afp: list[str] = Query([]), fondo: list[str] = Query([]), instrumento: list[str] = Query([]),
               fecha: str | None = None, texto: str | None = None, sep: str = ";"):
    if sep not in (";", ",", "\t", "|"):
        raise HTTPException(400, "separador no válido")
    # valida los filtros antes de empezar a enviar (después ya no se puede devolver un error)
    _or_404(service.query, afp, fondo, instrumento, fecha, texto, 1)
    name = f"afp_{datetime.now():%Y%m%d_%H%M%S}.csv"
    return StreamingResponse(service.export_csv(afp, fondo, instrumento, fecha, texto, sep),
                             media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})
