"""Módulo Macro: catálogo, actualización (job macro_update) e historial. El resto de la API llega en la fase 4."""
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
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


# Los jobs corren como hilos dentro de este proceso: si uvicorn se reinicia (p. ej. --reload), los que estaban en curso mueren
# y su fila queda «running» para siempre. Solo cuentan como «en curso» los creados desde que arrancó este proceso.
PROCESS_START = datetime.now(timezone.utc)


def _running(db: Session):
    return (db.query(Job).filter(Job.type == JobType.macro_update, Job.status.in_([JobStatus.pending, JobStatus.running]),
                                 Job.created_at >= PROCESS_START).first())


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


@router.post("/events/load")
def events_load(db: Session = Depends(get_db)) -> dict:
    """Carga (o completa) el historial del calendario económico de EODHD desde 2019: una llamada por mes aún no cargado."""
    return _submit(db, {"events": "history"})


KEY_EVENTS = [  # (tipo EODHD, comparación o None, nombre)
    ("ISM Manufacturing PMI", None, "ISM manufacturero"), ("ISM Services PMI", None, "ISM de servicios"), ("Non Farm Payrolls", None, "Empleo no agrícola (miles)"),
    ("Unemployment Rate", None, "Tasa de desempleo"), ("Inflation Rate", "mom", "IPC mensual"), ("Core Inflation Rate", "mom", "IPC subyacente mensual"),
    ("Retail Sales", "mom", "Ventas minoristas mensual"), ("GDP Growth Rate", "qoq", "PIB trimestral anualizado"), ("Core PCE Price Index", "mom", "PCE subyacente mensual"),
    ("Michigan Consumer Sentiment", None, "Sentimiento U. de Michigan"), ("Housing Starts", None, "Inicio de viviendas (millones)"),
    ("JOLTs Job Openings", None, "JOLTS vacantes (millones)"),
]


def _event_json(r) -> dict:
    d = dict(r)
    d["surprise"] = None if d["actual"] is None or d["estimate"] is None else round(d["actual"] - d["estimate"], 6)
    return d


@router.get("/events")
def events(start: date | None = None, end: date | None = None, importance: str = "high,medium", type: str | None = None,
           limit: int = 500, db: Session = Depends(get_db)) -> dict:
    """Calendario económico de EE. UU. (EODHD): dato, consenso, anterior y sorpresa. Consenso vacío = EODHD no lo entrega (no se completa)."""
    from datetime import timedelta
    start = start or date.today() - timedelta(days=3)
    end = end or date.today() + timedelta(days=30)
    imps = [x for x in importance.split(",") if x]
    rows = db.execute(text(
        "SELECT id, type, comparison, period, event_at, actual, estimate, previous, previous_revised_from, importance, unit, scale, status, category "
        "FROM macro.economic_event WHERE event_at >= :a AND event_at < :b AND removed_at IS NULL AND (:all OR importance = ANY(:imps)) "
        "AND (CAST(:t AS text) IS NULL OR type ILIKE '%' || :t || '%') AND (category = 'indicator' OR category IS NULL) ORDER BY event_at, type LIMIT :n"),
        {"a": start, "b": end + timedelta(days=1), "all": "all" in imps, "imps": imps, "t": type, "n": max(1, min(limit, 5000))}).mappings().all()
    return {"events": [_event_json(r) for r in rows],
            "note": "Fuente: calendario económico de EODHD. El consenso (estimate) viene solo en parte de los eventos y nunca se completa."}


@router.get("/surprises")
def surprises(n: int = 12, db: Session = Depends(get_db)) -> dict:
    """Últimas publicaciones clave: dato, consenso y sorpresa; y la proporción en que el dato superó al consenso."""
    out = []
    for typ, comp, name in KEY_EVENTS:
        alt = ("ISM Non-Manufacturing PMI",) if typ == "ISM Services PMI" else ()
        rows = db.execute(text(
            "SELECT period, event_at, actual, estimate, previous, unit FROM macro.economic_event WHERE type = ANY(:t) AND actual IS NOT NULL AND removed_at IS NULL "
            "AND (CAST(:c AS text) IS NULL OR comparison = :c) ORDER BY event_at DESC LIMIT :n"), {"t": [typ, *alt], "c": comp, "n": max(1, min(n, 60))}).mappings().all()
        rows = [dict(r) for r in rows]
        with_est = [r for r in rows if r["estimate"] is not None]
        for r in rows:
            r["surprise"] = None if r["estimate"] is None else round(r["actual"] - r["estimate"], 6)
        out.append({"type": typ, "name": name, "latest": rows[0] if rows else None, "history": rows,
                    "n_with_consensus": len(with_est), "beat": sum(1 for r in with_est if r["surprise"] > 0), "miss": sum(1 for r in with_est if r["surprise"] < 0),
                    "in_line": sum(1 for r in with_est if r["surprise"] == 0)})
    return {"surprises": out, "note": "Sorpresa = dato − consenso (en la unidad del indicador). Solo donde EODHD entrega consenso. No es una señal de inversión."}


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


# ---- fase 4: tablero, ficha de indicador y observaciones ----------------------------------------------------------------
# (código, modo): level = el valor; yoy = variación anual %; chg = cambio respecto de la observación anterior.
DASH = [
    ("liquidity", [("NET_LIQUIDITY", "level"), ("M2", "yoy"), ("FED_ASSETS", "yoy"), ("RESERVES", "level"), ("ON_RRP", "level"), ("TGA", "level"), ("FED_FUNDS", "level")]),
    ("inflation", [("CPI", "yoy"), ("CORE_CPI", "yoy"), ("PCE", "yoy"), ("CORE_PCE", "yoy"), ("PPI", "yoy"), ("BREAKEVEN_10Y", "level"), ("WTI", "level")]),
    ("labor", [("UNEMPLOYMENT", "level"), ("PAYROLLS", "chg"), ("INITIAL_CLAIMS", "level"), ("CONT_CLAIMS", "level"), ("JOLTS_OPENINGS", "level"), ("HOURLY_EARNINGS", "yoy"), ("PARTICIPATION", "level")]),
    ("growth", [("REAL_GDP", "yoy"), ("INDUSTRIAL_PROD", "yoy"), ("RETAIL_SALES", "yoy"), ("ISM_MFG_PMI", "level"), ("ISM_SERVICES_PMI", "level"), ("REGIONAL_PMI", "level"), ("PHILLY_FED", "level"), ("UMICH_SENTIMENT", "level"), ("HOUSING_STARTS", "level"), ("GDPNOW", "level")]),
    ("rates", [("UST_2Y", "level"), ("UST_10Y", "level"), ("SPREAD_10Y2Y", "level"), ("SPREAD_10Y3M", "level"), ("HY_SPREAD", "level"), ("NFCI", "level"), ("VIX", "level")]),
    ("market", [("SP500", "level"), ("SP500_BREADTH", "level"), ("SP500_VALUATION", "level"), ("PUT_CALL", "level"), ("NASDAQ100", "level"), ("RUSSELL2000", "level"), ("DXY", "level"), ("GOLD", "level"), ("USDCLP", "level")]),
]
SECTION_NAMES = {"liquidity": "Liquidez y política monetaria", "inflation": "Inflación", "labor": "Mercado laboral", "growth": "Crecimiento y actividad",
                 "rates": "Tasas y condiciones financieras", "market": "Mercado, dólar y oro"}


def series_of(db: Session, code: str, approx: bool = False, asof: date | None = None):
    """Serie vigente (o la conocida en `asof`) de un código del catálogo, o de un cálculo con la forma CODIGO.CALCULO."""
    import pandas as pd

    from app.analysis import macro_data as D
    base, _, calc = code.partition(".")
    e = BY_CODE.get(base)
    if e is None:
        raise HTTPException(404, f"indicador desconocido: {base}")
    if calc or e.source == "calc":
        rows = db.execute(text(
            "SELECT c.observation_date, c.value FROM macro.calculation c JOIN macro.indicator i ON i.id = c.indicator_id "
            "WHERE i.code = :i AND c.calculation_code = :c AND c.calculation_version = 1 AND c.value IS NOT NULL ORDER BY 1"),
            {"i": base, "c": calc or "LEVEL"}).all()
        if not rows:
            raise HTTPException(404, f"{code}: sin valores calculados")
        return pd.Series([r[1] for r in rows], index=pd.DatetimeIndex([r[0] for r in rows]), dtype=float), e
    return D.load(db, base, approx=approx).asof(asof), e


def transform(s, how: str):
    import pandas as pd
    if how == "level" or s.empty:
        return s
    if how == "yoy":
        prev = s.reindex(s.index - pd.DateOffset(years=1), method="nearest", tolerance=pd.Timedelta(days=12)).values
        return ((s / prev - 1.0) * 100.0).dropna()
    if how == "pct":
        return (s.pct_change() * 100.0).dropna()
    if how == "diff":
        return s.diff().dropna()
    raise HTTPException(400, "transform: level | yoy | pct | diff")


def _published(db: Session, code: str, obs: date) -> date | None:
    """Fecha en que se publicó por primera vez esa observación (FRED con vintages); mercado: día hábil siguiente."""
    from pandas.tseries.offsets import BDay
    e = BY_CODE[code]
    if e.vintage == "full" and e.source == "fred":
        return db.execute(text("SELECT min(o.realtime_start) FROM macro.observation o JOIN macro.indicator i ON i.id = o.indicator_id "
                               "WHERE i.code = :c AND o.observation_date = :d"), {"c": code, "d": obs}).scalar()
    if e.vintage == "none" or e.source == "eodhd":
        return (obs + BDay(1)).date()
    return None


def _card(db: Session, code: str, mode: str) -> dict | None:
    s, e = series_of(db, code)
    raw = s
    s = transform(raw, "yoy" if mode == "yoy" else "diff" if mode == "chg" else "level")
    if len(s) < 2:
        return None
    last, prev = float(s.iloc[-1]), float(s.iloc[-2])
    d = s.index[-1].date()
    tail = s.iloc[-24:]
    ref = s.iloc[-4] if len(s) >= 4 else s.iloc[0]
    delta = last - prev
    scale = max(abs(prev), 1e-9)
    ind = db.execute(text("SELECT unit_short, frequency_short, last_success_at FROM macro.indicator WHERE code = :c"), {"c": code}).first()
    unit = {"yoy": "% anual", "chg": (ind[0] or "") + " (cambio)"}.get(mode, (ind[0] if ind else None) or "")
    return {"code": code, "name": e.name, "mode": mode, "unit": unit, "frequency": ind[1] if ind else None, "source": e.source, "source_id": e.source_id,
            "latest": last, "previous": prev, "change": delta, "change_pct": None if mode != "level" or prev == 0 else delta / scale * 100.0,
            "obs_date": d, "prev_date": s.index[-2].date(), "published": _published(db, code, d), "last_download": ind[2] if ind else None,
            "trend": "up" if last > float(ref) else "down" if last < float(ref) else "flat",
            "spark": [{"date": i.date(), "value": float(v)} for i, v in tail.items()]}


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db)) -> dict:
    """Todo lo del tablero «Macro dashboard» en una sola llamada."""
    from app.analysis import macro_regime as R
    vints = _vints(False)
    regime = R.regime_at(vints, None)
    rec = R.recession_at(vints, None)
    hist = {r["date"]: r["value"] for r in _calc_series(db, "RECESSION_SCORE", "LEVEL", date(date.today().year - 15, 1, 1))}
    reg_hist = {r["date"]: r["value"] for r in _calc_series(db, "REGIME", "LEVEL", date(date.today().year - 15, 1, 1))}
    sections = []
    for key, items in DASH:
        cards = [c for c in (_card(db, code, mode) for code, mode in items) if c]
        sections.append({"key": key, "name": SECTION_NAMES[key], "cards": cards})
    problems = db.execute(text("SELECT count(*) FROM macro.indicator WHERE active AND last_error IS NOT NULL")).scalar()
    last = db.execute(text("SELECT max(last_success_at) FROM macro.indicator")).scalar()
    return {"as_of": date.today(), "last_update": last, "series_with_error": problems, "regime": regime, "regimes": R.REGIMES,
            "regime_history": [{"date": d, "regime": int(v)} for d, v in sorted(reg_hist.items())],
            "recession": rec, "recession_history": [{"date": d, "value": v} for d, v in sorted(hist.items())],
            "sections": sections}


@router.get("/indicators/{code}")
def indicator_detail(code: str, db: Session = Depends(get_db)) -> dict:
    """Ficha de un indicador: metadatos, último valor, revisiones, cálculos disponibles y próxima publicación."""
    e = BY_CODE.get(code)
    if e is None:
        raise HTTPException(404, f"indicador desconocido: {code}")
    m = db.execute(text("SELECT i.*, r.name AS release_name, r.id AS rid FROM macro.indicator i LEFT JOIN macro.release r ON r.id = i.release_id WHERE i.code = :c"),
                   {"c": code}).mappings().first()
    if m is None:
        raise HTTPException(404, f"{code} aún no está creado en la base")
    s, _ = series_of(db, code)
    out = {k: m[k] for k in ("code", "name", "description", "category", "country", "source", "source_series_id", "unit", "unit_short", "frequency",
                              "frequency_short", "seasonal_adjustment", "vintage_mode", "note", "observation_start", "observation_end",
                              "source_last_updated", "last_success_at", "last_error", "release_name")}
    out["n_observations"] = int(len(s))
    out["latest"] = {"date": s.index[-1].date(), "value": float(s.iloc[-1]), "published": _published(db, code, s.index[-1].date())} if len(s) else None
    nxt = None
    if m["rid"]:
        nxt = db.execute(text("SELECT min(date) FROM macro.release_date WHERE release_id = :r AND date >= :t"), {"r": m["rid"], "t": date.today()}).scalar()
    out["next_release"] = nxt  # null = FRED aún no la anuncia (no se estima)
    out["point_in_time"] = e.vintage == "full"
    from app.analysis.macro_calc import meta
    mt = meta()
    out["calculations"] = [{"code": c, "series": f"{code}.{c}", "description": (mt.get((code, c)) or (None, None))[0], "unit": (mt.get((code, c)) or (None, None))[1]}
                           for (c,) in db.execute(text(
                               "SELECT DISTINCT c.calculation_code FROM macro.calculation c JOIN macro.indicator i ON i.id = c.indicator_id "
                               "WHERE i.code = :c AND c.calculation_version = 1 ORDER BY 1"), {"c": code}).all()]
    # revisiones: de las últimas 12 observaciones, primera publicación vs valor vigente
    if e.vintage == "full" and e.source == "fred":
        rows = db.execute(text(
            "SELECT o.observation_date, count(*) AS n, (array_agg(o.value ORDER BY o.realtime_start))[1] AS first_value, "
            "(array_agg(o.value ORDER BY o.realtime_start DESC))[1] AS current_value, min(o.realtime_start) AS published "
            "FROM macro.observation o JOIN macro.indicator i ON i.id = o.indicator_id WHERE i.code = :c AND o.observation_date >= :d "
            "GROUP BY 1 ORDER BY 1 DESC LIMIT 12"), {"c": code, "d": s.index[-1].date().replace(year=s.index[-1].year - 3) if len(s) else date(1990, 1, 1)}).mappings().all()
        out["revisions"] = [dict(r) for r in rows]
    else:
        out["revisions"] = []
    return out


@router.get("/observations")
def observations(codes: str, start: date | None = None, end: date | None = None, transform_: str = Query("level", alias="transform"),
                 asof: date | None = None, max_points: int | None = None, limit: int = 20000, offset: int = 0,
                 format: str = "json", db: Session = Depends(get_db)):
    """Valores de una o más series (códigos separados por coma; `M2.YOY` = cálculo). transform: level|yoy|pct|diff.
    asof = lo que se sabía ese día (punto en el tiempo; solo series con vintages). max_points reduce para graficar (conserva el último)."""
    import csv
    import io

    out: dict = {}
    for code in [c.strip() for c in codes.split(",") if c.strip()][:12]:
        s, e = series_of(db, code, asof=asof)
        s = transform(s, transform_)
        if start:
            s = s[s.index >= str(start)]
        if end:
            s = s[s.index <= str(end)]
        total = len(s)
        s = s.iloc[max(offset, 0): max(offset, 0) + max(1, min(limit, 50000))]
        if max_points and len(s) > max_points > 2:
            step = len(s) / max_points
            idx = sorted({int(i * step) for i in range(max_points)} | {len(s) - 1})
            s = s.iloc[idx]
        out[code] = {"name": e.name, "unit": db.execute(text("SELECT unit_short FROM macro.indicator WHERE code = :c"), {"c": code.partition(".")[0]}).scalar(), "total": total,
                     "points": [{"date": i.date(), "value": float(v)} for i, v in s.items()],
                     "point_in_time": e.vintage == "full" if asof else None}
    if format == "csv":
        rows = {}
        for code, v in out.items():
            for p in v["points"]:
                rows.setdefault(p["date"], {})[code] = p["value"]
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["date", *out])
        for d in sorted(rows):
            w.writerow([d.isoformat(), *[rows[d].get(c, "") for c in out]])
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="macro.csv"'})
    return {"transform": transform_, "asof": asof, "series": out}


@router.get("/valuation")
def valuation(db: Session = Depends(get_db)) -> dict:
    """Valoración agregada del S&P 500 (última foto de las fichas de EODHD), amplitud y put/call, con su metodología."""
    row = db.execute(text("SELECT payload, computed_at FROM macro.analysis_result WHERE code = 'sp500_valuation'")).first()
    def last(ind, calc):
        r = _last2(db, ind, calc)
        return {"date": r["date"], "value": r["value"], "previous": r["prev"]}
    breadth = {c: last("SP500_BREADTH", c) for c in ("LEVEL", "PCT_ABOVE_50", "AD_NET", "NET_HIGHS", "COVERAGE")}
    pc = {c: last("PUT_CALL", c) for c in ("LEVEL", "SPY_OI", "SECTORS_VOL", "SECTORS_OI", "SPY_VOL_MA5")}
    from app.analysis.macro_valuation import CALCS
    return {"valuation": row[0] if row else None, "computed_at": row[1] if row else None, "labels": {k: v[0] for k, v in CALCS.items()},
            "breadth": breadth, "put_call": pc,
            "method": "P/E agregados ponderados por capitalización con las fichas de EODHD de los miembros actuales (una por empresa), bajadas en fechas "
                      "distintas: es una foto, no un dato diario. ERP = rendimiento de utilidades forward − tasa a 10 años (aproximación simple). "
                      "Amplitud con los miembros de cada fecha; antes de 2018 la cobertura de precios es < 80 %. Put/call de las cadenas de Yahoo "
                      "de SPY y los 11 sectores (no es el total de Cboe)."}


@router.get("/environments")
def environments(db: Session = Depends(get_db)) -> dict:
    """Retorno en exceso sobre SPY de sectores y estilos el mes siguiente a cada régimen y nivel de riesgo de recesión."""
    row = db.execute(text("SELECT payload FROM macro.analysis_result WHERE code = 'environments'")).scalar()
    if row is None:
        raise HTTPException(404, "entornos aún no calculados (corra la actualización macro o POST /api/macro/calculate)")
    from app.analysis import macro_regime as R
    cur = R.regime_at(_vints(False), None)
    return {**row, "current_regime": cur.get("name"), "current_ambiguous": cur.get("ambiguous")}


@router.get("/update-history")
def update_history(code: str | None = None, limit: int = 200, db: Session = Depends(get_db)) -> dict:
    rows = db.execute(text(
        "SELECT id, job_id, indicator_code, source, mode, started_at, finished_at, obs_start, obs_end, rows_received, rows_new, "
        "rows_revised, rows_closed, rows_conflict, rows_failed, api_calls, status, message FROM macro.update_log "
        "WHERE (CAST(:c AS text) IS NULL OR indicator_code = :c) ORDER BY id DESC LIMIT :n"), {"c": code, "n": min(max(limit, 1), 2000)}).mappings()
    return {"runs": [dict(r) for r in rows]}
