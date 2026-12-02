"""Precios históricos desde Yahoo Finance guardados en parquet (un archivo por ticker).

Lógica separada del script para poder probarla sin red: la descarga se inyecta como función
`fetch(yahoo_ticker, start) -> DataFrame` (en producción, `yfinance`).

- La conversión nemo -> ticker de Yahoo vive en un CSV editable (`manual_overrides/yahoo_ticker_map.csv`).
- Cada archivo parquet tiene una fila por día con: date, open, high, low, close, adj_close, volume,
  dividends, stock_splits, nemo, yahoo_ticker. `close` es el de Yahoo (ajustado por splits, NO por
  dividendos); `adj_close` está ajustado por splits y dividendos.
- La descarga es incremental. Como `adj_close` cambia hacia atrás cuando hay un dividendo nuevo, si el tramo
  que se traslapa con lo guardado no coincide, se vuelve a bajar el historial completo.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import pandas as pd

from app.extract.dividendos import normalize_nemo

MAP_FIELDS = ["nemo", "yahoo_ticker", "enabled", "note"]
COLUMNS = ["date", "open", "high", "low", "close", "adj_close", "volume", "dividends", "stock_splits"]
STATUS_FIELDS = ["nemo", "yahoo_ticker", "status", "rows", "first_date", "last_date", "mode", "checked_at", "detail"]
OVERLAP_DAYS = 7
REL_TOL = 1e-6
SUFFIX = ".SN"  # Bolsa de Santiago en Yahoo Finance

_YAHOO_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-^=]*$")


class YahooMapError(ValueError):
    """Error en el CSV de conversión."""


def default_yahoo_ticker(nemo: str) -> str:
    """CMPC -> CMPC.SN; los espacios y guiones bajos pasan a guion (SM-CHILE_B -> SM-CHILE-B.SN)."""
    base = re.sub(r"[ _]+", "-", normalize_nemo(nemo).replace("_", "-"))
    return base + SUFFIX


@dataclass(frozen=True)
class MapRow:
    nemo: str
    yahoo_ticker: str
    enabled: bool = True
    note: str = ""


def _truthy(v: str) -> bool:
    return (v or "").strip().lower() not in ("0", "false", "no", "n", "off", "")


def read_map(path: Path) -> list[MapRow]:
    """Lee y valida el CSV. Errores claros con el número de línea; no hay nemos ni tickers repetidos."""
    if not path.exists():
        raise YahooMapError(f"no existe {path}; créelo con: python scripts/yahoo_prices.py init-map")
    rows: list[MapRow] = []
    seen_n: dict[str, int] = {}
    seen_y: dict[str, int] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = {"nemo", "yahoo_ticker"} - set(reader.fieldnames or [])
        if missing:
            raise YahooMapError(f"{path}: faltan columnas {sorted(missing)}")
        for i, r in enumerate(reader, start=2):
            nemo = normalize_nemo(r.get("nemo") or "")
            yt = (r.get("yahoo_ticker") or "").strip().upper()
            if not nemo and not yt:
                continue
            if not nemo or not yt:
                raise YahooMapError(f"{path} línea {i}: nemo y yahoo_ticker son obligatorios")
            if not _YAHOO_RE.match(yt):
                raise YahooMapError(f"{path} línea {i}: yahoo_ticker '{yt}' tiene caracteres no válidos")
            if nemo in seen_n:
                raise YahooMapError(f"{path} línea {i}: nemo {nemo} repetido (línea {seen_n[nemo]})")
            if yt in seen_y:
                raise YahooMapError(f"{path} línea {i}: yahoo_ticker {yt} repetido (línea {seen_y[yt]})")
            seen_n[nemo], seen_y[yt] = i, i
            rows.append(MapRow(nemo, yt, _truthy(r.get("enabled", "1")) if r.get("enabled") not in (None, "") else True,
                               (r.get("note") or "").strip()))
    return rows


def write_map(path: Path, rows: list[MapRow]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=MAP_FIELDS)
        w.writeheader()
        for r in sorted(rows, key=lambda x: x.nemo):
            w.writerow({"nemo": r.nemo, "yahoo_ticker": r.yahoo_ticker, "enabled": 1 if r.enabled else 0, "note": r.note})


def extend_map(existing: list[MapRow], nemos: list[str]) -> tuple[list[MapRow], list[str]]:
    """Agrega los nemos que faltan con la conversión por defecto, sin tocar las filas existentes (que pueden
    estar editadas a mano). Devuelve (filas, nemos agregados)."""
    have_n = {r.nemo for r in existing}
    have_y = {r.yahoo_ticker for r in existing}
    out, added = list(existing), []
    for raw in nemos:
        n = normalize_nemo(raw)
        if not n or n in have_n:
            continue
        yt = default_yahoo_ticker(n)
        if n.endswith("-OSA"):  # opciones de suscripción: no cotizan como serie propia en Yahoo
            out.append(MapRow(n, yt, False, "OSA: no suele existir en Yahoo; habilitar solo si se verifica"))
            have_y.add(yt)
        elif yt in have_y:  # dos nemos darían el mismo ticker: se agrega deshabilitado para revisar
            out.append(MapRow(n, yt + "?", False, f"colisión con otro nemo: revisar ({yt})"))
            have_y.add(yt + "?")
        else:
            out.append(MapRow(n, yt))
            have_y.add(yt)
        have_n.add(n)
        added.append(n)
    return out, added


# --------------------------------------------------------------------------- datos


def normalize_frame(df: pd.DataFrame, nemo: str, yahoo_ticker: str) -> pd.DataFrame:
    """DataFrame de yfinance (índice fecha; columnas Open, High, ...) al esquema de COLUMNS + nemo + yahoo_ticker."""
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=COLUMNS + ["nemo", "yahoo_ticker"])
    d = df.copy()
    idx = pd.to_datetime(d.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    d.index = idx.normalize()
    d = d.rename(columns={
        "Open": "open", "High": "high", "Low": "low", "Close": "close", "Adj Close": "adj_close",
        "Volume": "volume", "Dividends": "dividends", "Stock Splits": "stock_splits",
    })
    if "adj_close" not in d.columns:
        d["adj_close"] = d["close"]
    for c in ("dividends", "stock_splits"):
        if c not in d.columns:
            d[c] = 0.0
    d["date"] = d.index.date
    d = d[~pd.Index(d["date"]).duplicated(keep="last")]
    d = d.dropna(subset=["close"])
    d["volume"] = d["volume"].fillna(0).astype("int64")
    for c in ("open", "high", "low", "close", "adj_close", "dividends", "stock_splits"):
        d[c] = d[c].astype("float64")
    d["nemo"], d["yahoo_ticker"] = nemo, yahoo_ticker
    return d[COLUMNS + ["nemo", "yahoo_ticker"]].sort_values("date").reset_index(drop=True)


def overlap_matches(stored: pd.DataFrame, fresh: pd.DataFrame) -> bool:
    """True si en las fechas comunes close y adj_close coinciden (si no, hubo ajuste y hay que rehacer todo).
    La última fecha guardada no se compara: si se bajó con el mercado abierto su cierre era parcial."""
    if stored.empty or fresh.empty:
        return True
    stored = stored[stored["date"] < max(stored["date"])]
    m = stored.merge(fresh, on="date", suffixes=("_a", "_b"))
    if m.empty:
        return True
    for c in ("close", "adj_close"):
        a, b = m[f"{c}_a"].to_numpy(), m[f"{c}_b"].to_numpy()
        if ((abs(a - b) > REL_TOL * abs(a).clip(min=1e-12))).any():
            return False
    return True


def merge_frames(stored: pd.DataFrame, fresh: pd.DataFrame) -> pd.DataFrame:
    """Une lo guardado con lo nuevo; en fechas repetidas gana lo nuevo."""
    if stored.empty:
        return fresh.reset_index(drop=True)
    if fresh.empty:
        return stored.reset_index(drop=True)
    both = pd.concat([stored, fresh], ignore_index=True)
    both = both.drop_duplicates(subset="date", keep="last").sort_values("date")
    return both.reset_index(drop=True)


def parquet_path(out_dir: Path, nemo: str) -> Path:
    safe = re.sub(r"[^A-Z0-9._-]", "_", nemo.upper())
    return out_dir / f"{safe}.parquet"


def read_stored(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path) if path.exists() else pd.DataFrame(columns=COLUMNS + ["nemo", "yahoo_ticker"])


def write_parquet(path: Path, df: pd.DataFrame) -> None:
    """Escritura atómica: archivo temporal y renombrar, para no dejar un parquet a medias."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".parquet.tmp")
    df.to_parquet(tmp, index=False)
    tmp.replace(path)


@dataclass
class Result:
    nemo: str
    yahoo_ticker: str
    status: str  # ok | no_data | error | skipped
    rows: int = 0
    first_date: str = ""
    last_date: str = ""
    mode: str = ""  # full | incremental | up_to_date
    detail: str = ""


def update_ticker(row: MapRow, out_dir: Path, fetch: Callable[[str, date | None], pd.DataFrame], *,
                  full: bool = False, start: date | None = None, today: date | None = None) -> Result:
    """Baja y guarda un ticker. `fetch(yahoo_ticker, start)` devuelve el DataFrame de yfinance (start None =
    todo el historial)."""
    today = today or date.today()
    path = parquet_path(out_dir, row.nemo)
    stored = pd.DataFrame(columns=COLUMNS + ["nemo", "yahoo_ticker"])
    if path.exists() and not full:
        try:
            stored = read_stored(path)
        except Exception as e:  # archivo dañado: se rehace completo
            stored = pd.DataFrame(columns=COLUMNS + ["nemo", "yahoo_ticker"])
            full = True
            note = f"parquet ilegible ({e}); se rehace"
        else:
            note = ""
    else:
        note = ""
    try:
        if stored.empty:
            fresh = normalize_frame(fetch(row.yahoo_ticker, start), row.nemo, row.yahoo_ticker)
            mode = "full"
            merged = fresh
        else:
            last = max(stored["date"])
            if last >= today:
                return Result(row.nemo, row.yahoo_ticker, "ok", len(stored), str(min(stored["date"])), str(last),
                              "up_to_date")
            since = last - timedelta(days=OVERLAP_DAYS)
            fresh = normalize_frame(fetch(row.yahoo_ticker, since), row.nemo, row.yahoo_ticker)
            if overlap_matches(stored, fresh):
                merged, mode = merge_frames(stored, fresh), "incremental"
            else:
                fresh = normalize_frame(fetch(row.yahoo_ticker, start), row.nemo, row.yahoo_ticker)
                merged, mode = fresh, "full"
                note = (note + "; " if note else "") + "ajuste detectado en lo ya guardado: historial rehecho"
    except Exception as e:
        return Result(row.nemo, row.yahoo_ticker, "error", detail=f"{type(e).__name__}: {e}")
    if merged.empty:
        return Result(row.nemo, row.yahoo_ticker, "no_data", detail=note or "Yahoo no devolvió datos")
    write_parquet(path, merged)
    return Result(row.nemo, row.yahoo_ticker, "ok", len(merged), str(min(merged["date"])), str(max(merged["date"])),
                  mode, note)


def write_status(path: Path, results: list[Result]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=STATUS_FIELDS)
        w.writeheader()
        for r in results:
            w.writerow({"nemo": r.nemo, "yahoo_ticker": r.yahoo_ticker, "status": r.status, "rows": r.rows,
                        "first_date": r.first_date, "last_date": r.last_date, "mode": r.mode, "checked_at": now,
                        "detail": r.detail})
