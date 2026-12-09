"""Ranking de acciones por AFP: para un fondo y un mes, la inversión de cada AFP en cada acción (ACC), con los
totales para expresarla como % del fondo o % de la cartera de acciones. Usa la copia solo ACC del parquet de
carteras y, para el total del fondo, el parquet completo (agregado una vez y guardado en memoria)."""
from __future__ import annotations

import calendar
import datetime as dt
import re
import threading

import pyarrow.compute as pc
import pyarrow.dataset as ds

from app.afp import service

_lock = threading.Lock()
_totals: dict = {"key": None, "value": None}  # (afp, fondo, 'YYYY-MM') → inversión total del fondo
_months: dict = {"key": None, "value": None}  # fondo → meses con acciones


def _key(output) -> int:
    return output.stat().st_mtime_ns


def _acc_dataset() -> ds.Dataset:
    _, output = service.paths()
    return service._dataset_for(output, [service.ACC])  # rearma la copia ACC si quedó atrás


def fund_totals() -> dict[tuple[str, str, str], float]:
    _, output = service.paths()
    dataset = service._dataset(output)
    key = _key(output)
    with _lock:
        if _totals["key"] == key:
            return _totals["value"]
        # se agrupa por fecha (rápido) y el mes se saca después, sobre ~10 mil grupos y no 19 millones de filas
        t = dataset.to_table(columns=["afp", "tipo_de_fondo", "fecha", "inversion"])
        g = t.group_by(["afp", "tipo_de_fondo", "fecha"]).aggregate([("inversion", "sum")]).to_pylist()
        value: dict[tuple[str, str, str], float] = {}
        for r in g:
            if r["fecha"] is None:
                continue
            k = (r["afp"], r["tipo_de_fondo"], r["fecha"].strftime("%Y-%m"))
            value[k] = value.get(k, 0.0) + (r["inversion_sum"] or 0.0)
        _totals.update(key=key, value=value)
        return value


def months_by_fund() -> dict[str, list[str]]:
    _, output = service.paths()
    dataset = _acc_dataset()
    key = _key(output)
    with _lock:
        if _months["key"] == key:
            return _months["value"]
        t = dataset.to_table(columns=["tipo_de_fondo", "fecha"], filter=ds.field("tipo_de_instrumento") == service.ACC)
        t = t.append_column("mes", pc.strftime(t["fecha"], format="%Y-%m"))
        g = t.group_by(["tipo_de_fondo", "mes"]).aggregate([]).to_pylist()
        value: dict[str, list[str]] = {}
        for r in g:
            value.setdefault(r["tipo_de_fondo"], []).append(r["mes"])
        value = {k: sorted(v) for k, v in sorted(value.items())}
        _months.update(key=key, value=value)
        return value


def _weights(items: dict[str, float]) -> dict[str, float]:
    tot = sum(items.values())
    return {k: v / tot for k, v in items.items()} if tot else {}


def _active_share(w: dict[str, float], b: dict[str, float]) -> float | None:
    """½ Σ |w − b| sobre la unión de acciones (0 = igual al benchmark, 1 = nada en común)."""
    if not w or not b:
        return None
    return 0.5 * sum(abs(w.get(k, 0.0) - b.get(k, 0.0)) for k in w.keys() | b.keys())


def active_shares(per_afp: dict[str, dict[str, float]]) -> dict[str, dict]:
    """Por AFP, la inversión activa de su cartera de acciones contra dos benchmarks:

    - ind: la industria sin ella (las demás AFP sumadas, ponderadas por monto);
    - prom: el promedio simple de los pesos de todas las AFP del mes (cada AFP pesa igual, ella incluida).
    También devuelve los pesos de cada benchmark, para mostrar sobre/subponderaciones."""
    per_afp = {a: it for a, it in per_afp.items() if sum(it.values()) > 0}
    weights = {a: _weights(it) for a, it in per_afp.items()}
    all_items: dict[str, float] = {}
    for it in per_afp.values():
        for k, v in it.items():
            all_items[k] = all_items.get(k, 0.0) + v
    n = len(weights)
    prom: dict[str, float] = {}
    for w in weights.values():
        for k, v in w.items():
            prom[k] = prom.get(k, 0.0) + v / n
    out = {}
    for a, it in per_afp.items():
        rest = {k: all_items[k] - it.get(k, 0.0) for k in all_items}
        bench = _weights({k: v for k, v in rest.items() if v > 1e-9})
        out[a] = {"ind": _active_share(weights[a], bench), "prom": _active_share(weights[a], prom),
                  "bench_ind": bench, "bench_prom": prom}
    out["total"] = {"ind": None, "prom": _active_share(_weights(all_items), prom), "bench_ind": {}, "bench_prom": prom}
    return out


def ranking(fondo: str, mes: str | None = None) -> dict:
    """Inversión de cada AFP en cada acción del fondo en el mes (el último si no se indica).

    Devuelve por AFP: total del fondo, total en acciones y las acciones de mayor a menor; y lo mismo para el total
    de todas las AFP."""
    meses = months_by_fund()
    if fondo not in meses:
        raise service.FilterError(f"fondo no válido: {fondo} (hay {', '.join(meses)})")
    if mes is None:
        mes = meses[fondo][-1]
    if not re.fullmatch(r"\d{4}-\d{2}", mes):
        raise service.FilterError(f"mes no válido: {mes} (AAAA-MM)")
    y, m = int(mes[:4]), int(mes[5:])
    lo, hi = dt.date(y, m, 1), dt.date(y, m, calendar.monthrange(y, m)[1])
    t = _acc_dataset().to_table(
        columns=["afp", "nemotecnico_del_instrumento", "nombre_del_emisor", "inversion"],
        filter=(ds.field("tipo_de_instrumento") == service.ACC) & (ds.field("tipo_de_fondo") == fondo)
        & (ds.field("fecha") >= lo) & (ds.field("fecha") <= hi))
    g = t.group_by(["afp", "nemotecnico_del_instrumento"]).aggregate(
        [("inversion", "sum"), ("nombre_del_emisor", "max")]).to_pylist()
    totals = fund_totals()

    per_afp: dict[str, dict[str, dict]] = {}
    emisor: dict[str, str | None] = {}
    for r in g:
        nemo = r["nemotecnico_del_instrumento"] or "(sin nemotécnico)"
        emisor[nemo] = r["nombre_del_emisor_max"]
        d = per_afp.setdefault(r["afp"], {})
        d[nemo] = d.get(nemo, 0.0) + (r["inversion_sum"] or 0.0)

    act = active_shares(per_afp)

    def panel(name: str, items: dict[str, float], total_fondo: float) -> dict:
        a = act.get(name, {"ind": None, "prom": None, "bench_ind": {}, "bench_prom": {}})
        rows = sorted(({"nemo": k, "emisor": emisor.get(k), "inversion": v,
                        "bench_ind": a["bench_ind"].get(k, 0.0) * 100 if a["bench_ind"] else None,
                        "bench_prom": a["bench_prom"].get(k, 0.0) * 100 if a["bench_prom"] else None}
                       for k, v in items.items()), key=lambda x: -x["inversion"])
        # acciones del benchmark que esta AFP no tiene (cuentan como subponderación en la inversión activa)
        faltan = sorted(({"nemo": k, "emisor": emisor.get(k), "inversion": 0.0,
                          "bench_ind": a["bench_ind"].get(k, 0.0) * 100 if a["bench_ind"] else None,
                          "bench_prom": a["bench_prom"].get(k, 0.0) * 100}
                         for k in (a["bench_ind"].keys() | a["bench_prom"].keys()) - items.keys()),
                        key=lambda x: -(x["bench_ind"] or x["bench_prom"] or 0))
        return {"afp": name, "total_fondo": total_fondo, "total_acc": sum(items.values()), "items": rows,
                "faltantes": faltan,
                "activo_ind": a["ind"] * 100 if a["ind"] is not None else None,
                "activo_prom": a["prom"] * 100 if a["prom"] is not None else None}

    afps = [panel(a, items, totals.get((a, fondo, mes), 0.0)) for a, items in per_afp.items()]
    afps.sort(key=lambda p: -p["total_acc"])
    all_items: dict[str, float] = {}
    for items in per_afp.values():
        for k, v in items.items():
            all_items[k] = all_items.get(k, 0.0) + v
    total = panel("total", all_items, sum(p["total_fondo"] for p in afps))
    return {"fondo": fondo, "mes": mes, "meses": meses[fondo], "fondos": list(meses), "afps": afps, "total": total}


_series: dict = {}  # (mtime, fondo) → serie de inversión activa


def active_share_series(fondo: str) -> dict:
    """Inversión activa de cada AFP, mes a mes, para un fondo (los dos benchmarks), en %."""
    meses = months_by_fund()
    if fondo not in meses:
        raise service.FilterError(f"fondo no válido: {fondo} (hay {', '.join(meses)})")
    _, output = service.paths()
    key = (_key(output), fondo)
    with _lock:
        if key in _series:
            return _series[key]
    t = _acc_dataset().to_table(
        columns=["afp", "fecha", "nemotecnico_del_instrumento", "inversion"],
        filter=(ds.field("tipo_de_instrumento") == service.ACC) & (ds.field("tipo_de_fondo") == fondo))
    g = t.group_by(["fecha", "afp", "nemotecnico_del_instrumento"]).aggregate([("inversion", "sum")]).to_pylist()
    by_month: dict[str, dict[str, dict[str, float]]] = {}
    for r in g:
        if r["fecha"] is None:
            continue
        d = by_month.setdefault(r["fecha"].strftime("%Y-%m"), {}).setdefault(r["afp"], {})
        k = r["nemotecnico_del_instrumento"] or "(sin nemotécnico)"
        d[k] = d.get(k, 0.0) + (r["inversion_sum"] or 0.0)
    ms = sorted(by_month)
    afps: dict[str, dict[str, list]] = {}
    for i, m in enumerate(ms):
        act = active_shares(by_month[m])
        for a, v in act.items():
            s = afps.setdefault(a, {"ind": [None] * len(ms), "prom": [None] * len(ms)})
            s["ind"][i] = round(v["ind"] * 100, 4) if v["ind"] is not None else None
            s["prom"][i] = round(v["prom"] * 100, 4) if v["prom"] is not None else None
    value = {"fondo": fondo, "meses": ms, "afps": afps}
    with _lock:
        _series[key] = value
    return value


# ------------------------------------------------- inversión activa guardada en archivos
ACTIVO_COLS = ["mes", "fondo", "afp", "total_fondo", "total_acc", "n_acciones", "activo_ind", "activo_prom"]
PESOS_COLS = ["mes", "fondo", "afp", "nemotecnico", "emisor", "inversion", "peso", "bench_ind", "bench_prom",
              "activo_ind", "activo_prom"]


def activo_paths(output) -> tuple:
    """Archivos junto al parquet consolidado: inversión activa por AFP y peso activo por acción."""
    return (output.with_name(output.stem + "_inversion_activa.parquet"),
            output.with_name(output.stem + "_peso_activo.parquet"))


def activo_up_to_date(output) -> bool:
    return output.exists() and all(p.exists() and p.stat().st_mtime_ns >= output.stat().st_mtime_ns
                                   for p in activo_paths(output))


def activo_tables() -> tuple:
    """Calcula, para todos los meses y fondos, las dos tablas (pyarrow):

    - inversión activa: una fila por mes × fondo × AFP (y 'total', solo contra el promedio), en %;
    - peso activo: una fila por mes × fondo × AFP × acción, con el peso de la AFP y de cada benchmark (en %) y la
      diferencia (en puntos porcentuales). Incluye las acciones del benchmark que la AFP no tiene (peso 0)."""
    import pyarrow as pa

    t = _acc_dataset().to_table(
        columns=["afp", "tipo_de_fondo", "fecha", "nemotecnico_del_instrumento", "nombre_del_emisor", "inversion"],
        filter=ds.field("tipo_de_instrumento") == service.ACC)
    g = t.group_by(["tipo_de_fondo", "fecha", "afp", "nemotecnico_del_instrumento"]).aggregate(
        [("inversion", "sum"), ("nombre_del_emisor", "max")]).to_pylist()
    data: dict[tuple[str, str], dict[str, dict[str, float]]] = {}
    emisor: dict[str, str | None] = {}
    for r in g:
        if r["fecha"] is None:
            continue
        nemo = r["nemotecnico_del_instrumento"] or "(sin nemotécnico)"
        emisor[nemo] = r["nombre_del_emisor_max"] or emisor.get(nemo)
        d = data.setdefault((r["fecha"].strftime("%Y-%m"), r["tipo_de_fondo"]), {}).setdefault(r["afp"], {})
        d[nemo] = d.get(nemo, 0.0) + (r["inversion_sum"] or 0.0)
    totals = fund_totals()
    res = {c: [] for c in ACTIVO_COLS}
    pes = {c: [] for c in PESOS_COLS}
    pct = lambda v: None if v is None else v * 100  # noqa: E731
    for (mes, fondo) in sorted(data):
        per_afp = data[(mes, fondo)]
        act = active_shares(per_afp)
        all_items: dict[str, float] = {}
        for it in per_afp.values():
            for k, v in it.items():
                all_items[k] = all_items.get(k, 0.0) + v
        for a in sorted(per_afp, key=lambda a: -sum(per_afp[a].values())) + ["total"]:
            if a not in act:
                continue
            items = all_items if a == "total" else per_afp[a]
            x = act[a]
            tf = (sum(totals.get((b, fondo, mes), 0.0) for b in per_afp) if a == "total"
                  else totals.get((a, fondo, mes), 0.0))
            for c, v in zip(ACTIVO_COLS, [mes, fondo, a, tf, sum(items.values()), len(items), pct(x["ind"]),
                                          pct(x["prom"])]):
                res[c].append(v)
            w = _weights(items)
            bi, bp = x["bench_ind"], x["bench_prom"]
            for k in sorted(w.keys() | bi.keys() | bp.keys(), key=lambda k: (-w.get(k, 0.0), -bp.get(k, 0.0))):
                wk = w.get(k, 0.0) * 100
                vi = bi.get(k, 0.0) * 100 if bi else None
                vp = bp.get(k, 0.0) * 100 if bp else None
                for c, v in zip(PESOS_COLS, [mes, fondo, a, k, emisor.get(k), items.get(k, 0.0), wk, vi, vp,
                                             None if vi is None else wk - vi, None if vp is None else wk - vp]):
                    pes[c].append(v)
    return pa.table(res), pa.table(pes)


def build_activo_files(output) -> tuple[int, int]:
    """Rearma los dos archivos de inversión activa (escritura a temporal + reemplazo). Devuelve sus filas."""
    import pyarrow.parquet as pq

    res, pes = activo_tables()
    for table, path in zip((res, pes), activo_paths(output)):
        tmp = path.with_suffix(".parquet.tmp")
        pq.write_table(table, tmp, compression="zstd")
        tmp.replace(path)
    return res.num_rows, pes.num_rows


_activo_lock = threading.Lock()


def activo_csv(tabla: str, fondo: str | None = None, sep: str = ";"):
    """CSV (con BOM, por bloques) de una de las dos tablas guardadas; las rearma si quedaron atrás del parquet."""
    import io

    import pyarrow.csv as pacsv

    if tabla not in ("resumen", "acciones"):
        raise service.FilterError("tabla no válida: resumen o acciones")
    _, output = service.paths()
    if fondo and fondo not in months_by_fund():
        raise service.FilterError(f"fondo no válido: {fondo}")
    with _activo_lock:
        if not activo_up_to_date(output):
            build_activo_files(output)
    path = activo_paths(output)[0 if tabla == "resumen" else 1]
    dataset = ds.dataset(str(path), format="parquet")
    expr = ds.field("fondo") == fondo if fondo else None

    def gen():
        yield b"\xef\xbb\xbf"
        first = True
        for batch in dataset.scanner(filter=expr).to_batches():
            if not batch.num_rows and not first:
                continue
            buf = io.BytesIO()
            pacsv.write_csv(batch, buf, write_options=pacsv.WriteOptions(include_header=first, delimiter=sep))
            first = False
            yield buf.getvalue()
    return gen()
