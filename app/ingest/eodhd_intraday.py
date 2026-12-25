"""Velas intradía de EODHD (`/api/intraday/{CODE}.{BOLSA}`): plan, descarga y almacenamiento en Parquet.

- Una consulta cuesta 5 llamadas de la cuota diaria, traiga datos, venga vacía o dé 404 (medido 2026-12-15) y es de
  un solo ticker. Por eso se pide siempre la ventana más larga que acepta cada intervalo (1m: 120 días, 5m: 600,
  1h: 7.200) sobre una **grilla fija**: la misma ventana no se pide dos veces y se sabe qué falta.
- EE. UU.: 1m desde 2004, 5m y 1h desde 2020-10. Los datos se finalizan 2-3 h después del cierre.
- Almacenamiento: `{intraday_dir}/{intervalo}/{CÓDIGO}/{año}.parquet` (columnas ts, open, high, low, close, volume;
  ts = segundos UTC; precios sin ajustar por splits). La base solo guarda qué ventanas se pidieron
  (`eodhd.intraday_window`). Nada se borra; volver a pedir una ventana mezcla por `ts` (gana lo último).
- El token nunca se imprime ni se registra.
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import quote

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.ingest.eodhd import BASE, RateLimiter, _token
from app.ingest.eodhd_fund import QuotaGuard

COST = 5  # llamadas por consulta
EXCHANGE = "US"
INTERVALS = ("1m", "5m", "1h")
SPAN = {"1m": 120, "5m": 600, "1h": 7200}  # días máximos por consulta
MIN_DATE = {"1m": date(2004, 1, 1), "5m": date(2020, 10, 1), "1h": date(2020, 10, 1)}
ORIGIN = date(2000, 1, 1)  # origen de la grilla de ventanas
US_EXCHANGES = ("NYSE", "NASDAQ", "NYSE ARCA", "NYSE MKT", "AMEX", "BATS")
TYPES = ("Common Stock", "ETF")
# KB de Parquet por ventana de 120 días en 1m, según monto diario transado (medido 2026-12-15: 6 tickers por grupo)
KB_PER_120D = ((5e7, 576), (1e7, 369), (1e6, 194), (0, 66))
SCHEMA = pa.schema([("ts", pa.int64()), ("open", pa.float64()), ("high", pa.float64()), ("low", pa.float64()),
                    ("close", pa.float64()), ("volume", pa.int64())])
_locks: dict[tuple, threading.Lock] = {}
_locks_guard = threading.Lock()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def last_closed_day(now: datetime | None = None) -> date:
    """Último día con datos finalizados (cierre + after-hours + 3 h): ayer UTC desde las 08:00 UTC, antes de eso anteayer."""
    now = now or utcnow()
    return now.date() - timedelta(days=1 if now.hour >= 8 else 2)


# ---------------------------------------------------------------------------------------------------- ventanas

def window_of(d: date, interval: str) -> tuple[date, date]:
    """Ventana de la grilla que contiene el día `d`: (inicio, fin) inclusive."""
    span = SPAN[interval]
    k = (d - ORIGIN).days // span
    start = ORIGIN + timedelta(days=k * span)
    return start, start + timedelta(days=span - 1)


def windows(start: date, end: date, interval: str) -> list[tuple[date, date]]:
    """Ventanas de la grilla que tocan [start, end], de la más antigua a la más nueva."""
    out, d = [], start
    while d <= end:
        w = window_of(d, interval)
        out.append(w)
        d = w[1] + timedelta(days=1)
    return out


def pending_windows(first: date | None, start: date, end: date, interval: str,
                    done: dict[date, date], last_closed: date) -> list[tuple[date, date, date]]:
    """Ventanas por pedir de un ticker: (inicio, fin de la grilla, hasta qué día pedir). `first`: primer día con precio
    diario (no se pide antes). `done`: {inicio de ventana: req_to} de lo ya pedido sin error. Una ventana está completa
    si se pidió hasta min(su fin, último día cerrado, `end`); la última queda abierta y se completa al tener días nuevos."""
    lo = max(start, MIN_DATE[interval], first or start)
    hi = min(end, last_closed)
    if lo > hi:
        return []
    out = []
    for ws, we in windows(lo, hi, interval):
        want = min(we, hi)
        if done.get(ws) is not None and done[ws] >= want:
            continue
        out.append((ws, we, want))
    return out


def to_params(w_from: date, req_to: date) -> tuple[int, int]:
    """Segundos UTC de la consulta: desde las 00:00 de `w_from` hasta las 23:59:59 de `req_to`."""
    a = datetime.combine(w_from, dtime.min, tzinfo=timezone.utc)
    b = datetime.combine(req_to + timedelta(days=1), dtime.min, tzinfo=timezone.utc)
    return int(a.timestamp()), int(b.timestamp()) - 1


# ------------------------------------------------------------------------------------------------ almacenamiento

def base_dir(base: Path | None = None) -> Path:
    return Path(base) if base else Path(get_settings().intraday_dir)


def bars_path(base: Path | None, interval: str, code: str, year: int) -> Path:
    return base_dir(base) / interval / quote(code, safe="-_.") / f"{year}.parquet"


def _lock(key: tuple) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def to_frame(rows: list[dict]) -> pd.DataFrame:
    """JSON de EODHD → DataFrame (ts, open, high, low, close, volume). Sin filas válidas: vacío."""
    if not rows:
        return pd.DataFrame({c: pd.Series(dtype="int64" if c in ("ts", "volume") else "float64") for c in SCHEMA.names})
    df = pd.DataFrame(rows)
    out = pd.DataFrame({"ts": pd.to_numeric(df["timestamp"], errors="coerce")})
    for c in ("open", "high", "low", "close"):
        out[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")
    out["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0).astype("int64")
    out = out.dropna(subset=["ts", "open", "high", "low", "close"])
    out["ts"] = out["ts"].astype("int64")
    return out


def write_bars(df: pd.DataFrame, interval: str, code: str, base: Path | None = None) -> int:
    """Mezcla `df` en los archivos {año}.parquet del ticker (atómico). Devuelve filas escritas."""
    if df.empty:
        return 0
    years = pd.to_datetime(df["ts"], unit="s", utc=True).dt.year
    n = 0
    for y, part in df.groupby(years):
        p = bars_path(base, interval, code, int(y))
        with _lock((interval, code, int(y))):
            if p.exists():
                part = pd.concat([pq.read_table(p).to_pandas(), part], ignore_index=True)
            part = part.drop_duplicates("ts", keep="last").sort_values("ts")
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(f"{p.name}.tmp{os.getpid()}_{threading.get_ident()}")
            try:
                pq.write_table(pa.Table.from_pandas(part[SCHEMA.names], schema=SCHEMA, preserve_index=False), tmp,
                               compression="zstd")
                with open(tmp, "rb") as f:
                    os.fsync(f.fileno())
                os.replace(tmp, p)
            finally:
                if tmp.exists():
                    tmp.unlink()
        n += len(part)
    return n


def read_bars(interval: str, code: str, t0: int, t1: int, base: Path | None = None) -> pd.DataFrame:
    """Velas guardadas entre los segundos UTC t0 y t1 (inclusive)."""
    y0, y1 = datetime.fromtimestamp(t0, timezone.utc).year, datetime.fromtimestamp(t1, timezone.utc).year
    parts = [pq.read_table(p).to_pandas() for y in range(y0, y1 + 1) if (p := bars_path(base, interval, code, y)).exists()]
    if not parts:
        return to_frame([])
    df = pd.concat(parts, ignore_index=True)
    return df[(df["ts"] >= t0) & (df["ts"] <= t1)].sort_values("ts").reset_index(drop=True)


def stored_intervals(code: str, base: Path | None = None) -> list[str]:
    return [i for i in INTERVALS if (base_dir(base) / i / quote(code, safe="-_.")).is_dir()]


RULES = {"1m": "1min", "5m": "5min", "15m": "15min", "1h": "1h", "1d": "1D"}


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Agrega velas a un intervalo mayor (alineado a la hora UTC; 1d = día UTC). Las barras vacías se omiten."""
    if df.empty or rule == "1m":
        return df
    x = df.copy()
    x.index = pd.to_datetime(x["ts"], unit="s", utc=True)
    g = x.resample(RULES[rule], label="left", closed="left")
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                        "close": g["close"].last(), "volume": g["volume"].sum()}).dropna(subset=["open"])
    out["ts"] = (out.index.view("int64") // 10**9).astype("int64")
    return out.reset_index(drop=True)[["ts", "open", "high", "low", "close", "volume"]]


def adjust_splits(df: pd.DataFrame, splits: list[tuple[date, float, float]]) -> pd.DataFrame:
    """Ajusta precios y volumen por splits posteriores a cada vela. `splits`: (fecha, nuevas, antiguas): 4 por 1 →
    (f, 4, 1). Las velas de la fecha del split ya vienen en la base nueva."""
    if df.empty or not splits:
        return df
    x = df.copy()
    day = pd.to_datetime(x["ts"], unit="s", utc=True).dt.date
    f = pd.Series(1.0, index=x.index)
    for d, new, old in splits:
        if new and old and new > 0 and old > 0:
            f = f * pd.Series([old / new if dd < d else 1.0 for dd in day], index=x.index)
    for c in ("open", "high", "low", "close"):
        x[c] = x[c] * f
    x["volume"] = (x["volume"] / f).round().astype("int64")
    return x


# -------------------------------------------------------------------------------------------------- universo

_liq_cache: dict = {"at": 0.0, "rows": None}


def liquidity(db: Session, max_age: float = 1800) -> list[dict]:
    """Tickers activos de EE. UU. (acciones y ETF en bolsas principales) con su monto diario transado promedio de
    los últimos ~60 días hábiles (precio de cierre × volumen), mayor a menor. Se guarda en memoria `max_age` s."""
    if _liq_cache["rows"] is not None and time.time() - _liq_cache["at"] < max_age:
        return _liq_cache["rows"]
    last = db.execute(text("SELECT max(date) FROM eodhd.eod_price WHERE exchange_code = 'US' AND code = 'AAPL'")).scalar()
    since = (last or date.today()) - timedelta(days=87)
    rows = db.execute(text(
        "SELECT s.code, s.type, s.exchange, coalesce(l.v, 0), d.first_date FROM eodhd.symbol s "
        "LEFT JOIN (SELECT code, sum(close * volume) / 60.0 AS v FROM eodhd.eod_price WHERE exchange_code = 'US' "
        "AND date >= :since GROUP BY code) l ON l.code = s.code "
        "LEFT JOIN eodhd.eod_download d ON d.exchange_code = s.exchange_code AND d.code = s.code "
        "WHERE s.exchange_code = 'US' AND s.removed_at IS NULL AND NOT coalesce(s.delisted, false) "
        "AND s.type = ANY(:t) AND s.exchange = ANY(:ex) ORDER BY 4 DESC, s.code"),
        {"since": since, "t": list(TYPES), "ex": list(US_EXCHANGES)}).all()
    out = [{"code": r[0], "type": r[1], "exchange": r[2], "liq": float(r[3] or 0), "first": r[4]} for r in rows]
    _liq_cache.update(at=time.time(), rows=out)
    return out


def kb_per_day(liq: float, interval: str) -> float:
    """KB de Parquet por día calendario según liquidez (1m medido; 5m ≈ 0,28 de 1m; 1h ≈ 0,05)."""
    base = next(kb for lo, kb in KB_PER_120D if liq >= lo)
    return base / 120 * {"1m": 1.0, "5m": 0.28, "1h": 0.05}[interval]


def plan(db: Session, interval: str, start: date, end: date, min_liq: float = 0.0, max_liq: float | None = None,
         codes: list[str] | None = None, limit_tickers: int | None = None, now: datetime | None = None) -> dict:
    """Qué falta por pedir: tickers (de más a menos transados) con sus ventanas pendientes, la más nueva primero."""
    if interval not in INTERVALS:
        raise ValueError(f"intervalo: {', '.join(INTERVALS)}")
    last = last_closed_day(now)
    uni = [u for u in liquidity(db) if u["liq"] >= min_liq and (max_liq is None or u["liq"] < max_liq)]
    if codes:
        want = {c.strip().upper() for c in codes if c.strip()}
        uni = [u for u in liquidity(db) if u["code"] in want]
    done: dict[str, dict[date, date]] = {}
    for code, ws, rt in db.execute(text(
            "SELECT code, from_date, req_to FROM eodhd.intraday_window WHERE exchange_code = :ex AND interval = :i "
            "AND status IN ('done', 'empty')"), {"ex": EXCHANGE, "i": interval}):
        done.setdefault(code, {})[ws] = rt
    items, tickers, kb, skipped = [], 0, 0.0, 0
    for u in uni:
        pend = pending_windows(u["first"], start, end, interval, done.get(u["code"], {}), last)
        skipped += len(pending_windows(u["first"], start, end, interval, {}, last)) - len(pend)
        if not pend:
            continue
        if limit_tickers and tickers >= limit_tickers:
            break
        tickers += 1
        for ws, we, rt in sorted(pend, reverse=True):
            items.append((u["code"], ws, we, rt))
            kb += kb_per_day(u["liq"], interval) * ((rt - ws).days + 1)
    return {"interval": interval, "tickers": tickers, "windows": len(items), "calls": len(items) * COST,
            "est_gb": round(kb / 1024 / 1024, 1), "items": items, "universe": len(uni), "last_closed": last,
            "skipped_windows": skipped, "saved_calls": skipped * COST}


# --------------------------------------------------------------------------------------------------- descarga

class IntradayError(RuntimeError):
    pass


@dataclass
class Fetched:
    status: str  # done | empty | error | quota | fatal
    http: int | None = None
    rows: list | None = None
    error: str | None = None
    calls: int = 0


def fetch_window(session, token: str, code: str, interval: str, t0: int, t1: int, limiter: RateLimiter,
                 retries: int = 4, sleep: Callable[[float], None] = time.sleep, timeout: float = 120,
                 exchange: str = EXCHANGE) -> Fetched:
    """Una consulta. 429/5xx/red: reintentos con espera creciente. 401: fatal. 402: cuota agotada. [] : empty."""
    url = f"{BASE}/intraday/{quote(code, safe='-_.')}.{exchange}"
    err, http = None, None
    for attempt in range(retries + 1):
        if attempt:
            sleep(min(300, 5 * 3 ** (attempt - 1)))
        limiter.acquire()
        try:
            r = session.get(url, params={"api_token": token, "fmt": "json", "interval": interval, "from": t0, "to": t1},
                            timeout=timeout)
        except requests.RequestException as e:
            err, http = f"error de red ({type(e).__name__})", None
            continue
        http = r.status_code
        body = (r.text[:200] if http != 200 else "").replace(token, "***")
        if http == 429:
            limiter.penalize()
            err = "HTTP 429 (límite por minuto)"
            continue
        if http == 401:
            return Fetched("fatal", http, error=f"HTTP 401: {body} — token rechazado", calls=0)
        if http == 402:
            return Fetched("quota", http, error=f"HTTP 402: {body}", calls=0)
        if http >= 500:
            err = f"HTTP {http}: {body}"
            continue
        if http == 404:
            return Fetched("empty", http, rows=[], error="HTTP 404: ticker sin datos", calls=COST)
        if http != 200:
            return Fetched("error", http, error=f"HTTP {http}: {body}", calls=COST)
        try:
            data = r.json()
        except ValueError:
            err = "respuesta no es JSON"
            continue
        if not isinstance(data, list):
            return Fetched("error", http, error=f"formato inesperado: {str(data)[:150]}".replace(token, "***"), calls=COST)
        return Fetched("done" if data else "empty", http, rows=data, calls=COST)
    return Fetched("error", http, error=err or "sin respuesta tras reintentos", calls=0)


_RECORD = """
INSERT INTO eodhd.intraday_window AS w (exchange_code, code, interval, from_date, to_date, req_to, status, n_rows,
    calls, fetched_at, error)
VALUES (:ex, :code, :iv, :f, :t, :rt, :st, :n, :calls, :now, :err)
ON CONFLICT (exchange_code, code, interval, from_date) DO UPDATE SET
    to_date = EXCLUDED.to_date, req_to = EXCLUDED.req_to, status = EXCLUDED.status,
    n_rows = CASE WHEN EXCLUDED.status = 'error' THEN w.n_rows ELSE EXCLUDED.n_rows END,
    calls = w.calls + EXCLUDED.calls, fetched_at = EXCLUDED.fetched_at, error = EXCLUDED.error
"""


def _n(x: int) -> str:
    return f"{x:,}".replace(",", ".")


@dataclass
class Stats:
    total: int = 0
    done: int = 0
    empty: int = 0
    error: int = 0
    calls: int = 0
    rows: int = 0

    def line(self, remaining: int | None) -> str:
        left = "" if remaining is None else f" · quedan hoy {_n(remaining)}"
        return (f"{self.done + self.empty + self.error}/{self.total} ({self.done} con datos, {self.empty} vacías, "
                f"{self.error} error) · {_n(self.calls)} llamadas · {_n(self.rows)} velas" + left)


class DailyCapGuard(QuotaGuard):
    """QuotaGuard con tope propio de llamadas por día GMT (el día de la cuota de EODHD). Al llegar al tope espera
    a la medianoche GMT (+2 min) y sigue. Lo ya gastado hoy se lee de `eodhd.intraday_window` (calls con
    fetched_at de hoy), así que el tope vale entre corridas distintas el mismo día."""

    def __init__(self, *a, daily_cap: int, used_today: Callable[[], int], **kw):
        super().__init__(*a, **kw)
        self.daily_cap, self.used_today_fn = daily_cap, used_today
        self.cap_day: date | None = None
        self.cap_used = 0

    def _roll(self) -> None:
        d = self.now().date()
        if d != self.cap_day:
            self.cap_day = d
            self.cap_used = int(self.used_today_fn())

    def take(self, cost: int = COST) -> bool:
        while not self.stop.is_set():
            with self.lock:
                self._roll()
                if self.daily_cap <= 0 or self.cap_used + cost <= self.daily_cap:
                    self.cap_used += cost
                    break
                nxt = datetime.combine(self.cap_day + timedelta(days=1), datetime.min.time(),
                                       tzinfo=self.now().tzinfo) + timedelta(minutes=2)
                self.log(f"tope diario alcanzado ({_n(self.cap_used)} de {_n(self.daily_cap)} llamadas hoy); "
                         f"sigo a las 00:02 GMT ({nxt.isoformat(timespec='minutes')})")
            self._wait_until(nxt)
        else:
            return False
        if not super().take(cost):
            with self.lock:
                self.cap_used -= cost
            return False
        return True

    def adjust(self, delta: int) -> None:
        super().adjust(delta)
        with self.lock:
            self.cap_used += delta


def used_today(db_factory: Callable[[], Session]) -> int:
    """Llamadas intradía gastadas hoy (día GMT), según las ventanas registradas."""
    now = utcnow()
    db = db_factory()
    try:
        return int(db.execute(text("SELECT coalesce(sum(calls), 0) FROM eodhd.intraday_window WHERE fetched_at >= :d"),
                              {"d": datetime.combine(now.date(), datetime.min.time(), tzinfo=now.tzinfo)}).scalar() or 0)
    finally:
        db.close()


def run_download(db_factory: Callable[[], Session], items: list[tuple], interval: str, *, log: Callable[[str], None],
                 stop: threading.Event, workers: int = 4, rpm: int = 600, reserve: int = 10_000,
                 max_calls: int | None = None, base: Path | None = None, progress: Callable[[int, int], None] | None = None,
                 progress_every: float = 120, session_factory: Callable[[], requests.Session] = requests.Session,
                 guard: QuotaGuard | None = None, sleep: Callable[[float], None] = time.sleep,
                 exchange: str = EXCHANGE, daily_cap: int | None = None) -> Stats:
    """Descarga `items` [(código, inicio ventana, fin grilla, pedir hasta)]. Cada ventana: cuota → consulta → Parquet
    atómico → registro. Con stop termina lo que está en vuelo y sale sin dejar nada a medias."""
    token = _token()
    limiter = RateLimiter(rpm, 60.0)
    if guard is None:
        if daily_cap:
            guard = DailyCapGuard(reserve, log, stop, max_calls=max_calls, daily_cap=daily_cap,
                                  used_today=lambda: used_today(db_factory))
        else:
            guard = QuotaGuard(reserve, log, stop, max_calls=max_calls)
    queue: deque = deque(items)
    qlock, slock = threading.Lock(), threading.Lock()
    st = Stats(total=len(items))
    last_log = [time.monotonic()]

    def maybe_log(force=False):
        with slock:
            if force or time.monotonic() - last_log[0] >= progress_every:
                last_log[0] = time.monotonic()
                log(st.line(guard.remaining))

    def worker():
        session = session_factory()
        while not stop.is_set():
            with qlock:
                item = queue.popleft() if queue else None
            if item is None:
                return
            if not guard.take(COST):
                with qlock:
                    queue.appendleft(item)
                return
            code, ws, we, rt = item
            t0, t1 = to_params(ws, rt)
            res = fetch_window(session, token, code, interval, t0, t1, limiter, sleep=sleep, exchange=exchange)
            if res.calls != COST:
                guard.adjust(res.calls - COST)
            if res.status == "fatal":
                log(f"{code}: {res.error}. Se detiene todo.")
                with qlock:
                    queue.appendleft(item)
                stop.set()
                return
            if res.status == "quota":
                log(f"{code}: EODHD dice que la cuota se agotó; se espera la renovación")
                guard.exhausted()
                with qlock:
                    queue.appendleft(item)
                continue
            n = 0
            try:
                if res.status == "done":
                    n = write_bars(to_frame(res.rows), interval, code, base)  # el archivo queda completo antes del registro
            except Exception as e:  # disco lleno, permisos…: no se registra como hecho
                res = Fetched("error", res.http, error=f"no se pudo guardar ({type(e).__name__}: {str(e)[:120]})", calls=res.calls)
            db = db_factory()
            try:
                db.execute(text(_RECORD), {"ex": exchange, "code": code, "iv": interval, "f": ws, "t": we, "rt": rt,
                                           "st": res.status, "n": len(res.rows or []) if res.status != "error" else 0,
                                           "calls": res.calls, "now": utcnow(), "err": res.error})
                db.commit()
            finally:
                db.close()
            with slock:
                st.calls += res.calls
                if res.status == "done":
                    st.done += 1
                    st.rows += len(res.rows or [])
                elif res.status == "empty":
                    st.empty += 1
                else:
                    st.error += 1
                    log(f"{code} {ws}: {res.error}")
                n_done = st.done + st.empty + st.error
            if progress:
                try:
                    progress(n_done, st.total)
                except Exception:
                    pass
            maybe_log()

    log(f"{_n(len(items))} ventanas por pedir (~{_n(len(items) * COST)} llamadas); {workers} hilos; reserva {_n(reserve)}"
        + (f"; tope {_n(daily_cap)} llamadas/día" if daily_cap else ""))
    threads = [threading.Thread(target=worker, name=f"intraday-{i}", daemon=True) for i in range(max(1, workers))]
    for t in threads:
        t.start()
    for t in threads:
        while t.is_alive():
            t.join(timeout=1.0)
    maybe_log(force=True)
    return st
