#!/usr/bin/env python
"""Descarga precios de Yahoo Finance y los guarda en parquet (un archivo por ticker).

    python scripts/yahoo_prices.py init-map                  # crea/amplía el CSV de conversión desde la base
    python scripts/yahoo_prices.py download                  # todos los habilitados (incremental)
    python scripts/yahoo_prices.py download --tickers CMPC,BCI
    python scripts/yahoo_prices.py download --full           # rehace el historial completo
    python scripts/yahoo_prices.py status                    # qué hay guardado

El CSV de conversión (manual_overrides/yahoo_ticker_map.csv) tiene: nemo, yahoo_ticker, enabled, note.
`init-map` solo agrega los nemos que faltan, con la regla NEMO -> NEMO.SN, sin tocar lo editado a mano.
No escribe en la base de datos (solo la lee para armar el CSV).
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.store.yahoo_prices import (  # noqa: E402
    COLUMNS,
    MapRow,
    YahooMapError,
    extend_map,
    parquet_path,
    read_map,
    read_stored,
    update_ticker,
    write_map,
    write_status,
)

DEFAULT_MAP = ROOT / "manual_overrides" / "yahoo_ticker_map.csv"
DEFAULT_OUT = ROOT / "data" / "yahoo_prices"


def _yfinance_fetch(yahoo_ticker: str, start: date | None):
    import yfinance as yf

    kwargs = {"auto_adjust": False, "actions": True}
    if start is not None:
        kwargs["start"] = start.isoformat()
    else:
        kwargs["period"] = "max"
    return yf.Ticker(yahoo_ticker).history(**kwargs)


def _db_nemos(only_with_prices: bool) -> list[str]:
    from sqlalchemy import text

    from app.db import SessionLocal

    db = SessionLocal()
    try:
        if only_with_prices:
            q = "select distinct s.nemo from stocks s join prices p on p.stock_id = s.id order by 1"
        else:
            q = "select nemo from stocks order by 1"
        return [r[0] for r in db.execute(text(q))]
    finally:
        db.close()


def cmd_init_map(a) -> int:
    path = Path(a.map)
    existing = read_map(path) if path.exists() else []
    rows, added = extend_map(existing, _db_nemos(only_with_prices=not a.all_stocks))
    write_map(path, rows)
    print(f"{path}: {len(rows)} filas ({len(added)} agregadas, {len(existing)} ya existentes sin tocar)")
    flagged = [r for r in rows if not r.enabled and r.note.startswith("colisión")]
    for r in flagged:
        print(f"  revisar: {r.nemo} -> {r.yahoo_ticker} ({r.note})")
    print("Revise el CSV: los tickers de Yahoo de series (A, B, ...) pueden no seguir la regla NEMO.SN.")
    return 0


def cmd_download(a) -> int:
    rows = read_map(Path(a.map))
    wanted = {t.strip().upper().replace(" ", "_") for t in a.tickers.split(",")} if a.tickers else None
    todo: list[MapRow] = [r for r in rows if r.enabled and (wanted is None or r.nemo in wanted or r.yahoo_ticker in wanted)]
    if wanted:
        known = {r.nemo for r in rows} | {r.yahoo_ticker for r in rows}
        unknown = sorted(wanted - known)
        if unknown:
            print(f"no están en el CSV de conversión: {', '.join(unknown)}", file=sys.stderr)
            return 2
    if not todo:
        print("nada que descargar (¿todos deshabilitados?)")
        return 0
    start = date.fromisoformat(a.start) if a.start else None
    out = Path(a.out)
    results = []
    for i, row in enumerate(todo, start=1):
        res = update_ticker(row, out, _yfinance_fetch, full=a.full, start=start)
        results.append(res)
        extra = f" [{res.mode}] {res.rows} filas {res.first_date}..{res.last_date}" if res.status == "ok" else f" {res.detail}"
        print(f"{i}/{len(todo)} {row.nemo} ({row.yahoo_ticker}): {res.status}{extra}", flush=True)
        if i < len(todo) and a.sleep:
            time.sleep(a.sleep)
    write_status(out / "_status.csv", results)
    bad = [r for r in results if r.status != "ok"]
    print(f"listo: {len(results) - len(bad)} ok, {len(bad)} sin datos o con error (ver {out / '_status.csv'})")
    return 0 if not bad else 1


def cmd_status(a) -> int:
    rows = read_map(Path(a.map))
    out = Path(a.out)
    n = 0
    for r in rows:
        p = parquet_path(out, r.nemo)
        if not p.exists():
            continue
        df = read_stored(p)
        n += 1
        print(f"{r.nemo:<14} {r.yahoo_ticker:<12} {len(df):>6} filas {min(df['date'])}..{max(df['date'])}")
    print(f"{n} de {len(rows)} tickers del CSV con parquet en {out}  (columnas: {', '.join(COLUMNS)})")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--map", default=str(DEFAULT_MAP), help="CSV de conversión nemo -> ticker Yahoo")
    p.add_argument("--out", default=str(DEFAULT_OUT), help="carpeta de los parquet")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init-map")
    s.add_argument("--all-stocks", action="store_true", help="incluir tickers sin precios en la base")
    s = sub.add_parser("download")
    s.add_argument("--tickers", help="lista separada por comas (nemo o ticker Yahoo)")
    s.add_argument("--full", action="store_true", help="rehacer el historial completo")
    s.add_argument("--start", help="fecha inicial YYYY-MM-DD (por defecto, todo el historial)")
    s.add_argument("--sleep", type=float, default=1.0, help="segundos entre tickers (evita el límite de Yahoo)")
    sub.add_parser("status")
    a = p.parse_args(argv)
    try:
        return {"init-map": cmd_init_map, "download": cmd_download, "status": cmd_status}[a.cmd](a)
    except YahooMapError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
