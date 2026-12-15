"""Fundamentales EODHD: descarga a archivos raw y carga a PostgreSQL (esquema `eodhd`, tablas `fund_*`).

Plan: fundamental_plan.md; hallazgos del probe: docs/eodhd_fundamentales_probe.md.

- Una ficha por empresa (`/api/fundamentals/{CODE}.{EXCH}`) cuesta 10 llamadas, traiga datos, venga vacía o
  dé 404. Se guarda tal cual llega en data/raw/eodhd_fund/{EXCH}/{CODE}.json.gz (temporal + rename).
- Lo hecho no se repite: `eodhd.fund_download` guarda el estado por empresa; `done` no se vuelve a pedir salvo
  refresco o `force`.
- La cuota real manda: se consulta `/api/user` (no cobra) y, si quedan menos de `reserve`, se espera a la
  medianoche GMT y se sigue. Así convive con las descargas del backend.
- La carga a las tablas sale de los raw y se puede repetir sin gastar cuota. Nada se borra: lo que deja de
  venir se marca `removed_at`.
- El token nunca se imprime ni se registra.
"""
from __future__ import annotations

import calendar
import gzip
import json
import math
import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import quote

import requests
from psycopg2.extras import Json, execute_values
from sqlalchemy import text  # noqa: F401 (también lo usa scripts/eodhd_fund.py)
from sqlalchemy.orm import Session

from app.ingest.eodhd import BASE, EodhdError, RateLimiter, _token

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "data" / "raw" / "eodhd_fund"

SECTIONS = ["General", "Highlights", "Valuation", "SharesStats", "Technicals", "SplitsDividends", "Earnings",
            "Financials", "outstandingShares"]
FILTER = ",".join(SECTIONS)
COST = 10  # llamadas por ficha (medido en el probe: también un 404 o una ficha vacía)
MAX_NO_DATA = 3  # intentos de una empresa sin datos (404 / respuesta vacía) antes de darla por cerrada
MAX_ERRORS = 5  # intentos con error antes de dejarla en `error` hasta que se fuerce
NO_DATA_RETRY = timedelta(days=1)
ERROR_RETRY = timedelta(hours=1)  # se multiplica por el número de intentos
DEFAULT_TYPES = ("Common Stock",)
PREFERRED = "Preferred Stock"
SCOPES = ("tickers", "chile", "listed", "delisted", "all")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _n(x) -> str:
    """Entero con punto de miles (12.345)."""
    return f"{int(x):,}".replace(",", ".")


# ------------------------------------------------------------------------------------------------- parseo

_NULLS = {"", "none", "null", "nan", "n/a", "na", "-", "--"}


def num(v) -> float | None:
    """Número o None. EODHD manda muchos números como texto ("114477000000.00") y vacíos como None/"None"."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    else:
        s = str(v).strip()
        if s.lower() in _NULLS:
            return None
        try:
            f = float(s)
        except ValueError:
            return None
    return f if math.isfinite(f) else None


def day(v) -> date | None:
    if v is None:
        return None
    s = str(v).strip()[:10]
    if not s or s.startswith("0000"):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def txt(v, n: int | None = None) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    if not s or s.lower() in ("none", "null"):
        return None
    return s[:n] if n else s


def _int(v) -> int | None:
    f = num(v)
    return int(f) if f is not None and abs(f) < 2**31 else None


def _bool(v) -> bool | None:
    if isinstance(v, bool):
        return v
    s = txt(v)
    if s is None:
        return None
    return {"true": True, "1": True, "false": False, "0": False}.get(s.lower())


def _compact(d: dict, skip: Iterable[str] = ()) -> dict:
    """Solo los campos con dato; los numéricos en texto pasan a número (para poder hacer cálculos en SQL)."""
    skip = set(skip)
    out = {}
    for k, v in d.items():
        if k in skip or v is None:
            continue
        if isinstance(v, (dict, list)):
            if v:
                out[k] = v
            continue
        if isinstance(v, str) and v.strip().lower() in _NULLS:
            continue
        f = num(v) if isinstance(v, str) else None
        out[k] = f if f is not None else v
    return out


STATEMENTS = {"Balance_Sheet": "balance_sheet", "Income_Statement": "income_statement", "Cash_Flow": "cash_flow"}
PERIOD_TYPES = ("yearly", "quarterly")

# columna de fund_statement -> campo EODHD, por estado. Una tupla = el primero con dato; solo el primero sale
# del jsonb `data` (los otros se conservan ahí).
KEY_FIELDS: dict[str, dict[str, str | tuple[str, ...]]] = {
    "income_statement": {
        "total_revenue": "totalRevenue", "cost_of_revenue": "costOfRevenue", "gross_profit": "grossProfit",
        "operating_income": "operatingIncome", "ebit": "ebit", "ebitda": "ebitda",
        "interest_expense": "interestExpense", "income_before_tax": "incomeBeforeTax",
        # bancos y muchas chilenas traen el impuesto solo en `taxProvision` (CHILE.SN, 2026-12-03)
        "income_tax_expense": ("incomeTaxExpense", "taxProvision"), "net_income": "netIncome",
    },
    "balance_sheet": {
        "total_assets": "totalAssets", "total_current_assets": "totalCurrentAssets", "total_liab": "totalLiab",
        "total_current_liabilities": "totalCurrentLiabilities", "total_equity": "totalStockholderEquity",
        "cash_and_equivalents": ("cash", "cashAndEquivalents"),  # `cash` viene mucho más seguido (probe)
        "cash_and_short_term_investments": "cashAndShortTermInvestments",
        "total_debt": "shortLongTermDebtTotal", "long_term_debt": "longTermDebt", "net_debt": "netDebt",
        "shares_outstanding": "commonStockSharesOutstanding",
    },
    "cash_flow": {
        "operating_cash_flow": "totalCashFromOperatingActivities", "capex": "capitalExpenditures",
        "free_cash_flow": "freeCashFlow", "dividends_paid": "dividendsPaid",
        "investing_cash_flow": "totalCashflowsFromInvestingActivities",
        "financing_cash_flow": "totalCashFromFinancingActivities", "stock_repurchase": "salePurchaseOfStock",
    },
}
KEY_COLS = [c for m in KEY_FIELDS.values() for c in m]
_primary = {st: {(f[0] if isinstance(f, tuple) else f) for f in m.values()} for st, m in KEY_FIELDS.items()}


def _first_num(rec: dict, src: str | tuple[str, ...]) -> float | None:
    for f in (src if isinstance(src, tuple) else (src,)):
        v = num(rec.get(f))
        if v is not None:
            return v
    return None
_STMT_META = ("date", "filing_date", "currency_symbol")

GENERAL_FIELDS = {  # columna -> (campo General, largo máx.)
    "name": ("Name", None), "type": ("Type", 64), "exchange": ("Exchange", 64), "country_iso": ("CountryISO", 8),
    "currency": ("CurrencyCode", 16), "isin": ("ISIN", 32), "cusip": ("CUSIP", 32), "cik": ("CIK", 32),
    "lei": ("LEI", 32), "primary_ticker": ("PrimaryTicker", 64), "sector": ("Sector", 128),
    "industry": ("Industry", 128), "gic_sector": ("GicSector", 128), "gic_group": ("GicGroup", 128),
    "gic_industry": ("GicIndustry", 128), "gic_sub_industry": ("GicSubIndustry", 128),
    "description": ("Description", None), "web_url": ("WebURL", None), "fiscal_year_end": ("FiscalYearEnd", 16),
}
_GENERAL_SPECIAL = {"FullTimeEmployees", "IPODate", "IsDelisted", "DelistedDate", "UpdatedAt"}


@dataclass
class Parsed:
    general: dict | None = None  # columnas de fund_general (sin claves ni fechas de registro)
    statements: list[dict] = field(default_factory=list)
    shares: list[dict] = field(default_factory=list)
    earnings: list[dict] = field(default_factory=list)
    snapshot: dict = field(default_factory=dict)

    @property
    def n_periods(self) -> int:
        return len(self.statements)

    @property
    def period_range(self) -> tuple[date | None, date | None]:
        ds = [s["period_end"] for s in self.statements]
        return (min(ds), max(ds)) if ds else (None, None)


def _records(v) -> list[dict]:
    """Las secciones vienen como dict {clave: registro} o como lista; se devuelven los registros."""
    if isinstance(v, dict):
        return [r for r in v.values() if isinstance(r, dict)]
    if isinstance(v, list):
        return [r for r in v if isinstance(r, dict)]
    return []


def parse(data: dict) -> Parsed:
    """Convierte la ficha EODHD en filas para las tablas fund_*. No falla con campos faltantes o vacíos."""
    p = Parsed()
    if not isinstance(data, dict):
        return p
    g = data.get("General")
    if isinstance(g, dict) and g:
        row = {col: txt(g.get(src), n) for col, (src, n) in GENERAL_FIELDS.items()}
        row["employees"] = _int(g.get("FullTimeEmployees")) or None  # 0 = sin dato (p. ej. COPEC)
        row["ipo_date"] = day(g.get("IPODate"))
        row["is_delisted"] = _bool(g.get("IsDelisted"))
        row["delisted_date"] = day(g.get("DelistedDate"))
        row["eodhd_updated_at"] = day(g.get("UpdatedAt"))
        used = {src for src, _ in GENERAL_FIELDS.values()} | _GENERAL_SPECIAL
        row["data"] = _compact(g, skip=used) or None
        p.general = row

    fin = data.get("Financials")
    if isinstance(fin, dict):
        for src, statement in STATEMENTS.items():
            block = fin.get(src)
            if not isinstance(block, dict):
                continue
            cur_default = txt(block.get("currency_symbol"), 16)
            keys = KEY_FIELDS[statement]
            for ptype in PERIOD_TYPES:
                periods = block.get(ptype)
                if not isinstance(periods, dict):
                    continue
                seen = set()
                for k, rec in periods.items():
                    if not isinstance(rec, dict):
                        continue
                    pe = day(rec.get("date")) or day(k)
                    if pe is None or pe in seen:
                        continue
                    seen.add(pe)
                    row = {"statement": statement, "period_type": ptype, "period_end": pe,
                           "filing_date": day(rec.get("filing_date")),
                           "currency": txt(rec.get("currency_symbol"), 16) or cur_default}
                    for col in KEY_COLS:
                        row[col] = _first_num(rec, keys[col]) if col in keys else None
                    row["data"] = _compact(rec, skip=_primary[statement] | set(_STMT_META)) or None
                    p.statements.append(row)

    osh = data.get("outstandingShares")
    if isinstance(osh, dict):
        for ptype in ("annual", "quarterly"):
            seen = set()
            for rec in _records(osh.get(ptype)):
                pe = day(rec.get("dateFormatted")) or day(rec.get("date"))
                if pe is None or pe in seen:
                    continue
                seen.add(pe)
                shares = num(rec.get("shares"))
                if shares is None and num(rec.get("sharesMln")) is not None:
                    shares = num(rec.get("sharesMln")) * 1e6
                p.shares.append({"period_type": ptype, "period_end": pe, "label": txt(rec.get("date"), 16),
                                 "shares": shares})

    e = data.get("Earnings")
    if isinstance(e, dict):
        for kind, src in (("history", "History"), ("annual", "Annual")):
            seen = set()
            for rec in _records(e.get(src)):
                pe = day(rec.get("date"))
                if pe is None or pe in seen:
                    continue
                seen.add(pe)
                p.earnings.append({
                    "kind": kind, "period_end": pe, "report_date": day(rec.get("reportDate")),
                    "before_after_market": txt(rec.get("beforeAfterMarket"), 16),
                    "currency": txt(rec.get("currency"), 16), "eps_actual": num(rec.get("epsActual")),
                    "eps_estimate": num(rec.get("epsEstimate")), "eps_difference": num(rec.get("epsDifference")),
                    "surprise_percent": num(rec.get("surprisePercent")),
                })
        trend = e.get("Trend")
        p.snapshot["earnings_trend"] = trend if trend else None

    for col, src in (("highlights", "Highlights"), ("valuation", "Valuation"), ("shares_stats", "SharesStats"),
                     ("technicals", "Technicals"), ("splits_dividends", "SplitsDividends")):
        v = data.get(src)
        p.snapshot[col] = _compact(v) or None if isinstance(v, dict) else None
    return p


# ------------------------------------------------------------------------------------------ archivos raw

def raw_path(exchange_code: str, code: str, base: Path | None = None) -> Path:
    return (base or RAW_DIR) / exchange_code / f"{quote(code, safe='-_.')}.json.gz"


def write_raw(exchange_code: str, code: str, content: bytes, base: Path | None = None) -> int:
    """Escribe el gzip de forma atómica (temporal en la misma carpeta + fsync + rename). Devuelve bytes gzip."""
    p = raw_path(exchange_code, code, base)
    p.parent.mkdir(parents=True, exist_ok=True)
    gz = gzip.compress(content, 6)
    tmp = p.with_name(f"{p.name}.tmp{os.getpid()}_{threading.get_ident()}")
    try:
        with open(tmp, "wb") as f:
            f.write(gz)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            tmp.unlink()
    return len(gz)


def history_path(exchange_code: str, code: str, day: date, base: Path | None = None) -> Path:
    """Copia con fecha de una ficha: history/{EXCH}/{CODE}/{AAAA-MM-DD}.json.gz (no pisa la anterior)."""
    return (base or RAW_DIR) / "history" / exchange_code / quote(code, safe="-_.") / f"{day.isoformat()}.json.gz"


def write_history(exchange_code: str, code: str, content: bytes, day: date, base: Path | None = None) -> int:
    """Guarda la ficha completa con su fecha de descarga (atómico). Si ya hay una del mismo día, se reemplaza."""
    p = history_path(exchange_code, code, day, base)
    p.parent.mkdir(parents=True, exist_ok=True)
    gz = gzip.compress(content, 6)
    tmp = p.with_name(f"{p.name}.tmp{os.getpid()}_{threading.get_ident()}")
    try:
        with open(tmp, "wb") as f:
            f.write(gz)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            tmp.unlink()
    return len(gz)


def read_raw(exchange_code: str, code: str, base: Path | None = None) -> dict:
    with gzip.open(raw_path(exchange_code, code, base), "rb") as f:
        return json.loads(f.read())


# ------------------------------------------------------------------------------------------- universo

def parse_tickers(s: str | None) -> list[tuple[str, str]]:
    """"AAPL.US,SQM-B.SN" -> [("US","AAPL"), ("SN","SQM-B")]. La bolsa es lo que va después del último punto."""
    out = []
    for t in (s or "").replace("\n", ",").split(","):
        t = t.strip()
        if not t or t.startswith("#"):
            continue
        if "." not in t:
            raise EodhdError(f"ticker sin bolsa: {t} (use CODIGO.BOLSA, p. ej. AAPL.US)")
        code, ex = t.rsplit(".", 1)
        out.append((ex.upper(), code))
    return out


def _types(include_preferred: bool) -> list[str]:
    return list(DEFAULT_TYPES) + ([PREFERRED] if include_preferred else [])


_SCOPE_SQL = {
    "chile": ("s.exchange_code = 'SN'", "coalesce(s.delisted, false), s.code"),
    "listed": ("s.exchange_code = 'US' AND NOT coalesce(s.delisted, false)", "s.code"),
    # sin fecha de deslistado ni precios: el último dividendo es la mejor aproximación de "más reciente"
    "delisted": ("s.exchange_code = 'US' AND s.delisted",
                 "(SELECT max(d.date) FROM eodhd.dividend d WHERE d.exchange_code = s.exchange_code "
                 "AND d.code = s.code AND d.removed_at IS NULL) DESC NULLS LAST, s.code"),
}


def universe(db: Session, scope: str, include_preferred: bool = False) -> list[tuple[str, str]]:
    """Empresas de un alcance, en el orden de descarga. `all` = chile → listed → delisted."""
    if scope == "all":
        return [x for s in ("chile", "listed", "delisted") for x in universe(db, s, include_preferred)]
    if scope not in _SCOPE_SQL:
        raise EodhdError(f"alcance desconocido: {scope}")
    where, order = _SCOPE_SQL[scope]
    rows = db.execute(text(
        f"SELECT s.exchange_code, s.code FROM eodhd.symbol s WHERE {where} AND s.removed_at IS NULL "
        f"AND s.type = ANY(:types) ORDER BY {order}"), {"types": _types(include_preferred)}).all()
    return [(r[0], r[1]) for r in rows]


# monto transado promedio (precio × volumen) de los últimos 45 días, con los precios EODHD ya bajados
_TRADED_SQL = ("(SELECT avg(p.close * p.volume) FROM eodhd.eod_price p WHERE p.exchange_code = s.exchange_code "
               "AND p.code = s.code AND p.date >= current_date - 45) DESC NULLS LAST, s.code")


def universe_exchange(db: Session, exchange_code: str, status: str = "all",
                      include_preferred: bool = False, by_traded: bool = False) -> list[tuple[str, str]]:
    """Empresas de una bolsa (pestaña Descarga fundamentales). status: active | delisted | all. Las deslistadas
    US van en el mismo orden que la carga histórica (último dividendo más reciente primero). `by_traded`: las
    vigentes de más monto transado primero (≈ 12 s en US; solo al lanzar la descarga, no en los conteos)."""
    where = ["s.exchange_code = :ex", "s.removed_at IS NULL", "s.type = ANY(:types)"]
    if status == "active":
        where.append("NOT coalesce(s.delisted, false)")
    elif status == "delisted":
        where.append("s.delisted")
    elif status != "all":
        raise EodhdError("status: active, delisted o all")
    order = (_SCOPE_SQL["delisted"][1] if status == "delisted"
             else f"coalesce(s.delisted, false), {_TRADED_SQL}" if by_traded
             else "coalesce(s.delisted, false), s.code")
    rows = db.execute(text(f"SELECT s.exchange_code, s.code FROM eodhd.symbol s WHERE {' AND '.join(where)} "
                           f"ORDER BY {order}"),
                      {"ex": exchange_code, "types": _types(include_preferred)}).all()
    return [(r[0], r[1]) for r in rows]


def scope_of(db: Session, items: list[tuple[str, str]]) -> dict[tuple[str, str], bool | None]:
    """delisted por empresa (None si no está en eodhd.symbol)."""
    if not items:
        return {}
    rows = db.execute(text(
        "SELECT exchange_code, code, delisted FROM eodhd.symbol WHERE removed_at IS NULL "
        "AND (exchange_code, code) IN (SELECT * FROM unnest(CAST(:ex AS text[]), CAST(:cd AS text[])))"),
        {"ex": [e for e, _ in items], "cd": [c for _, c in items]}).all()
    found = {(r[0], r[1]): r[2] for r in rows}
    return {k: found.get(k) for k in items}


def pending(db: Session, items: list[tuple[str, str]], force: bool = False,
            now: datetime | None = None) -> list[tuple[str, str]]:
    """Filtra lo que falta, manteniendo el orden. Nunca devuelve una empresa `done` (salvo force); `no_data`
    y `error` solo si les toca reintentar y no agotaron sus intentos."""
    if force:
        return list(dict.fromkeys(items))
    now = now or utcnow()
    exs = sorted({e for e, _ in items})
    state = {}
    if exs:
        for r in db.execute(text(
                "SELECT exchange_code, code, status, attempts, next_retry_at FROM eodhd.fund_download "
                "WHERE exchange_code = ANY(:exs)"), {"exs": exs}):
            state[(r[0], r[1])] = (r[2], r[3], r[4])
    out = []
    for k in dict.fromkeys(items):
        st = state.get(k)
        if st is None or st[0] == "pending":
            out.append(k)
            continue
        status, attempts, retry = st
        if status == "done":
            continue
        limit = MAX_NO_DATA if status == "no_data" else MAX_ERRORS
        if attempts < limit and (retry is None or retry <= now):
            out.append(k)
    return out


# ---------------------------------------------------------------------------------------------- cuota

def fetch_quota() -> dict:
    """Cuota real (`/api/user`, no cobra), con la renovación de medianoche GMT ya considerada."""
    from app.ingest.eodhd_bulk import user_quota
    return user_quota()


class QuotaGuard:
    """Reparte la cuota diaria entre los workers. Consulta la cuota real cada `check_every` fichas (o cuando
    no alcanza); si quedan menos de `reserve`, espera a la próxima renovación (+5 min) y sigue. Devuelve False
    cuando hay que parar: señal de stop, fin de ventana (`until`) o tope total (`max_calls`)."""

    def __init__(self, reserve: int, log: Callable[[str], None], stop: threading.Event,
                 max_calls: int | None = None, until: datetime | None = None, check_every: int = 50,
                 quota_fn: Callable[[], dict] = fetch_quota, now: Callable[[], datetime] = utcnow,
                 sleep: Callable[[float], None] = time.sleep):
        self.reserve, self.log, self.stop = reserve, log, stop
        self.max_calls, self.until, self.check_every = max_calls, until, check_every
        self.quota_fn, self.now, self.sleep = quota_fn, now, sleep
        self.lock = threading.Lock()
        self.remaining: int | None = None
        self.next_reset: datetime | None = None
        self.since_check = 0
        self.spent = 0
        self.last: dict | None = None

    def _refresh(self) -> None:
        while not self.stop.is_set():
            try:
                q = self.quota_fn()
                self.last = q
                self.remaining = int(q["remaining"])
                self.next_reset = datetime.fromisoformat(q["next_reset"])
                self.since_check = 0
                return
            except Exception as e:  # red caída: no gastar a ciegas; reintentar en un minuto
                self.log(f"no se pudo consultar la cuota ({type(e).__name__}); reintento en 60 s")
                self._wait(60)

    def _wait(self, secs: float) -> None:
        end = time.monotonic() + secs
        while not self.stop.is_set() and time.monotonic() < end:
            self.sleep(min(5.0, max(0.0, end - time.monotonic())))

    def _wait_until(self, when: datetime) -> None:
        while not self.stop.is_set():
            left = (when - self.now()).total_seconds()
            if left <= 0:
                return
            self.sleep(min(5.0, left))

    def take(self, cost: int = COST) -> bool:
        with self.lock:
            while True:
                if self.stop.is_set():
                    return False
                if self.until and self.now() >= self.until:
                    self.log(f"fin de la ventana ({self.until.isoformat(timespec='minutes')}): se detiene")
                    self.stop.set()
                    return False
                if self.max_calls is not None and self.spent + cost > self.max_calls:
                    self.log(f"tope de la corrida alcanzado ({_n(self.spent)} llamadas): se detiene")
                    self.stop.set()
                    return False
                if self.remaining is None or self.since_check >= self.check_every or self.remaining - cost < self.reserve:
                    self._refresh()
                    if self.stop.is_set():
                        return False
                if self.remaining - cost >= self.reserve:
                    self.remaining -= cost
                    self.spent += cost
                    self.since_check += 1
                    return True
                wake = (self.next_reset or self.now()) + timedelta(minutes=5)
                if self.until and wake >= self.until:
                    self.log(f"cuota de hoy agotada (quedan {self.remaining}, reserva {self.reserve}) y la ventana "
                             f"termina antes de la renovación: se detiene")
                    self.stop.set()
                    return False
                self.log(f"cuota de hoy agotada (quedan {self.remaining}, reserva {self.reserve}); "
                         f"esperando la renovación: {wake.astimezone().isoformat(timespec='minutes')}")
                self._wait_until(wake)
                self.remaining = None

    def exhausted(self) -> None:
        """EODHD respondió 402: forzar la espera hasta la renovación."""
        with self.lock:
            self.remaining = 0

    def adjust(self, delta: int) -> None:
        with self.lock:
            self.spent += delta
            if self.remaining is not None:
                self.remaining -= delta


# -------------------------------------------------------------------------------------------- descarga

@dataclass
class FetchResult:
    status: str  # done | no_data | error | quota | fatal
    http: int | None = None
    content: bytes | None = None
    error: str | None = None
    calls: int = 0


def fetch_one(session, token: str, exchange_code: str, code: str, limiter: RateLimiter, retries: int = 4,
              sleep: Callable[[float], None] = time.sleep, timeout: float = 120) -> FetchResult:
    """Una ficha. 429/5xx/red: reintentos con espera creciente. 404 o vacío: no_data. 401: fatal (token).
    402: quota (cuota agotada; no se marca la empresa)."""
    url = f"{BASE}/fundamentals/{quote(code, safe='-_.')}.{exchange_code}"
    calls, err, http = 0, None, None
    for attempt in range(retries + 1):
        if attempt:
            sleep(min(300, 5 * 3 ** (attempt - 1)))  # 5, 15, 45, 135 s
        limiter.acquire()
        try:
            r = session.get(url, params={"api_token": token, "fmt": "json", "filter": FILTER}, timeout=timeout)
        except requests.RequestException as e:
            err, http = f"error de red ({type(e).__name__})", None
            continue
        http = r.status_code
        body = (r.text[:200] if r.status_code != 200 else "").replace(token, "***")
        if http in (200, 404):
            calls += COST
        if http == 429:
            limiter.penalize()
            err = "HTTP 429 (límite por minuto)"
            continue
        if http == 401:
            return FetchResult("fatal", http, error=f"HTTP 401: {body} — token rechazado; si cambió en .env, "
                                                     f"reinicie el proceso", calls=calls)
        if http == 402:
            return FetchResult("quota", http, error=f"HTTP 402: {body}", calls=calls)
        if http == 404:
            return FetchResult("no_data", http, error=f"HTTP 404: {body}", calls=calls)
        if http >= 500:
            err = f"HTTP {http}: {body}"
            continue
        if http != 200:
            return FetchResult("error", http, error=f"HTTP {http}: {body}", calls=calls)
        try:
            data = json.loads(r.content)
        except ValueError:
            err = "respuesta no es JSON"
            continue
        if not isinstance(data, dict) or not data:
            return FetchResult("no_data", http, error="respuesta vacía", calls=calls)
        return FetchResult("done", http, content=r.content, calls=calls)
    return FetchResult("error", http, error=err or "sin respuesta tras reintentos", calls=calls)


_RECORD_SQL = """
INSERT INTO eodhd.fund_download AS f (exchange_code, code, status, http_code, attempts, calls, bytes, gz_bytes,
    fetched_at, ok_at, n_periods, first_period, last_period, next_retry_at, error)
VALUES (:ex, :code, :status, :http, :att, :calls, :bytes, :gz, :now, :ok_at, :n, :first, :last, :retry, :error)
ON CONFLICT (exchange_code, code) DO UPDATE SET
    -- una empresa con archivo bueno no pierde su `done` si un refresco falla: queda el error anotado
    status = CASE WHEN EXCLUDED.status <> 'done' AND f.ok_at IS NOT NULL THEN 'done' ELSE EXCLUDED.status END,
    http_code = EXCLUDED.http_code,
    attempts = CASE WHEN EXCLUDED.status = 'done' THEN 0
                    WHEN f.status = EXCLUDED.status THEN f.attempts + 1 ELSE 1 END,
    calls = f.calls + EXCLUDED.calls,
    bytes = coalesce(EXCLUDED.bytes, f.bytes),
    gz_bytes = coalesce(EXCLUDED.gz_bytes, f.gz_bytes),
    fetched_at = EXCLUDED.fetched_at,
    ok_at = coalesce(EXCLUDED.ok_at, f.ok_at),
    n_periods = CASE WHEN EXCLUDED.status = 'done' THEN EXCLUDED.n_periods ELSE f.n_periods END,
    first_period = CASE WHEN EXCLUDED.status = 'done' THEN EXCLUDED.first_period ELSE f.first_period END,
    last_period = CASE WHEN EXCLUDED.status = 'done' THEN EXCLUDED.last_period ELSE f.last_period END,
    next_retry_at = CASE WHEN EXCLUDED.status = 'done' THEN NULL
                         ELSE EXCLUDED.next_retry_at END,
    error = EXCLUDED.error
RETURNING status, attempts
"""


def record(db: Session, exchange_code: str, code: str, res: FetchResult, now: datetime, gz_bytes: int | None = None,
           parsed: Parsed | None = None) -> None:
    prev = db.execute(text("SELECT status, attempts FROM eodhd.fund_download WHERE exchange_code = :ex AND code = :c"),
                      {"ex": exchange_code, "c": code}).first()
    att_next = 1 if prev is None or prev[0] != res.status else prev[1] + 1
    retry = None
    if res.status == "no_data":
        retry = now + NO_DATA_RETRY
    elif res.status == "error":
        retry = now + ERROR_RETRY * att_next
    first, last = parsed.period_range if parsed else (None, None)
    db.execute(text(_RECORD_SQL), {
        "ex": exchange_code, "code": code, "status": res.status, "http": res.http,
        "att": 0 if res.status == "done" else 1, "calls": res.calls,
        "bytes": len(res.content) if res.content else None, "gz": gz_bytes, "now": now,
        "ok_at": now if res.status == "done" else None, "n": parsed.n_periods if parsed else None,
        "first": first, "last": last, "retry": retry, "error": res.error})


@dataclass
class RunStats:
    total: int = 0
    done: int = 0
    no_data: int = 0
    error: int = 0
    loaded: int = 0
    load_errors: int = 0
    calls: int = 0
    started: float = field(default_factory=time.monotonic)

    @property
    def processed(self) -> int:
        return self.done + self.no_data + self.error

    def line(self, remaining_quota: int | None, reserve: int) -> str:
        hrs = max((time.monotonic() - self.started) / 3600, 1e-9)
        left = self.total - self.processed
        per_day = max(100_000 - reserve, 1)
        q = f", quedan hoy {_n(remaining_quota)}" if remaining_quota is not None else ""
        return (f"{_n(self.processed)}/{_n(self.total)} ({_n(self.done)} ok, {_n(self.no_data)} sin datos, "
                f"{_n(self.error)} error; cargadas {_n(self.loaded)}) · {_n(self.calls)} llamadas{q} · "
                f"{_n(round(self.processed / hrs))}/h · faltan {_n(left)} ≈ "
                f"{left * COST / per_day:.1f} días de cuota")


def run_fetch(db_factory: Callable[[], Session], items: list[tuple[str, str]], *, log: Callable[[str], None],
              stop: threading.Event, workers: int = 2, rpm: int = 60, reserve: int = 10_000,
              max_calls: int | None = None, until: datetime | None = None, load: bool = True,
              progress_every: float = 300, session_factory: Callable[[], requests.Session] = requests.Session,
              guard: QuotaGuard | None = None, raw_base: Path | None = None,
              sleep: Callable[[float], None] = time.sleep,
              progress: Callable[[int, int], None] | None = None, history: bool = False) -> RunStats:
    """Descarga `items` (ya filtrados con `pending`). Cada empresa: cuota → ficha → raw atómico → registro →
    carga opcional. Con stop (Ctrl+C/SIGTERM) termina lo que está en vuelo y sale sin dejar nada a medias."""
    token = _token()
    limiter = RateLimiter(rpm, 60.0)
    guard = guard or QuotaGuard(reserve, log, stop, max_calls=max_calls, until=until)
    queue: deque[tuple[str, str]] = deque(items)
    qlock, slock = threading.Lock(), threading.Lock()
    st = RunStats(total=len(items))
    last_log = [time.monotonic()]

    def next_item():
        with qlock:
            return queue.popleft() if queue else None

    def requeue(item):
        with qlock:
            queue.appendleft(item)

    def maybe_log(force=False):
        with slock:
            if force or time.monotonic() - last_log[0] >= progress_every:
                last_log[0] = time.monotonic()
                log(st.line(guard.remaining, reserve))

    def worker():
        session = session_factory()
        while not stop.is_set():
            item = next_item()
            if item is None:
                return
            if not guard.take(COST):
                requeue(item)
                return
            ex, code = item
            res = fetch_one(session, token, ex, code, limiter, sleep=sleep)
            if res.calls != COST:
                guard.adjust(res.calls - COST)
            if res.status == "fatal":
                log(f"{code}.{ex}: {res.error}. Se detiene todo.")
                requeue(item)
                stop.set()
                return
            if res.status == "quota":
                log(f"{code}.{ex}: EODHD dice que la cuota se agotó; se espera la renovación")
                guard.exhausted()
                requeue(item)
                continue
            now = utcnow()
            gz, parsed, data = None, None, None
            if res.status == "done":
                data = json.loads(res.content)
                parsed = parse(data)
                gz = write_raw(ex, code, res.content, raw_base)  # el archivo queda completo antes de marcar done
                if history:  # además, una copia con la fecha de hoy: la ficha anterior no se pierde
                    write_history(ex, code, res.content, now.date(), raw_base)
            db = db_factory()
            try:
                record(db, ex, code, res, now, gz, parsed)
                db.commit()
                if load and parsed is not None:
                    try:
                        load_parsed(db, ex, code, parsed, fetched_at=now, now=now)
                        db.commit()
                        with slock:
                            st.loaded += 1
                    except Exception as e:  # el raw quedó bien: `load` lo reintenta después
                        db.rollback()
                        with slock:
                            st.load_errors += 1
                        log(f"{code}.{ex}: descargada, pero falló la carga ({type(e).__name__}: {str(e)[:150]})")
            finally:
                db.close()
            with slock:
                st.calls += res.calls
                if res.status == "done":
                    st.done += 1
                elif res.status == "no_data":
                    st.no_data += 1
                else:
                    st.error += 1
                    log(f"{code}.{ex}: {res.error}")
                done_n = st.processed
            if progress:
                try:
                    progress(done_n, st.total)
                except Exception:  # el progreso es informativo: nunca detiene la descarga
                    pass
            maybe_log()

    log(f"{_n(len(items))} empresas por descargar (~{_n(len(items) * COST)} llamadas); {workers} workers, "
        f"máx. {rpm} consultas/min, reserva {_n(reserve)}")
    threads = [threading.Thread(target=worker, name=f"fund-{i}", daemon=True) for i in range(max(1, workers))]
    for t in threads:
        t.start()
    for t in threads:
        while t.is_alive():
            t.join(timeout=1.0)
    maybe_log(force=True)
    return st


# ----------------------------------------------------------------------------------------------- carga

def _exec_values(db: Session, sql: str, rows: list[tuple]) -> None:
    if not rows:
        return
    cur = db.connection().connection.cursor()
    try:
        execute_values(cur, sql, rows, page_size=1000)
    finally:
        cur.close()


_GEN_COLS = list(GENERAL_FIELDS) + ["employees", "ipo_date", "is_delisted", "delisted_date", "eodhd_updated_at",
                                    "data"]
_STMT_COLS = ["statement", "period_type", "period_end", "filing_date", "currency"] + KEY_COLS + ["data"]


def _upsert_sql(table: str, key: list[str], cols: list[str], extra_insert: list[str], extra_update: str) -> str:
    allc = key + cols + extra_insert
    upd = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols)
    return (f"INSERT INTO eodhd.{table} ({', '.join(allc)}) VALUES %s ON CONFLICT ({', '.join(key)}) "
            f"DO UPDATE SET {upd}{', ' + extra_update if extra_update else ''}")


_K = ["exchange_code", "code"]
_SEEN = ["first_seen_at", "last_seen_at"]
_GEN_SQL = _upsert_sql("fund_general", _K, _GEN_COLS, _SEEN, "last_seen_at = EXCLUDED.last_seen_at")
def _stmt_sql() -> str:
    key = _K + ["statement", "period_type", "period_end"]
    cols = _STMT_COLS[3:]
    allc = key + cols + ["source", "loaded_at"] + _SEEN + ["removed_at"]
    upd = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols)
    return (f"INSERT INTO eodhd.fund_statement ({', '.join(allc)}) VALUES %s ON CONFLICT ({', '.join(key)}) "
            f"DO UPDATE SET {upd}, source = EXCLUDED.source, loaded_at = EXCLUDED.loaded_at, "
            f"last_seen_at = EXCLUDED.last_seen_at, removed_at = NULL")


_STMT_SQL = _stmt_sql()
_SHARES_SQL = ("INSERT INTO eodhd.fund_shares (exchange_code, code, period_type, period_end, label, shares, "
               "first_seen_at, last_seen_at, removed_at) VALUES %s ON CONFLICT (exchange_code, code, period_type, "
               "period_end) DO UPDATE SET label = EXCLUDED.label, shares = EXCLUDED.shares, "
               "last_seen_at = EXCLUDED.last_seen_at, removed_at = NULL")
_EARN_COLS = ["report_date", "before_after_market", "currency", "eps_actual", "eps_estimate", "eps_difference",
              "surprise_percent"]
_EARN_SQL = ("INSERT INTO eodhd.fund_earnings (exchange_code, code, kind, period_end, " + ", ".join(_EARN_COLS) +
             ", first_seen_at, last_seen_at, removed_at) VALUES %s ON CONFLICT (exchange_code, code, kind, "
             "period_end) DO UPDATE SET " + ", ".join(f"{c} = EXCLUDED.{c}" for c in _EARN_COLS) +
             ", last_seen_at = EXCLUDED.last_seen_at, removed_at = NULL")
_SNAP_COLS = ["highlights", "valuation", "shares_stats", "technicals", "splits_dividends", "earnings_trend"]
_SNAP_SQL = ("INSERT INTO eodhd.fund_snapshot (exchange_code, code, " + ", ".join(_SNAP_COLS) +
             ", fetched_at, loaded_at) VALUES %s ON CONFLICT (exchange_code, code) DO UPDATE SET " +
             ", ".join(f"{c} = EXCLUDED.{c}" for c in _SNAP_COLS + ["fetched_at", "loaded_at"]))


def _j(v):
    return Json(v) if v is not None else None


def _mark_removed(db: Session, table: str, ex: str, code: str, now: datetime) -> int:
    r = db.execute(text(f"UPDATE eodhd.{table} SET removed_at = :now WHERE exchange_code = :ex AND code = :c "
                        f"AND removed_at IS NULL AND last_seen_at < :now"), {"now": now, "ex": ex, "c": code})
    return r.rowcount or 0


def load_parsed(db: Session, ex: str, code: str, p: Parsed, fetched_at: datetime, now: datetime) -> dict:
    """Upsert idempotente de una empresa. Lo que antes estaba y ahora no viene se marca removed_at (solo si
    la sección trae algo: una sección vacía no marca nada). No hace commit."""
    n_removed = 0
    if p.general is not None:
        g = p.general
        _exec_values(db, _GEN_SQL, [tuple([ex, code] + [(_j(g[c]) if c == "data" else g[c]) for c in _GEN_COLS]
                                          + [now, now])])
    if p.statements:
        rows = [tuple([ex, code] + [(_j(s[c]) if c == "data" else s[c]) for c in _STMT_COLS]
                      + ["full", now, now, now, None]) for s in p.statements]
        _exec_values(db, _STMT_SQL, rows)
        n_removed += _mark_removed(db, "fund_statement", ex, code, now)
    if p.shares:
        _exec_values(db, _SHARES_SQL, [(ex, code, s["period_type"], s["period_end"], s["label"], s["shares"],
                                        now, now, None) for s in p.shares])
        n_removed += _mark_removed(db, "fund_shares", ex, code, now)
    if p.earnings:
        _exec_values(db, _EARN_SQL, [tuple([ex, code, e["kind"], e["period_end"]] + [e[c] for c in _EARN_COLS]
                                           + [now, now, None]) for e in p.earnings])
        n_removed += _mark_removed(db, "fund_earnings", ex, code, now)
    _exec_values(db, _SNAP_SQL, [tuple([ex, code] + [_j(p.snapshot.get(c)) for c in _SNAP_COLS]
                                       + [fetched_at, now])])
    db.execute(text("UPDATE eodhd.fund_download SET loaded_at = :now WHERE exchange_code = :ex AND code = :c"),
               {"now": now, "ex": ex, "c": code})
    return {"statements": len(p.statements), "shares": len(p.shares), "earnings": len(p.earnings),
            "removed": n_removed}


def run_load(db_factory: Callable[[], Session], *, log: Callable[[str], None], stop: threading.Event,
             items: list[tuple[str, str]] | None = None, reload_all: bool = False, raw_base: Path | None = None,
             progress_every: float = 60) -> dict:
    """Carga a las tablas los raw `done` que faltan (sin cargar o descargados después de la última carga).
    `reload_all`: todos de nuevo (p. ej. tras agregar una columna). No llama a EODHD."""
    db = db_factory()
    try:
        q = ("SELECT exchange_code, code, ok_at FROM eodhd.fund_download WHERE status = 'done' AND ok_at IS NOT NULL"
             + ("" if reload_all else " AND (loaded_at IS NULL OR loaded_at < ok_at)")
             + " ORDER BY exchange_code, code")
        rows = [(r[0], r[1], r[2]) for r in db.execute(text(q))]
    finally:
        db.close()
    if items is not None:
        want = set(items)
        rows = [r for r in rows if (r[0], r[1]) in want]
    out = {"total": len(rows), "loaded": 0, "errors": 0, "missing_raw": 0}
    log(f"{_n(len(rows))} empresas por cargar desde los raw")
    t_log = time.monotonic()
    for ex, code, ok_at in rows:
        if stop.is_set():
            break
        db = db_factory()
        try:
            try:
                data = read_raw(ex, code, raw_base)
            except FileNotFoundError:
                out["missing_raw"] += 1
                log(f"{code}.{ex}: falta el archivo raw (se volverá a descargar con fetch --force)")
                continue
            load_parsed(db, ex, code, parse(data), fetched_at=ok_at, now=utcnow())
            db.commit()
            out["loaded"] += 1
        except Exception as e:
            db.rollback()
            out["errors"] += 1
            log(f"{code}.{ex}: error al cargar ({type(e).__name__}: {str(e)[:150]})")
        finally:
            db.close()
        if time.monotonic() - t_log >= progress_every:
            t_log = time.monotonic()
            log(f"cargadas {_n(out['loaded'])}/{_n(len(rows))}, errores {out['errors']}")
    return out


# --------------------------------------------------------------------------------------- estado / verify

def status(db: Session, include_preferred: bool = False, reserve: int = 10_000) -> list[dict]:
    """Avance por alcance: total, hechas, sin datos, con error, pendientes, llamadas y días de cuota."""
    out = []
    for scope in ("chile", "listed", "delisted"):
        where, _ = _SCOPE_SQL[scope]
        r = db.execute(text(
            f"SELECT count(*), "
            f"count(*) FILTER (WHERE f.status = 'done'), "
            f"count(*) FILTER (WHERE f.status = 'done' AND coalesce(f.n_periods, 0) > 0), "
            f"count(*) FILTER (WHERE f.status = 'no_data'), "
            f"count(*) FILTER (WHERE f.status = 'error'), "
            f"coalesce(sum(f.calls), 0), "
            f"count(*) FILTER (WHERE f.status = 'done' AND (f.loaded_at IS NULL OR f.loaded_at < f.ok_at)), "
            f"max(f.fetched_at) "
            f"FROM eodhd.symbol s LEFT JOIN eodhd.fund_download f USING (exchange_code, code) "
            f"WHERE {where} AND s.removed_at IS NULL AND s.type = ANY(:types)"),
            {"types": _types(include_preferred)}).one()
        total, done, with_data, no_data, error, calls, unloaded, last = r
        n_pending = len(pending(db, universe(db, scope, include_preferred)))
        out.append({"scope": scope, "total": total, "done": done, "with_data": with_data, "no_data": no_data,
                    "error": error, "pending": n_pending, "calls": int(calls), "unloaded": unloaded,
                    "last_fetch": last, "days": n_pending * COST / max(100_000 - reserve, 1)})
    return out


def verify(db: Session, sample: int = 20, raw_base: Path | None = None) -> dict:
    """Conteos, muestra contra los raw y empresas sospechosas (historia corta, posible símbolo reutilizado,
    balances descuadrados)."""
    res: dict = {}
    res["counts"] = {t: db.execute(text(f"SELECT count(*) FROM eodhd.{t}")).scalar()
                     for t in ("fund_download", "fund_general", "fund_statement", "fund_shares", "fund_earnings",
                               "fund_snapshot")}
    res["unloaded"] = db.execute(text(
        "SELECT count(*) FROM eodhd.fund_download WHERE status = 'done' "
        "AND (loaded_at IS NULL OR loaded_at < ok_at)")).scalar()
    mismatches = []
    rows = db.execute(text(
        "SELECT exchange_code, code FROM eodhd.fund_download WHERE status = 'done' AND loaded_at >= ok_at "
        "ORDER BY random() LIMIT :n"), {"n": sample}).all()
    for ex, code in rows:
        try:
            p = parse(read_raw(ex, code, raw_base))
        except FileNotFoundError:
            mismatches.append((f"{code}.{ex}", "falta raw", None))
            continue
        n_db = db.execute(text("SELECT count(*) FROM eodhd.fund_statement WHERE exchange_code = :ex AND code = :c "
                               "AND removed_at IS NULL"), {"ex": ex, "c": code}).scalar()
        if n_db != p.n_periods:
            mismatches.append((f"{code}.{ex}", p.n_periods, n_db))
    res["sample"] = {"checked": len(rows), "mismatches": mismatches}
    # grande (> 1.000 millones de USD; en Chile viene en CLP: 10^12) con menos de 3 años de resultados anuales
    res["short_history"] = [tuple(r) for r in db.execute(text(
        "SELECT f.code || '.' || f.exchange_code, (s.highlights->>'MarketCapitalization')::float, "
        "(SELECT count(*) FROM eodhd.fund_statement t WHERE t.exchange_code = f.exchange_code AND t.code = f.code "
        " AND t.statement = 'income_statement' AND t.period_type = 'yearly' AND t.removed_at IS NULL) AS n "
        "FROM eodhd.fund_download f JOIN eodhd.fund_snapshot s USING (exchange_code, code) "
        "WHERE f.status = 'done' AND (s.highlights->>'MarketCapitalization')::float > "
        "CASE WHEN f.exchange_code = 'SN' THEN 1e12 ELSE 1e9 END "
        "AND (SELECT count(*) FROM eodhd.fund_statement t WHERE t.exchange_code = f.exchange_code "
        " AND t.code = f.code AND t.statement = 'income_statement' AND t.period_type = 'yearly' "
        " AND t.removed_at IS NULL) < 3 ORDER BY 2 DESC LIMIT 50"))]
    # deslistada antes del primer período con datos: probablemente otra empresa con el mismo símbolo
    res["reused_symbol"] = [tuple(r) for r in db.execute(text(
        "SELECT f.code || '.' || f.exchange_code, g.delisted_date, f.first_period, f.last_period "
        "FROM eodhd.fund_download f JOIN eodhd.fund_general g USING (exchange_code, code) "
        "WHERE g.delisted_date IS NOT NULL AND f.first_period IS NOT NULL "
        "AND g.delisted_date < f.first_period - 365 AND g.delisted_date < (f.ok_at::date - 7) "
        "ORDER BY 1 LIMIT 50"))]
    res["unbalanced"] = db.execute(text(
        "SELECT count(*) FROM eodhd.fund_statement WHERE statement = 'balance_sheet' AND removed_at IS NULL "
        "AND total_assets > 0 AND total_liab IS NOT NULL AND total_equity IS NOT NULL "
        "AND abs(total_assets - total_liab - total_equity) / total_assets > 0.05")).scalar()
    return res


# --------------------------------------------------------------------------------------------- refresh

GAP_YEARS = 3  # se revisan los trimestres de los últimos 3 años
GAP_STATEMENTS = ("income_statement", "balance_sheet")


def _quarter_after(d: date) -> date:
    m = d.month + 2  # índice 0-based del mes + 3
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, calendar.monthrange(y, m)[1])


def quarter_gaps(db: Session, keys: list[tuple[str, str]], today: date | None = None
                 ) -> dict[tuple[str, str], dict[str, list[date]]]:
    """Trimestres que faltan en resultados y balance (últimos GAP_YEARS años): huecos de más de un trimestre
    entre dos períodos, y fechas que otro estado sí trae (p. ej. el flujo de caja). No marca a las que
    reportan cada seis meses (ningún paso de un trimestre en ese estado)."""
    if not keys:
        return {}
    since = (today or date.today()) - timedelta(days=365 * GAP_YEARS)
    have: dict[tuple[str, str], dict[str, set[date]]] = {}
    for e, c, st, p in db.execute(text(
            "SELECT exchange_code, code, statement, period_end FROM eodhd.fund_statement WHERE period_type = 'quarterly' "
            "AND removed_at IS NULL AND period_end >= :since AND (exchange_code, code) IN "
            "(SELECT * FROM unnest(CAST(:ex AS text[]), CAST(:cd AS text[])))"),
            {"since": since, "ex": [k[0] for k in keys], "cd": [k[1] for k in keys]}):
        have.setdefault((e, c), {}).setdefault(st, set()).add(p)
    out = {}
    for k, sts in have.items():
        every = set().union(*sts.values())
        res = {}
        for st in GAP_STATEMENTS:
            ps = sorted(sts.get(st, ()))
            if not ps:
                continue
            steps = [(b - a).days for a, b in zip(ps, ps[1:])]
            quarterly = any(s <= 100 for s in steps)
            miss = {p for p in every if p >= ps[0]} - set(ps)  # lo que otro estado trae y este no
            if quarterly:
                for a, b in zip(ps, ps[1:]):
                    d = _quarter_after(a)
                    while d < b - timedelta(days=20):
                        miss.add(d)
                        d = _quarter_after(d)
            elif not miss:
                continue
            if miss:
                res[st] = sorted(miss)
        if res:
            out[k] = res
    return out


def earnings_calendar(start: date, end: date, session=None) -> list[dict]:
    """Reportes de resultados entre start y end según el calendario de earnings de EODHD (1 llamada por cada
    7 días, todas las bolsas). Una fila por empresa: la del reporte más reciente del rango."""
    token = _token()
    session = session or requests.Session()
    out: dict[tuple[str, str], dict] = {}
    d = start
    while d <= end:
        to = min(d + timedelta(days=6), end)
        try:
            r = session.get(f"{BASE}/calendar/earnings", params={"api_token": token, "fmt": "json",
                                                                  "from": d.isoformat(), "to": to.isoformat()},
                            timeout=120)
        except requests.RequestException as e:
            raise EodhdError(f"calendario de earnings: {str(e).replace(token, '***')}") from None
        if r.status_code != 200:
            raise EodhdError(f"calendario de earnings: HTTP {r.status_code}: {r.text[:200].replace(token, '***')}")
        for e in (r.json() or {}).get("earnings", []):
            c = e.get("code") or ""
            if "." not in c:
                continue
            code, ex = c.rsplit(".", 1)
            row = {"exchange_code": ex.upper(), "code": code, "report_date": day(e.get("report_date")),
                   "period_end": day(e.get("date")), "before_after_market": txt(e.get("before_after_market"))}
            k = (row["exchange_code"], code)
            prev = out.get(k)
            if prev is None or (row["report_date"] or date.min) > (prev["report_date"] or date.min):
                out[k] = row
        d = to + timedelta(days=1)
    return list(out.values())


def earnings_reported(start: date, end: date, session=None) -> list[tuple[str, str]]:
    """Empresas con reporte entre start y end (bolsa, código)."""
    return [(r["exchange_code"], r["code"]) for r in earnings_calendar(start, end, session)]


def calendar_calls(start: date, end: date) -> int:
    return (end - start).days // 7 + 1
