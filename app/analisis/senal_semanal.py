"""Análisis › Señal semanal por sector: participación semanal de cada sector en el monto transado, su desvío respecto
de lo normal (puntaje z contra las semanas anteriores), la probabilidad histórica de que el desvío siga la semana
siguiente y el retorno del sector la semana siguiente.

Los datos salen del mismo cálculo que el monto mensual (job analisis_monto, app/analisis/monto_transado.py), que
en la misma pasada agrega cada acción por semana (lunes a viernes, etiquetada con la fecha del lunes) y guarda:

- `monto_semanal_{BOLSA}.parquet`: por semana × sector × mercado: monto (con y sin días atípicos), acciones, días,
  último día con datos, y la suma ponderada de retornos de la semana (para el retorno del sector);
- `monto_semanal_top_{BOLSA}.parquet`: las acciones con más monto de cada semana × sector × mercado (detalle).

Retorno semanal de una acción: último adjusted_close de la semana / último de la semana anterior − 1 (solo si
transó en las dos semanas, y se descarta si el salto es mayor a ×4 o menor a ÷4: dato malo). Retorno del sector:
promedio de sus acciones ponderado por el monto (sin atípicos) de cada una la semana ANTERIOR, que se conoce al
momento de decidir. Retorno en exceso = retorno del sector − retorno del mercado (mismo cálculo con todas las
acciones). Va de cierre del viernes a cierre del viernes siguiente.

Puntaje z del sector s en la semana t: (participación_t − media de las `ventana` semanas anteriores) / desviación
estándar de esas semanas. Solo usa datos anteriores a t, así que no mira el futuro. "Alto" = z > umbral,
"bajo" = z < −umbral. La probabilidad de que siga = de las semanas alto (o bajo) del período, en cuántas la
semana siguiente también fue alto (o bajo). Se calcula en un período de estimación (desde .. corte) y se
contrasta en el de prueba (corte .. hoy), para ver si se sostiene fuera de la muestra."""
from __future__ import annotations

import csv
import io
import json
import math
import threading
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.config import get_settings

TOP_N = 10  # acciones guardadas por semana × sector × mercado (por monto con y sin atípicos: hasta 2 × TOP_N)
MIN_PESO = 1.0  # % de participación promedio bajo el cual un sector no entra a la señal (una operación lo mueve todo)
MAX_LN_RET = math.log(4.0)  # retorno semanal de una acción fuera de ×4 / ÷4: dato malo, no se usa
KEYS = ["semana", "sector", "bolsa"]


def path(exchange: str) -> Path:
    return get_settings().analysis_dir / f"monto_semanal_{exchange}.parquet"


def path_top(exchange: str) -> Path:
    return get_settings().analysis_dir / f"monto_semanal_top_{exchange}.parquet"


# ── construcción (lo llama monto_transado.build por cada lote de acciones) ──

def aggregate_batch(rows, meta: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Filas acción-semana de un lote -> (agregado semana × sector × mercado, acciones con más monto)."""
    from app.analisis.monto_transado import SIN_SECTOR

    df = pd.DataFrame([(r.code, r.semana, r.monto, r.dias, r.monto_limpio, r.n_atipicos, r.adj_last, r.ult)
                       for r in rows],
                      columns=["code", "semana", "monto", "dias", "monto_limpio", "n_atipicos", "adj", "ult"])
    for c in ("monto", "monto_limpio", "adj"):
        df[c] = df[c].astype(float)
    df["ult"] = df["ult"].astype(str)
    df = df.sort_values(["code", "semana"], kind="stable").reset_index(drop=True)
    sem = pd.to_datetime(df["semana"])
    same = df["code"].eq(df["code"].shift(1))
    consec = same & (sem - sem.shift(1)).eq(pd.Timedelta(days=7))
    prev_adj = df["adj"].shift(1)
    prev_ml = df["monto_limpio"].shift(1)
    lr = np.log(df["adj"] / prev_adj)
    ok = consec & (prev_ml > 0) & np.isfinite(lr) & (lr.abs() <= MAX_LN_RET)
    df["ret"] = np.where(ok, df["adj"] / prev_adj - 1, np.nan)
    df["w"] = np.where(ok, prev_ml, 0.0)
    df["rw"] = np.where(ok, df["w"] * df["ret"], 0.0)
    m = df["code"].map(lambda c: meta.get(c, (SIN_SECTOR, None, None)))
    df["sector"] = [x[0] for x in m]
    df["bolsa"] = [x[1] or "(sin dato)" for x in m]
    df["nombre"] = [x[2] for x in m]
    df["n"] = 1
    df["n_limpio"] = (df["monto_limpio"] > 0).astype(int)
    agg = _reduce(df)
    tp = _top(df[["semana", "sector", "bolsa", "code", "monto", "monto_limpio", "n_atipicos", "dias", "ret"]])
    return agg, tp.astype({"n_atipicos": "int16", "dias": "int8", "ret": "float32"})


def _reduce(df: pd.DataFrame) -> pd.DataFrame:
    return (df.groupby(KEYS, observed=True, sort=False)
            .agg(monto=("monto", "sum"), monto_limpio=("monto_limpio", "sum"), n=("n", "sum"),
                 n_limpio=("n_limpio", "sum"), n_atipicos=("n_atipicos", "sum"), dias=("dias", "max"),
                 ult=("ult", "max"), rw=("rw", "sum"), w=("w", "sum"))
            .reset_index())


def _top(df: pd.DataFrame) -> pd.DataFrame:
    """Las TOP_N con más monto de cada semana × sector × mercado, por monto con y sin días atípicos (unión)."""
    a = df.sort_values("monto", ascending=False).groupby(KEYS, observed=True, sort=False).head(TOP_N)
    b = df.sort_values("monto_limpio", ascending=False).groupby(KEYS, observed=True, sort=False).head(TOP_N)
    return pd.concat([a, b]).drop_duplicates(["semana", "code"])


def merge(sem_acc: pd.DataFrame | None, top_acc: pd.DataFrame | None, agg: pd.DataFrame,
          tp: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Suma el lote a lo acumulado y deja solo las TOP_N de cada grupo: la memoria no crece con los lotes."""
    if sem_acc is None:
        return agg, tp
    return (_reduce(pd.concat([sem_acc, agg], ignore_index=True)),
            _top(pd.concat([top_acc, tp], ignore_index=True)))


def write(exchange: str, sem: pd.DataFrame, top: pd.DataFrame, stamp: dict) -> None:
    sem = sem.sort_values(KEYS)
    top = top.sort_values(["semana", "monto"], ascending=[True, False])
    md = {b"mdhub_stamp": json.dumps(stamp).encode()}
    for p, df in ((path(exchange), sem), (path_top(exchange), top)):
        p.parent.mkdir(parents=True, exist_ok=True)
        t = pa.Table.from_pandas(df, preserve_index=False)
        t = t.replace_schema_metadata({**(t.schema.metadata or {}), **md})
        tmp = p.with_suffix(".tmp")
        pq.write_table(t, tmp)
        tmp.replace(p)
    _cache.clear()


def built(exchange: str) -> bool:
    return path(exchange).exists() and path_top(exchange).exists()


# ── consultas ──

_cache: dict[tuple[str, str], tuple[float, pd.DataFrame]] = {}
_lock = threading.Lock()


def _load(p: Path, key: tuple[str, str]) -> pd.DataFrame:
    if not p.exists():
        raise FileNotFoundError(f"{key[0]}: falta calcular el semanal (botón Calcular / Recalcular)")
    mtime = p.stat().st_mtime
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] == mtime:
            return hit[1]
    df = pq.read_table(p).to_pandas()
    with _lock:
        _cache[key] = (mtime, df)
    return df


def load(exchange: str) -> pd.DataFrame:
    return _load(path(exchange), (exchange, "sem"))


def load_top(exchange: str) -> pd.DataFrame:
    return _load(path_top(exchange), (exchange, "top"))


def panel(exchange: str, bolsas: list[str] | None, limpio: bool = True) -> dict:
    """Matrices semana × sector: monto, participación (%), retorno y retorno en exceso al mercado (%)."""
    d = load(exchange)
    if bolsas:
        d = d[d["bolsa"].isin(bolsas)]
    mcol = "monto_limpio" if limpio else "monto"
    g = d.groupby(["semana", "sector"]).agg(monto=(mcol, "sum"), n=("n_limpio" if limpio else "n", "sum"),
                                            rw=("rw", "sum"), w=("w", "sum"))
    M = g["monto"].unstack(fill_value=0.0).sort_index()
    total = M.sum(axis=1)
    keep = total > 0
    M, total = M[keep], total[keep]
    S = M.div(total, axis=0) * 100
    with np.errstate(invalid="ignore", divide="ignore"):
        R = (g["rw"] / g["w"]).unstack().reindex(index=M.index, columns=M.columns) * 100
        wk = g.groupby(level="semana")[["rw", "w"]].sum().reindex(M.index)
        RM = wk["rw"] / wk["w"] * 100
    X = R.sub(RM, axis=0)
    N = g["n"].unstack(fill_value=0).reindex(index=M.index, columns=M.columns, fill_value=0)
    wk_info = d.groupby("semana").agg(ult=("ult", "max"), dias=("dias", "max"), n=("n", "sum")).reindex(M.index)
    return {"M": M, "S": S, "R": R, "RM": RM, "X": X, "N": N, "total": total, "info": wk_info}


def _wilson(k: int, n: int, z: float = 1.96) -> tuple[float | None, float | None]:
    if n == 0:
        return None, None
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return c - h, c + h


def _f(v, nd: int = 4):
    if v is None:
        return None
    try:
        fv = float(v)
    except (TypeError, ValueError):
        return None
    return round(fv, nd) if math.isfinite(fv) else None


def _ret_stats(x: pd.Series) -> dict:
    x = x.dropna()
    n = len(x)
    if n == 0:
        return {"n_ret": 0, "ret": None, "hit": None, "t": None}
    sd = x.std(ddof=1) if n > 1 else float("nan")
    t = x.mean() / (sd / math.sqrt(n)) if n > 1 and sd > 0 else float("nan")
    return {"n_ret": n, "ret": _f(x.mean()), "hit": _f((x > 0).mean()), "t": _f(t, 2)}


def _stat(sub: pd.DataFrame, d: str) -> dict:
    """d = 'alto' | 'bajo'. Probabilidad de que la semana siguiente siga igual, con su intervalo, comparada con la
    probabilidad sin condición (base), y el retorno en exceso de la semana siguiente."""
    e = sub[sub[d]]
    n = int(len(e))
    k = int(e[d + "_sig"].sum())
    lo, hi = _wilson(k, n)
    sobre = (e["z_sig"] > 0) if d == "alto" else (e["z_sig"] < 0)
    return {"n": n, "k": k, "p": _f(k / n) if n else None, "lo": _f(lo), "hi": _f(hi),
            "p_lado": _f(sobre.mean()) if n else None,
            "base": _f(sub[d + "_sig"].mean()) if len(sub) else None,
            **_ret_stats(e["x_sig"]),
            "ret_base": _f(sub["x_sig"].dropna().mean()) if len(sub) else None}


BUCKETS = [(-math.inf, -2, "< −2"), (-2, -1.5, "−2 a −1,5"), (-1.5, -1, "−1,5 a −1"), (-1, 1, "−1 a 1"),
           (1, 1.5, "1 a 1,5"), (1.5, 2, "1,5 a 2"), (2, math.inf, "> 2")]


def _bucket(z: float) -> str | None:
    if z is None or not math.isfinite(z):
        return None
    for lo, hi, lab in BUCKETS:
        if lo <= z < hi:
            return lab
    return None


def _racha(flag: pd.Series) -> pd.Series:
    """Semanas seguidas con flag verdadero, contando la actual (0 si es falso)."""
    grp = (~flag).cumsum()
    return flag.astype(int).groupby(grp).cumsum()


def senal(exchange: str, bolsas: list[str] | None, limpio: bool = True, desde: str | None = None,
          corte: str | None = None, ventana: int = 52, umbral: float = 1.0, ver: int = 104,
          min_peso: float = MIN_PESO) -> dict:
    P = panel(exchange, bolsas, limpio)
    S, X, R, N, M, info = P["S"], P["X"], P["R"], P["N"], P["M"], P["info"]
    if S.empty:
        return {"semanas": [], "sectores": []}
    semanas = list(S.index)
    last = semanas[-1]
    viernes = (pd.Timestamp(last) + pd.Timedelta(days=4)).strftime("%Y-%m-%d")
    parcial = str(info.loc[last, "ult"]) < viernes
    completas = semanas[:-1] if parcial else semanas
    ultima = completas[-1] if completas else None

    # desde sugerido: primera semana con al menos 30 % del máximo de acciones transando (antes hay muy pocas)
    nwk = info["n"]
    sugerido = str(nwk[nwk >= 0.3 * nwk.max()].index[0])
    desde = desde or sugerido
    corte = corte or f"{int(last[:4]) - 4}-01-01"

    minp = max(10, ventana // 2)
    Sc = S.loc[completas]
    mu = Sc.rolling(ventana, min_periods=minp).mean().shift(1)
    sd = Sc.rolling(ventana, min_periods=minp).std().shift(1)
    Z = (Sc - mu) / sd.where(sd > 1e-9)
    if parcial:  # la semana en curso se compara con lo normal hasta la última completa
        mu_p = Sc.iloc[-ventana:].mean()
        sd_p = Sc.iloc[-ventana:].std()
        Z.loc[last] = (S.loc[last] - mu_p) / sd_p.where(sd_p > 1e-9)
        mu.loc[last], sd.loc[last] = mu_p, sd_p

    rng = M.loc[(M.index >= desde)]
    sectores = list(rng.sum().sort_values(ascending=False).index)
    peso = S.loc[S.index >= desde].mean()
    poco = {s for s in sectores if not peso.get(s, 0) >= min_peso}
    activos = [s for s in sectores if s not in poco]

    # tabla larga sector × semana completa, con lo que pasó la semana siguiente
    long = []
    for s in activos:
        z = Z[s].loc[completas]
        a = z > umbral
        b = z < -umbral
        long.append(pd.DataFrame({
            "semana": completas, "sector": s, "z": z.values, "z_sig": z.shift(-1).values,
            "alto": a.values, "bajo": b.values, "alto_sig": a.shift(-1, fill_value=False).values,
            "bajo_sig": b.shift(-1, fill_value=False).values, "x_sig": X[s].loc[completas].shift(-1).values,
            "racha_alto": _racha(a).values, "racha_bajo": _racha(b).values}))
    L = pd.concat(long, ignore_index=True)
    L = L[L["semana"] >= desde]
    hist = L[L["z"].notna() & L["z_sig"].notna()]  # semanas con la siguiente conocida
    est = hist[hist["semana"] < corte]
    prueba = hist[hist["semana"] >= corte]
    hist_b = hist.assign(bucket=hist["z"].map(_bucket))

    def both(fn):
        return {"est": fn(est), "prueba": fn(prueba), "todo": fn(hist)}

    persistencia = []
    for s in activos + ["Todos los sectores"]:
        f = (lambda df: df) if s == "Todos los sectores" else (lambda df, s=s: df[df["sector"] == s])
        persistencia.append({"sector": s, "alto": both(lambda df: _stat(f(df), "alto")),
                             "bajo": both(lambda df: _stat(f(df), "bajo"))})

    def bucket_rows(df):
        out = []
        df = df.assign(bucket=df["z"].map(_bucket))
        for _, _, lab in BUCKETS:
            e = df[df["bucket"] == lab]
            n = len(e)
            out.append({"bucket": lab, "n": n, "p_alto": _f(e["alto_sig"].mean()) if n else None,
                        "p_bajo": _f(e["bajo_sig"].mean()) if n else None,
                        "z_sig": _f(e["z_sig"].mean(), 2) if n else None, **_ret_stats(e["x_sig"])})
        return out

    def racha_rows(df):
        out = []
        for d in ("alto", "bajo"):
            for r in (1, 2, 3, 4):
                e = df[(df[d]) & ((df["racha_" + d] == r) if r < 4 else (df["racha_" + d] >= 4))]
                n = len(e)
                k = int(e[d + "_sig"].sum())
                lo, hi = _wilson(k, n)
                out.append({"dir": d, "racha": r, "n": n, "p": _f(k / n) if n else None, "lo": _f(lo), "hi": _f(hi),
                            **_ret_stats(e["x_sig"])})
        return out

    # señal de la última semana completa (y la parcial, si la hay), con las probabilidades de toda la historia
    actual = []
    for s in sectores:
        z = Z.at[ultima, s] if ultima else float("nan")
        d = None if s in poco else "alto" if z > umbral else "bajo" if z < -umbral else None
        racha = 0
        if d:
            flags = (Z[s].loc[completas] > umbral) if d == "alto" else (Z[s].loc[completas] < -umbral)
            racha = int(_racha(flags).iloc[-1])
        row = {"sector": s, "share": _f(S.at[ultima, s]), "normal": _f(mu.at[ultima, s]), "sd": _f(sd.at[ultima, s]),
               "z": _f(z, 2), "dir": d, "racha": racha, "poco_peso": s in poco, "peso": _f(peso.get(s)), "n_acc": int(N.at[ultima, s]),
               "ret": _f(R.at[ultima, s]), "exceso": _f(X.at[ultima, s]),
               "z_parcial": _f(Z.at[last, s], 2) if parcial else None,
               "share_parcial": _f(S.at[last, s]) if parcial else None}
        if d:
            hs = hist[hist["sector"] == s]
            row["p_sector"] = _stat(hs, d)
            b = _bucket(z)
            row["bucket"] = b
            row["p_bucket"] = _stat(hist_b[hist_b["bucket"] == b], d)
            rr = min(racha, 4)
            hr = hist[(hist["racha_" + d] == rr) if rr < 4 else (hist["racha_" + d] >= 4)]
            row["p_racha"] = _stat(hr, d)
        actual.append(row)

    vista = semanas[-ver:]
    return {
        "desde": desde, "desde_sugerido": sugerido, "min_peso": min_peso, "poco_peso": [s for s in sectores if s in poco], "corte": corte, "ventana": ventana, "umbral": umbral,
        "ultima": ultima, "parcial": last if parcial else None,
        "parcial_ult": str(info.loc[last, "ult"]) if parcial else None,
        "primera": semanas[0], "n_semanas": {"est": int(est["semana"].nunique()), "prueba": int(prueba["semana"].nunique())},
        "sectores": sectores, "actual": actual, "persistencia": persistencia,
        "buckets": {"est": bucket_rows(est), "prueba": bucket_rows(prueba)},
        "rachas": {"est": racha_rows(est), "prueba": racha_rows(prueba)},
        "vista": {"semanas": vista,
                  "z": {s: [_f(v, 2) for v in Z[s].reindex(vista)] for s in sectores},
                  "share": {s: [_f(v, 3) for v in S[s].reindex(vista)] for s in sectores},
                  "normal": {s: [_f(v, 3) for v in mu[s].reindex(vista)] for s in sectores},
                  "exceso": {s: [_f(v, 3) for v in X[s].reindex(vista)] for s in sectores},
                  "mercado": [_f(v, 3) for v in P["RM"].reindex(vista)]},
    }


def top(exchange: str, bolsas: list[str] | None, semana: str, sector: str | None, limpio: bool = True,
        limit: int = 25) -> dict:
    t = load_top(exchange)
    t = t[t["semana"] == semana]
    if bolsas:
        t = t[t["bolsa"].isin(bolsas)]
    d = load(exchange)
    d = d[d["semana"] == semana]
    if bolsas:
        d = d[d["bolsa"].isin(bolsas)]
    mcol = "monto_limpio" if limpio else "monto"
    total = float(d[mcol].sum())
    if sector:
        t = t[t["sector"] == sector]
        d = d[d["sector"] == sector]
    sec_total = float(d[mcol].sum())
    t = t[t[mcol] > 0].sort_values(mcol, ascending=False).head(limit)
    nombres = _nombres(exchange)
    rows = [{"code": r.code, "nombre": nombres.get(r.code), "sector": r.sector, "bolsa": r.bolsa, "monto": float(getattr(r, mcol)),
             "monto_total": float(r.monto), "n_atipicos": int(r.n_atipicos), "dias": int(r.dias),
             "ret": _f(r.ret * 100) if r.ret == r.ret else None,
             "share_sector": float(getattr(r, mcol) / sec_total * 100) if sec_total else None,
             "share_total": float(getattr(r, mcol) / total * 100) if total else None} for r in t.itertuples()]
    return {"semana": semana, "sector": sector, "total": total, "total_sector": sec_total,
            "n_codes": int(d["n_limpio" if limpio else "n"].sum()), "rows": rows}


def _nombres(exchange: str) -> dict[str, str | None]:
    from app.analisis import monto_transado as mt

    try:
        df = mt.load(exchange)
    except FileNotFoundError:
        return {}
    d = df[["code", "nombre"]].drop_duplicates("code")
    return dict(zip(d["code"], d["nombre"]))


def csv_export(exchange: str, bolsas: list[str] | None, limpio: bool, desde: str | None, ventana: int,
               sep: str = ";") -> str:
    P = panel(exchange, bolsas, limpio)
    S, X, R, N = P["S"], P["X"], P["R"], P["N"]
    minp = max(10, ventana // 2)
    mu = S.rolling(ventana, min_periods=minp).mean().shift(1)
    sd = S.rolling(ventana, min_periods=minp).std().shift(1)
    Z = (S - mu) / sd.where(sd > 1e-9)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=sep)
    num = (lambda v: "" if v != v else f"{v:.6f}".replace(".", ",")) if sep == ";" else \
        (lambda v: "" if v != v else f"{v:.6f}")
    w.writerow(["semana_lunes", "sector", "participacion_pct", "normal_pct", "desv_est_pp", "z", "retorno_pct",
                "retorno_mercado_pct", "retorno_exceso_pct", "n_acciones", "monto"])
    for sem in S.index:
        if desde and sem < desde:
            continue
        for s in S.columns:
            w.writerow([sem, s, num(S.at[sem, s]), num(mu.at[sem, s]), num(sd.at[sem, s]), num(Z.at[sem, s]),
                        num(R.at[sem, s]), num(P["RM"].at[sem]), num(X.at[sem, s]), int(N.at[sem, s]),
                        num(P["M"].at[sem, s])])
    return buf.getvalue()
