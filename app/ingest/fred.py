"""Cliente de la API de FRED / ALFRED (St. Louis Fed), para el módulo Macro.

- La clave va en FRED_API_KEY (.env) y se lee con get_settings(); nunca se muestra: en los errores se reemplaza
  por ***.
- Límite de FRED: 120 llamadas por minuto por clave. Se respeta con un limitador compartido por el proceso
  (fred_max_requests_per_minute, 100 por omisión).
- Reintentos con espera creciente ante 429, 5xx y errores de red. Un 400 (serie inexistente, parámetro malo) no se
  reintenta.
- Paginación: observations entrega hasta 100.000 filas por llamada; se sigue con offset hasta completar `count`.
- Vintages (ALFRED): con realtime_start=1776-07-04 y realtime_end=9999-12-31 se obtiene cada valor con el período
  en que estuvo vigente; el primer realtime_start de una observación es su fecha de publicación.

Documentación: https://fred.stlouisfed.org/docs/api/fred/
"""
from __future__ import annotations

import threading
import time
from collections import deque
from datetime import date

import requests

from app.config import get_settings

BASE = "https://api.stlouisfed.org/fred"
ALL_START = "1776-07-04"  # inicio de los vintages en ALFRED
ALL_END = "9999-12-31"
PAGE = 100_000  # máximo de observations por llamada
TIMEOUT = 90


class FredError(RuntimeError):
    pass


class FredNotFound(FredError):
    """La serie o el recurso no existe (400 de FRED): no se reintenta."""


def _key() -> str:
    k = get_settings().fred_api_key
    if not k:
        raise FredError("falta FRED_API_KEY en .env (la clave no se muestra)")
    return k


def _mask(text: str) -> str:
    k = get_settings().fred_api_key
    return text.replace(k, "***") if k else text


class _Limiter:
    """Ventana deslizante de 60 s compartida por todos los hilos del proceso."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.calls: deque[float] = deque()

    def wait(self) -> None:
        cap = max(1, get_settings().fred_max_requests_per_minute)
        while True:
            with self.lock:
                now = time.monotonic()
                while self.calls and now - self.calls[0] > 60:
                    self.calls.popleft()
                if len(self.calls) < cap:
                    self.calls.append(now)
                    return
                sleep = 60 - (now - self.calls[0]) + 0.05
            time.sleep(sleep)


_limiter = _Limiter()


class FredClient:
    def __init__(self, session: requests.Session | None = None, retries: int = 4, sleep=time.sleep) -> None:
        self.s = session or requests.Session()
        self.retries = retries
        self.sleep = sleep
        self.calls = 0

    def get(self, path: str, **params) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        last = None
        for i in range(self.retries):
            _limiter.wait()
            self.calls += 1
            try:
                r = self.s.get(f"{BASE}/{path}", params={**params, "api_key": _key(), "file_type": "json"}, timeout=TIMEOUT)
            except requests.RequestException as e:
                last = f"{type(e).__name__}: {_mask(str(e))[:200]}"
                self.sleep(2 * (i + 1))
                continue
            if r.status_code == 200:
                return r.json()
            msg = _mask(r.text[:300])
            if r.status_code == 400:
                raise FredNotFound(f"{path} {params.get('series_id') or params.get('release_id') or ''}: {msg}")
            last = f"HTTP {r.status_code}: {msg}"
            if r.status_code == 429 or r.status_code >= 500:
                self.sleep(10 * (i + 1) if r.status_code == 429 else 3 * (i + 1))
                continue
            raise FredError(f"{path}: {last}")
        raise FredError(f"{path}: sin respuesta tras {self.retries} intentos ({last})")

    # ---- series ------------------------------------------------------------------------------------------------
    def series(self, series_id: str) -> dict:
        """Metadatos: título, unidades, frecuencia, ajuste estacional, last_updated, observation_start…"""
        j = self.get("series", series_id=series_id)
        s = j.get("seriess") or []
        if not s:
            raise FredNotFound(f"series {series_id}: sin metadatos")
        return s[0]

    def release_of(self, series_id: str) -> dict | None:
        j = self.get("series/release", series_id=series_id)
        r = j.get("releases") or []
        return r[0] if r else None

    def vintage_dates(self, series_id: str) -> list[date]:
        out, offset = [], 0
        while True:
            j = self.get("series/vintagedates", series_id=series_id, limit=10_000, offset=offset)
            v = j.get("vintage_dates") or []
            out += [date.fromisoformat(x) for x in v]
            offset += len(v)
            if not v or offset >= int(j.get("count", 0)):
                return out

    def observations(self, series_id: str, *, observation_start: str | None = None, realtime_start: str | None = None,
                     realtime_end: str | None = None) -> list[dict]:
        """Todas las observaciones (pagina con offset). Con realtime_start/end amplios trae los vintages."""
        out, offset = [], 0
        while True:
            j = self.get("series/observations", series_id=series_id, observation_start=observation_start,
                         realtime_start=realtime_start, realtime_end=realtime_end, limit=PAGE, offset=offset, sort_order="asc")
            obs = j.get("observations") or []
            out += obs
            offset += len(obs)
            if not obs or offset >= int(j.get("count", 0)):
                return out

    # ---- calendario ----------------------------------------------------------------------------------------------
    def release_dates(self, release_id: int, start: str, end: str = ALL_END) -> list[date]:
        """Fechas de publicación de un release, incluidas las futuras ya anunciadas."""
        out, offset = [], 0
        while True:
            j = self.get("release/dates", release_id=release_id, realtime_start=start, realtime_end=end, limit=10_000,
                         offset=offset, sort_order="asc", include_release_dates_with_no_data="true")
            v = j.get("release_dates") or []
            out += [date.fromisoformat(x["date"]) for x in v]
            offset += len(v)
            if not v or offset >= int(j.get("count", 0)):
                return out


def parse_value(v: str | None) -> float | None:
    """FRED marca el dato faltante con '.'; se guarda como NULL (la fila se conserva: el faltante es información)."""
    if v is None or v in (".", ""):
        return None
    try:
        return float(v)
    except ValueError:
        return None


def parse_obs(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Filas de FRED -> ({observation_date, realtime_start, realtime_end, value}, filas que no se pudieron leer).
    Las que fallan se devuelven aparte para registrarlas: no se descartan en silencio."""
    out, bad = [], []
    for r in rows:
        try:
            out.append({"observation_date": date.fromisoformat(r["date"]), "realtime_start": date.fromisoformat(r["realtime_start"]),
                        "realtime_end": date.fromisoformat(r["realtime_end"]), "value": parse_value(r.get("value"))})
        except (KeyError, ValueError, TypeError):
            bad.append(r)
    return out, bad
