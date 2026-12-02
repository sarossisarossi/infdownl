"""Descargas por ticker de EODHD, historia completa (sin from/to). Dos tipos (`kind`):

- 'eod': precios diarios `/api/eod/{code}.{exchange}` → `eodhd.eod_price` (upsert, nada se borra);
  estado por ticker en `eodhd.eod_download`. Job `eodhd_eod`.
- 'div': dividendos `/api/div/{code}.{exchange}` → `eodhd.dividend` (upsert; lo que deja de venir se marca
  `removed_at`, no se borra); estado en `eodhd.div_download`. Job `eodhd_div`.

Los usan las pestañas EODHD › Descarga precios / Descarga dividendos y `scripts/eodhd_eod.py`. Cada ticker
es una llamada. El token nunca aparece en logs ni errores.
"""
from __future__ import annotations

import queue
import threading
import time
from datetime import date, datetime, timezone
from typing import Callable, Iterable
from urllib.parse import quote

import requests
from psycopg2.extras import execute_values
from sqlalchemy.orm import Session

from app.config import get_settings
from app.ingest.eodhd import BASE, EodhdError, _token, limiter
from app.models import EodhdDivDownload, EodhdEodDownload, EodhdSymbol

CHUNK = 5000  # filas por INSERT
_COLS = ("exchange_code", "code", "date", "open", "high", "low", "close", "adjusted_close", "volume", "fetched_at")
_UPSERT = (
    f"INSERT INTO eodhd.eod_price ({', '.join(_COLS)}) VALUES %s "
    "ON CONFLICT (exchange_code, code, date) DO UPDATE SET "
    + ", ".join(f"{c} = EXCLUDED.{c}" for c in _COLS[3:])
)


class FatalEodhdError(EodhdError):
    """Error que afecta a toda la descarga (token inválido, cuota agotada): se detiene el lote."""


def _fetch_list(session: requests.Session, token: str, path: str, params: dict, exchange_code: str, code: str,
                retries: int = 3) -> list[dict]:
    url = f"{BASE}/{path}/{quote(code, safe='')}.{quote(exchange_code, safe='')}"
    return get_json_list(session, token, url, params, retries)


def get_json_list(session: requests.Session, token: str, url: str, params: dict, retries: int = 3,
                  weight: int = 1, timeout: float = 120) -> list[dict]:
    """GET a EODHD que debe devolver una lista. `weight` = llamadas que cobra EODHD (bulk: 100)."""
    for attempt in range(retries + 1):
        limiter().acquire(weight)  # máx. eodhd_max_requests_per_minute en todo el proceso
        try:
            r = session.get(url, params={"api_token": token, **params}, timeout=timeout)
        except requests.RequestException as e:
            if attempt < retries:
                time.sleep(5 * (attempt + 1))
                continue
            raise EodhdError(f"error de red ({type(e).__name__})") from None
        if r.status_code == 429 and attempt < retries:  # límite por minuto excedido: todos esperan la ventana
            limiter().penalize()
            continue
        if r.status_code in (401, 402, 403):
            hint = (" — token rechazado; si lo cambiaste en .env, reinicia el backend (lee .env solo al arrancar)"
                    if r.status_code == 401 else " — cuota o plan de EODHD" if r.status_code == 402 else "")
            raise FatalEodhdError(f"EODHD HTTP {r.status_code}: {r.text[:200].replace(token, '***')}{hint}")
        if r.status_code != 200:
            raise EodhdError(f"HTTP {r.status_code}: {r.text[:200].replace(token, '***')}")
        try:
            data = r.json()
        except ValueError:
            raise EodhdError("respuesta no es JSON") from None
        if not isinstance(data, list):
            raise EodhdError(f"formato inesperado: {str(data)[:200].replace(token, '***')}")
        return data
    raise EodhdError("sin respuesta tras reintentos")


def fetch_eod(session: requests.Session, token: str, exchange_code: str, code: str, retries: int = 3) -> list[dict]:
    return _fetch_list(session, token, "eod", {"period": "d", "fmt": "json"}, exchange_code, code, retries)


def fetch_div(session: requests.Session, token: str, exchange_code: str, code: str, retries: int = 3) -> list[dict]:
    return _fetch_list(session, token, "div", {"fmt": "json"}, exchange_code, code, retries)


def _num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def save_eod(db: Session, exchange_code: str, code: str, data: list[dict], now: datetime) -> dict:
    rows = {}
    for rec in data:
        try:
            d = date.fromisoformat(str(rec.get("date"))[:10])
        except ValueError:
            continue
        rows[d] = {  # si una fecha viene repetida, queda la última
            "exchange_code": exchange_code, "code": code, "date": d,
            "open": _num(rec.get("open")), "high": _num(rec.get("high")), "low": _num(rec.get("low")),
            "close": _num(rec.get("close")), "adjusted_close": _num(rec.get("adjusted_close")),
            "volume": _num(rec.get("volume")), "fetched_at": now,
        }
    values = list(rows.values())
    if values:
        # execute_values de psycopg2: ~10 veces más rápido que un INSERT de SQLAlchemy con miles de filas.
        cur = db.connection().connection.cursor()
        try:
            execute_values(cur, _UPSERT, [tuple(v[c] for c in _COLS) for v in values], page_size=CHUNK)
        finally:
            cur.close()
    return {"n_rows": len(values), "first_date": min(rows, default=None), "last_date": max(rows, default=None)}


_DIV_COLS = ("exchange_code", "code", "date", "seq", "value", "unadjusted_value", "currency", "declaration_date",
             "record_date", "payment_date", "period", "first_seen_at", "last_seen_at", "removed_at")
_DIV_UPSERT = (
    f"INSERT INTO eodhd.dividend ({', '.join(_DIV_COLS)}) VALUES %s "
    "ON CONFLICT (exchange_code, code, date, seq) DO UPDATE SET "
    + ", ".join(f"{c} = EXCLUDED.{c}" for c in _DIV_COLS[4:] if c != "first_seen_at")
)


# EODHD pone 99999.99999 cuando no tiene el monto de un dividendo (visto en SN: ITAUCL 2016-2023, CFIWEG-1,
# IVVCL…). Se guarda tal cual llega; al leer se trata como "sin dato" (API y vista eodhd.dividend_clean).
# Valor exacto, no umbral: hay montos grandes reales (BOLSASTGO pagó 76.000.000 por acción antes de su split).
PLACEHOLDER = 99999.99999


def is_placeholder(v: float | None) -> bool:
    return v is not None and abs(v - PLACEHOLDER) < 1e-6


def _date(v) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def save_div(db: Session, exchange_code: str, code: str, data: list[dict], now: datetime) -> dict:
    """Upsert de los dividendos recibidos. Los guardados que no vinieron esta vez se marcan `removed_at`
    (solo si la respuesta trae algo: una lista vacía no marca nada); los que reaparecen se limpian."""
    rows, seqs = [], {}
    for rec in data:
        d = _date(rec.get("date"))
        if d is None:
            continue
        seq = seqs[d] = seqs.get(d, -1) + 1  # mismo día ex repetido: 0, 1, …
        p = rec.get("period")
        rows.append((exchange_code, code, d, seq, _num(rec.get("value")), _num(rec.get("unadjustedValue")),
                     (str(rec["currency"])[:16] if rec.get("currency") else None),
                     _date(rec.get("declarationDate")), _date(rec.get("recordDate")), _date(rec.get("paymentDate")),
                     (str(p)[:32] if p else None), now, now, None))
    n_removed = 0
    if rows:
        cur = db.connection().connection.cursor()
        try:
            execute_values(cur, _DIV_UPSERT, rows, page_size=CHUNK)
            cur.execute("UPDATE eodhd.dividend SET removed_at = %s WHERE exchange_code = %s AND code = %s "
                        "AND removed_at IS NULL AND last_seen_at < %s", (now, exchange_code, code, now))
            n_removed = cur.rowcount
        finally:
            cur.close()
    dates = [r[2] for r in rows]
    return {"n_rows": len(rows), "first_date": min(dates, default=None), "last_date": max(dates, default=None),
            "n_removed": n_removed}


# kind → (función de descarga [nombre en este módulo], función de guardado, tabla de estado, unidad en el log)
KINDS = {
    "eod": ("fetch_eod", save_eod, EodhdEodDownload, "días"),
    "div": ("fetch_div", save_div, EodhdDivDownload, "dividendos"),
}


def _kind(kind: str):
    if kind not in KINDS:
        raise EodhdError("kind: eod o div")
    return KINDS[kind]


def _record(db: Session, exchange_code: str, code: str, now: datetime, job_id: str | None,
            res: dict | None = None, error: str | None = None, kind: str = "eod") -> None:
    model = _kind(kind)[2]
    st = db.get(model, (exchange_code, code))
    if st is None:
        st = model(exchange_code=exchange_code, code=code, n_rows=0)
        db.add(st)
    st.fetched_at, st.job_id, st.error = now, job_id, error
    if res is not None:
        st.ok_at, st.n_rows, st.first_date, st.last_date = now, res["n_rows"], res["first_date"], res["last_date"]


def select_codes(db: Session, exchange_code: str, scope: str, skip_downloaded: bool, kind: str = "eod") -> list[str]:
    """scope: 'active' (vigentes) | 'delisted' | 'all'. Solo tickers no eliminados de la lista."""
    q = db.query(EodhdSymbol.code).filter(EodhdSymbol.exchange_code == exchange_code,
                                          EodhdSymbol.removed_at.is_(None))
    if scope == "active":
        q = q.filter(EodhdSymbol.delisted.is_(False))
    elif scope == "delisted":
        q = q.filter(EodhdSymbol.delisted.is_(True))
    elif scope != "all":
        raise EodhdError("scope: active, delisted o all")
    codes = [c for (c,) in q.order_by(EodhdSymbol.code)]
    if skip_downloaded:
        model = _kind(kind)[2]
        done = {c for (c,) in db.query(model.code).filter(
            model.exchange_code == exchange_code, model.ok_at.isnot(None))}
        codes = [c for c in codes if c not in done]
    return codes


def download_many(db_factory: Callable[[], Session], exchange_code: str, codes: Iterable[str],
                  log: Callable[[str], None] = print,
                  progress: Callable[[int, int], None] | None = None,
                  cancelled: Callable[[], bool] = lambda: False,
                  job_id: str | None = None, workers: int | None = None, kind: str = "eod") -> dict:
    """Descarga (precios si kind='eod', dividendos si 'div') la historia completa de cada código con `workers` hilos en paralelo; el ritmo lo fija el
    limitador compartido (eodhd_max_requests_per_minute). Un error en un ticker se registra y se sigue; un
    error de token/cuota detiene el lote (se relanza al final). Devuelve el resumen."""
    fetch_name, save, _model, unit = _kind(kind)
    fetch = globals()[fetch_name]  # se busca al llamar (las pruebas la reemplazan)
    codes = list(dict.fromkeys(codes))
    token = _token()
    total = len(codes)
    workers = max(1, min(workers or get_settings().eodhd_eod_workers, total or 1))
    every = 100 if total <= 5000 else 1000
    pending: queue.Queue[str] = queue.Queue()
    for c in codes:
        pending.put(c)
    lock = threading.Lock()
    stop = threading.Event()
    st = {"done": 0, "ok": 0, "err": 0, "rows": 0, "fatal": None, "cancel_checked": 0.0}
    t0 = time.monotonic()

    def is_cancelled() -> bool:  # se consulta a lo más cada 2 s (es una lectura de la base)
        with lock:
            if time.monotonic() - st["cancel_checked"] < 2:
                return False
            st["cancel_checked"] = time.monotonic()
        return cancelled()

    def worker():
        with requests.Session() as session:
            while not stop.is_set():
                try:
                    code = pending.get_nowait()
                except queue.Empty:
                    return
                if is_cancelled():
                    stop.set()
                    return
                now = datetime.now(timezone.utc)
                db = db_factory()
                res = err = None
                try:
                    try:
                        res = save(db, exchange_code, code, fetch(session, token, exchange_code, code), now)
                        _record(db, exchange_code, code, now, job_id, res=res, kind=kind)
                        db.commit()
                    except EodhdError as e:
                        db.rollback()
                        err = e
                        _record(db, exchange_code, code, now, job_id, error=str(e), kind=kind)
                        db.commit()
                finally:
                    db.close()
                with lock:
                    st["done"] += 1
                    done = st["done"]
                    if res is not None:
                        st["ok"] += 1
                        st["rows"] += res["n_rows"]
                    else:
                        st["err"] += 1
                    ok, nerr, rows = st["ok"], st["err"], st["rows"]
                if res is not None and total <= 20:
                    gone = f"; {res['n_removed']} ya no vienen (marcados)" if res.get("n_removed") else ""
                    log(f"{code}.{exchange_code}: {res['n_rows']} {unit} ({res['first_date']} a {res['last_date']}){gone}")
                if isinstance(err, FatalEodhdError):
                    with lock:
                        st["fatal"] = st["fatal"] or err
                    log(f"{code}.{exchange_code}: {err} — se detiene la descarga")
                    stop.set()
                    return
                if err is not None:
                    log(f"{code}.{exchange_code}: ERROR {err}")
                if progress and (done % 10 == 0 or done == total):
                    progress(done, total)
                if total > 20 and done % every == 0:
                    mins = (time.monotonic() - t0) / 60
                    rate = done / max(mins, 1e-9)
                    log(f"{done}/{total} ({ok} ok, {nerr} con error, {rows} filas); {rate:.0f} tickers/min; "
                        f"faltan ~{(total - done) / rate:.0f} min")

    threads = [threading.Thread(target=worker, name=f"eodhd-eod-{i}", daemon=True) for i in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if progress:
        progress(st["done"], total)
    if stop.is_set() and st["fatal"] is None and st["done"] < total:
        log(f"cancelado por el usuario después de {st['done']} de {total}")
    mins = (time.monotonic() - t0) / 60
    summary = {"exchange_code": exchange_code, "total": total, "ok": st["ok"], "errores": st["err"],
               "filas": st["rows"], "minutos": round(mins, 2)}
    log(f"fin: {st['ok']} tickers ok, {st['err']} con error, {st['rows']} filas guardadas en {mins:.1f} min "
        f"({workers} en paralelo, máx. {limiter().max_calls} llamadas/min)")
    if st["fatal"] is not None:
        raise st["fatal"]
    return summary
