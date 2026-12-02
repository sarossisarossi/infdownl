#!/usr/bin/env python
"""Validación (solo lectura) de la cobertura de EODHD para la Bolsa de Santiago.

Lee el token de la variable EODHD_API_TOKEN (entorno o archivo .env; nunca se imprime) y:
  1. busca CMPC en EODHD y muestra los resultados de la bolsa SN;
  2. baja la lista de símbolos de SN (vigentes y deslistados) y la compara con el CSV de conversión;
  3. para CMPC, BCI y CHILE baja el historial y lo compara con los precios de los boletines de la base
     (el cierre crudo debería coincidir, también en tickers con liberadas).
No escribe en la base ni guarda archivos.

    python scripts/eodhd_check.py [--tickers CMPC,BCI,CHILE]
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import requests  # noqa: E402

BASE = "https://eodhd.com/api"


def load_token() -> str | None:
    tok = os.environ.get("EODHD_API_TOKEN")
    if tok:
        return tok.strip()
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("EODHD_API_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    return None


def get(path: str, token: str, **params):
    """GET que nunca deja el token en un mensaje de error."""
    try:
        r = requests.get(f"{BASE}/{path}", params={"api_token": token, "fmt": "json", **params}, timeout=60)
    except requests.RequestException as e:
        raise RuntimeError(f"error de red en {path}: {type(e).__name__}") from None
    if r.status_code != 200:
        raise RuntimeError(f"{path}: HTTP {r.status_code} {r.text[:120].replace(token, '***')}")
    return r.json()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tickers", default="CMPC,BCI,CHILE")
    a = ap.parse_args(argv)
    token = load_token()
    if not token:
        print("Falta EODHD_API_TOKEN: agréguelo a .env (EODHD_API_TOKEN=...) sin pegarlo en el chat.", file=sys.stderr)
        return 2

    print("== 1. búsqueda de CMPC ==")
    for r in get("search/CMPC", token, limit=15):
        print(f"  {r.get('Code')}.{r.get('Exchange')}  {r.get('Name')}  ({r.get('Country')}, {r.get('Currency')})")

    print("\n== 2. símbolos de SN vs CSV de conversión ==")
    live = get("exchange-symbol-list/SN", token)
    dead = get("exchange-symbol-list/SN", token, delisted=1)
    codes = {x["Code"].upper() for x in live} | {x["Code"].upper() for x in dead}
    print(f"  SN: {len(live)} vigentes, {len(dead)} deslistados")
    for title, items in (("VIGENTES", live), ("DESLISTADOS", dead)):
        print(f"\n  -- {title} ({len(items)}) --")
        for x in sorted(items, key=lambda i: i["Code"]):
            print(f"  {x['Code']:<14} {str(x.get('Type') or ''):<14} {str(x.get('Currency') or ''):<4} {x.get('Name')}")
    print()
    from app.store.yahoo_prices import read_map

    rows = [r for r in read_map(ROOT / "manual_overrides" / "yahoo_ticker_map.csv") if r.enabled]
    found = [r for r in rows if r.yahoo_ticker.removesuffix(".SN") in codes]
    missing = [r.nemo for r in rows if r.yahoo_ticker.removesuffix(".SN") not in codes]
    print(f"  del CSV (habilitados): {len(found)} de {len(rows)} existen con la regla NEMO.SN")
    print(f"  sin coincidencia (primeros 40): {', '.join(missing[:40])}")

    print("\n== 3. historial y comparación con boletines ==")
    from sqlalchemy import text

    from app.db import SessionLocal

    db = SessionLocal()
    try:
        for nemo in [t.strip().upper() for t in a.tickers.split(",") if t.strip()]:
            try:
                data = get(f"eod/{nemo}.SN", token, **{"from": "1990-01-01"})
            except RuntimeError as e:
                print(f"  {nemo}: {e}")
                continue
            df = pd.DataFrame(data)
            if df.empty:
                print(f"  {nemo}: sin datos")
                continue
            df["date"] = pd.to_datetime(df["date"]).dt.date
            print(f"  {nemo}.SN: {len(df)} filas {df['date'].min()}..{df['date'].max()}")
            if (df["date"].max() - df["date"].min()).days < 400:
                print("    OJO: menos de ~1 año de historial; el plan podría limitar la profundidad")
            q = text("select p.business_date as date, p.cierre from prices p join stocks s on s.id=p.stock_id "
                     "where s.nemo=:n and p.cierre>0")
            b = pd.DataFrame(db.execute(q, {"n": nemo}).all(), columns=["date", "cierre"])
            m = b.merge(df[["date", "close", "adjusted_close"]], on="date")
            if m.empty:
                print("    sin fechas comunes con los boletines")
                continue
            rel = (m["close"] / m["cierre"] - 1).abs()
            print(f"    contra boletines: {len(m)} días; close coincide (<0,5 %) en {(rel < 0.005).mean() * 100:.1f} %")
            bad = m[rel >= 0.005].head(3)
            if len(bad):
                print("    ejemplos que no coinciden:\n" + bad.to_string(index=False))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
