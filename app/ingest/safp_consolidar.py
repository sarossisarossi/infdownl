"""Consolida los p*.txt de preciosSafp en un único parquet, solo con los tipos de instrumento elegidos.

Los tipos (columna 2) se detectan en el archivo más reciente: se incluyen los que tienen más de
MIN_COUNT filas, y la lista se guarda en preciosSafp/_tipos.json (la inspección inicial). Las corridas
siguientes usan esa lista guardada, aunque el archivo nuevo traiga otros tipos.

Uso (línea de comandos, desde la raíz del proyecto):
    python -m app.ingest.safp_consolidar --detect        # solo detecta y guarda los tipos
    python -m app.ingest.safp_consolidar                 # consolida todo -> preciosSafp/safp_precios.parquet
    python -m app.ingest.safp_consolidar --incremental   # agrega solo los días que faltan en el parquet
El job diario `safp_download` llama a `consolidate(incremental=True)` tras la descarga.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

SRC = Path(__file__).resolve().parent.parent.parent / "preciosSafp"
TIPOS_FILE = SRC / "_tipos.json"
OUT = SRC / "safp_precios.parquet"
MIN_COUNT = 10
# El formato no trae encabezado; col5-col8 sin significado confirmado, por eso nombres neutros.
COLS = ["nemo", "tipo", "moneda", "precio", "c5", "c6", "c7", "c8"]


def daily_files() -> list[Path]:
    return sorted(p for p in SRC.glob("p[0-9]*.txt"))


def read_day(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, sep=";", header=None, names=COLS, encoding="latin-1", dtype=str,
                     keep_default_na=False)
    df["fecha"] = pd.to_datetime(path.stem[1:], format="%Y%m%d")
    return df


def detect() -> list[str]:
    last = daily_files()[-1]
    counts = read_day(last)["tipo"].value_counts()
    tipos = sorted(counts[counts > MIN_COUNT].index)
    TIPOS_FILE.write_text(json.dumps({"fuente": last.name, "min_count": MIN_COUNT, "conteo": counts.to_dict(),
                                      "tipos": tipos}, indent=2, ensure_ascii=False))
    print(f"{last.name}: {counts.to_dict()}\n-> tipos guardados: {tipos}")
    return tipos


def num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.str.strip().str.replace(",", ".", regex=False), errors="coerce")


def consolidate(incremental: bool = False, say=print) -> int:
    """Devuelve la cantidad de filas nuevas agregadas (o totales si no es incremental)."""
    if not TIPOS_FILE.exists():
        detect()
    tipos = json.loads(TIPOS_FILE.read_text())["tipos"]

    files = daily_files()
    old = None
    if incremental and OUT.exists():
        old = pd.read_parquet(OUT)
        have = set(old["fecha"].unique())
        files = [f for f in files if pd.Timestamp(f.stem[1:]) not in have]
        if not files:
            say("parquet SAFP al día; nada que agregar")
            return 0
    parts = []
    for i, f in enumerate(files, 1):
        d = read_day(f)
        parts.append(d[d["tipo"].isin(tipos)])
        if i % 500 == 0:
            say(f"{i}/{len(files)}")
    if not parts:
        say("nada que consolidar")
        return 0
    new = pd.concat(parts, ignore_index=True)
    for c in ("precio", "c5", "c6", "c7"):
        new[c] = num(new[c])
    df = pd.concat([old, new], ignore_index=True) if old is not None else new
    df["tipo"] = df["tipo"].astype("category")
    df["moneda"] = df["moneda"].astype("category")
    df = df.sort_values(["tipo", "nemo", "fecha"]).reset_index(drop=True)
    tmp = OUT.with_suffix(".parquet.tmp")
    df.to_parquet(tmp, index=False, compression="zstd")
    tmp.replace(OUT)
    say(f"{len(df):,} filas ({len(new):,} nuevas), {df['fecha'].min().date()}..{df['fecha'].max().date()} "
        f"-> {OUT.name} ({OUT.stat().st_size / 1e6:.1f} MB)")
    return len(new)


def parquet_info() -> dict:
    """Resumen del parquet consolidado, leyendo solo la columna fecha y los metadatos (barato)."""
    if not OUT.exists():
        return {"exists": False, "rows": 0, "last_date": None, "size_mb": 0.0, "tipos": []}
    import pyarrow.parquet as pq

    pf = pq.ParquetFile(OUT)
    fechas = pf.read(columns=["fecha"]).column("fecha")
    import pyarrow.compute as pc

    last = pc.max(fechas).as_py()
    tipos = json.loads(TIPOS_FILE.read_text())["tipos"] if TIPOS_FILE.exists() else []
    return {"exists": True, "rows": pf.metadata.num_rows, "last_date": last.date() if last else None,
            "size_mb": round(OUT.stat().st_size / 1e6, 1), "tipos": tipos}


def list_nemos(tipo: str = "ACC") -> list[str]:
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    if not OUT.exists():
        return []
    t = pq.read_table(OUT, columns=["nemo"], filters=[("tipo", "=", tipo)])
    return sorted(pc.unique(t.column("nemo")).to_pylist())


def prices(nemo: str, tipo: str = "ACC") -> list[dict]:
    """Historia completa de un nemo (ordenada por fecha). Un nemo puede repetirse el mismo día con
    otra moneda; se devuelven todas las filas."""
    import pyarrow.parquet as pq

    if not OUT.exists():
        return []
    t = pq.read_table(OUT, columns=["fecha", "moneda", "precio", "c5", "c6", "c7", "c8"],
                      filters=[("tipo", "=", tipo), ("nemo", "=", nemo)])
    df = t.to_pandas().sort_values("fecha")
    df["fecha"] = df["fecha"].dt.date
    df["moneda"] = df["moneda"].astype(str)
    return df.astype(object).where(df.notna(), None).to_dict("records")


def all_prices(tipo: str = "ACC") -> dict[str, list[dict]]:
    """Historia de todos los nemos de un tipo en una sola lectura: {nemo: filas ordenadas por fecha}."""
    import pyarrow.parquet as pq

    if not OUT.exists():
        return {}
    t = pq.read_table(OUT, columns=["nemo", "fecha", "moneda", "precio", "c5", "c6", "c7", "c8"],
                      filters=[("tipo", "=", tipo)])
    df = t.to_pandas().sort_values(["nemo", "fecha"])
    df["fecha"] = df["fecha"].dt.date
    df["moneda"] = df["moneda"].astype(str)
    df = df.astype(object).where(df.notna(), None)
    return {n: g.drop(columns="nemo").to_dict("records") for n, g in df.groupby("nemo", sort=True)}


def price_series(tipo: str = "ACC") -> dict[str, list[dict]]:
    """Como all_prices pero solo fecha/precio y sin filas sin precio: lectura liviana para recorrer todos los nemos."""
    import pyarrow.parquet as pq

    if not OUT.exists():
        return {}
    df = pq.read_table(OUT, columns=["nemo", "fecha", "precio"], filters=[("tipo", "=", tipo)]).to_pandas()
    df = df[df["precio"].notna()].sort_values(["nemo", "fecha"])
    return {n: [{"fecha": f, "precio": p} for f, p in zip(g["fecha"].dt.date, g["precio"].tolist())]
            for n, g in df.groupby("nemo", sort=True)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--detect", action="store_true")
    ap.add_argument("--incremental", action="store_true")
    a = ap.parse_args()
    if a.detect:
        detect()
        return 0
    consolidate(a.incremental)
    return 0


if __name__ == "__main__":
    sys.exit(main())
