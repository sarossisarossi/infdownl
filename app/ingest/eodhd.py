"""Descarga de listas de EODHD (bolsas y tickers por bolsa) y su copia en el esquema `eodhd`.

Solo se ejecuta cuando el usuario aprieta un botón (no hay job programado). Nada se borra: lo que deja de
venir se marca `removed_at`; si vuelve, se limpia. El token se lee de EODHD_API_TOKEN (.env) y nunca aparece
en respuestas, logs ni mensajes de error.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Callable

import requests
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import EodhdExchange, EodhdFetchLog, EodhdSymbol

BASE = "https://eodhd.com/api"
EXCHANGE_CODE_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
# Bolsas virtuales que EODHD atiende (exchange-symbol-list/<code>) pero que no vienen en exchanges-list.
# Se agregan a la lista al actualizar las bolsas, para que se puedan bajar sus símbolos y precios como cualquier otra.
VIRTUAL_EXCHANGES = {
    "INDX": {"Code": "INDX", "Name": "Índices (bolsa virtual de EODHD)", "OperatingMIC": None, "Country": "Unknown",
             "Currency": None, "CountryISO2": None, "CountryISO3": None},
}

EXCHANGE_FIELDS = {  # columna -> campo EODHD
    "name": "Name", "operating_mic": "OperatingMIC", "country": "Country", "currency": "Currency",
    "country_iso2": "CountryISO2", "country_iso3": "CountryISO3",
}
SYMBOL_FIELDS = {
    "name": "Name", "country": "Country", "exchange": "Exchange", "currency": "Currency", "type": "Type",
    "isin": "Isin", "delisted": "_delisted",  # "_…": valor propio (no viene de EODHD), se guarda tal cual
}


class EodhdError(RuntimeError):
    """Error de la descarga; el mensaje nunca contiene el token."""


class RateLimiter:
    """Ventana móvil: como máximo `max_calls` llamadas en cualquier lapso de `period` segundos. Seguro entre
    hilos; `acquire()` espera lo necesario antes de cada llamada."""

    def __init__(self, max_calls: int, period: float = 60.0, clock=time.monotonic, sleep=time.sleep):
        self.max_calls, self.period, self.clock, self.sleep = max_calls, period, clock, sleep
        self.calls: deque[float] = deque()
        self.lock = threading.Lock()

    def acquire(self, weight: int = 1) -> None:
        """`weight`: cuántas llamadas cobra EODHD por esta consulta (las bulk cobran 100)."""
        weight = max(1, min(weight, self.max_calls))
        while True:
            with self.lock:
                now = self.clock()
                while self.calls and now - self.calls[0] >= self.period:
                    self.calls.popleft()
                if len(self.calls) + weight <= self.max_calls:
                    self.calls.extend([now] * weight)
                    return
                wait = self.period - (now - self.calls[len(self.calls) + weight - self.max_calls - 1])
            self.sleep(max(wait, 0.01))

    def penalize(self) -> None:
        """EODHD respondió 429: se llena la ventana para que nadie llame durante `period` segundos."""
        with self.lock:
            now = self.clock()
            self.calls = deque([now] * self.max_calls)


_limiter: RateLimiter | None = None
_limiter_lock = threading.Lock()


def limiter() -> RateLimiter:
    """Limitador único del proceso: lo comparten las listas y la descarga de precios (todos los hilos)."""
    global _limiter
    with _limiter_lock:
        if _limiter is None:
            _limiter = RateLimiter(get_settings().eodhd_max_requests_per_minute, 60.0)
        return _limiter


def _token() -> str:
    tok = (get_settings().eodhd_api_token or "").strip()
    if not tok:
        raise EodhdError("falta EODHD_API_TOKEN en .env")
    return tok


def fetch_json(path: str, **params) -> list[dict]:
    token = _token()
    for attempt in range(3):
        limiter().acquire()
        try:
            r = requests.get(f"{BASE}/{path}", params={"api_token": token, "fmt": "json", **params}, timeout=180)
        except requests.RequestException as e:
            raise EodhdError(f"error de red al consultar EODHD ({type(e).__name__})") from None
        if r.status_code != 429:
            break
        limiter().penalize()  # límite por minuto excedido: esperar la ventana completa y reintentar
    if r.status_code != 200:
        raise EodhdError(f"EODHD respondió HTTP {r.status_code}: {r.text[:200].replace(token, '***')}")
    try:
        data = r.json()
    except ValueError:
        raise EodhdError("EODHD no devolvió JSON") from None
    if not isinstance(data, list):
        raise EodhdError("EODHD devolvió un formato inesperado (se esperaba una lista)")
    return data


def _clean(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _val(rec: dict, src: str):
    return rec.get(src) if src.startswith("_") else _clean(rec.get(src))


def _sync(db: Session, model, existing: dict, incoming: dict[str, dict], fields: dict[str, str],
          make: Callable[[str], object], now: datetime) -> dict:
    """Aplica `incoming` (clave -> registro EODHD) sobre `existing` (clave -> fila). Devuelve los conteos."""
    n = {"n_total": len(incoming), "n_new": 0, "n_updated": 0, "n_removed": 0, "n_reappeared": 0}
    for key, rec in incoming.items():
        row = existing.get(key)
        if row is None:
            row = make(key)
            row.first_seen_at = now
            db.add(row)
            n["n_new"] += 1
        else:
            if row.removed_at is not None:
                row.removed_at = None
                n["n_reappeared"] += 1
            elif any(getattr(row, col) != _val(rec, src) for col, src in fields.items()):
                n["n_updated"] += 1
        for col, src in fields.items():
            setattr(row, col, _val(rec, src))
        row.last_seen_at = now
    for key, row in existing.items():
        if key not in incoming and row.removed_at is None:
            row.removed_at = now
            n["n_removed"] += 1
    return n


def sync_exchanges(db: Session, data: list[dict], now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    incoming = {}
    for rec in data:
        code = _clean(rec.get("Code"))
        if code:
            incoming.setdefault(code, rec)
    if not incoming:
        raise EodhdError("EODHD devolvió una lista de bolsas vacía; no se cambió nada")
    for code, rec in VIRTUAL_EXCHANGES.items():
        incoming.setdefault(code, rec)
    existing = {r.code: r for r in db.query(EodhdExchange)}
    n = _sync(db, EodhdExchange, existing, incoming, EXCHANGE_FIELDS, lambda k: EodhdExchange(code=k), now)
    db.add(EodhdFetchLog(kind="exchanges", exchange_code=None, fetched_at=now, **n))
    db.commit()
    return {"fetched_at": now, **n}


def sync_symbols(db: Session, exchange_code: str, active: list[dict], delisted: list[dict] | None = None,
                 now: datetime | None = None) -> dict:
    """`active`: lista normal de EODHD; `delisted`: lista con delisted=1. Si un código viene en ambas, cuenta
    como vigente. Lo que no viene en ninguna se marca `removed_at`."""
    now = now or datetime.now(timezone.utc)
    incoming = {}
    for flag, data in ((False, active), (True, delisted or [])):
        for rec in data:
            code = _clean(rec.get("Code"))
            if code and code not in incoming:  # si EODHD repite un código, queda el primero (vigente)
                incoming[code] = {**rec, "_delisted": flag}
    if not any(_clean(r.get("Code")) for r in active):
        raise EodhdError(f"EODHD devolvió 0 tickers vigentes para {exchange_code}; no se cambió nada")
    existing = {r.code: r for r in db.query(EodhdSymbol).filter(EodhdSymbol.exchange_code == exchange_code)}
    n = _sync(db, EodhdSymbol, existing, incoming, SYMBOL_FIELDS,
              lambda k: EodhdSymbol(exchange_code=exchange_code, code=k), now)
    n["n_delisted"] = sum(1 for r in incoming.values() if r["_delisted"])
    db.add(EodhdFetchLog(kind="symbols", exchange_code=exchange_code, fetched_at=now, **n))
    db.commit()
    return {"fetched_at": now, "exchange_code": exchange_code, **n}


def refresh_exchanges(db: Session) -> dict:
    return sync_exchanges(db, fetch_json("exchanges-list/"))


def refresh_symbols(db: Session, exchange_code: str) -> dict:
    if not EXCHANGE_CODE_RE.match(exchange_code or ""):
        raise EodhdError(f"código de bolsa inválido: {exchange_code!r}")
    if db.get(EodhdExchange, exchange_code) is None and exchange_code in VIRTUAL_EXCHANGES:
        now = datetime.now(timezone.utc)
        row = EodhdExchange(code=exchange_code, first_seen_at=now, last_seen_at=now)
        for col, src in EXCHANGE_FIELDS.items():
            setattr(row, col, _val(VIRTUAL_EXCHANGES[exchange_code], src))
        db.add(row)
        db.flush()
    if db.get(EodhdExchange, exchange_code) is None:
        raise EodhdError(f"la bolsa {exchange_code} no está en la lista; actualice primero las bolsas")
    path = f"exchange-symbol-list/{exchange_code}"
    active = fetch_json(path)
    delisted = fetch_json(path, delisted=1)
    return sync_symbols(db, exchange_code, active, delisted)
