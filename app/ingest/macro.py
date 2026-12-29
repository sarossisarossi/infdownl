"""Descarga del módulo Macro: catálogo -> macro.indicator, FRED/ALFRED -> macro.observation (con revisiones).

Reglas:
- Nada se pisa. Una revisión cierra el realtime_end del valor anterior (el día antes de la revisión) y agrega una fila
  con el valor nuevo. El valor vigente de cada fecha tiene realtime_end = 9999-12-31 (índice único lo garantiza).
- Carga inicial: modo full baja todos los vintages de ALFRED; current y none bajan el valor vigente.
- Incremental: se pide a FRED los metadatos (1 llamada) y solo si last_updated es posterior a la última descarga buena
  se bajan observaciones:
    full    -> realtime_start = día de la última descarga buena (lo que cambió después trae su fecha exacta);
    current -> toda la serie vigente (revisa historia completa; 1 llamada);
    none    -> las últimas semanas (mercado: no se revisa).
- Cada serie y ejecución deja una fila en macro.update_log; las filas que FRED entrega mal se cuentan como fallidas y
  quedan en el mensaje, no se descartan en silencio.
- Fuentes eodhd: no se copian (los valores viven en eodhd.eod_price); solo se registran sus metadatos.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from psycopg2.extras import execute_values
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.ingest import fred as F
from app.ingest.macro_catalog import CATALOG, Entry
from app.models import MacroIndicator, MacroObservation, MacroRelease, MacroUpdateLog

OPEN = date(9999, 12, 31)
NY = ZoneInfo("America/New_York")
NONE_LOOKBACK = timedelta(days=21)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def parse_last_updated(v: str | None) -> datetime | None:
    """FRED: '2026-12-05 07:51:02-06' (zona con horas)."""
    if not v:
        return None
    s = v.strip()
    if len(s) >= 3 and s[-3] in "+-" and s[-2:].isdigit():
        s += "00"
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S%z")
    except ValueError:
        return None


def same(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


SOURCES = {
    "fred": ("FRED / ALFRED (Federal Reserve Bank of St. Louis)", "https://fred.stlouisfed.org/docs/api/fred/",
             "Fuente central. 120 llamadas por minuto por clave. Vintages en ALFRED."),
    "eodhd": ("EODHD (precios de mercado ya descargados)", "https://eodhd.com", "No se copia: los valores se leen de eodhd.eod_price."),
    "calc": ("Calculado (módulo Macro)", None, "Series derivadas de otras: sus valores viven en macro.calculation."),
    "treasury": ("U.S. Treasury Fiscal Data", "https://fiscaldata.treasury.gov/api-documentation/",
                 "API pública sin clave. Daily Treasury Statement: saldo diario de la cuenta del Tesoro en la Fed (TGA)."),
    "yahoo": ("Yahoo Finance (yfinance)", "https://finance.yahoo.com", "Solo lo que no está en FRED ni EODHD (índice Russell 2000). Cierre diario."),
}


def ensure_sources(db: Session) -> None:
    from app.models import MacroSource
    for code, (name, url, notes) in SOURCES.items():
        if db.get(MacroSource, code) is None:
            db.add(MacroSource(code=code, name=name, url=url, notes=notes))
    db.flush()


def fetch_yahoo(symbol: str) -> list[dict]:
    """Historia diaria de Yahoo como filas al estilo FRED (cierre)."""
    import yfinance as yf

    h = yf.Ticker(symbol).history(period="max", auto_adjust=False)
    today = date.today().isoformat()
    return [{"date": ix.date().isoformat(), "realtime_start": today, "realtime_end": today, "value": str(float(c))}
            for ix, c in h["Close"].items() if c == c]


DTS_URL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance"


def tga_close(row: dict) -> float | None:
    """Saldo de cierre de la TGA en una fila del Daily Treasury Statement (millones de USD). El formato cambió:
    hasta sep-2021 «Federal Reserve Account» (close_today_bal); oct-2021 a 2022 «Treasury General Account (TGA)»
    (close_today_bal); después «Treasury General Account (TGA) Closing Balance» con el valor en open_today_bal."""
    t = (row.get("account_type") or "").strip()
    col = "open_today_bal" if t == "Treasury General Account (TGA) Closing Balance" else \
        "close_today_bal" if t in ("Federal Reserve Account", "Treasury General Account (TGA)") else None
    if col is None:
        return None
    try:
        v = float(row.get(col))
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def fetch_treasury(series: str, since: date | None = None) -> list[dict]:
    """Serie del Tesoro como filas al estilo FRED. series: dts_tga."""
    import requests
    if series != "dts_tga":
        raise ValueError(f"serie del Tesoro desconocida: {series}")
    flt = f"record_date:gte:{since.isoformat()}" if since else None
    out, page, today = {}, 1, date.today().isoformat()
    while True:
        params = {"sort": "record_date", "page[size]": 10000, "page[number]": page,
                  "fields": "record_date,account_type,open_today_bal,close_today_bal"}
        if flt:
            params["filter"] = flt
        r = requests.get(DTS_URL, params=params, timeout=60)
        r.raise_for_status()
        d = r.json()
        for row in d.get("data", []):
            v = tga_close(row)
            if v is not None:
                out[row["record_date"]] = v
        if page >= int(d.get("meta", {}).get("total-pages", 1)):
            break
        page += 1
    return [{"date": k, "realtime_start": today, "realtime_end": today, "value": str(v)} for k, v in sorted(out.items())]


# ---- catálogo --------------------------------------------------------------------------------------------------------
def ensure_indicator(db: Session, e: Entry) -> MacroIndicator:
    ind = db.scalar(select(MacroIndicator).where(MacroIndicator.code == e.code))
    now = _now()
    if ind is None:
        ind = MacroIndicator(code=e.code, name=e.name, category=e.category, source=e.source, source_series_id=e.source_id,
                             vintage_mode=e.vintage, note=e.note or None, active=True, created_at=now, updated_at=now)
        db.add(ind)
        db.flush()
    else:  # el catálogo manda en lo que define él (nombre, categoría, modo, nota)
        changed = (ind.name, ind.category, ind.source, ind.source_series_id, ind.vintage_mode, ind.note, ind.active) != \
                  (e.name, e.category, e.source, e.source_id, e.vintage, e.note or None, True)
        if changed:
            ind.name, ind.category, ind.source, ind.source_series_id = e.name, e.category, e.source, e.source_id
            ind.vintage_mode, ind.note, ind.active, ind.updated_at = e.vintage, e.note or None, True, now
    return ind


def apply_metadata(db: Session, ind: MacroIndicator, meta: dict, release: dict | None) -> None:
    ind.unit, ind.unit_short = meta.get("units"), meta.get("units_short")
    ind.frequency, ind.frequency_short = meta.get("frequency"), meta.get("frequency_short")
    ind.seasonal_adjustment = meta.get("seasonal_adjustment_short") or meta.get("seasonal_adjustment")
    ind.description = (meta.get("notes") or "")[:4000] or None
    ind.observation_start = date.fromisoformat(meta["observation_start"]) if meta.get("observation_start") else None
    ind.observation_end = date.fromisoformat(meta["observation_end"]) if meta.get("observation_end") else None
    ind.source_last_updated = parse_last_updated(meta.get("last_updated"))
    if release:
        rel = db.get(MacroRelease, int(release["id"]))
        if rel is None:
            db.add(MacroRelease(id=int(release["id"]), name=release.get("name") or "", link=release.get("link"), updated_at=_now()))
            db.flush()
        ind.release_id = int(release["id"])
    ind.updated_at = _now()


def deactivate_missing(db: Session) -> int:
    """Indicadores que salieron del catálogo: se marcan inactivos (no se borran ni ellos ni sus datos)."""
    codes = {e.code for e in CATALOG}
    n = 0
    for ind in db.scalars(select(MacroIndicator).where(MacroIndicator.active.is_(True))):
        if ind.code not in codes:
            ind.active, ind.updated_at = False, _now()
            n += 1
    return n


# ---- mezcla de observaciones -----------------------------------------------------------------------------------------
def merge(existing: dict[date, tuple[date, float | None]], fetched: list[dict], *, initial: bool) -> dict:
    """Decide qué insertar y qué cerrar.

    existing: fecha -> (realtime_start, valor) de la fila vigente (realtime_end = 9999-12-31).
    fetched:  filas parseadas de FRED (ya normalizadas: la vigente trae realtime_end = 9999-12-31).
    Devuelve {inserts: [fila], closes: [(fecha, realtime_start, nuevo_end)], new, revised, conflict}.
    """
    by: dict[date, list[dict]] = {}
    for r in fetched:
        by.setdefault(r["observation_date"], []).append(r)
    inserts, closes = [], []
    new = revised = conflict = 0
    for d, ps in by.items():
        ps.sort(key=lambda r: r["realtime_start"])
        e = None if initial else existing.get(d)
        if e is None:
            inserts += ps
            new += 1
            continue
        e_start, e_val = e
        p0 = ps[0]
        if same(p0["value"], e_val):
            # continuación del valor vigente (FRED recorta el inicio del período a la ventana pedida)
            rest = ps[1:]
            if p0["realtime_end"] != OPEN:
                closes.append((d, e_start, p0["realtime_end"]))
        else:
            if p0["realtime_start"] <= e_start:
                conflict += 1  # FRED dice que en la misma fecha de vigencia regía otro valor: no se toca, se informa
                continue
            closes.append((d, e_start, p0["realtime_start"] - timedelta(days=1)))
            rest = ps
        if rest:
            inserts += rest
            revised += 1
    return {"inserts": inserts, "closes": closes, "new": new, "revised": revised, "conflict": conflict}


def _existing(db: Session, ind_id: int) -> dict[date, tuple[date, float | None]]:
    rows = db.execute(text("SELECT observation_date, realtime_start, value FROM macro.observation "
                           "WHERE indicator_id = :i AND realtime_end = '9999-12-31'"), {"i": ind_id}).all()
    return {d: (s, v) for d, s, v in rows}


def _write(db: Session, ind_id: int, plan: dict, now: datetime) -> None:
    cur = db.connection().connection.cursor()
    try:
        if plan["closes"]:
            # execute_values no admite un parámetro fuera de VALUES: se arma la consulta con el id ya validado (int).
            execute_values(cur, f"UPDATE macro.observation o SET realtime_end = v.e FROM (VALUES %s) AS v(d, s, e) "
                                f"WHERE o.indicator_id = {int(ind_id)} AND o.observation_date = v.d AND o.realtime_start = v.s",
                           [(d, s, e) for d, s, e in plan["closes"]], template="(%s::date, %s::date, %s::date)", page_size=5000)
        if plan["inserts"]:
            done = execute_values(cur, "INSERT INTO macro.observation (indicator_id, observation_date, realtime_start, realtime_end, value, fetched_at) "
                                       "VALUES %s ON CONFLICT DO NOTHING RETURNING 1",
                                  [(ind_id, r["observation_date"], r["realtime_start"], r["realtime_end"], r["value"], now) for r in plan["inserts"]],
                                  page_size=5000, fetch=True)
            plan["skipped_dup"] = len(plan["inserts"]) - len(done)
    finally:
        cur.close()


# ---- una serie -----------------------------------------------------------------------------------------------------
def update_indicator(db: Session, client: F.FredClient, ind: MacroIndicator, *, job_id=None, force: bool = False,
                     today: date | None = None) -> MacroUpdateLog:
    today = today or date.today()
    now = _now()
    calls0 = client.calls
    lg = MacroUpdateLog(job_id=job_id, indicator_code=ind.code, source=ind.source, mode="incremental", started_at=now, status="ok")
    ind.last_attempt_at = now
    try:
        if ind.source in ("eodhd", "calc"):
            lg.mode, lg.status = "metadata", "skipped"
            lg.message = "fuente eodhd: se lee de eodhd.eod_price (no se copia)" if ind.source == "eodhd" else "calculada: sus valores viven en macro.calculation"
            return lg
        if ind.source in ("yahoo", "treasury"):
            has = db.scalar(select(func.count()).select_from(MacroObservation).where(MacroObservation.indicator_id == ind.id)) > 0
            lg.mode = "incremental" if has else "initial"
            if ind.source == "yahoo":
                raw = fetch_yahoo(ind.source_series_id)
            else:
                last0 = db.scalar(select(func.max(MacroObservation.observation_date)).where(MacroObservation.indicator_id == ind.id)) if has else None
                raw = fetch_treasury(ind.source_series_id, (last0 - NONE_LOOKBACK) if last0 else date.fromisoformat(get_settings().macro_history_start))
            rows, bad = F.parse_obs(raw)
            for r in rows:
                r["realtime_end"] = OPEN
            ny = datetime.now(NY)
            if ind.source == "yahoo" and ny.time() < time(16, 30):  # sesión de hoy sin cerrar: el valor sería provisorio
                rows = [r for r in rows if r["observation_date"] < ny.date()]
            if has:  # solo las últimas semanas: el cierre de mercado no se revisa
                last = db.scalar(select(func.max(MacroObservation.observation_date)).where(MacroObservation.indicator_id == ind.id))
                rows = [r for r in rows if r["observation_date"] >= last - NONE_LOOKBACK]
            if ind.source == "yahoo":
                ind.frequency, ind.frequency_short, ind.unit, ind.unit_short = "Daily", "D", "Index", "Index"
            else:
                ind.frequency, ind.frequency_short, ind.unit, ind.unit_short = "Daily", "D", "Millions of U.S. Dollars", "Mil. of U.S. $"
            lg.rows_received, lg.rows_failed = len(raw), len(bad)
            plan = merge(_existing(db, ind.id) if has else {}, rows, initial=not has)
            _write(db, ind.id, plan, now)
            lg.rows_new, lg.rows_revised, lg.rows_closed = plan["new"], plan["revised"], len(plan["closes"])
            lg.rows_conflict = plan["conflict"] + plan.get("skipped_dup", 0)
            if rows:
                lg.obs_start, lg.obs_end = min(r["observation_date"] for r in rows), max(r["observation_date"] for r in rows)
                ind.observation_start = ind.observation_start or lg.obs_start
                ind.observation_end = lg.obs_end
            ind.last_success_at, ind.last_error = now, None
            return lg
        meta = client.series(ind.source_series_id)
        release = client.release_of(ind.source_series_id) if ind.release_id is None else None
        apply_metadata(db, ind, meta, release)
        has = db.scalar(select(func.count()).select_from(MacroObservation).where(MacroObservation.indicator_id == ind.id)) > 0
        initial = not has
        lg.mode = "initial" if initial else "incremental"
        if not initial and not force and ind.last_success_at and ind.source_last_updated and ind.source_last_updated <= ind.last_success_at:
            lg.status, lg.message = "skipped", "sin cambios en FRED desde la última descarga"
            return lg
        start = get_settings().macro_history_start
        mode = ind.vintage_mode
        if mode == "full":
            rt0 = F.ALL_START if initial or ind.last_success_at is None else ind.last_success_at.date().isoformat()
            raw = client.observations(ind.source_series_id, observation_start=start, realtime_start=rt0, realtime_end=F.ALL_END)
        else:
            obs_start = start
            if mode == "none" and not initial:
                last = db.scalar(select(func.max(MacroObservation.observation_date)).where(MacroObservation.indicator_id == ind.id))
                obs_start = max(date.fromisoformat(start), (last or date.fromisoformat(start)) - NONE_LOOKBACK).isoformat()
            raw = client.observations(ind.source_series_id, observation_start=obs_start)
        rows, bad = F.parse_obs(raw)
        if mode != "full":  # el valor vigente se guarda abierto, desde hoy
            for r in rows:
                r["realtime_start"], r["realtime_end"] = r["realtime_start"], OPEN
        lg.rows_received, lg.rows_failed = len(raw), len(bad)
        if bad:
            lg.message = f"{len(bad)} filas ilegibles de FRED, p. ej. {str(bad[:3])[:300]}"
        plan = merge(_existing(db, ind.id) if not initial else {}, rows, initial=initial)
        _write(db, ind.id, plan, now)
        lg.rows_new, lg.rows_revised, lg.rows_closed = plan["new"], plan["revised"], len(plan["closes"])
        lg.rows_conflict = plan["conflict"] + plan.get("skipped_dup", 0)
        if plan.get("skipped_dup"):
            lg.message = ((lg.message or "") + f" {plan['skipped_dup']} filas ya existían (no se duplicaron)").strip()
        if rows:
            lg.obs_start, lg.obs_end = min(r["observation_date"] for r in rows), max(r["observation_date"] for r in rows)
        if plan["conflict"]:
            lg.message = ((lg.message or "") + f" {plan['conflict']} fechas con conflicto de vigencia (no se tocaron)").strip()
        ind.last_success_at, ind.last_error = now, None
        return lg
    except Exception as e:  # noqa: BLE001 -- se registra y se sigue con la siguiente serie
        db.rollback()
        ind = db.get(MacroIndicator, ind.id)
        ind.last_attempt_at, ind.last_error = now, f"{type(e).__name__}: {F._mask(str(e))[:500]}"
        lg.status, lg.message = "error", ind.last_error
        return lg
    finally:
        lg.api_calls = client.calls - calls0
        lg.finished_at = _now()
        db.add(lg)
        db.commit()


# ---- lote ----------------------------------------------------------------------------------------------------------
def run(db: Session, *, codes: list[str] | None = None, category: str | None = None, force: bool = False, job_id=None,
        client: F.FredClient | None = None, log: Callable[[str], None] = print,
        progress: Callable[[int, int], None] = lambda a, b: None, cancelled: Callable[[], bool] = lambda: False) -> dict:
    client = client or F.FredClient()
    entries = [e for e in CATALOG if (not codes or e.code in codes) and (not category or e.category == category)]
    unknown = sorted(set(codes or []) - {e.code for e in CATALOG})
    if unknown:
        log(f"códigos que no están en el catálogo (se ignoran): {', '.join(unknown)}")
    ensure_sources(db)
    inds = [ensure_indicator(db, e) for e in entries]
    if not codes and not category:
        n = deactivate_missing(db)
        if n:
            log(f"{n} indicadores ya no están en el catálogo: quedan inactivos (sus datos se conservan)")
    db.commit()
    tot = {"ok": 0, "skipped": 0, "error": 0, "new": 0, "revised": 0, "failed": 0, "conflict": 0, "calls": 0}
    ids = [i.id for i in inds]
    for k, ind_id in enumerate(ids, 1):
        if cancelled():
            log("cancelado")
            break
        ind = db.get(MacroIndicator, ind_id)
        lg = update_indicator(db, client, ind, job_id=job_id, force=force)
        tot[lg.status] += 1
        tot["new"] += lg.rows_new
        tot["revised"] += lg.rows_revised
        tot["failed"] += lg.rows_failed
        tot["conflict"] += lg.rows_conflict
        tot["calls"] += lg.api_calls
        if lg.status != "skipped" or (lg.message and "eodhd" not in lg.message and "calculada" not in lg.message):
            log(f"{ind.code} ({ind.source_series_id}): {lg.status} · nuevas {lg.rows_new} · revisadas {lg.rows_revised}"
                + (f" · {lg.message}" if lg.message else ""))
        progress(k, len(ids))
    log(f"fin: {tot['ok']} ok, {tot['skipped']} sin cambios, {tot['error']} con error · fechas nuevas {tot['new']}, "
        f"revisadas {tot['revised']}, filas fallidas {tot['failed']}, conflictos {tot['conflict']} · {tot['calls']} llamadas a FRED")
    return tot


# ---- datos faltantes ---------------------------------------------------------------------------------------------------
# Atraso máximo esperado (días) entre la fecha de la última observación y hoy, según la frecuencia de la serie.
# La fecha de una observación es el inicio de su período (un mes, un trimestre), y su publicación llega semanas después:
# el límite suma el largo del período y el rezago normal de publicación.
STALE_DAYS = {"D": 10, "W": 21, "BW": 40, "M": 100, "Q": 230, "SA": 400, "A": 500}
STALE_OVERRIDE = {"FOREIGN_HOLDINGS": 300}  # Treasury Bulletin: rezago de ~3 meses


def health(db: Session, today: date | None = None) -> list[dict]:
    """Series atrasadas, con error o sin datos: lo que hay que mirar primero. Las de EODHD se leen de eodhd.eod_price."""
    today = today or date.today()
    out = []
    for ind in db.scalars(select(MacroIndicator).where(MacroIndicator.active.is_(True)).order_by(MacroIndicator.category, MacroIndicator.code)):
        if ind.source == "calc":
            continue
        if ind.source == "eodhd":
            ex, _, code = ind.source_series_id.partition(":")
            last = db.execute(text("SELECT max(date) FROM eodhd.eod_price WHERE exchange_code = :e AND code = :c"), {"e": ex, "c": code}).scalar()
            freq = "D"
        else:
            last = db.scalar(select(func.max(MacroObservation.observation_date)).where(
                MacroObservation.indicator_id == ind.id, MacroObservation.value.is_not(None)))
            freq = ind.frequency_short or ("D" if ind.source in ("yahoo", "treasury") else None)
        limit = STALE_OVERRIDE.get(ind.code) or STALE_DAYS.get(freq or "", 100)
        age = (today - last).days if last else None
        problems = []
        if last is None:
            problems.append("sin datos")
        elif age > limit:
            problems.append(f"atrasada: último dato {last:%Y-%m-%d} ({age} días; lo esperable es hasta {limit})")
        if ind.last_error:
            problems.append(f"último intento con error: {ind.last_error[:120]}")
        if problems:
            out.append({"code": ind.code, "name": ind.name, "source": ind.source, "frequency": freq, "last_observation": last,
                        "age_days": age, "problems": problems, "note": ind.note})
    return out

