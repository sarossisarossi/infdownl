"""Pestañas AFP → Consolidar / Consultar: lo que usan la API y el job, sobre el código de consolidación
(`update.py`) y de extracción (`extract.py`) traído de AfpBdPython.

Los archivos de origen (`<afp_root>/chistAFP*`) nunca se modifican. El parquet consolidado, sus partes y el
manifest viven en `<afp_root>/output`, igual que cuando se corría por línea de comandos."""
from __future__ import annotations

import io
import threading
from collections.abc import Iterator
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from app.afp.discovery import find_source_folders
from app.afp.extract import FILTER_COLUMNS, FilterError, build_filter, distinct_values
from app.afp.update import classify_files, load_manifest, manifest_path
from app.config import get_settings

EXCEL_MAX_ROWS = 1_048_575
PREVIEW_COLUMNS = ["fecha", "afp", "tipo_de_fondo", "tipo_de_instrumento", "nemotecnico_del_instrumento",
                   "nombre_del_emisor", "nacionalidad_del_emisor", "unidad_de_reajuste_de_moneda", "unidades",
                   "precio", "inversion", "grupo_economico"]
TEXT_COLUMNS = ["nemotecnico_del_instrumento", "nombre_del_emisor"]


def paths() -> tuple[Path, Path]:
    s = get_settings()
    return s.afp_root, s.afp_root / "output" / "consolidado_afp.parquet"


def report_path(output: Path) -> Path:
    return output.with_suffix(output.suffix + ".report.json")


# ----------------------------------------------- copia solo acciones nacionales
ACC = "ACC"


def acc_path(output: Path) -> Path:
    """Copia de consolidado_afp.parquet con solo tipo_de_instrumento = ACC (~2 % de las filas, ~35x más rápida)."""
    return output.with_name(output.stem + "_acc.parquet")


def acc_up_to_date(output: Path) -> bool:
    acc = acc_path(output)
    return output.exists() and acc.exists() and acc.stat().st_mtime_ns >= output.stat().st_mtime_ns


def build_acc_subset(output: Path) -> int:
    """Rearma la copia ACC desde el parquet consolidado (escritura a temporal + reemplazo). Devuelve las filas."""
    acc, tmp = acc_path(output), acc_path(output).with_suffix(".parquet.tmp")
    table = ds.dataset(str(output), format="parquet").to_table(filter=ds.field("tipo_de_instrumento") == ACC)
    pq.write_table(table, str(tmp), compression="snappy")
    tmp.replace(acc)
    return table.num_rows


_acc_lock = threading.Lock()


def _dataset_for(output: Path, instrumento: list[str] | None) -> ds.Dataset:
    """Si el filtro es exactamente ACC usa la copia ACC (la rearma si quedó atrás del parquet grande)."""
    if instrumento and [i.upper() for i in instrumento] == [ACC] and output.exists():
        with _acc_lock:
            if not acc_up_to_date(output):
                build_acc_subset(output)
        return ds.dataset(str(acc_path(output)), format="parquet")
    return _dataset(output)


# ------------------------------------------------------------------ estado
def status() -> dict:
    """Carpetas de origen, archivos nuevos/modificados respecto del manifest y datos del parquet."""
    root, output = paths()
    out: dict = {"root": str(root), "output": str(output), "root_exists": root.is_dir(), "folders": [],
                 "files": [], "missing": [], "pending": 0, "parquet": None, "history": []}
    if not root.is_dir():
        return out
    out["folders"] = [f.name for f in find_source_folders(root)]
    manifest = load_manifest(output)
    plan = classify_files(root, manifest)
    for item in plan["items"]:
        known = manifest["files"].get(item["key"])
        out["files"].append({
            "key": item["key"], "status": item["status"], "size_mb": round(item["size"] / 1e6, 1),
            "rows": known["entry"]["row_count"] if known else None,
            "processed_at": known.get("processed_at") if known else None,
        })
    out["missing"] = plan["missing"]
    out["pending"] = sum(1 for i in plan["items"] if i["status"] != "unchanged")
    out["history"] = list(reversed(manifest.get("history", [])))[:10]
    if output.exists():
        meta = pq.read_metadata(output)
        fechas = _date_range(output)
        out["parquet"] = {"rows": meta.num_rows, "size_mb": round(output.stat().st_size / 1e6, 1),
                          "modified": output.stat().st_mtime, "first_date": fechas[0], "last_date": fechas[1],
                          "manifest": str(manifest_path(output)), "acc_up_to_date": acc_up_to_date(output)}
    return out


# ------------------------------------------------- catálogo (con caché por mtime)
_cache_lock = threading.Lock()
_cache: dict = {"key": None, "values": None}


def _dataset(output: Path) -> ds.Dataset:
    if not output.exists():
        raise FileNotFoundError(f"no existe el parquet consolidado: {output}. Primero hay que consolidar.")
    return ds.dataset(str(output), format="parquet")


def _date_range(output: Path) -> tuple[str | None, str | None]:
    fechas = values()["fechas"]
    return (fechas[0], fechas[-1]) if fechas else (None, None)


def values() -> dict:
    """Valores válidos de cada filtro y fechas disponibles. Se recalcula solo si el parquet cambió."""
    _, output = paths()
    key = (str(output), output.stat().st_mtime_ns) if output.exists() else None
    with _cache_lock:
        if _cache["key"] == key and _cache["values"] is not None:
            return _cache["values"]
        dataset = _dataset(output)
        vals = {name: distinct_values(dataset, col) for name, col in FILTER_COLUMNS.items()}
        fechas = pc.unique(dataset.to_table(columns=["fecha"])["fecha"]).to_pylist()
        vals["fechas"] = [d.isoformat() for d in sorted(fechas) if d is not None]
        _cache.update(key=key, values=vals)
        return vals


# ------------------------------------------------------------------ consulta
def _join(v: list[str] | None) -> str | None:
    return ";".join(v) if v else None


def build_expression(dataset: ds.Dataset, afp: list[str] | None, fondo: list[str] | None,
                     instrumento: list[str] | None, fecha: str | None, texto: str | None):
    """Filtros de extract.py (AND entre campos, OR dentro de uno; comodines * y ?) más búsqueda de texto en
    nemotécnico o nombre del emisor (sin distinguir mayúsculas)."""
    expr, described = build_filter(dataset, afp=_join(afp), fondo=_join(fondo), instrumento=_join(instrumento),
                                   fecha=fecha or None)
    if texto and texto.strip():
        t = texto.strip()
        hit = None
        for col in TEXT_COLUMNS:
            one = pc.match_substring(ds.field(col), t, ignore_case=True)
            hit = one if hit is None else (hit | one)
        expr = hit if expr is None else (expr & hit)
        described["texto"] = [t]
    return expr, described


def query(afp=None, fondo=None, instrumento=None, fecha=None, texto=None, limit: int = 200) -> dict:
    _, output = paths()
    dataset = _dataset_for(output, instrumento)
    expr, described = build_expression(dataset, afp, fondo, instrumento, fecha, texto)
    table = dataset.to_table(columns=["afp", "fecha", "inversion"], filter=expr)
    total = table.num_rows
    # La inversión es un saldo a fin de mes (pesos chilenos): no se suma entre meses. Se informa el total del
    # último mes del período, el del primero y el promedio de los totales mensuales.
    out = {"filters": described, "rows": total, "months": [], "inversion_last": None, "inversion_first": None,
           "inversion_avg": None, "by_afp": [], "excel_limit": EXCEL_MAX_ROWS}
    if total:
        table = table.append_column("mes", pc.strftime(table["fecha"], format="%Y-%m"))
        per_month = {r["mes"]: r["inversion_sum"] or 0.0
                     for r in table.group_by(["mes"]).aggregate([("inversion", "sum")]).to_pylist()}
        months = sorted(per_month)
        first, last = months[0], months[-1]
        out.update(months=months, inversion_last=per_month[last], inversion_first=per_month[first],
                   inversion_avg=sum(per_month.values()) / len(months))
        by: dict[str, dict] = {}
        for r in table.group_by(["afp", "mes"]).aggregate([("inversion", "sum"), ("afp", "count")]).to_pylist():
            a = by.setdefault(r["afp"], {"afp": r["afp"], "filas": 0, "sum": 0.0, "last": None, "first": None})
            a["filas"] += r["afp_count"]
            a["sum"] += r["inversion_sum"] or 0.0
            if r["mes"] == last:
                a["last"] = r["inversion_sum"]
            if r["mes"] == first:
                a["first"] = r["inversion_sum"]
        # promedio sobre todos los meses del período: un mes sin posición cuenta como 0
        out["by_afp"] = sorted(({"afp": a["afp"], "filas": a["filas"], "inversion_last": a["last"],
                                 "inversion_first": a["first"], "inversion_avg": a["sum"] / len(months)}
                                for a in by.values()),
                               key=lambda r: (-(r["inversion_last"] or 0), -r["inversion_avg"]))
    preview = dataset.scanner(columns=PREVIEW_COLUMNS, filter=expr).head(limit).to_pylist() if total else []
    for r in preview:
        r["fecha"] = r["fecha"].isoformat() if r["fecha"] else None
    out["preview"] = preview
    return out


PIVOT_ROWS = {"afp": ["afp"], "fondo": ["tipo_de_fondo"], "afp_fondo": ["afp", "tipo_de_fondo"],
              "nemo": ["nemotecnico_del_instrumento", "nombre_del_emisor"]}
PIVOT_VALUES = {"inversion": "sum", "unidades": "sum", "precio": "mean"}
PIVOT_MAX_ROWS = 500


def pivot(afp=None, fondo=None, instrumento=None, fecha=None, texto=None, rows: str = "afp",
          value: str = "inversion") -> dict:
    """Tabla con un mes por columna: filas según `rows`, celdas = suma de inversión o unidades, o precio promedio.
    Con más de PIVOT_MAX_ROWS filas se dejan las de mayor valor en el último mes."""
    if rows not in PIVOT_ROWS or value not in PIVOT_VALUES:
        raise FilterError(f"filas o valor no válidos: {rows}, {value}")
    _, output = paths()
    dataset = _dataset_for(output, instrumento)
    expr, described = build_expression(dataset, afp, fondo, instrumento, fecha, texto)
    dims = PIVOT_ROWS[rows]
    table = dataset.to_table(columns=[*dims, "fecha", value], filter=expr)
    if not table.num_rows:
        return {"filters": described, "dims": dims, "months": [], "rows": [], "total": {}, "truncated": 0}
    table = table.append_column("mes", pc.strftime(table["fecha"], format="%Y-%m"))
    agg = PIVOT_VALUES[value]
    g = table.group_by([*dims, "mes"]).aggregate([(value, agg)]).to_pylist()
    months = sorted({r["mes"] for r in g})
    by_key: dict[tuple, dict] = {}
    for r in g:
        key = tuple(r[d] for d in dims)
        by_key.setdefault(key, {})[r["mes"]] = r[f"{value}_{agg}"]
    total: dict[str, float] = {}
    if agg == "sum":
        for r in g:
            total[r["mes"]] = total.get(r["mes"], 0.0) + (r[f"{value}_{agg}"] or 0.0)
    last = months[-1]
    out = sorted(({"key": list(k), "values": v} for k, v in by_key.items()),
                 key=lambda r: (-(r["values"].get(last) or 0), r["key"]))
    truncated = max(0, len(out) - PIVOT_MAX_ROWS)
    return {"filters": described, "dims": dims, "months": months, "rows": out[:PIVOT_MAX_ROWS], "total": total,
            "truncated": truncated}


def export_csv(afp=None, fondo=None, instrumento=None, fecha=None, texto=None, sep: str = ";") -> Iterator[bytes]:
    """CSV con todas las columnas de las filas filtradas, por bloques (no se arma en memoria).
    Con BOM para que Excel lea bien los acentos, igual que extract.py."""
    _, output = paths()
    dataset = _dataset_for(output, instrumento)
    expr, _ = build_expression(dataset, afp, fondo, instrumento, fecha, texto)
    yield b"\xef\xbb\xbf"
    first = True
    for batch in dataset.scanner(filter=expr).to_batches():
        if not batch.num_rows and not first:
            continue
        buf = io.BytesIO()
        pacsv.write_csv(batch, buf, write_options=pacsv.WriteOptions(include_header=first, delimiter=sep))
        first = False
        yield buf.getvalue()


__all__ = ["FilterError", "status", "values", "query", "pivot", "export_csv", "paths", "report_path"]
