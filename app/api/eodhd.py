"""Pestaña EODHD: listas de bolsas y tickers guardadas en el esquema `eodhd`, actualizadas a pedido."""
from datetime import date, datetime
from enum import Enum

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, literal, or_, tuple_
from sqlalchemy.orm import Session

from app.db import get_db
from app.ingest import eodhd as ing
from app.jobs.runner import submit_job
from app.models import (EodhdBulkDownload, EodhdDividend, EodhdDivDownload, EodhdSplit, EodhdEodDownload, EodhdEodPrice, EodhdExchange, EodhdFetchLog, EodhdSymbol, Job,
                        JobStatus, JobType)

router = APIRouter(tags=["eodhd"])


class ExchangeOut(BaseModel):
    code: str
    name: str | None
    operating_mic: str | None
    country: str | None
    currency: str | None
    country_iso2: str | None
    country_iso3: str | None
    first_seen_at: datetime
    last_seen_at: datetime
    removed_at: datetime | None
    n_symbols: int = 0  # tickers guardados (no eliminados), vigentes + deslistados
    n_delisted: int = 0  # de ellos, deslistados
    symbols_fetched_at: datetime | None = None  # última descarga de tickers de esta bolsa


class SymbolOut(BaseModel):
    exchange_code: str
    code: str
    name: str | None
    country: str | None
    exchange: str | None
    currency: str | None
    type: str | None
    isin: str | None
    delisted: bool | None
    first_seen_at: datetime
    last_seen_at: datetime
    removed_at: datetime | None


class SymbolPage(BaseModel):
    total: int
    rows: list[SymbolOut]
    types: list[str]


class FetchOut(BaseModel):
    id: int
    kind: str
    exchange_code: str | None
    fetched_at: datetime
    n_total: int
    n_new: int
    n_updated: int
    n_removed: int
    n_reappeared: int
    n_delisted: int | None


def _run(fn):
    try:
        return fn()
    except ing.EodhdError as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/eodhd/exchanges", response_model=list[ExchangeOut])
def list_exchanges(db: Session = Depends(get_db)):
    counts = dict(
        db.query(EodhdSymbol.exchange_code, func.count())
        .filter(EodhdSymbol.removed_at.is_(None)).group_by(EodhdSymbol.exchange_code).all()
    )
    n_del = dict(
        db.query(EodhdSymbol.exchange_code, func.count())
        .filter(EodhdSymbol.removed_at.is_(None), EodhdSymbol.delisted.is_(True))
        .group_by(EodhdSymbol.exchange_code).all()
    )
    last = dict(
        db.query(EodhdFetchLog.exchange_code, func.max(EodhdFetchLog.fetched_at))
        .filter(EodhdFetchLog.kind == "symbols").group_by(EodhdFetchLog.exchange_code).all()
    )
    out = []
    for e in db.query(EodhdExchange).order_by(EodhdExchange.code):
        o = ExchangeOut.model_validate(e, from_attributes=True)
        o.n_symbols, o.symbols_fetched_at = counts.get(e.code, 0), last.get(e.code)
        o.n_delisted = n_del.get(e.code, 0)
        out.append(o)
    return out


@router.post("/eodhd/exchanges/refresh")
def refresh_exchanges(db: Session = Depends(get_db)):
    return _run(lambda: ing.refresh_exchanges(db))


@router.post("/eodhd/exchanges/{code}/symbols/refresh")
def refresh_symbols(code: str, db: Session = Depends(get_db)):
    return _run(lambda: ing.refresh_symbols(db, code))


@router.get("/eodhd/symbols", response_model=SymbolPage)
def list_symbols(
    exchange: str | None = None,  # None = todas las bolsas
    q: str | None = None,
    type: str | None = None,
    include_removed: bool = False,
    status: str | None = None,  # active | delisted | unknown (None = todos)
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    base = db.query(EodhdSymbol)
    if exchange:
        base = base.filter(EodhdSymbol.exchange_code == exchange)
    types = [t for (t,) in base.with_entities(EodhdSymbol.type).distinct().order_by(EodhdSymbol.type) if t]
    query = base
    if not include_removed:
        query = query.filter(EodhdSymbol.removed_at.is_(None))
    if type:
        query = query.filter(EodhdSymbol.type == type)
    if status == "active":
        query = query.filter(EodhdSymbol.delisted.is_(False))
    elif status == "delisted":
        query = query.filter(EodhdSymbol.delisted.is_(True))
    elif status == "unknown":
        query = query.filter(EodhdSymbol.delisted.is_(None))
    elif status:
        raise HTTPException(status_code=400, detail="status: active, delisted o unknown")
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(EodhdSymbol.code.ilike(like), EodhdSymbol.name.ilike(like),
                                 EodhdSymbol.isin.ilike(like)))
    total = query.count()
    rows = query.order_by(EodhdSymbol.exchange_code, EodhdSymbol.code).limit(limit).offset(offset).all()
    return {"total": total, "rows": rows, "types": types}


@router.get("/eodhd/fetches", response_model=list[FetchOut])
def list_fetches(limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db)):
    return db.query(EodhdFetchLog).order_by(EodhdFetchLog.fetched_at.desc()).limit(limit).all()


# ── Descargas por ticker (pestañas EODHD › Descarga precios / Descarga dividendos) ──
# Las rutas /eodhd/{kind}/… sirven para ambas: kind = eod (precios) o div (dividendos).


class Kind(str, Enum):
    eod = "eod"
    div = "div"


_JOB = {Kind.eod: JobType.eodhd_eod, Kind.div: JobType.eodhd_div}
_STATUS = {Kind.eod: EodhdEodDownload, Kind.div: EodhdDivDownload}


def _invalid_counts(db: Session, exchange: str):
    """Subconsulta (code, n_invalid): dividendos vigentes con el relleno 99999.99999 en algún monto."""
    from app.ingest.eodhd_eod import PLACEHOLDER

    bad = or_(func.abs(EodhdDividend.value - PLACEHOLDER) < 1e-6,
              func.abs(EodhdDividend.unadjusted_value - PLACEHOLDER) < 1e-6)
    return (db.query(EodhdDividend.code.label("code"), func.count().label("n_invalid"))
            .filter(EodhdDividend.exchange_code == exchange, EodhdDividend.removed_at.is_(None), bad)
            .group_by(EodhdDividend.code).subquery())


class EodDownloadIn(BaseModel):
    exchange_code: str
    codes: list[str] | None = None  # tickers elegidos; si no, `scope`
    scope: str | None = None  # active | delisted | all
    skip_downloaded: bool = False


class EodCount(BaseModel):
    active: int
    delisted: int
    downloaded: int  # tickers de la bolsa con al menos una descarga exitosa
    with_data: int = 0  # de ellos, con al menos una fila (en dividendos: tickers que pagaron alguno)
    with_invalid: int = 0  # dividendos: tickers con algún monto de relleno 99999.99999
    active_pending: int  # vigentes aún sin descargar
    delisted_pending: int


class EodStatusOut(BaseModel):
    exchange_code: str
    code: str
    name: str | None = None
    delisted: bool | None = None
    fetched_at: datetime
    ok_at: datetime | None
    n_rows: int
    first_date: date | None
    last_date: date | None
    error: str | None
    n_invalid: int | None = None  # dividendos: cuántos traen el valor de relleno 99999.99999


class EodStatusPage(BaseModel):
    total: int
    rows: list[EodStatusOut]


class DividendOut(BaseModel):
    date: date
    seq: int
    value: float | None
    unadjusted_value: float | None
    currency: str | None
    declaration_date: date | None
    record_date: date | None
    payment_date: date | None
    period: str | None
    invalid: list[str] = []  # campos que traían el relleno 99999.99999 (se devuelven en null)
    first_seen_at: datetime
    last_seen_at: datetime
    removed_at: datetime | None


class EodPriceOut(BaseModel):
    date: date
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    adjusted_close: float | None
    volume: float | None


@router.post("/eodhd/{kind}/download", status_code=202)
def eod_download(kind: Kind, body: EodDownloadIn, db: Session = Depends(get_db)):
    from app.ingest.eodhd_eod import select_codes

    if db.get(EodhdExchange, body.exchange_code) is None:
        raise HTTPException(status_code=400, detail=f"bolsa desconocida: {body.exchange_code}")
    running = db.query(Job).filter(Job.type == _JOB[kind],
                                   Job.status.in_([JobStatus.pending, JobStatus.running])).first()
    if running:
        raise HTTPException(status_code=409, detail=f"ya hay una descarga en curso (job {running.id})")
    if body.codes:
        codes = list(dict.fromkeys(c.strip() for c in body.codes if c and c.strip()))
        known = {c for (c,) in db.query(EodhdSymbol.code).filter(EodhdSymbol.exchange_code == body.exchange_code,
                                                                  EodhdSymbol.code.in_(codes))}
        unknown = [c for c in codes if c not in known]
        if unknown:
            raise HTTPException(status_code=400, detail=f"tickers que no están en {body.exchange_code}: "
                                                        f"{', '.join(unknown[:10])}")
        params = {"exchange_code": body.exchange_code, "codes": codes}
        n = len(codes)
    else:
        if body.scope not in ("active", "delisted", "all"):
            raise HTTPException(status_code=400, detail="elija tickers o un alcance (active, delisted, all)")
        n = len(select_codes(db, body.exchange_code, body.scope, body.skip_downloaded, kind=kind.value))
        if n == 0:
            raise HTTPException(status_code=400, detail="no hay tickers por descargar con ese alcance")
        params = {"exchange_code": body.exchange_code, "scope": body.scope,
                  "skip_downloaded": body.skip_downloaded}
    return {"job_id": str(submit_job(_JOB[kind], params)), "n_tickers": n}


@router.post("/eodhd/{kind}/jobs/{job_id}/cancel")
def eod_cancel(kind: Kind, job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None or job.type != _JOB[kind]:
        raise HTTPException(status_code=404, detail="job no encontrado")
    if job.status not in (JobStatus.pending, JobStatus.running):
        raise HTTPException(status_code=400, detail=f"el job ya terminó ({job.status.value})")
    job.status = JobStatus.cancelled
    db.commit()
    return {"ok": True}


@router.get("/eodhd/{kind}/current-job")
def eod_current_job(kind: Kind, db: Session = Depends(get_db)):
    job = (db.query(Job).filter(Job.type == _JOB[kind])
           .order_by(Job.created_at.desc()).first())
    return {"job_id": str(job.id) if job else None}


@router.get("/eodhd/{kind}/counts", response_model=EodCount)
def eod_counts(kind: Kind, exchange: str, db: Session = Depends(get_db)):
    from app.ingest.eodhd_eod import select_codes

    M = _STATUS[kind]
    ok = db.query(M).filter(M.exchange_code == exchange, M.ok_at.isnot(None))
    base = db.query(EodhdSymbol).filter(EodhdSymbol.exchange_code == exchange, EodhdSymbol.removed_at.is_(None))
    return EodCount(
        active=base.filter(EodhdSymbol.delisted.is_(False)).count(),
        delisted=base.filter(EodhdSymbol.delisted.is_(True)).count(),
        downloaded=ok.count(),
        with_data=ok.filter(M.n_rows > 0).count(),
        with_invalid=(db.query(func.count()).select_from(_invalid_counts(db, exchange)).scalar()
                      if kind == Kind.div else 0),
        active_pending=len(select_codes(db, exchange, "active", True, kind=kind.value)),
        delisted_pending=len(select_codes(db, exchange, "delisted", True, kind=kind.value)),
    )


@router.get("/eodhd/{kind}/status", response_model=EodStatusPage)
def eod_status(kind: Kind, exchange: str, q: str | None = None, only_errors: bool = False, with_data: bool = False,
               only_invalid: bool = False,
               limit: int = Query(200, ge=1, le=2000), offset: int = Query(0, ge=0),
               db: Session = Depends(get_db)):
    M = _STATUS[kind]
    inv = _invalid_counts(db, exchange) if kind == Kind.div else None
    query = (db.query(M, EodhdSymbol.name, EodhdSymbol.delisted, inv.c.n_invalid if inv is not None else literal(None))
             .outerjoin(EodhdSymbol, (EodhdSymbol.exchange_code == M.exchange_code)
                        & (EodhdSymbol.code == M.code))
             .filter(M.exchange_code == exchange))
    if inv is not None:
        query = query.outerjoin(inv, inv.c.code == M.code)
        if only_invalid:
            query = query.filter(inv.c.n_invalid > 0)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(M.code.ilike(like), EodhdSymbol.name.ilike(like)))
    if only_errors:
        query = query.filter(M.error.isnot(None))
    if with_data:
        query = query.filter(M.n_rows > 0)
    total = query.count()
    rows = query.order_by(M.fetched_at.desc(), M.code).limit(limit).offset(offset).all()
    out = []
    for st, name, delisted, n_invalid in rows:
        o = EodStatusOut.model_validate(st, from_attributes=True)
        o.name, o.delisted = name, delisted
        if kind == Kind.div:
            o.n_invalid = n_invalid or 0
        out.append(o)
    return {"total": total, "rows": out}


@router.get("/eodhd/eod/prices", response_model=list[EodPriceOut])
def eod_prices(exchange: str, code: str, limit: int = Query(30, ge=1, le=100000), db: Session = Depends(get_db)):
    """Últimos `limit` días guardados de un ticker (del más reciente al más antiguo)."""
    return (db.query(EodhdEodPrice).filter(EodhdEodPrice.exchange_code == exchange, EodhdEodPrice.code == code)
            .order_by(EodhdEodPrice.date.desc()).limit(limit).all())


@router.get("/eodhd/div/dividends", response_model=list[DividendOut])
def div_dividends(exchange: str, code: str, include_removed: bool = True, db: Session = Depends(get_db)):
    """Todos los dividendos guardados de un ticker (del más reciente al más antiguo); los que dejaron de
    venir en EODHD traen `removed_at`."""
    q = db.query(EodhdDividend).filter(EodhdDividend.exchange_code == exchange, EodhdDividend.code == code)
    if not include_removed:
        q = q.filter(EodhdDividend.removed_at.is_(None))
    from app.ingest.eodhd_eod import is_placeholder

    out = []
    for d in q.order_by(EodhdDividend.date.desc(), EodhdDividend.seq):
        o = DividendOut.model_validate(d, from_attributes=True)
        for f in ("value", "unadjusted_value"):
            if is_placeholder(getattr(o, f)):
                setattr(o, f, None)
                o.invalid.append(f)
        out.append(o)
    return out


# ── Bulk por día (pestaña EODHD › Descarga bulk) ──
# Router aparte, registrado en main.py ANTES de `router`: si no, /eodhd/{kind}/download captura /eodhd/bulk/….
bulk_router = APIRouter(tags=["eodhd"])


class BulkIn(BaseModel):
    exchange_code: str
    start: date
    end: date | None = None  # None = un solo día
    kinds: list[str] = ["eod", "dividends", "splits"]
    skip_downloaded: bool = True
    use_calendar: bool = True


class BulkStatusOut(BaseModel):
    exchange_code: str
    kind: str
    date: date
    fetched_at: datetime
    ok_at: datetime | None
    n_rows: int
    n_new: int
    error: str | None


class SplitOut(BaseModel):
    exchange_code: str
    code: str
    date: date
    split: str | None
    ratio_new: float | None
    ratio_old: float | None
    first_seen_at: datetime


def _plan(db: Session, body: BulkIn) -> dict:
    from app.ingest.eodhd_bulk import plan

    if db.get(EodhdExchange, body.exchange_code) is None:
        raise HTTPException(status_code=400, detail=f"bolsa desconocida: {body.exchange_code}")
    try:
        return plan(db, body.exchange_code, body.start, body.end or body.start, body.kinds, body.skip_downloaded,
                    body.use_calendar)
    except ing.EodhdError as e:
        raise HTTPException(status_code=400, detail=str(e))


@bulk_router.post("/eodhd/bulk/plan")
def bulk_plan(body: BulkIn, db: Session = Depends(get_db)):
    """Cuántas consultas y llamadas costaría la descarga (no llama a EODHD)."""
    p = _plan(db, body)
    p.pop("todo")
    return p


@bulk_router.get("/eodhd/quota")
def eodhd_quota():
    """Cuota diaria de la cuenta EODHD (usada, límite, restante)."""
    from app.ingest.eodhd_bulk import user_quota

    return _run(user_quota)


@bulk_router.post("/eodhd/bulk/download", status_code=202)
def bulk_download(body: BulkIn, db: Session = Depends(get_db)):
    p = _plan(db, body)
    if p["n_requests"] == 0:
        raise HTTPException(status_code=400, detail="no hay días por descargar (todos saltados o sin sesión)")
    running = db.query(Job).filter(Job.type == JobType.eodhd_bulk,
                                   Job.status.in_([JobStatus.pending, JobStatus.running])).first()
    if running:
        raise HTTPException(status_code=409, detail=f"ya hay una descarga bulk en curso (job {running.id})")
    params = {"exchange_code": body.exchange_code, "start": body.start.isoformat(),
              "end": (body.end or body.start).isoformat(), "kinds": p["kinds"],
              "skip_downloaded": body.skip_downloaded, "use_calendar": body.use_calendar}
    return {"job_id": str(submit_job(JobType.eodhd_bulk, params)), "n_requests": p["n_requests"],
            "n_calls": p["n_calls"]}


@bulk_router.post("/eodhd/bulk/jobs/{job_id}/cancel")
def bulk_cancel(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None or job.type != JobType.eodhd_bulk:
        raise HTTPException(status_code=404, detail="job no encontrado")
    if job.status not in (JobStatus.pending, JobStatus.running):
        raise HTTPException(status_code=400, detail=f"el job ya terminó ({job.status.value})")
    job.status = JobStatus.cancelled
    db.commit()
    return {"ok": True}


@bulk_router.get("/eodhd/bulk/current-job")
def bulk_current_job(db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.type == JobType.eodhd_bulk).order_by(Job.created_at.desc()).first()
    return {"job_id": str(job.id) if job else None}


@bulk_router.get("/eodhd/bulk/status")
def bulk_status(exchange: str, kind: str | None = None, only_errors: bool = False,
                limit: int = Query(200, ge=1, le=5000), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    q = db.query(EodhdBulkDownload).filter(EodhdBulkDownload.exchange_code == exchange)
    if kind:
        q = q.filter(EodhdBulkDownload.kind == kind)
    if only_errors:
        q = q.filter(EodhdBulkDownload.error.isnot(None))
    total = q.count()
    agg = (db.query(EodhdBulkDownload.kind, func.count(), func.min(EodhdBulkDownload.date),
                    func.max(EodhdBulkDownload.date))
           .filter(EodhdBulkDownload.exchange_code == exchange, EodhdBulkDownload.ok_at.isnot(None))
           .group_by(EodhdBulkDownload.kind).all())
    rows = q.order_by(EodhdBulkDownload.date.desc(), EodhdBulkDownload.kind).limit(limit).offset(offset).all()
    return {"total": total,
            "summary": [{"kind": k, "n_days": n, "first": a, "last": b} for k, n, a, b in agg],
            "rows": [BulkStatusOut.model_validate(r, from_attributes=True) for r in rows]}


@bulk_router.get("/eodhd/splits", response_model=dict)
def list_splits(exchange: str, q: str | None = None, limit: int = Query(200, ge=1, le=5000),
                offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    query = db.query(EodhdSplit).filter(EodhdSplit.exchange_code == exchange, EodhdSplit.removed_at.is_(None))
    if q and q.strip():
        query = query.filter(EodhdSplit.code.ilike(f"%{q.strip()}%"))
    total = query.count()
    rows = query.order_by(EodhdSplit.date.desc(), EodhdSplit.code).limit(limit).offset(offset).all()
    return {"total": total, "rows": [SplitOut.model_validate(r, from_attributes=True) for r in rows]}


# ── Monedas e índices (pestaña EODHD › Monedas e índices) ──


class MercadoDownloadIn(BaseModel):
    keys: list[str]  # BOLSA:CÓDIGO o CALC:CÓDIGO


def _mercado_keys(keys: list[str] | str | None) -> list[str]:
    """Normaliza claves BOLSA:CÓDIGO (solo FOREX/INDX) o CALC:CÓDIGO; 400 si alguna no vale."""
    from app.ingest import eodhd_mercado as mk

    if isinstance(keys, str):
        keys = keys.split(",")
    out: list[str] = []
    try:
        for k in keys or []:
            if not k.strip():
                continue
            ex, code = mk.split_key(k.strip())
            kk = f"{ex}:{code}"
            if ex == "CALC" and kk not in mk.CALC:
                raise ValueError(f"serie calculada desconocida: {k}")
            if ex != "CALC" and ex not in mk.ALLOWED_EXCHANGES:
                raise ValueError(f"solo se aceptan FOREX o INDX: {k}")
            if kk not in out:
                out.append(kk)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return out


@router.get("/eodhd/mercado")
def mercado_table(extra: str | None = None, db: Session = Depends(get_db)):
    """Series fijas + `extra` (BOLSA:CÓDIGO separados por coma) con último valor y variaciones."""
    from app.ingest import eodhd_mercado as mk

    try:
        ex = mk.parse_extra(extra)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"rows": mk.table(db, ex), "lists": {c: db.get(EodhdExchange, c) is not None
                                                 and db.query(EodhdSymbol).filter(EodhdSymbol.exchange_code == c).first() is not None
                                                 for c in mk.ALLOWED_EXCHANGES}}


# no "/download": esa ruta la toma antes /eodhd/{kind}/download
@router.post("/eodhd/mercado/descargar", status_code=202)
def mercado_download(body: MercadoDownloadIn, db: Session = Depends(get_db)):
    from app.ingest import eodhd_mercado as mk

    keys = _mercado_keys(body.keys)
    pairs = mk.downloadable(keys)
    if not pairs:
        raise HTTPException(status_code=400, detail="elija al menos una serie")
    known = {(e, c) for e, c in db.query(EodhdSymbol.exchange_code, EodhdSymbol.code)
             .filter(tuple_(EodhdSymbol.exchange_code, EodhdSymbol.code).in_(pairs))}
    unknown = [f"{e}:{c}" for e, c in pairs if (e, c) not in known]
    if unknown:
        raise HTTPException(status_code=400, detail="no están en las listas de EODHD (actualice FOREX/INDX en "
                                                    f"EODHD › Listas o revise el código): {', '.join(unknown)}")
    running = db.query(Job).filter(Job.type == JobType.eodhd_eod,
                                   Job.status.in_([JobStatus.pending, JobStatus.running])).first()
    if running:
        raise HTTPException(status_code=409, detail=f"ya hay una descarga de precios en curso (job {running.id})")
    return {"job_id": str(submit_job(JobType.eodhd_eod, {"items": [list(p) for p in pairs]})), "n_tickers": len(pairs)}


@router.get("/eodhd/mercado/serie")
def mercado_serie(keys: str, desde: date | None = None, db: Session = Depends(get_db)):
    """Cierre de fin de mes de cada serie (para el gráfico)."""
    from app.ingest import eodhd_mercado as mk

    return mk.monthly(db, _mercado_keys(keys), desde)


@router.get("/eodhd/mercado/diaria")
def mercado_diaria(key: str, desde: date | None = None, hasta: date | None = None, db: Session = Depends(get_db)):
    """Cierres diarios de una serie entre desde y hasta, con estadísticas del tramo (pestaña Visualización)."""
    from app.ingest import eodhd_mercado as mk

    ks = _mercado_keys(key)
    if len(ks) != 1:
        raise HTTPException(status_code=400, detail="elija una serie")
    return mk.daily(db, ks[0], desde, hasta)


@router.get("/eodhd/mercado/export")
def mercado_export(keys: str, desde: date | None = None, freq: str = Query("diaria", pattern="^(diaria|mensual)$"),
                   sep: str = Query(";", pattern="^[;,]$"), hasta: date | None = None, db: Session = Depends(get_db)):
    from fastapi.responses import Response

    from app.ingest import eodhd_mercado as mk

    ks = _mercado_keys(keys)
    if not ks:
        raise HTTPException(status_code=400, detail="elija al menos una serie")
    body = mk.csv_export(db, ks, desde, "mensual" if freq == "mensual" else "diaria", sep, hasta)
    name = f"monedas_indices_{freq}.csv"
    return Response("\ufeff" + body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
