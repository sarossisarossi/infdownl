"""Estado y disparo manual de la descarga diaria de precios SAFP."""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.schemas import JobOut
from app.config import get_settings
from app.db import get_db
from app.ingest import safp_consolidar
from app.ingest.safp_consolidar import parquet_info
from app.ingest.safp import folder_summary, recent_days_state
from app.jobs.runner import submit_job
from app.store.investment_evolution import db_providers
from app.extract.dividendos import normalize_nemo
from app.store.price_adjust import with_corporate_actions
from app.store.price_links import db_all_links
from app.store.rename_candidates import candidates as rename_candidates
from app.store.end_dates import clear_end_date, set_end_date, suggestions as end_date_suggestions
from app.store.stock_lookup import find_stock
from app.store import safp_prices
from app.jobs.schedules import SAFP_JOB_ID, _scheduler
from app.models import DividendChangeLog, Job, JobStatus, JobType, NemoAlias, PriceOverride, Stock

router = APIRouter()


class RecentDay(BaseModel):
    date: date
    state: str  # ok | sin_dato | pendiente


class ParquetStatus(BaseModel):
    exists: bool
    rows: int
    last_date: date | None
    size_mb: float
    tipos: list[str]
    up_to_date: bool  # el parquet llega hasta el último .txt descargado


class SafpStatus(BaseModel):
    state: str  # al_dia | descargando | pendiente | error
    message: str
    cron: str
    next_run: datetime | None
    folder: str
    files: int
    first_file: date | None
    last_file: date | None
    recent: list[RecentDay]
    last_job: JobOut | None
    last_success_at: datetime | None
    parquet: ParquetStatus


@router.get("/safp/status", response_model=SafpStatus)
def safp_status(db: Session = Depends(get_db)):
    settings = get_settings()
    summary = folder_summary(settings.safp_dir)
    recent = recent_days_state(settings.safp_dir, date.today())
    jobs = db.query(Job).filter(Job.type == JobType.safp_download).order_by(Job.created_at.desc())
    last_job = jobs.first()
    last_ok = jobs.filter(Job.status == JobStatus.succeeded).first()
    pending = [d["date"] for d in recent if d["state"] == "pendiente"]

    if last_job and last_job.status in (JobStatus.pending, JobStatus.running):
        state, msg = "descargando", "Hay una descarga en curso."
    elif last_job and last_job.status == JobStatus.failed:
        state, msg = "error", "La última ejecución falló (ver el log). Se reintenta en la próxima corrida."
    elif pending:
        state, msg = "pendiente", f"Días hábiles sin intentar: {', '.join(pending)}."
    else:
        state, msg = "al_dia", "Al día: todos los días hábiles recientes están descargados o confirmados sin dato (feriado)."

    pq_info = parquet_info()
    pq_info["up_to_date"] = bool(pq_info["exists"] and summary["last"] and pq_info["last_date"] == summary["last"])

    sched = _scheduler.get_job(SAFP_JOB_ID)
    return SafpStatus(
        state=state, message=msg, cron=settings.safp_cron,
        next_run=sched.next_run_time if sched else None,
        folder=str(settings.safp_dir), files=summary["files"],
        first_file=summary["first"], last_file=summary["last"],
        recent=recent, last_job=last_job, last_success_at=last_ok.finished_at if last_ok else None, parquet=pq_info,
    )


@router.post("/safp/run")
def safp_run():
    return {"job_id": submit_job(JobType.safp_download)}


class PricePoint(BaseModel):
    fecha: date
    moneda: str
    precio: float | None
    c5: float | None
    c6: float | None
    c7: float | None
    c8: str | None
    precio_safp: float | None = None  # lo publicado por SAFP si el precio fue corregido a mano
    corregido: bool = False


@router.get("/safp/acc/nemos", response_model=list[str])
def safp_acc_nemos():
    return safp_consolidar.list_nemos("ACC")


class Canje(BaseModel):
    pred: str  # nombre en el parquet (o el registrado si no existe)
    succ: str
    fec_lim: date
    ratio_new: float
    ratio_old: float
    descrip: str
    pred_en_parquet: bool
    succ_en_parquet: bool
    pred_ultimo: date | None  # último precio SAFP del antecesor
    succ_primero: date | None  # primer precio SAFP del sucesor
    alias: bool = False  # registrado como cambio de nombre (nemo_alias)
    renombre: bool  # el sucesor no cotizaba antes del canje (si cotizaba, es una fusión, no un cambio de nombre)


@router.get("/safp/acc/canjes", response_model=list[Canje])
def safp_acc_canjes(db: Session = Depends(get_db)):
    """Canjes registrados (exchange_other) que tocan algún nemo ACC: para avisar en pantalla que un
    nemo terminó por canje (antecesor) o que incluye el historial de otro (sucesor)."""
    by_norm = {normalize_nemo(n): n for n in safp_consolidar.list_nemos("ACC")}
    out = []
    for l in db_all_links(db):
        pn, sn = by_norm.get(l["pred"]), by_norm.get(l["succ"])
        if pn is None and sn is None:
            continue
        pr = safp_prices.prices(db, pn, "ACC") if pn else []
        sr = safp_prices.prices(db, sn, "ACC") if sn else []
        out.append({
            "pred": pn or l["pred"], "succ": sn or l["succ"], "fec_lim": l["fec_lim"],
            "ratio_new": l["ratio_new"], "ratio_old": l["ratio_old"], "descrip": l["descrip"] or "",
            "pred_en_parquet": pn is not None, "succ_en_parquet": sn is not None,
            "pred_ultimo": pr[-1]["fecha"] if pr else None, "succ_primero": sr[0]["fecha"] if sr else None,
            "renombre": bool(l.get("rename")) or (bool(sr) and sr[0]["fecha"] > l["fec_lim"]),
            "alias": bool(l.get("rename")),
        })
    return sorted(out, key=lambda c: c["fec_lim"])


class AliasOut(BaseModel):
    id: int
    old_nemo: str
    new_nemo: str
    last_date: date
    note: str | None
    created_at: datetime
    revoked_at: datetime | None


class AliasIn(BaseModel):
    old_nemo: str
    new_nemo: str
    last_date: date | None = None  # por defecto: último día con precio del nombre antiguo antes de que parta el nuevo
    note: str | None = None


def _alias_out(a: NemoAlias) -> dict:
    return {"id": a.id, "old_nemo": a.old_nemo, "new_nemo": a.new_nemo, "last_date": a.last_date,
            "note": a.note, "created_at": a.created_at, "revoked_at": a.revoked_at}


@router.get("/safp/acc/aliases", response_model=list[AliasOut])
def safp_acc_aliases(db: Session = Depends(get_db)):
    return [_alias_out(a) for a in db.query(NemoAlias).order_by(NemoAlias.id.desc())]


@router.post("/safp/acc/aliases", response_model=AliasOut, status_code=201)
def safp_acc_alias_create(body: AliasIn, db: Session = Depends(get_db)):
    """Registra que `old_nemo` pasó a llamarse `new_nemo` (mismo papel). No toca datos originales y deja
    una fila en dividend_change_log."""
    by_norm = {normalize_nemo(n): n for n in safp_consolidar.list_nemos("ACC")}
    old, new = normalize_nemo(body.old_nemo), normalize_nemo(body.new_nemo)
    if old == new:
        raise HTTPException(400, "el nombre antiguo y el nuevo son iguales")
    for n in (old, new):
        if n not in by_norm:
            raise HTTPException(400, f"{n} no tiene precios ACC en el parquet")
    new_rows = safp_prices.prices(db, by_norm[new], "ACC")
    old_rows = safp_prices.prices(db, by_norm[old], "ACC")
    last = body.last_date
    if last is None:
        before = [r["fecha"] for r in old_rows if r["fecha"] < new_rows[0]["fecha"]]
        if not before:
            raise HTTPException(400, f"{old} no tiene precios antes del primer precio de {new} ({new_rows[0]['fecha']}); indica last_date")
        last = before[-1]
    existing = db.query(NemoAlias).filter_by(old_nemo=old, new_nemo=new).one_or_none()
    if existing and existing.revoked_at is None:
        raise HTTPException(409, f"ya existe el alias #{existing.id}")
    if existing:  # estaba anulado: se reactiva con los datos nuevos
        existing.last_date, existing.note, existing.revoked_at = last, body.note, None
        alias = existing
    else:
        alias = NemoAlias(old_nemo=old, new_nemo=new, last_date=last, note=body.note)
        db.add(alias)
    db.add(DividendChangeLog(
        target_table="nemo_alias", target_nemo=old, target_descrip=f"cambio de nombre {old} → {new}",
        effective_date=last, change_type="alias_create", old_value=None, new_value=f"{old} → {new}", note=body.note))
    db.commit()
    db.refresh(alias)
    _quality_cache["key"] = None
    return _alias_out(alias)


@router.post("/safp/acc/aliases/{alias_id}/revoke", response_model=AliasOut)
def safp_acc_alias_revoke(alias_id: int, db: Session = Depends(get_db)):
    a = db.get(NemoAlias, alias_id)
    if a is None:
        raise HTTPException(404, "alias no encontrado")
    if a.revoked_at is not None:
        raise HTTPException(409, "el alias ya está anulado")
    a.revoked_at = datetime.utcnow()
    db.add(DividendChangeLog(
        target_table="nemo_alias", target_nemo=a.old_nemo, target_descrip=f"cambio de nombre {a.old_nemo} → {a.new_nemo}",
        effective_date=a.last_date, change_type="alias_revoke", old_value=f"{a.old_nemo} → {a.new_nemo}", new_value=None))
    db.commit()
    db.refresh(a)
    _quality_cache["key"] = None
    return _alias_out(a)


class EndDateCandidate(BaseModel):
    nemo: str
    end_date: date  # último día en que cambió el precio
    precio: float  # precio congelado desde entonces
    dias_congelado: int
    primer_dia: date


class EndDateOut(BaseModel):
    nemo: str
    end_date: date
    origin: str


class EndDateIn(BaseModel):
    nemo: str
    end_date: date
    note: str | None = None


_end_date_cache: dict = {}


@router.get("/safp/acc/end-date-candidates", response_model=list[EndDateCandidate])
def safp_acc_end_date_candidates(db: Session = Depends(get_db)):
    """Acciones con el precio congelado hasta hoy (≥ 90 días) y sin fecha de término. Se omiten los nemos
    cuya serie sigue en un sucesor (alias o canje): esos ya terminan en el empalme."""
    skip = frozenset({normalize_nemo(l["pred"]) for l in db_all_links(db)}
                     | {normalize_nemo(s.nemo) for s in db.query(Stock).filter(Stock.end_date.isnot(None))})
    key = (safp_consolidar.OUT.stat().st_mtime if safp_consolidar.OUT.exists() else None, skip,
           safp_prices.overrides_version(db))
    if _end_date_cache.get("key") != key:
        _end_date_cache.update(key=key, rows=end_date_suggestions(safp_prices.price_series(db, "ACC"), skip=skip))
    return _end_date_cache["rows"]


@router.get("/safp/acc/end-dates", response_model=list[EndDateOut])
def safp_acc_end_dates(db: Session = Depends(get_db)):
    return [{"nemo": s.nemo, "end_date": s.end_date, "origin": s.origin}
            for s in db.query(Stock).filter(Stock.end_date.isnot(None)).order_by(Stock.end_date, Stock.nemo)]


@router.post("/safp/acc/end-dates", response_model=EndDateOut, status_code=201)
def safp_acc_end_date_set(body: EndDateIn, db: Session = Depends(get_db)):
    """Registra la fecha de término (último día con precio real). Queda en dividend_change_log."""
    by_norm = {normalize_nemo(n): n for n in safp_consolidar.list_nemos("ACC")}
    norm = normalize_nemo(body.nemo)
    if norm not in by_norm:
        raise HTTPException(400, f"{norm} no tiene precios ACC en el parquet")
    rows = safp_prices.prices(db, by_norm[norm], "ACC")
    if body.end_date < rows[0]["fecha"]:
        raise HTTPException(400, f"la fecha de término es anterior al primer precio de {norm} ({rows[0]['fecha']})")
    s = set_end_date(db, norm, body.end_date, rows[0]["fecha"], body.note)
    return {"nemo": s.nemo, "end_date": s.end_date, "origin": s.origin}


@router.post("/safp/acc/end-dates/{nemo}/clear", response_model=EndDateOut)
def safp_acc_end_date_clear(nemo: str, db: Session = Depends(get_db)):
    stock = find_stock(db, nemo)
    if stock is None or stock.end_date is None:
        raise HTTPException(404, f"{normalize_nemo(nemo)} no tiene fecha de término")
    old = stock.end_date
    clear_end_date(db, nemo)
    return {"nemo": stock.nemo, "end_date": old, "origin": stock.origin}


class RenameCandidate(BaseModel):
    old_nemo: str
    new_nemo: str
    last_date: date  # último día con precio del nombre antiguo antes de que parta el nuevo
    first_new: date
    price_old: float
    price_new: float
    diff: float  # precio nuevo / precio antiguo − 1
    confidence: str  # alta | media | baja
    frozen_rows: int  # días que el nombre antiguo lleva con precio congelado


@router.get("/safp/acc/alias-candidates", response_model=list[RenameCandidate])
def safp_acc_alias_candidates(db: Session = Depends(get_db)):
    """Pares que parecen un cambio de nombre y todavía no están registrados (alias vigente o canje)."""
    taken = frozenset((l["pred"], l["succ"]) for l in db_all_links(db))
    key = (safp_consolidar.OUT.stat().st_mtime if safp_consolidar.OUT.exists() else None, taken,
           safp_prices.overrides_version(db))
    if _candidates_cache.get("key") != key:  # recalcula solo si cambió el parquet, los alias/canjes o una corrección
        _candidates_cache.update(key=key, rows=rename_candidates(
            safp_prices.price_series(db, "ACC"), key=normalize_nemo, taken=taken))
    return _candidates_cache["rows"]


_candidates_cache: dict = {}


@router.get("/safp/acc/{nemo}/prices", response_model=list[PricePoint])
def safp_acc_prices(nemo: str, db: Session = Depends(get_db)):
    rows = safp_prices.prices(db, nemo, "ACC")
    if not rows:
        raise HTTPException(404, f"sin precios para {nemo} (tipo ACC)")
    return rows


class AdjustingEvent(BaseModel):
    fec_lim: date
    action_type: str
    descrip: str
    ratio_new: float | None
    ratio_old: float | None
    multiplier: float | None
    applied: bool
    reason: str | None
    effective_from: date | None
    nemo: str
    categoria: str  # accion | dividendo | emision
    monto: float | None  # dividendos: monto pagado por acción (CLP); emisiones: valor del derecho por acción
    precio_cum: float | None  # dividendos: último cierre con derecho
    heredado_de: str | None = None  # evento guardado bajo otro nombre (renombre)


class AdjustedPricePoint(PricePoint):
    factor: float
    precio_ajustado: float | None
    factor_div: float
    precio_ajustado_div: float | None
    origen: str  # nemo del que viene el dato (distinto del pedido si se empalmó por un canje)
    precio_origen: float | None  # precio tal como lo publicó `origen`


class Splice(BaseModel):
    pred: str
    succ: str
    fec_lim: date
    ratio_new: float
    ratio_old: float
    descrip: str
    empalmado: bool
    reason: str | None
    razon_empalme: float | None  # ~1 = el precio es continuo al cambiar de nombre


class AdjustedPrices(BaseModel):
    prices: list[AdjustedPricePoint]
    events: list[AdjustingEvent]
    splices: list[Splice]


@router.get("/safp/acc/{nemo}/prices-adjusted", response_model=AdjustedPrices)
def safp_acc_prices_adjusted(nemo: str, db: Session = Depends(get_db)):
    """Mismos precios que /prices, decorados con el ajuste por splits y acciones liberadas."""
    events_for, _ = db_providers(db)
    by_norm = {normalize_nemo(n): n for n in safp_consolidar.list_nemos("ACC")}
    links = db_all_links(db)
    decorated = with_corporate_actions(
        lambda n: safp_prices.prices(db, n, "ACC"),
        lambda n: events_for(n, date.min, None),
        enlaces=lambda: links,
        norm=normalize_nemo,
        nombre=by_norm.get,
    )
    rows, events, splices = decorated(nemo)
    if not rows:
        raise HTTPException(404, f"sin precios para {nemo} (tipo ACC)")
    return {"prices": rows, "events": events, "splices": splices}


_quality_cache: dict = {"key": None, "at": None, "rows": [], "spikes": []}


def _quality(db: Session, refresh: bool) -> dict:
    """Calidad y picos de todos los nemos ACC, guardados hasta que cambie el parquet o una corrección de
    precio, o se pida `refresh` (p. ej. tras registrar acciones corporativas)."""
    import datetime as _dt

    from app.store.price_quality import assess, spikes

    key = (safp_consolidar.OUT.stat().st_mtime if safp_consolidar.OUT.exists() else None,
           safp_prices.overrides_version(db))
    if not refresh and _quality_cache["key"] == key and _quality_cache["rows"]:
        return _quality_cache
    allp = safp_prices.all_prices(db, "ACC")
    by_norm = {normalize_nemo(n): n for n in allp}
    events_for, _ = db_providers(db)
    links = db_all_links(db)
    decorated = with_corporate_actions(
        lambda n: allp.get(n, []), lambda n: events_for(n, date.min, None),
        enlaces=lambda: links, norm=normalize_nemo, nombre=by_norm.get,
    )
    rows, picos = [], []
    for n in allp:
        prices_, events, splices = decorated(n)
        rows.append(assess(n, prices_, events, splices))
        picos += spikes(n, prices_)
    rows.sort(key=lambda r: (-r["puntaje"], r["nemo"]))
    _quality_cache.update(key=key, at=_dt.datetime.now(), rows=rows, spikes=picos)
    return _quality_cache


@router.get("/safp/acc/quality")
def safp_acc_quality(refresh: bool = False, db: Session = Depends(get_db)):
    """Calidad de todos los nemos ACC (ver app.store.price_quality)."""
    q = _quality(db, refresh)
    return {"computed_at": q["at"], "rows": q["rows"]}


class PriceSpike(BaseModel):
    nemo: str
    fecha: date
    dias: int  # largo del tramo anómalo
    precio_safp: float
    precio_anterior: float
    fecha_anterior: date
    precio_siguiente: float
    fecha_siguiente: date
    salto: float  # precio ajustado del día / el del día anterior al tramo
    sugerido: float | None
    motivo: str


@router.get("/safp/acc/price-spikes", response_model=list[PriceSpike])
def safp_acc_price_spikes(refresh: bool = False, db: Session = Depends(get_db)):
    """Precios que saltan y vuelven al nivel anterior en 1 a 3 días (probable dato mal publicado), aún sin
    corregir. Comparte cálculo y caché con /quality."""
    return _quality(db, refresh)["spikes"]


class PriceOverrideOut(BaseModel):
    id: int
    nemo: str
    fecha: date
    action: str
    precio: float | None
    precio_original: float | None
    note: str | None
    created_at: datetime
    revoked_at: datetime | None


class PriceOverrideIn(BaseModel):
    nemo: str
    fecha: date
    action: str = "replace"  # replace | exclude
    precio: float | None = None
    note: str | None = None


@router.get("/safp/acc/price-overrides", response_model=list[PriceOverrideOut])
def safp_acc_price_overrides(db: Session = Depends(get_db)):
    return db.query(PriceOverride).order_by(PriceOverride.revoked_at.isnot(None), PriceOverride.nemo,
                                            PriceOverride.fecha).all()


@router.post("/safp/acc/price-overrides", response_model=PriceOverrideOut, status_code=201)
def safp_acc_price_override_set(body: PriceOverrideIn, db: Session = Depends(get_db)):
    """Corrige (replace) o quita (exclude) el precio SAFP de un día. Queda en dividend_change_log."""
    try:
        return safp_prices.set_override(db, body.nemo, body.fecha, body.action, body.precio, body.note)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/safp/acc/price-overrides/{override_id}/revoke", response_model=PriceOverrideOut)
def safp_acc_price_override_revoke(override_id: int, db: Session = Depends(get_db)):
    o = safp_prices.revoke_override(db, override_id)
    if o is None:
        raise HTTPException(404, "corrección no encontrada o ya anulada")
    return o
