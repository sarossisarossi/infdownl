"""Pestañas AFP: Consolidar (estado de los archivos chistAFP* y job de consolidación) y Consultar (filtros sobre
consolidado_afp.parquet, vista previa y descarga CSV). Solo lectura sobre los archivos de origen."""
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.afp import agregada_query, ranking, rentabilidad, rentabilidad_diaria, service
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
    except (service.FilterError, agregada_query.QueryError) as exc:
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


# ------------------------------------------------- ConsolidaAfp: cartera agregada (spensiones.cl)
_site_cache: dict[str, Any] = {"at": 0.0, "periods": None, "error": None}


def _site_periods(refresh: bool = False) -> tuple[list[str] | None, str | None]:
    """Meses del listbox del sitio, con caché de 1 hora (cada carga de la pestaña no debe ir al sitio)."""
    import time

    from app.afp import agregada as A

    if refresh or _site_cache["periods"] is None or time.time() - _site_cache["at"] > 3600:
        try:
            _site_cache.update(periods=A.site_periods(A.new_session()), error=None, at=time.time())
        except Exception as exc:
            _site_cache.update(error=f"no se pudo leer el sitio: {exc}", at=time.time())
    return _site_cache["periods"], _site_cache["error"]


@router.get("/agregada/status")
def afp_agregada_status(refresh: bool = False, db: Session = Depends(get_db)) -> dict[str, Any]:
    from app.afp import agregada as A

    out = A.status()
    site, err = _site_periods(refresh)
    out["site"] = site
    out["site_error"] = err
    out["missing"] = [p for p in (site or []) if p not in set(out["local"])]
    last = db.query(Job).filter(Job.type == JobType.afp_agregada).order_by(Job.created_at.desc()).first()
    out["last_job"] = JobOut.model_validate(last).model_dump(mode="json") if last else None
    out["running"] = bool(last and last.status in (JobStatus.pending, JobStatus.running))
    return out


class AgregadaIn(BaseModel):
    desde: str | None = None  # AAAAMM
    hasta: str | None = None
    download: bool = True
    redownload: bool = False
    consolidate: bool = True
    rebuild: bool = False


@router.post("/agregada/run")
def afp_agregada_run(body: AgregadaIn, db: Session = Depends(get_db)):
    import re

    for v in (body.desde, body.hasta):
        if v and not re.fullmatch(r"\d{6}", v):
            raise HTTPException(400, f"mes no válido: {v} (AAAAMM)")
    if body.desde and body.hasta and body.desde > body.hasta:
        raise HTTPException(400, "desde es posterior a hasta")
    running = db.query(Job).filter(Job.type == JobType.afp_agregada,
                                   Job.status.in_([JobStatus.pending, JobStatus.running])).first()
    if running:
        raise HTTPException(409, f"ya hay una ejecución en curso (job {running.id})")
    return {"job_id": submit_job(JobType.afp_agregada, body.model_dump())}


# ------------------------------------------------- Consultar la cartera agregada
@router.get("/agregada/cuadros")
def afp_agregada_cuadros() -> list[dict[str, Any]]:
    return _or_404(agregada_query.catalog)


class SerieIn(BaseModel):
    tema: int
    seccion: str = ""
    medida: str | None = None
    columnas: list[str] = []
    desde: str | None = None  # AAAA-MM
    hasta: str | None = None
    texto: str | None = None


@router.post("/agregada/serie")
def afp_agregada_serie(body: SerieIn) -> dict[str, Any]:
    return _or_404(agregada_query.serie, body.tema, body.seccion, body.medida, body.columnas, body.desde, body.hasta,
                   body.texto)


# ------------------------------------------------- Ranking de acciones por AFP
@router.get("/ranking")
def afp_ranking(fondo: str = "A", mes: str | None = None) -> dict[str, Any]:
    return _or_404(ranking.ranking, fondo, mes or None)


@router.get("/ranking/activo")
def afp_ranking_activo(fondo: str = "A") -> dict[str, Any]:
    return _or_404(ranking.active_share_series, fondo)


@router.get("/ranking/activo/export")
def afp_ranking_activo_export(tabla: str = "resumen", fondo: str | None = None, sep: str = ";"):
    """CSV de la inversión activa guardada: tabla=resumen (por AFP y mes) o acciones (peso activo por acción)."""
    if sep not in (";", ",", "\t", "|"):
        raise HTTPException(400, "separador no válido")
    gen = _or_404(ranking.activo_csv, tabla, fondo or None, sep)
    name = f"afp_inversion_activa_{tabla}{'_' + fondo if fondo else ''}.csv"
    return StreamingResponse(gen, media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------- Rentabilidad: cartera de acciones a inicio de mes
@router.get("/rentabilidad")
def afp_rentabilidad(fondo: str = "A", mes: str | None = None, fuente: str = "safp",
                     db: Session = Depends(get_db)) -> dict[str, Any]:
    return _or_404(rentabilidad.mes_detalle, db, fondo, mes or None, fuente)


@router.get("/rentabilidad/serie")
def afp_rentabilidad_serie(fondo: str = "A", fuente: str = "safp", db: Session = Depends(get_db)) -> dict[str, Any]:
    return _or_404(rentabilidad.serie, db, fondo, fuente)


# ------------------------------------------------- Rentabilidad diaria (misma cartera, valorizada cada día)
@router.get("/rentabilidad/diaria")
def afp_rentabilidad_diaria(fondo: str = "A", desde: date | None = None, hasta: date | None = None,
                            fuente: str = "safp", db: Session = Depends(get_db)) -> dict[str, Any]:
    return _or_404(rentabilidad_diaria.serie, db, fondo, desde, hasta, fuente)


@router.get("/rentabilidad/diaria/control")
def afp_rentabilidad_diaria_control(fondo: str = "A", fuente: str = "safp",
                                    db: Session = Depends(get_db)) -> dict[str, Any]:
    return _or_404(rentabilidad_diaria.control, db, fondo, fuente)


@router.get("/rentabilidad/diaria/export")
def afp_rentabilidad_diaria_export(fondo: str | None = None, sep: str = ";", fuente: str = "safp",
                                   db: Session = Depends(get_db)):
    if sep not in (";", ",", "\t", "|"):
        raise HTTPException(400, "separador no válido")
    gen = _or_404(rentabilidad_diaria.csv_export, db, fondo or None, sep, fuente)
    name = f"afp_rentabilidad_diaria_{fuente}{'_' + fondo if fondo else ''}.csv"
    return StreamingResponse(gen, media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/rentabilidad/export")
def afp_rentabilidad_export(tabla: str = "resumen", fondo: str | None = None, sep: str = ";", fuente: str = "safp",
                            db: Session = Depends(get_db)):
    """CSV de la rentabilidad guardada: tabla=resumen (por AFP y mes) o detalle (por acción, con sus eventos)."""
    if sep not in (";", ",", "\t", "|"):
        raise HTTPException(400, "separador no válido")
    gen = _or_404(rentabilidad.csv_export, db, tabla, fondo or None, sep, fuente)
    name = f"afp_rentabilidad_{fuente}_{tabla}{'_' + fondo if fondo else ''}.csv"
    return StreamingResponse(gen, media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})
