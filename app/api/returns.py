"""Consulta de la tabla safp_monthly_return (retorno total mensual) y recálculo manual."""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db import get_db
from app.extract.dividendos import normalize_nemo
from app.jobs.runner import submit_job
from app.jobs.schedules import MONTHLY_RETURNS_JOB_ID, _scheduler
from app.models import JobType, SafpMonthlyReturn as R

router = APIRouter(tags=["returns"])


class MonthlyReturn(BaseModel):
    nemo: str
    mes: date
    retorno_total: float
    fecha_ini: date
    fecha_fin: date
    precio_ini: float
    precio_fin: float
    n_dias: int
    n_cambios: int
    origen: str | None


class ReturnsSummary(BaseModel):
    nemos: list[str]
    meses: list[date]  # meses con datos, del más reciente al más antiguo
    filas: int
    computed_at: datetime | None
    next_run: datetime | None  # próxima ejecución del proceso mensual


@router.get("/returns/monthly/summary", response_model=ReturnsSummary)
def returns_summary(db: Session = Depends(get_db)):
    job = _scheduler.get_job(MONTHLY_RETURNS_JOB_ID) if _scheduler.running else None
    return {
        "nemos": [n for (n,) in db.query(R.nemo).distinct().order_by(R.nemo)],
        "meses": [m for (m,) in db.query(R.mes).distinct().order_by(R.mes.desc())],
        "filas": db.query(func.count()).select_from(R).scalar(),
        "computed_at": db.query(func.max(R.computed_at)).scalar(),
        "next_run": job.next_run_time if job else None,
    }


@router.get("/returns/monthly/by-nemo/{nemo}", response_model=list[MonthlyReturn])
def returns_by_nemo(nemo: str, db: Session = Depends(get_db)):
    rows = db.query(R).filter(R.nemo == nemo).order_by(R.mes).all()
    if not rows:  # por si viene con otra escritura (SM-CHILE B / SM-CHILE_B)
        norm = normalize_nemo(nemo)
        names = [n for (n,) in db.query(R.nemo).distinct() if normalize_nemo(n) == norm]
        rows = db.query(R).filter(R.nemo.in_(names)).order_by(R.mes).all() if names else []
    if not rows:
        raise HTTPException(404, f"sin retornos para {nemo}")
    return rows


@router.get("/returns/monthly/by-month/{mes}", response_model=list[MonthlyReturn])
def returns_by_month(mes: date, db: Session = Depends(get_db)):
    return db.query(R).filter(R.mes == mes.replace(day=1)).order_by(R.retorno_total.desc()).all()


@router.get("/returns/monthly/by-year/{year}", response_model=list[MonthlyReturn])
def returns_by_year(year: int, db: Session = Depends(get_db)):
    """Todos los meses del año, de todas las acciones (la grilla acción × mes se arma en la página)."""
    return (db.query(R).filter(R.mes >= date(year, 1, 1), R.mes <= date(year, 12, 1))
            .order_by(R.nemo, R.mes).all())


@router.get("/returns/monthly/extremes", response_model=list[MonthlyReturn])
def returns_extremes(umbral: float = Query(0.5, gt=0), solo_con_cambios: bool = True,
                     db: Session = Depends(get_db)):
    """Meses con |retorno| ≥ umbral (0.5 = 50 %), del más extremo al menos extremo."""
    q = db.query(R).filter(func.abs(R.retorno_total) >= umbral)
    if solo_con_cambios:
        q = q.filter(R.n_cambios > 0)
    return q.order_by(func.abs(R.retorno_total).desc()).limit(2000).all()


@router.post("/returns/monthly/rebuild", status_code=202)
def returns_rebuild():
    """Recalcula la tabla ahora (mismo job que el proceso mensual)."""
    return {"job_id": str(submit_job(JobType.monthly_returns))}
