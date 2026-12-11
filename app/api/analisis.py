"""Sección Análisis. Monto transado por sector (app/analisis/monto_transado.py)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.analisis import monto_transado as mt
from app.analisis import senal_semanal as ss
from app.db import get_db
from app.jobs.runner import submit_job
from app.models import EodhdExchange, Job, JobStatus, JobType

router = APIRouter(tags=["analisis"])


def _bolsas(bolsas: str | None) -> list[str] | None:
    return [b for b in bolsas.split(",") if b] if bolsas else None


def _or_404(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/analisis/monto/bolsas")
def monto_exchanges(db: Session = Depends(get_db)):
    """Bolsas con acciones con precios, con el estado de su cálculo."""
    return mt.exchanges(db)


@router.get("/analisis/monto/{exchange}/sub")
def monto_sub(exchange: str):
    """Bolsas dentro de la bolsa EODHD (en US: NYSE, NASDAQ, OTC…), con su participación en el monto."""
    return _or_404(mt.bolsas, exchange)


@router.get("/analisis/monto/{exchange}/resumen")
def monto_resumen(exchange: str, bolsas: str | None = None, freq: str = Query("anual", pattern="^(anual|mensual)$"),
                  desde: str | None = None, hasta: str | None = None, limpio: bool = True):
    return _or_404(mt.resumen, exchange, _bolsas(bolsas), freq, desde, hasta, limpio)


@router.get("/analisis/monto/{exchange}/top")
def monto_top(exchange: str, periodo: str, sector: str | None = None, bolsas: str | None = None,
              limit: int = Query(25, ge=1, le=500), limpio: bool = True):
    return _or_404(mt.top, exchange, _bolsas(bolsas), periodo, sector, limit, limpio)


@router.get("/analisis/monto/{exchange}/export")
def monto_export(exchange: str, bolsas: str | None = None, freq: str = Query("anual", pattern="^(anual|mensual)$"),
                 desde: str | None = None, hasta: str | None = None,
                 tabla: str = Query("sector", pattern="^(sector|accion)$"), sep: str = Query(";", pattern="^[;,]$"),
                 limpio: bool = True):
    body = _or_404(mt.csv_export, exchange, _bolsas(bolsas), freq, desde, hasta, tabla, sep, limpio)
    name = f"monto_transado_{exchange}_{tabla}_{freq if tabla == 'sector' else 'mensual'}.csv"
    return Response("﻿" + body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


class BuildIn(BaseModel):
    exchange_code: str


@router.post("/analisis/monto/calcular", status_code=202)
def monto_build(body: BuildIn, db: Session = Depends(get_db)):
    if db.get(EodhdExchange, body.exchange_code) is None:
        raise HTTPException(status_code=400, detail=f"bolsa desconocida: {body.exchange_code}")
    running = db.query(Job).filter(Job.type == JobType.analisis_monto,
                                   Job.status.in_([JobStatus.pending, JobStatus.running])).first()
    if running:
        raise HTTPException(status_code=409, detail=f"ya hay un cálculo en curso (job {running.id})")
    return {"job_id": str(submit_job(JobType.analisis_monto, {"exchange_code": body.exchange_code}))}


@router.get("/analisis/monto/current-job")
def monto_current_job(db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.type == JobType.analisis_monto).order_by(Job.created_at.desc()).first()
    return {"job_id": str(job.id) if job else None}


@router.post("/analisis/monto/jobs/{job_id}/cancel")
def monto_cancel(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None or job.type != JobType.analisis_monto:
        raise HTTPException(status_code=404, detail="job no encontrado")
    if job.status not in (JobStatus.pending, JobStatus.running):
        raise HTTPException(status_code=400, detail=f"el job ya terminó ({job.status.value})")
    job.status = JobStatus.cancelled
    db.commit()
    return {"ok": True}


# ── Señal semanal por sector (app/analisis/senal_semanal.py; sale del mismo cálculo) ──

@router.get("/analisis/semanal/{exchange}/senal")
def semanal_senal(exchange: str, bolsas: str | None = None, limpio: bool = True, desde: str | None = None,
                  corte: str | None = None, ventana: int = Query(52, ge=13, le=260),
                  umbral: float = Query(1.0, gt=0, le=4), ver: int = Query(104, ge=13, le=2000)):
    return _or_404(ss.senal, exchange, _bolsas(bolsas), limpio, desde, corte, ventana, umbral, ver)


@router.get("/analisis/semanal/{exchange}/top")
def semanal_top(exchange: str, semana: str, sector: str | None = None, bolsas: str | None = None,
                limpio: bool = True):
    return _or_404(ss.top, exchange, _bolsas(bolsas), semana, sector, limpio)


@router.get("/analisis/semanal/{exchange}/export")
def semanal_export(exchange: str, bolsas: str | None = None, limpio: bool = True, desde: str | None = None,
                   ventana: int = Query(52, ge=13, le=260), sep: str = Query(";", pattern="^[;,]$")):
    body = _or_404(ss.csv_export, exchange, _bolsas(bolsas), limpio, desde, ventana, sep)
    return Response("\ufeff" + body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="senal_semanal_{exchange}.csv"'})
