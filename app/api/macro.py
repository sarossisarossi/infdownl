"""Módulo Macro: catálogo, actualización (job macro_update) e historial. El resto de la API llega en la fase 4."""
from datetime import date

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


@router.post("/calculate")
def calculate(db: Session = Depends(get_db)) -> dict:
    """Recalcula los indicadores derivados, el régimen y el riesgo de recesión con lo que ya hay (no llama a FRED)."""
    return _submit(db, {"only_calc": True})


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


def _calc_series(db: Session, ind: str, calc: str, since: date | None = None, version: int = 1) -> list[dict]:
    rows = db.execute(text(
        "SELECT c.observation_date AS d, c.value FROM macro.calculation c JOIN macro.indicator i ON i.id = c.indicator_id "
        "WHERE i.code = :i AND c.calculation_code = :c AND c.calculation_version = :v AND (CAST(:s AS date) IS NULL OR c.observation_date >= :s) "
        "ORDER BY 1"), {"i": ind, "c": calc, "v": version, "s": since}).all()
    return [{"date": d, "value": v} for d, v in rows]


def _last2(db: Session, ind: str, calc: str) -> dict:
    rows = db.execute(text(
        "SELECT c.observation_date, c.value FROM macro.calculation c JOIN macro.indicator i ON i.id = c.indicator_id "
        "WHERE i.code = :i AND c.calculation_code = :c AND c.calculation_version = 1 ORDER BY 1 DESC LIMIT 2"), {"i": ind, "c": calc}).all()
    return {"date": rows[0][0] if rows else None, "value": rows[0][1] if rows else None, "prev": rows[1][1] if len(rows) > 1 else None}


def _obs_last2(db: Session, code: str) -> dict:
    rows = db.execute(text(
        "SELECT o.observation_date, o.value, o.realtime_start FROM macro.observation o JOIN macro.indicator i ON i.id = o.indicator_id "
        "WHERE i.code = :c AND o.realtime_end = '9999-12-31' AND o.value IS NOT NULL ORDER BY 1 DESC LIMIT 2"), {"c": code}).all()
    return {"date": rows[0][0] if rows else None, "value": rows[0][1] if rows else None, "published": rows[0][2] if rows else None,
            "prev": rows[1][1] if len(rows) > 1 else None}


@router.get("/calculations")
def calculations(indicator: str, calc: str, since: date | None = None, db: Session = Depends(get_db)) -> dict:
    """Serie de un cálculo derivado (versión 1), p. ej. indicator=M2&calc=YOY."""
    from app.analysis.macro_calc import meta
    m = meta().get((indicator, calc))
    rows = _calc_series(db, indicator, calc, since)
    if not rows and m is None and calc not in ("LEVEL", "LEVEL_STRICT"):
        raise HTTPException(404, f"{indicator}.{calc} no existe")
    return {"indicator": indicator, "calc": calc, "description": m[0] if m else None, "unit": m[1] if m else None, "version": 1, "series": rows}


@router.get("/liquidity")
def liquidity(years: int = 5, db: Session = Depends(get_db)) -> dict:
    """Liquidez: M2, balance de la Fed, reservas, TGA, ON RRP y liquidez neta (proxy), con sus cambios."""
    from datetime import timedelta
    since = date.today() - timedelta(days=365 * max(1, min(years, 30)))
    items = []

    def add(code, name, unit, chg_calc=None, chg_label=None, yoy_calc=None):
        o = _obs_last2(db, code)
        item = {"code": code, "name": name, "unit": unit, "date": o["date"], "latest": o["value"], "previous": o["prev"],
                "published": o["published"], "change": None, "yoy": None}
        if chg_calc:
            c = _last2(db, code, chg_calc)
            item["change"], item["change_label"] = c["value"], chg_label
        if yoy_calc:
            item["yoy"] = _last2(db, code, yoy_calc)["value"]
        items.append(item)
    add("M2", "M2", "miles de millones USD", "MOM", "var. mensual %", "YOY")
    add("FED_ASSETS", "Activos de la Fed", "millones USD", None, None, "YOY")
    add("RESERVES", "Reservas bancarias", "millones USD", "CHG_4W", "cambio 4 semanas")
    add("ON_RRP", "Repos reversos overnight", "miles de millones USD", "CHG_4W", "cambio 28 días")
    add("TGA", "Cuenta General del Tesoro", "millones USD", "CHG_4W", "cambio 4 semanas", "YOY")
    add("FED_FUNDS", "Tasa de fondos federales", "%")
    add("IORB", "Interés sobre reservas (IORB)", "%")
    nl = _last2(db, "NET_LIQUIDITY", "LEVEL")
    nl4, nly = _last2(db, "NET_LIQUIDITY", "CHG_4W"), _last2(db, "NET_LIQUIDITY", "YOY")
    reading = None
    if nl4["value"] is not None:
        d = nl4["value"]
        reading = ("La liquidez neta subió" if d > 0 else "La liquidez neta bajó") + f" {abs(d):,.0f} mil millones en 4 semanas" + \
                  (f" y {nly['value']:+.1f}% en 12 meses" if nly["value"] is not None else "") + ". Es un proxy (activos de la Fed − TGA − ON RRP), no una medida oficial."
    return {"items": items, "net_liquidity": {"date": nl["date"], "latest": nl["value"], "previous": nl["prev"], "change_4w": nl4["value"], "yoy": nly["value"]},
            "reading": reading, "method": "Liquidez neta = activos totales de la Fed (WALCL, miércoles) − TGA (WTREGEN) − ON RRP (RRPONTSYD), en miles de millones de USD. "
                                           "Es una aproximación analítica usada por el mercado, NO una medida oficial de dinero; no distingue quién tiene la liquidez.",
            "series": {"net_liquidity": _calc_series(db, "NET_LIQUIDITY", "LEVEL", since), "m2_yoy": _calc_series(db, "M2", "YOY", since),
                       "fed_assets_yoy": _calc_series(db, "FED_ASSETS", "YOY", since)}}


def _vints(approx: bool):
    from app.analysis import macro_analysis as A
    from app.db import SessionLocal
    db = SessionLocal()
    try:
        return A.vintages(db, approx)
    finally:
        db.close()


@router.get("/regimes")
def regimes(months: int = 180, variant: str = "approx", db: Session = Depends(get_db)) -> dict:
    """Régimen actual con las variables detrás de la clasificación, y la historia punto en el tiempo."""
    from datetime import timedelta

    from app.analysis import macro_regime as R
    if variant not in ("approx", "strict"):
        raise HTTPException(400, "variant: approx | strict")
    cur = R.regime_at(_vints(False), None)
    code = "LEVEL" if variant == "approx" else "LEVEL_STRICT"
    since = date.today() - timedelta(days=31 * max(6, min(months, 400)))
    hist = {k: {r["date"]: r["value"] for r in _calc_series(db, ind, code, since)} for k, ind in
            (("growth", "GROWTH_SCORE"), ("inflation", "INFLATION_SCORE"), ("regime", "REGIME"))}
    rows = [{"date": d, "growth": hist["growth"].get(d), "inflation": hist["inflation"].get(d),
             "regime": int(hist["regime"][d]) if d in hist["regime"] else None} for d in sorted(hist["regime"])]
    return {"current": cur, "history": rows, "variant": variant, "regimes": R.REGIMES,
            "method": "Cada puntaje es el promedio de z-scores de cambios a 6 meses (frente a los 10 años previos) de sus variables. "
                      "Clasifica la DIRECCIÓN reciente de crecimiento e inflación; no es una predicción ni una recomendación. "
                      "Se calcula punto en el tiempo (solo datos publicados hasta cada fecha).",
            "variants_note": "approx extiende la historia con rezagos típicos de publicación donde ALFRED no tiene vintages (con valores actuales); strict usa solo vintages reales."}


@router.get("/recession-risk")
def recession_risk(months: int = 360, variant: str = "approx", db: Session = Depends(get_db)) -> dict:
    """Puntaje de riesgo de recesión (0–100, NO una probabilidad): componentes, historia y validación contra NBER."""
    from datetime import timedelta

    from app.analysis import macro_regime as R
    if variant not in ("approx", "strict"):
        raise HTTPException(400, "variant: approx | strict")
    cur = R.recession_at(_vints(False), None)
    code = "LEVEL" if variant == "approx" else "LEVEL_STRICT"
    since = date.today() - timedelta(days=31 * max(6, min(months, 500)))
    val = db.execute(text("SELECT payload, computed_at FROM macro.analysis_result WHERE code = 'recession_validation'")).first()
    return {"current": cur, "history": _calc_series(db, "RECESSION_SCORE", code, since), "variant": variant,
            "validation": val[0] if val else None, "validated_at": val[1] if val else None,
            "method": "Promedio ponderado del riesgo (0–100) de 7 indicadores; cada uno es lineal entre un valor «sin riesgo» y uno de «riesgo máximo» "
                      "(ver los umbrales en la tabla). NO es una probabilidad de recesión: no está calibrado. Validación contra las recesiones NBER "
                      "con datos punto en el tiempo; ISM se sustituye por la encuesta de Filadelfia."}


@router.get("/update-history")
def update_history(code: str | None = None, limit: int = 200, db: Session = Depends(get_db)) -> dict:
    rows = db.execute(text(
        "SELECT id, job_id, indicator_code, source, mode, started_at, finished_at, obs_start, obs_end, rows_received, rows_new, "
        "rows_revised, rows_closed, rows_conflict, rows_failed, api_calls, status, message FROM macro.update_log "
        "WHERE (CAST(:c AS text) IS NULL OR indicator_code = :c) ORDER BY id DESC LIMIT :n"), {"c": code, "n": min(max(limit, 1), 2000)}).mappings()
    return {"runs": [dict(r) for r in rows]}
