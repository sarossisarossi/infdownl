"""Descarga bulk de EODHD: `/api/eod-bulk-last-day/{EXCHANGE}?date=YYYY-MM-DD` trae en una consulta todos los
tickers de una bolsa para un día. Tres tipos:

- 'eod' (precios) → se suman a `eodhd.eod_price` (misma tabla que la descarga por ticker; upsert).
- 'dividends'      → se suman a `eodhd.dividend`. Si el dividendo ya estaba (bajado por ticker), se conserva su
  `value` (ajustado por splits posteriores) salvo que fuera el relleno 99999.99999; el resto de los campos se
  completa con lo que traiga el bulk. No marca eliminados: un día no dice nada de los demás días.
- 'splits'         → `eodhd.split`.

Cada consulta cobra 100 llamadas de la cuota diaria de EODHD (medido 2026-12-01), haya datos o no (un sábado
devuelve [] y cobra igual): por eso solo se piden los días con sesión según el calendario de la bolsa
(`exchange_calendars`: US = NYSE, SN = Bolsa de Santiago). El estado de cada consulta va a
`eodhd.bulk_download`. El token nunca aparece en logs ni errores.
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Callable, Iterable
from urllib.parse import quote

import requests
from psycopg2.extras import execute_values
from sqlalchemy.orm import Session

from app.ingest.eodhd import BASE, EodhdError, _token, limiter
from app.ingest.eodhd_eod import _COLS, _UPSERT, CHUNK, PLACEHOLDER, FatalEodhdError, _date, _num, get_json_list
from app.models import EodhdBulkDownload

BULK_COST = 100  # llamadas que cobra EODHD por cada consulta bulk
KINDS = ("eod", "dividends", "splits")
KIND_LABEL = {"eod": "precios", "dividends": "dividendos", "splits": "splits"}
# bolsa EODHD → calendario de exchange_calendars. Las demás: lunes a viernes (sin feriados).
CALENDARS = {"US": ("XNYS", "NYSE"), "SN": ("XSGO", "Bolsa de Santiago")}


@lru_cache(maxsize=8)
def _calendar(name: str):
    import exchange_calendars as xc

    return xc.get_calendar(name, start="1990-01-01")


def trading_days(exchange_code: str, start: date, end: date, use_calendar: bool = True) -> tuple[list[date], str]:
    """Días a pedir entre start y end (inclusive) y la descripción del calendario usado."""
    if end < start:
        raise EodhdError("la fecha final es anterior a la inicial")
    if (end - start).days > 366 * 40:
        raise EodhdError("rango máximo: 40 años")
    weekdays = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    weekdays = [d for d in weekdays if d.weekday() < 5]
    cal = CALENDARS.get(exchange_code) if use_calendar else None
    if cal is None:
        return weekdays, "lunes a viernes (sin feriados)" if use_calendar else "lunes a viernes (calendario desactivado)"
    c = _calendar(cal[0])
    first, last = c.first_session.date(), c.last_session.date()
    sessions = {s.date() for s in c.sessions_in_range(max(start, first), min(end, last))} if start <= last and end >= first else set()
    # fuera del rango que cubre el calendario: lunes a viernes
    days = [d for d in weekdays if d in sessions or d < first or d > last]
    return days, f"{cal[1]} ({cal[0]}): sin fines de semana ni feriados"


def fetch_bulk(session: requests.Session, token: str, exchange_code: str, day: date, kind: str,
               retries: int = 3) -> list[dict]:
    params = {"fmt": "json", "date": day.isoformat()}
    if kind != "eod":
        params["type"] = kind
    url = f"{BASE}/eod-bulk-last-day/{quote(exchange_code, safe='')}"
    return get_json_list(session, token, url, params, retries=retries, weight=BULK_COST, timeout=300)


def _n(x: int) -> str:
    return f"{x:,}".replace(",", ".")


def _exec(db: Session, sql: str, rows: list[tuple]) -> int:
    """execute_values con RETURNING (xmax = 0): devuelve cuántas filas eran nuevas."""
    if not rows:
        return 0
    cur = db.connection().connection.cursor()
    try:
        res = execute_values(cur, sql + " RETURNING (xmax = 0)", rows, page_size=CHUNK, fetch=True)
    finally:
        cur.close()
    return sum(1 for (new,) in res if new)


def save_bulk_eod(db: Session, exchange_code: str, data: list[dict], now: datetime) -> dict:
    rows = {}
    for rec in data:
        d, code = _date(rec.get("date")), rec.get("code")
        if d is None or not code:
            continue
        rows[(str(code), d)] = (exchange_code, str(code), d, _num(rec.get("open")), _num(rec.get("high")),
                                _num(rec.get("low")), _num(rec.get("close")), _num(rec.get("adjusted_close")),
                                _num(rec.get("volume")), now)
    vals = [rows[k] for k in sorted(rows)]
    return {"n_rows": len(vals), "n_new": _exec(db, _UPSERT, vals)}


_DIV_BULK = (
    "INSERT INTO eodhd.dividend (exchange_code, code, date, seq, value, unadjusted_value, currency, "
    "declaration_date, record_date, payment_date, period, first_seen_at, last_seen_at, removed_at) VALUES %s "
    "ON CONFLICT (exchange_code, code, date, seq) DO UPDATE SET "
    f"value = CASE WHEN dividend.value IS NULL OR abs(dividend.value - {PLACEHOLDER}) < 1e-6 "
    "THEN EXCLUDED.value ELSE dividend.value END, "
    "unadjusted_value = COALESCE(EXCLUDED.unadjusted_value, dividend.unadjusted_value), "
    "currency = COALESCE(EXCLUDED.currency, dividend.currency), "
    "declaration_date = COALESCE(EXCLUDED.declaration_date, dividend.declaration_date), "
    "record_date = COALESCE(EXCLUDED.record_date, dividend.record_date), "
    "payment_date = COALESCE(EXCLUDED.payment_date, dividend.payment_date), "
    "period = COALESCE(EXCLUDED.period, dividend.period), "
    "last_seen_at = EXCLUDED.last_seen_at, removed_at = NULL"
)


def save_bulk_dividends(db: Session, exchange_code: str, data: list[dict], now: datetime) -> dict:
    rows, seqs = [], {}
    for rec in data:
        d, code = _date(rec.get("date")), rec.get("code")
        if d is None or not code:
            continue
        k = (str(code), d)
        seq = seqs[k] = seqs.get(k, -1) + 1
        p = rec.get("period")
        rows.append((exchange_code, str(code), d, seq, _num(rec.get("dividend")), _num(rec.get("unadjustedValue")),
                     (str(rec["currency"])[:16] if rec.get("currency") else None),
                     _date(rec.get("declarationDate")), _date(rec.get("recordDate")), _date(rec.get("paymentDate")),
                     (str(p)[:32] if p else None), now, now, None))
    rows.sort(key=lambda r: (r[1], r[2], r[3]))
    return {"n_rows": len(rows), "n_new": _exec(db, _DIV_BULK, rows)}


_SPLIT = (
    "INSERT INTO eodhd.split (exchange_code, code, date, split, ratio_new, ratio_old, first_seen_at, last_seen_at, "
    "removed_at) VALUES %s ON CONFLICT (exchange_code, code, date) DO UPDATE SET split = EXCLUDED.split, "
    "ratio_new = EXCLUDED.ratio_new, ratio_old = EXCLUDED.ratio_old, last_seen_at = EXCLUDED.last_seen_at, "
    "removed_at = NULL"
)


def parse_split(s) -> tuple[float | None, float | None]:
    """'2.000000/1.000000' → (2.0, 1.0): 2 nuevas por 1 antigua."""
    try:
        a, b = str(s).split("/")
        return float(a), float(b)
    except (ValueError, TypeError):
        return None, None


def save_bulk_splits(db: Session, exchange_code: str, data: list[dict], now: datetime) -> dict:
    rows = {}
    for rec in data:
        d, code = _date(rec.get("date")), rec.get("code")
        if d is None or not code:
            continue
        new, old = parse_split(rec.get("split"))
        rows[(str(code), d)] = (exchange_code, str(code), d, (str(rec.get("split"))[:64] if rec.get("split") else None),
                                new, old, now, now, None)
    vals = [rows[k] for k in sorted(rows)]
    return {"n_rows": len(vals), "n_new": _exec(db, _SPLIT, vals)}


SAVERS = {"eod": save_bulk_eod, "dividends": save_bulk_dividends, "splits": save_bulk_splits}


def plan(db: Session, exchange_code: str, start: date, end: date, kinds: Iterable[str], skip_downloaded: bool,
         use_calendar: bool = True) -> dict:
    """Qué consultas haría una descarga: lista de (día, tipo), cuántas se saltan y el costo en llamadas."""
    kinds = [k for k in KINDS if k in set(kinds)]
    if not kinds:
        raise EodhdError("elija al menos un tipo: precios, dividendos o splits")
    days, cal = trading_days(exchange_code, start, end, use_calendar)
    todo = [(d, k) for d in days for k in kinds]
    skipped = 0
    if skip_downloaded and todo:
        done = {(d, k) for d, k in db.query(EodhdBulkDownload.date, EodhdBulkDownload.kind).filter(
            EodhdBulkDownload.exchange_code == exchange_code, EodhdBulkDownload.ok_at.isnot(None),
            EodhdBulkDownload.date >= start, EodhdBulkDownload.date <= end)}
        before = len(todo)
        todo = [t for t in todo if t not in done]
        skipped = before - len(todo)
    return {"calendar": cal, "n_days": len(days), "first_day": days[0] if days else None,
            "last_day": days[-1] if days else None, "kinds": kinds, "todo": todo, "n_requests": len(todo),
            "n_skipped": skipped, "n_calls": len(todo) * BULK_COST,
            "minutes": round(len(todo) / max(1, limiter().max_calls // BULK_COST), 1)}


def _record(db: Session, exchange_code: str, kind: str, day: date, now: datetime, job_id: str | None,
            res: dict | None = None, error: str | None = None) -> None:
    st = db.get(EodhdBulkDownload, (exchange_code, kind, day))
    if st is None:
        st = EodhdBulkDownload(exchange_code=exchange_code, kind=kind, date=day, n_rows=0, n_new=0)
        db.add(st)
    st.fetched_at, st.job_id, st.error = now, job_id, error
    if res is not None:
        st.ok_at, st.n_rows, st.n_new = now, res["n_rows"], res["n_new"]


def download_bulk(db_factory: Callable[[], Session], exchange_code: str, todo: list[tuple[date, str]],
                  log: Callable[[str], None] = print, progress: Callable[[int, int], None] | None = None,
                  cancelled: Callable[[], bool] = lambda: False, job_id: str | None = None) -> dict:
    """Hace las consultas de `todo` (día, tipo) en orden, una a la vez (el límite por minuto deja ~9 por
    minuto). Un error en una consulta se registra y se sigue; token inválido o cuota agotada detienen todo."""
    token = _token()
    total, ok, err, rows, new = len(todo), 0, 0, 0, 0
    t0 = time.monotonic()
    fatal = None
    with requests.Session() as session:
        for i, (day, kind) in enumerate(todo, 1):
            if cancelled():
                log(f"cancelado por el usuario después de {i - 1} de {total}")
                break
            now = datetime.now(timezone.utc)
            db = db_factory()
            try:
                try:
                    data = fetch_bulk(session, token, exchange_code, day, kind)
                    res = SAVERS[kind](db, exchange_code, data, now)
                    _record(db, exchange_code, kind, day, now, job_id, res=res)
                    db.commit()
                    ok, rows, new = ok + 1, rows + res["n_rows"], new + res["n_new"]
                    log(f"{day} {KIND_LABEL[kind]}: {_n(res['n_rows'])} filas ({_n(res['n_new'])} nuevas)")
                except EodhdError as e:
                    db.rollback()
                    _record(db, exchange_code, kind, day, now, job_id, error=str(e))
                    db.commit()
                    err += 1
                    log(f"{day} {KIND_LABEL[kind]}: ERROR {e}")
                    if isinstance(e, FatalEodhdError):
                        fatal = e
                        log("se detiene la descarga (token o cuota)")
                        break
            finally:
                db.close()
            if progress:
                progress(i, total)
    mins = (time.monotonic() - t0) / 60
    log(f"fin: {ok} consultas ok, {err} con error, {_n(rows)} filas ({_n(new)} nuevas) en {mins:.1f} min; "
        f"{ok + err} × {BULK_COST} = {_n((ok + err) * BULK_COST)} llamadas de la cuota")
    if fatal is not None:
        raise fatal
    return {"exchange_code": exchange_code, "total": total, "ok": ok, "errores": err, "filas": rows, "nuevas": new,
            "minutos": round(mins, 2)}


def user_quota() -> dict:
    """Uso de la cuota diaria (`/api/user`; esta consulta no cobra llamadas, medido)."""
    token = _token()
    try:
        r = requests.get(f"{BASE}/user", params={"api_token": token, "fmt": "json"}, timeout=30)
    except requests.RequestException as e:
        raise EodhdError(f"error de red ({type(e).__name__})") from None
    if r.status_code != 200:
        raise EodhdError(f"HTTP {r.status_code}: {r.text[:200].replace(token, '***')}")
    return quota_from_user(r.json())


def quota_from_user(d: dict, now: datetime | None = None) -> dict:
    """La cuota se renueva a medianoche GMT, pero EODHD sigue mostrando el contador del día anterior hasta el
    primer pedido. Si la fecha del contador es anterior al día GMT actual, se informa la cuota renovada."""
    now = now or datetime.now(timezone.utc)
    today = now.date()
    used, limit, extra = d.get("apiRequests") or 0, d.get("dailyRateLimit") or 0, d.get("extraLimit") or 0
    raw_date = d.get("apiRequestsDate")
    try:
        counter_day = date.fromisoformat(raw_date) if raw_date else None
    except ValueError:
        counter_day = None
    renewed = counter_day is not None and counter_day < today
    if renewed:
        used = 0
    next_reset = datetime.combine(today + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    return {"used": used, "daily_limit": limit, "extra_limit": extra, "remaining": max(0, limit + extra - used),
            "date": today.isoformat() if renewed else raw_date, "renewed": renewed,
            "counter_date": raw_date, "next_reset": next_reset.isoformat()}
