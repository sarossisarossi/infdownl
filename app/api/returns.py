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
from app.store.price_compare import compare_nemo
from app.store.rights_review import rights_list

router = APIRouter(tags=["returns"])

# fuente de precio de la serie (ver app.store.price_sources)
FUENTE = Query("afp", pattern="^(afp|boletin|eodhd|consolidada)$")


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
def returns_summary(fuente: str = FUENTE, db: Session = Depends(get_db)):
    job = _scheduler.get_job(MONTHLY_RETURNS_JOB_ID) if _scheduler.running else None
    return {
        "nemos": [n for (n,) in db.query(R.nemo).filter(R.fuente == fuente).distinct().order_by(R.nemo)],
        "meses": [m for (m,) in db.query(R.mes).filter(R.fuente == fuente).distinct().order_by(R.mes.desc())],
        "filas": db.query(func.count()).select_from(R).filter(R.fuente == fuente).scalar(),
        "computed_at": db.query(func.max(R.computed_at)).scalar(),
        "next_run": job.next_run_time if job else None,
    }


@router.get("/returns/monthly/by-nemo/{nemo}", response_model=list[MonthlyReturn])
def returns_by_nemo(nemo: str, fuente: str = FUENTE, db: Session = Depends(get_db)):
    q = db.query(R).filter(R.fuente == fuente)
    rows = q.filter(R.nemo == nemo).order_by(R.mes).all()
    if not rows:  # por si viene con otra escritura (SM-CHILE B / SM-CHILE_B)
        norm = normalize_nemo(nemo)
        names = [n for (n,) in db.query(R.nemo).filter(R.fuente == fuente).distinct() if normalize_nemo(n) == norm]
        rows = q.filter(R.nemo.in_(names)).order_by(R.mes).all() if names else []
    if not rows:
        raise HTTPException(404, f"sin retornos para {nemo}")
    return rows


@router.get("/returns/monthly/by-month/{mes}", response_model=list[MonthlyReturn])
def returns_by_month(mes: date, fuente: str = FUENTE, db: Session = Depends(get_db)):
    return db.query(R).filter(R.fuente == fuente, R.mes == mes.replace(day=1)).order_by(R.retorno_total.desc()).all()


@router.get("/returns/monthly/by-year/{year}", response_model=list[MonthlyReturn])
def returns_by_year(year: int, fuente: str = FUENTE, db: Session = Depends(get_db)):
    """Todos los meses del año, de todas las acciones (la grilla acción × mes se arma en la página)."""
    return (db.query(R).filter(R.fuente == fuente, R.mes >= date(year, 1, 1), R.mes <= date(year, 12, 1))
            .order_by(R.nemo, R.mes).all())


@router.get("/returns/monthly/extremes", response_model=list[MonthlyReturn])
def returns_extremes(umbral: float = Query(0.5, gt=0), solo_con_cambios: bool = True,
                     fuente: str = FUENTE, db: Session = Depends(get_db)):
    """Meses con |retorno| ≥ umbral (0.5 = 50 %), del más extremo al menos extremo."""
    q = db.query(R).filter(R.fuente == fuente, func.abs(R.retorno_total) >= umbral)
    if solo_con_cambios:
        q = q.filter(R.n_cambios > 0)
    return q.order_by(func.abs(R.retorno_total).desc()).limit(2000).all()


@router.post("/returns/monthly/rebuild", status_code=202)
def returns_rebuild():
    """Recalcula la tabla ahora (mismo job que el proceso mensual)."""
    return {"job_id": str(submit_job(JobType.monthly_returns))}


@router.get("/returns/sources/compare")
def sources_compare(umbral: float = Query(0.1, ge=0), db: Session = Depends(get_db)):
    """Meses en que el factor mensual de EODHD difiere del factor del boletín más que `umbral` (0.1 = 10 %)."""
    def por_fuente(f):
        return {(r.nemo, r.mes): r for r in db.query(R).filter(R.fuente == f)}

    eod, bol = por_fuente("eodhd"), por_fuente("boletin")
    comunes = eod.keys() & bol.keys()

    def lado(r):
        return {"px_ini": r.precio_ini, "px_fin": r.precio_fin, "factor": 1 + r.retorno_total}

    filas = []
    for k in comunes:
        e, b = eod[k], bol[k]
        dif = (1 + e.retorno_total) / (1 + b.retorno_total) - 1
        if abs(dif) > umbral:
            filas.append({"nemo": k[0], "mes": k[1], "eodhd": lado(e), "boletin": lado(b), "diferencia": dif,
                          "n_cambios_boletin": b.n_cambios})
    filas.sort(key=lambda f: -abs(f["diferencia"]))
    return {"comparados": len(comunes), "difieren": len(filas), "filas": filas[:1000],
            "nemos": sorted({n for n, _ in comunes})}


@router.get("/returns/rights-issues")
def rights_issues(db: Session = Depends(get_db)):
    """Emisiones de pago desde 2001 con el valor del derecho calculado (boletín y AFP) y su estado."""
    return rights_list(db)


@router.get("/returns/sources/nemo/{nemo}")
def sources_nemo(nemo: str, umbral: float = Query(0.05, ge=0), db: Session = Depends(get_db)):
    """Las dos series de un papel (base 100) y los días en que sus factores difieren más que `umbral`."""
    out = compare_nemo(db, nemo, umbral)
    if out is None:
        raise HTTPException(404, f"{nemo} no tiene precios en las dos fuentes")
    return out
