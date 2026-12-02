#!/usr/bin/env python
"""Descarga la historia completa de precios diarios (eodhd.eod_price) o de dividendos (--div, eodhd.dividend)
de EODHD.

Mismo código que las pestañas EODHD › Descarga precios / Descarga dividendos. El token se lee de EODHD_API_TOKEN (.env); nunca se imprime.
Cada ticker es una llamada a la API.

    PYTHONPATH=. .venv/bin/python scripts/eodhd_eod.py SN CMPC BCI          # tickers elegidos
    PYTHONPATH=. .venv/bin/python scripts/eodhd_eod.py SN --scope active    # todos los vigentes de SN
    PYTHONPATH=. .venv/bin/python scripts/eodhd_eod.py SN --scope delisted --skip-downloaded
    PYTHONPATH=. .venv/bin/python scripts/eodhd_eod.py SN --div --scope active    # dividendos
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal  # noqa: E402
from app.ingest.eodhd import EodhdError  # noqa: E402
from app.ingest.eodhd_eod import download_many, select_codes  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("exchange", help="código de bolsa EODHD (SN, US, …)")
    ap.add_argument("codes", nargs="*", help="tickers; si no se dan, usar --scope")
    ap.add_argument("--scope", choices=["active", "delisted", "all"])
    ap.add_argument("--skip-downloaded", action="store_true", help="saltar los que ya tienen descarga exitosa")
    ap.add_argument("--div", action="store_true", help="dividendos en vez de precios")
    ap.add_argument("--yes", action="store_true", help="no pedir confirmación para más de 20 tickers")
    a = ap.parse_args(argv)
    if not a.codes and not a.scope:
        ap.error("indique tickers o --scope")
    codes = a.codes
    kind = "div" if a.div else "eod"
    if not codes:
        db = SessionLocal()
        try:
            codes = select_codes(db, a.exchange, a.scope, a.skip_downloaded, kind=kind)
        finally:
            db.close()
    print(f"{a.exchange}: {len(codes)} tickers, {'dividendos' if a.div else 'precios'} "
          f"({len(codes)} llamadas a la API)")
    if len(codes) > 20 and not a.yes and input("¿Continuar? [s/N] ").strip().lower() not in ("s", "si", "sí", "y"):
        return 1
    try:
        download_many(SessionLocal, a.exchange, codes, kind=kind)
    except EodhdError as e:
        print(f"detenido: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
