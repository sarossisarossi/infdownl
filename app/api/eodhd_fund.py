"""Pestaña EODHD → Fundamentales (solo lectura): avance de la descarga, vistas de problemas, buscador y ficha.

La descarga corre fuera del backend (scripts/eodhd_fund.py); aquí solo se lee lo que dejó en `eodhd.fund_*`."""
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.ingest import eodhd_fund as F
from app.jobs.runner import submit_job
from app.models import Job, JobStatus, JobType

router = APIRouter(prefix="/eodhd/fund", tags=["eodhd-fund"])

PROBLEMS = {
    "error": "f.status = 'error'",
    "no_data": "f.status = 'no_data'",
    "empty": "f.status = 'done' AND coalesce(f.n_periods, 0) = 0",
    "unloaded": "f.status = 'done' AND (f.loaded_at IS NULL OR f.loaded_at < f.ok_at)",
    # "grande": > 1.000 millones de USD; en Chile la capitalización viene en CLP (umbral 10^12)
    "short": ("f.status = 'done' AND (sn.highlights->>'MarketCapitalization')::float > "
              "CASE WHEN s.exchange_code = 'SN' THEN 1e12 ELSE 1e9 END AND "
              "(SELECT count(*) FROM eodhd.fund_statement t WHERE t.exchange_code = s.exchange_code "
              "AND t.code = s.code AND t.statement = 'income_statement' AND t.period_type = 'yearly' "
              "AND t.removed_at IS NULL) < 3"),
    "unbalanced": ("EXISTS (SELECT 1 FROM eodhd.fund_statement t WHERE t.exchange_code = s.exchange_code "
                   "AND t.code = s.code AND t.statement = 'balance_sheet' AND t.removed_at IS NULL "
                   "AND t.total_assets > 0 AND t.total_liab IS NOT NULL AND t.total_equity IS NOT NULL "
                   "AND abs(t.total_assets - t.total_liab - t.total_equity) / t.total_assets > 0.05)"),
    # mismo criterio que F.quarter_gaps: huecos de más de un trimestre (solo si el estado es trimestral) o fechas
    # que otro estado trae y resultados/balance no; últimos 3 años
    "gaps": ("f.status = 'done' AND (EXISTS (SELECT 1 FROM (SELECT t.statement, lead(t.period_end) OVER "
             "(PARTITION BY t.statement ORDER BY t.period_end) - t.period_end AS step FROM eodhd.fund_statement t "
             "WHERE t.exchange_code = s.exchange_code AND t.code = s.code AND t.period_type = 'quarterly' "
             "AND t.statement IN ('income_statement', 'balance_sheet') AND t.removed_at IS NULL "
             "AND t.period_end >= current_date - 1095) z GROUP BY z.statement HAVING max(z.step) > 100 AND min(z.step) <= 100) "
             "OR EXISTS (SELECT 1 FROM eodhd.fund_statement a CROSS JOIN (VALUES ('income_statement'), ('balance_sheet')) v(st) "
             "WHERE a.exchange_code = s.exchange_code AND a.code = s.code AND a.period_type = 'quarterly' "
             "AND a.removed_at IS NULL AND a.period_end >= current_date - 1095 "
             "AND a.period_end >= (SELECT min(b.period_end) FROM eodhd.fund_statement b WHERE b.exchange_code = a.exchange_code "
             "AND b.code = a.code AND b.statement = v.st AND b.period_type = 'quarterly' AND b.removed_at IS NULL "
             "AND b.period_end >= current_date - 1095) "
             "AND NOT EXISTS (SELECT 1 FROM eodhd.fund_statement b WHERE b.exchange_code = a.exchange_code "
             "AND b.code = a.code AND b.statement = v.st AND b.period_type = 'quarterly' AND b.period_end = a.period_end "
             "AND b.removed_at IS NULL)))"),
    "reused": ("g.delisted_date IS NOT NULL AND f.first_period IS NOT NULL "
               "AND g.delisted_date < f.first_period - 365 AND g.delisted_date < (f.ok_at::date - 7)"),
}
SCOPE_WHERE = {"chile": "s.exchange_code = 'SN'", "listed": "s.exchange_code = 'US' AND NOT coalesce(s.delisted, false)",
               "delisted": "s.exchange_code = 'US' AND s.delisted"}


class ScopeStatus(BaseModel):
    scope: str
    total: int
    done: int
    with_data: int
    no_data: int
    error: int
    pending: int
    calls: int
    unloaded: int
    last_fetch: datetime | None
    days: float


class FundStatusOut(BaseModel):
    scopes: list[ScopeStatus]
    quota: dict | None
    quota_error: str | None = None
    problems: dict[str, int]
    raw_dir: str


class CompanyOut(BaseModel):
    exchange_code: str
    code: str
    name: str | None
    type: str | None
    delisted: bool | None
    sector: str | None
    industry: str | None
    status: str | None
    http_code: int | None
    attempts: int | None
    n_periods: int | None
    first_period: date | None
    last_period: date | None
    fetched_at: datetime | None
    error: str | None
    market_cap: float | None
    currency: str | None


class CompaniesOut(BaseModel):
    total: int
    rows: list[CompanyOut]


def _types(include_preferred: bool) -> list[str]:
    return list(F.DEFAULT_TYPES) + ([F.PREFERRED] if include_preferred else [])


_FROM = ("FROM eodhd.symbol s LEFT JOIN eodhd.fund_download f USING (exchange_code, code) "
         "LEFT JOIN eodhd.fund_general g USING (exchange_code, code) "
         "LEFT JOIN eodhd.fund_snapshot sn USING (exchange_code, code) "
         "WHERE s.removed_at IS NULL AND s.type = ANY(:types)")


@router.get("/status", response_model=FundStatusOut)
def fund_status(include_preferred: bool = False, db: Session = Depends(get_db)):
    scopes = [ScopeStatus(**r) for r in F.status(db, include_preferred)]
    quota, qerr = None, None
    try:
        quota = F.fetch_quota()
    except Exception as e:  # sin red o token: el resto de la pantalla sirve igual
        qerr = type(e).__name__
    params = {"types": _types(include_preferred)}
    problems = {k: db.execute(text(f"SELECT count(*) {_FROM} AND {w}"), params).scalar() for k, w in PROBLEMS.items()}
    return FundStatusOut(scopes=scopes, quota=quota, quota_error=qerr, problems=problems, raw_dir=str(F.RAW_DIR))


@router.get("/sectors")
def fund_sectors(exchange: str | None = None, db: Session = Depends(get_db)) -> list[dict]:
    q = ("SELECT coalesce(g.sector, '') AS sector, count(*) AS n FROM eodhd.fund_general g "
         + ("WHERE g.exchange_code = :ex " if exchange else "") + "GROUP BY 1 ORDER BY 2 DESC")
    return [{"sector": r[0], "n": r[1]} for r in db.execute(text(q), {"ex": exchange})]


@router.get("/companies", response_model=CompaniesOut)
def fund_companies(
    scope: str | None = None,  # chile | listed | delisted
    exchange: str | None = None,
    delisted: bool | None = None,
    q: str | None = None,
    sector: str | None = None,
    status: str | None = None,  # done | no_data | error | pending | with_data
    problem: str | None = None,
    include_preferred: bool = False,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    where, params = [], {"types": _types(include_preferred), "limit": limit, "offset": offset}
    if scope:
        if scope not in SCOPE_WHERE:
            raise HTTPException(400, "scope: chile, listed o delisted")
        where.append(SCOPE_WHERE[scope])
    if exchange:
        where.append("s.exchange_code = :ex")
        params["ex"] = exchange
    if delisted is not None:
        where.append("coalesce(s.delisted, false) = :del")
        params["del"] = delisted
    if q:
        where.append("(s.code ILIKE :q OR s.name ILIKE :q)")
        params["q"] = f"%{q.strip()}%"
    if sector is not None and sector != "":
        where.append("g.sector = :sector" if sector != "(sin sector)" else "coalesce(g.sector, '') = ''")
        params["sector"] = sector
    if status:
        if status == "pending":
            where.append("(f.status IS NULL OR f.status = 'pending')")
        elif status == "with_data":
            where.append("f.status = 'done' AND coalesce(f.n_periods, 0) > 0")
        elif status in ("done", "no_data", "error"):
            where.append("f.status = :status")
            params["status"] = status
        else:
            raise HTTPException(400, "status: done, no_data, error, pending o with_data")
    if problem:
        if problem not in PROBLEMS:
            raise HTTPException(400, f"problem: {', '.join(PROBLEMS)}")
        where.append(PROBLEMS[problem])
    cond = "".join(f" AND {w}" for w in where)
    total = db.execute(text(f"SELECT count(*) {_FROM}{cond}"), params).scalar()
    rows = db.execute(text(
        "SELECT s.exchange_code, s.code, coalesce(g.name, s.name), s.type, s.delisted, g.sector, g.industry, "
        "f.status, f.http_code, f.attempts, f.n_periods, f.first_period, f.last_period, f.fetched_at, f.error, "
        "(sn.highlights->>'MarketCapitalization')::float, coalesce(g.currency, s.currency) "
        f"{_FROM}{cond} ORDER BY s.exchange_code DESC, (sn.highlights->>'MarketCapitalization')::float DESC NULLS LAST, "
        "s.code LIMIT :limit OFFSET :offset"), params).all()  # US antes que SN: capitalizaciones en distinta moneda
    keys = list(CompanyOut.model_fields)
    return CompaniesOut(total=total, rows=[CompanyOut(**dict(zip(keys, r))) for r in rows])


def _row(r) -> dict[str, Any]:
    return dict(r._mapping) if r is not None else None


STMT_EODHD = {"income_statement": "Income_Statement", "balance_sheet": "Balance_Sheet"}


@router.get("/gaps")
def fund_gaps(exchange: str | None = None, include_preferred: bool = False, db: Session = Depends(get_db)) -> dict:
    """Trimestres faltantes por empresa (botón "trimestres faltantes"), con el texto para reportarlos a EODHD."""
    params: dict = {"types": _types(include_preferred)}
    cond = f" AND {PROBLEMS['gaps']}"
    if exchange:
        cond += " AND s.exchange_code = :ex"
        params["ex"] = exchange
    found = db.execute(text(f"SELECT s.exchange_code, s.code, coalesce(g.name, s.name) {_FROM}{cond} "
                            "ORDER BY s.exchange_code DESC, s.code"), params).all()
    gaps = F.quarter_gaps(db, [(r[0], r[1]) for r in found])
    rows, lines = [], []
    for ex, code, name in found:
        miss = gaps.get((ex, code))
        if not miss:
            continue
        rows.append({"exchange_code": ex, "code": code, "name": name,
                     "missing": {st: [d.isoformat() for d in ds] for st, ds in miss.items()}})
        lines.append(f"{code}.{ex} ({name}): " + "; ".join(
            f"{STMT_EODHD[st]} quarterly {', '.join(d.isoformat() for d in ds)}" for st, ds in miss.items()))
    return {"rows": rows, "text": "\n".join(lines)}


@router.get("/company/{exchange}/{code}")
def fund_company(exchange: str, code: str, db: Session = Depends(get_db)) -> dict:
    p = {"ex": exchange, "c": code}
    sym = db.execute(text("SELECT exchange_code, code, name, type, delisted, isin, currency FROM eodhd.symbol "
                          "WHERE exchange_code = :ex AND code = :c"), p).first()
    dl = db.execute(text("SELECT * FROM eodhd.fund_download WHERE exchange_code = :ex AND code = :c"), p).first()
    if sym is None and dl is None:
        raise HTTPException(404, "empresa no encontrada")
    gen = db.execute(text("SELECT * FROM eodhd.fund_general WHERE exchange_code = :ex AND code = :c"), p).first()
    snap = db.execute(text("SELECT * FROM eodhd.fund_snapshot WHERE exchange_code = :ex AND code = :c"), p).first()
    shares = db.execute(text("SELECT period_type, period_end, label, shares, removed_at FROM eodhd.fund_shares "
                             "WHERE exchange_code = :ex AND code = :c ORDER BY period_type, period_end DESC"), p).all()
    earn = db.execute(text("SELECT kind, period_end, report_date, before_after_market, currency, eps_actual, "
                           "eps_estimate, eps_difference, surprise_percent, removed_at FROM eodhd.fund_earnings "
                           "WHERE exchange_code = :ex AND code = :c ORDER BY kind, period_end DESC"), p).all()
    counts = db.execute(text("SELECT statement, period_type, count(*), min(period_end), max(period_end) "
                             "FROM eodhd.fund_statement WHERE exchange_code = :ex AND code = :c "
                             "AND removed_at IS NULL GROUP BY 1, 2 ORDER BY 1, 2"), p).all()
    return {
        "symbol": _row(sym), "download": _row(dl), "general": _row(gen), "snapshot": _row(snap),
        "shares": [_row(r) for r in shares], "earnings": [_row(r) for r in earn],
        "statements": [{"statement": r[0], "period_type": r[1], "n": r[2], "first": r[3], "last": r[4]}
                       for r in counts],
    }


@router.get("/company/{exchange}/{code}/statements")
def fund_statements(exchange: str, code: str, statement: str = "income_statement", period_type: str = "yearly",
                    include_removed: bool = False, db: Session = Depends(get_db)) -> dict:
    if statement not in F.KEY_FIELDS:
        raise HTTPException(400, "statement: income_statement, balance_sheet o cash_flow")
    if period_type not in F.PERIOD_TYPES:
        raise HTTPException(400, "period_type: yearly o quarterly")
    cols = list(F.KEY_FIELDS[statement])
    rows = db.execute(text(
        f"SELECT period_end, filing_date, currency, {', '.join(cols)}, data, removed_at FROM eodhd.fund_statement "
        "WHERE exchange_code = :ex AND code = :c AND statement = :st AND period_type = :pt"
        + ("" if include_removed else " AND removed_at IS NULL") + " ORDER BY period_end DESC"),
        {"ex": exchange, "c": code, "st": statement, "pt": period_type}).all()
    return {"key_columns": cols, "rows": [_row(r) for r in rows]}


# ------------------------------------------------------------------------------- descarga desde la pestaña

class FundCountsOut(BaseModel):
    active: int
    delisted: int
    downloaded: int  # status done
    with_data: int  # done con al menos un estado financiero
    no_data: int
    errors: int
    active_pending: int
    delisted_pending: int


@router.get("/counts", response_model=FundCountsOut)
def fund_counts(exchange: str, include_preferred: bool = False, db: Session = Depends(get_db)):
    r = db.execute(text(
        "SELECT count(*) FILTER (WHERE NOT coalesce(s.delisted, false)), count(*) FILTER (WHERE s.delisted), "
        "count(*) FILTER (WHERE f.status = 'done'), "
        "count(*) FILTER (WHERE f.status = 'done' AND coalesce(f.n_periods, 0) > 0), "
        "count(*) FILTER (WHERE f.status = 'no_data'), count(*) FILTER (WHERE f.status = 'error') "
        "FROM eodhd.symbol s LEFT JOIN eodhd.fund_download f USING (exchange_code, code) "
        "WHERE s.exchange_code = :ex AND s.removed_at IS NULL AND s.type = ANY(:types)"),
        {"ex": exchange, "types": _types(include_preferred)}).one()
    return FundCountsOut(
        active=r[0], delisted=r[1], downloaded=r[2], with_data=r[3], no_data=r[4], errors=r[5],
        active_pending=len(F.pending(db, F.universe_exchange(db, exchange, "active", include_preferred))),
        delisted_pending=len(F.pending(db, F.universe_exchange(db, exchange, "delisted", include_preferred))))


@router.get("/symbols")
def fund_symbols(exchange: str, q: str | None = None, status: str | None = None, include_preferred: bool = False,
                 limit: int = Query(2000, ge=1, le=5000), db: Session = Depends(get_db)) -> dict:
    """Empresas de la bolsa para elegir (solo los tipos del universo), con su estado de descarga."""
    where, params = ["s.exchange_code = :ex", "s.removed_at IS NULL", "s.type = ANY(:types)"], {
        "ex": exchange, "types": _types(include_preferred), "limit": limit}
    if q:
        where.append("(s.code ILIKE :q OR s.name ILIKE :q OR s.isin ILIKE :q)")
        params["q"] = f"%{q.strip()}%"
    if status == "active":
        where.append("NOT coalesce(s.delisted, false)")
    elif status == "delisted":
        where.append("s.delisted")
    cond = " AND ".join(where)
    total = db.execute(text(f"SELECT count(*) FROM eodhd.symbol s WHERE {cond}"), params).scalar()
    rows = db.execute(text(
        f"SELECT s.code, s.name, s.delisted, f.status FROM eodhd.symbol s LEFT JOIN eodhd.fund_download f "
        f"USING (exchange_code, code) WHERE {cond} ORDER BY s.code LIMIT :limit"), params).all()
    return {"total": total, "rows": [{"code": r[0], "name": r[1], "delisted": r[2], "status": r[3]} for r in rows]}


class FundDownloadIn(BaseModel):
    exchange_code: str
    codes: list[str] | None = None  # elegidas; si no, `scope`
    scope: str | None = None  # active | delisted | all
    skip_downloaded: bool = True
    include_preferred: bool = False
    limit: int | None = Field(None, ge=1)  # solo con `scope`: las N primeras pendientes (vigentes: más transadas)


def _running(db: Session):
    return db.query(Job).filter(Job.type == JobType.eodhd_fund,
                                Job.status.in_([JobStatus.pending, JobStatus.running])).first()


@router.post("/download")
def fund_download(body: FundDownloadIn, db: Session = Depends(get_db)):
    run = _running(db)
    if run:
        raise HTTPException(409, f"ya hay una descarga de fundamentales en curso (job {run.id})")
    params: dict = {"exchange_code": body.exchange_code, "skip_downloaded": body.skip_downloaded,
                    "include_preferred": body.include_preferred}
    if body.codes:
        codes = list(dict.fromkeys(c.strip() for c in body.codes if c and c.strip()))
        known = {r[0] for r in db.execute(text("SELECT code FROM eodhd.symbol WHERE exchange_code = :ex "
                                               "AND code = ANY(:c)"), {"ex": body.exchange_code, "c": codes})}
        unknown = [c for c in codes if c not in known]
        if unknown:
            raise HTTPException(400, f"no están en {body.exchange_code}: {', '.join(unknown[:10])}")
        n = len(F.pending(db, [(body.exchange_code, c) for c in codes], force=not body.skip_downloaded))
        params["codes"] = codes
    else:
        if body.scope not in ("active", "delisted", "all"):
            raise HTTPException(400, "elija empresas o un alcance (active, delisted, all)")
        n = len(F.pending(db, F.universe_exchange(db, body.exchange_code, body.scope, body.include_preferred)))
        params["scope"] = body.scope
        if body.limit:
            n = min(n, body.limit)
            params["limit"] = body.limit
    if n == 0:
        raise HTTPException(400, "no hay empresas por descargar (ya están todas descargadas)")
    return {"job_id": str(submit_job(JobType.eodhd_fund, params)), "n_companies": n, "calls": n * F.COST}


MARKETS = ("US", "SN")  # alcance del proyecto: solo USA y Chile
MAX_REPORTED_DAYS = 92


@router.get("/reported")
def fund_reported(start: date, end: date, include_preferred: bool = False, db: Session = Depends(get_db)) -> dict:
    """Empresas vigentes de US y SN que reportaron resultados entre `start` y `end` (calendario de earnings de
    EODHD: 1 llamada por cada 7 días), con su última descarga. `up_to_date`: se bajó después del día del reporte."""
    if end < start:
        raise HTTPException(400, "la fecha final es anterior a la inicial")
    if (end - start).days >= MAX_REPORTED_DAYS:
        raise HTTPException(400, f"rango máximo {MAX_REPORTED_DAYS} días")
    try:
        cal = F.earnings_calendar(start, end)
    except F.EodhdError as e:
        raise HTTPException(502, str(e))
    cal = [r for r in cal if r["exchange_code"] in MARKETS]
    by_key = {(r["exchange_code"], r["code"]): r for r in cal}
    rows = []
    if by_key:
        q = db.execute(text(
            "SELECT s.exchange_code, s.code, s.name, f.status, f.ok_at, f.last_period "
            "FROM eodhd.symbol s LEFT JOIN eodhd.fund_download f USING (exchange_code, code) "
            "WHERE s.removed_at IS NULL AND NOT coalesce(s.delisted, false) AND s.type = ANY(:types) "
            "AND (s.exchange_code, s.code) IN (SELECT * FROM unnest(CAST(:ex AS text[]), CAST(:cd AS text[])))"),
            {"types": _types(include_preferred), "ex": [k[0] for k in by_key], "cd": [k[1] for k in by_key]})
        for ex, code, name, st, ok_at, last_period in q:
            r = by_key[(ex, code)]
            rows.append({**r, "name": name, "status": st, "ok_at": ok_at, "last_period": last_period,
                         "up_to_date": bool(ok_at and r["report_date"] and ok_at.date() > r["report_date"])})
    rows.sort(key=lambda r: (r["exchange_code"] != "SN", r["report_date"] or date.min, r["code"]))
    return {"calendar_calls": F.calendar_calls(start, end), "reported": len(cal), "rows": rows}


MAX_UPDATE_DAYS = 92


def _updates(db: Session, days: int, exchange: str | None) -> dict:
    from app.store import fund_updates as U

    if days < 1 or days > MAX_UPDATE_DAYS:
        raise HTTPException(400, f"días entre 1 y {MAX_UPDATE_DAYS}")
    if exchange and exchange not in MARKETS:
        raise HTTPException(400, "bolsa: US o SN")
    try:
        return U.build(db, days, exchange or None)
    except F.EodhdError as e:
        raise HTTPException(502, str(e))


@router.get("/updates")
def fund_updates(days: int = 7, exchange: str | None = None, db: Session = Depends(get_db)) -> dict:
    """Estados nuevos: reportes de los últimos `days` días (calendario de EODHD, 1 llamada por 7 días) más las
    chilenas sin calendario, con la situación de cada ficha (¿ya trae el trimestre?)."""
    from app.store import fund_updates as U

    out = _updates(db, days, exchange)
    todo = [r for r in out["rows"] if r["situation"] in U.SELECTABLE]
    out.update({"label": U.LABEL, "to_refresh": len(todo), "calls": len(todo) * F.COST,
                "retry_days": U.RETRY_DAYS, "max_attempts": U.MAX_ATTEMPTS})
    return out


class FundUpdatesRefreshIn(BaseModel):
    days: int = 7
    exchange: str | None = None
    situations: list[str] = ["por_bajar", "falta"]


@router.post("/updates/refresh")
def fund_updates_refresh(body: FundUpdatesRefreshIn, db: Session = Depends(get_db)):
    """Vuelve a bajar las fichas que están `por_bajar` o `falta el trimestre` (10 llamadas cada una). Guarda además una
    copia con fecha de cada ficha y anota el intento para espaciar los reintentos."""
    from app.store import fund_updates as U

    run = _running(db)
    if run:
        raise HTTPException(409, f"ya hay una descarga de fundamentales en curso (job {run.id})")
    bad = [s for s in body.situations if s not in U.SELECTABLE]
    if bad:
        raise HTTPException(400, f"situaciones válidas: {', '.join(U.SELECTABLE)}")
    out = _updates(db, body.days, body.exchange)
    todo = [r for r in out["rows"] if r["situation"] in body.situations]
    if not todo:
        raise HTTPException(400, "no hay fichas por actualizar")
    params = {"exchange_code": body.exchange or "US+SN", "items": [[r["exchange_code"], r["code"]] for r in todo],
              "history": True,
              "targets": {f"{r['code']}.{r['exchange_code']}": r["target_period"].isoformat() for r in todo}}
    return {"job_id": str(submit_job(JobType.eodhd_fund, params)), "n_companies": len(todo),
            "calls": len(todo) * F.COST}


@router.get("/updates/news")
def fund_updates_news(days: int = 7, db: Session = Depends(get_db)) -> list[dict]:
    """Empresas que recibieron períodos nuevos en los últimos `days` días."""
    from app.store import fund_updates as U

    return U.news(db, max(1, min(days, 365)))


class FundRefreshIn(BaseModel):
    items: list[str]  # "CODE.EX"


@router.post("/refresh")
def fund_refresh(body: FundRefreshIn, db: Session = Depends(get_db)):
    """Vuelve a bajar empresas vigentes puntuales de US/SN (aunque ya estén descargadas)."""
    run = _running(db)
    if run:
        raise HTTPException(409, f"ya hay una descarga de fundamentales en curso (job {run.id})")
    try:
        items = list(dict.fromkeys(F.parse_tickers(",".join(body.items))))
    except F.EodhdError as e:
        raise HTTPException(400, str(e))
    bad = [f"{c}.{e}" for e, c in items if e not in MARKETS]
    if bad:
        raise HTTPException(400, f"solo US y SN: {', '.join(bad[:10])}")
    sc = F.scope_of(db, items)
    unknown = [f"{c}.{e}" for (e, c), d in sc.items() if d is None]
    if unknown:
        raise HTTPException(400, f"no están en eodhd.symbol: {', '.join(unknown[:10])}")
    delisted = [f"{c}.{e}" for (e, c), d in sc.items() if d]
    if delisted:
        raise HTTPException(400, f"deslistadas (se bajan una sola vez): {', '.join(delisted[:10])}")
    if not items:
        raise HTTPException(400, "no hay empresas para refrescar")
    exs = "+".join(sorted({e for e, _ in items}))
    params = {"exchange_code": exs, "items": [[e, c] for e, c in items]}
    return {"job_id": str(submit_job(JobType.eodhd_fund, params)), "n_companies": len(items),
            "calls": len(items) * F.COST}


@router.post("/jobs/{job_id}/cancel")
def fund_cancel(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None or job.type != JobType.eodhd_fund:
        raise HTTPException(404, "job no encontrado")
    if job.status not in (JobStatus.pending, JobStatus.running):
        raise HTTPException(400, f"el job ya terminó ({job.status.value})")
    job.status = JobStatus.cancelled
    db.commit()
    return {"ok": True}


@router.get("/current-job")
def fund_current_job(db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.type == JobType.eodhd_fund).order_by(Job.created_at.desc()).first()
    return {"job_id": str(job.id) if job else None}
