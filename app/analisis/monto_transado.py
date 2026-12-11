"""Análisis › Monto transado: monto transado (en dinero) por mes, total y por sector, de cada bolsa por separado.

Monto de una acción en un día = precio promedio (open + high + low + close) / 4 × acciones transadas.

Ojo con EODHD: el OHLC viene sin ajustar (precio del día) y el volumen USUALMENTE ajustado por splits (en acciones
de hoy), pero no siempre (SOS, ADR con cambios de razón, lo trae bruto). Multiplicar directo un volumen ajustado
infla o achica los montos anteriores a cada split (AAPL antes del 4:1 de 2020 saldría ×4; ITAUCL antes de su
agrupación de 2023, ÷4.500). Se corrige dividiendo el volumen por el factor de los splits posteriores, split por
split, y solo si en ese split el volumen venía ajustado: con volumen bruto, el promedio geométrico del volumen de
los 20 días siguientes salta respecto de los 20 anteriores en la proporción del split; con volumen ajustado no.
Los días con el relleno 999999.9999 de EODHD (en OHLC o adjusted_close) se descartan. Los splits se detectan en el salto diario de adjusted_close / close
(que junta splits y dividendos): cuenta como split un salto ≥ ×1,9 (un dividendo de casi la mitad del precio no
ocurre en la práctica) o uno que calce a ±0,2 % con una razón típica (6:5, 5:4, 4:3, 3:2, 5:3). Así un dividendo
grande (VAPORES 2023-2024: saltos de ×1,38 y ×1,49) no se toma por split.

Solo acciones (type = Common Stock) con precios descargados, incluidas las deslistadas. Sector: el GICS de los
fundamentales de EODHD (`fund_general.gic_sector`); si falta, el `sector` de EODHD traducido a GICS; si no hay,
"Sin sector". El cálculo se hace en la base por lotes de acciones (job analisis_monto) y queda en un parquet por
bolsa (`analysis_dir/monto_transado_{BOLSA}.parquet`); las consultas leen ese archivo."""
from __future__ import annotations

import csv
import io
import json
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.analisis import senal_semanal as ss
from app.config import get_settings

SECTOR_ES = {
    "Communication Services": "Comunicaciones", "Consumer Discretionary": "Consumo discrecional",
    "Consumer Staples": "Consumo básico", "Energy": "Energía", "Financials": "Financiero",
    "Health Care": "Salud", "Industrials": "Industriales", "Information Technology": "Tecnología",
    "Materials": "Materiales", "Real Estate": "Inmobiliario", "Utilities": "Utilities (servicios básicos)",
}
SIN_SECTOR = "Sin sector"
# `sector` de EODHD (estilo Yahoo) -> GICS, cuando falta gic_sector
SECTOR_TO_GICS = {
    "Financial Services": "Financials", "Healthcare": "Health Care", "Basic Materials": "Materials",
    "Technology": "Information Technology", "Consumer Cyclical": "Consumer Discretionary",
    "Consumer Defensive": "Consumer Staples", "Consumer Non-Cyclicals": "Consumer Staples",
    "Metals & Mining": "Materials", "Industrials": "Industrials", "Utilities": "Utilities",
    "Real Estate": "Real Estate", "Energy": "Energy", "Communication Services": "Communication Services",
}
# bolsas (campo `exchange` del símbolo) que cuentan como mercado principal en US; el resto es OTC / pink sheets
US_PRINCIPALES = ("NYSE", "NASDAQ", "NYSE MKT", "AMEX", "BATS", "NYSE ARCA", "TXSE")

BATCH = 500
VERSION = 4  # subirla si cambia el cálculo: los archivos viejos se marcan como desactualizados

_SQL = text("""
SELECT c.code, x.mes, x.semana, x.monto, x.dias, x.max_dia, x.monto_limpio, x.n_atipicos, x.adj_last, x.ult
FROM unnest(CAST(:codes AS text[])) AS c(code)
CROSS JOIN LATERAL (
  -- una sola pasada por los precios: filas por mes (semana nula) y por semana de lunes a viernes (mes nulo)
  SELECT mes, to_char(semana, 'YYYY-MM-DD') AS semana, sum(m) AS monto, count(*) AS dias, max(m) AS max_dia,
         coalesce(sum(m) FILTER (WHERE NOT atipico), 0) AS monto_limpio, count(*) FILTER (WHERE atipico) AS n_atipicos,
         (array_agg(adj ORDER BY date DESC))[1] AS adj_last, max(date) AS ult
  FROM (
    -- día atípico: más de 100 veces la media geométrica del monto de los 20 días antes y 20 después (sin él);
    -- puede ser un dato malo o una operación puntual real (OPA, salida a bolsa): se guardan ambos montos
    SELECT date, mes, date_trunc('week', date)::date AS semana, adj, m,
           coalesce(ln(m) - (sum(ln(m)) OVER nb - ln(m)) / nullif(count(*) OVER nb - 1, 0) > 4.6051702, false)
           AS atipico
    FROM (
    SELECT date, to_char(date, 'YYYY-MM') AS mes, adj,
           -- factor de los splits posteriores = total de saltos - acumulado hasta hoy (lineal; un marco
           -- "1 FOLLOWING .. UNBOUNDED FOLLOWING" es cuadrático en Postgres)
           px * volume / exp(sum(sv) OVER () - sum(sv) OVER (ORDER BY date ROWS UNBOUNDED PRECEDING)) AS m
    FROM (
      SELECT date, volume, px, adj,
             -- el split se deshace en el volumen solo si el volumen venía ajustado: si venía bruto, el volumen
             -- medio salta ese mismo día en la proporción del split (dv ≈ sj); si venía ajustado, sigue (dv ≈ 0)
             CASE WHEN sj <> 0 AND abs(dv - sj) >= abs(dv) THEN sj ELSE 0 END AS sv
      FROM (
        SELECT date, volume, px, sj, adj,
               avg(ln(volume)) OVER (ORDER BY date ROWS BETWEEN CURRENT ROW AND 19 FOLLOWING)
               - avg(ln(volume)) OVER (ORDER BY date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS dv
        FROM (
          SELECT date, volume, (open + high + low + close) / 4.0 AS px, adjusted_close AS adj,
                 CASE WHEN abs(lj) >= 0.6418539 THEN lj                                   -- ×1,9 o más
                      WHEN abs(lj) >= 0.1823 AND (abs(abs(lj) - 0.1823216) < 0.002      -- 6:5
                                               OR abs(abs(lj) - 0.2231436) < 0.002      -- 5:4
                                               OR abs(abs(lj) - 0.2876821) < 0.002      -- 4:3
                                               OR abs(abs(lj) - 0.4054651) < 0.002      -- 3:2
                                               OR abs(abs(lj) - 0.5108256) < 0.002)     -- 5:3
                      THEN lj ELSE 0 END AS sj                                          -- primer día: 0
          FROM (
            SELECT date, volume, open, high, low, close, adjusted_close,
                   ln(adjusted_close / close) - lag(ln(adjusted_close / close)) OVER (ORDER BY date) AS lj
            FROM eodhd.eod_price
            WHERE exchange_code = :ex AND code = c.code AND close > 0 AND adjusted_close > 0
              AND open > 0 AND high > 0 AND low > 0 AND volume > 0
              -- 999999.9999 es un relleno de EODHD (en OHLC o en adjusted_close): esos días no sirven
              AND greatest(open, high, low, close, adjusted_close) < 999999
          ) a
        ) b
      ) v
    ) w
    ) d0
    WINDOW nb AS (ORDER BY date ROWS BETWEEN 20 PRECEDING AND 20 FOLLOWING)
  ) d GROUP BY GROUPING SETS ((mes), (semana))
) x
""")

SCHEMA = pa.schema([("code", pa.string()), ("mes", pa.string()), ("monto", pa.float64()), ("dias", pa.int32()),
                    ("max_dia", pa.float64()), ("monto_limpio", pa.float64()), ("n_atipicos", pa.int32()),
                    ("sector", pa.string()), ("bolsa", pa.string()),
                    ("nombre", pa.string())])


def path(exchange: str) -> Path:
    return get_settings().analysis_dir / f"monto_transado_{exchange}.parquet"


def sector_label(gic: str | None, yahoo: str | None) -> str:
    g = gic or SECTOR_TO_GICS.get(yahoo or "")
    return SECTOR_ES.get(g, SIN_SECTOR) if g else SIN_SECTOR


def codes_for(db: Session, exchange: str) -> list[str]:
    return list(db.execute(text("""
        SELECT s.code FROM eodhd.symbol s JOIN eodhd.eod_download d USING (exchange_code, code)
        WHERE s.exchange_code = :ex AND s.type = 'Common Stock' AND d.n_rows > 0 ORDER BY s.code"""),
        {"ex": exchange}).scalars())


def _meta(db: Session, exchange: str) -> dict[str, tuple[str, str | None, str | None]]:
    rows = db.execute(text("""
        SELECT s.code, s.exchange, coalesce(g.name, s.name), g.gic_sector, g.sector
        FROM eodhd.symbol s LEFT JOIN eodhd.fund_general g USING (exchange_code, code)
        WHERE s.exchange_code = :ex AND s.type = 'Common Stock'"""), {"ex": exchange})
    return {c: (sector_label(gs, ys), b, n) for c, b, n, gs, ys in rows}


def source_stamp(db: Session, exchange: str) -> str | None:
    """Última descarga de precios de la bolsa (si cambia, el archivo queda desactualizado)."""
    v = db.execute(text("SELECT max(ok_at) FROM eodhd.eod_download WHERE exchange_code = :ex"), {"ex": exchange}).scalar()
    return v.isoformat() if v else None


def exchanges(db: Session) -> list[dict]:
    """Bolsas con acciones con precios descargados (candidatas al cálculo), con el estado de su archivo."""
    rows = db.execute(text("""
        SELECT s.exchange_code, count(*), max(d.ok_at), max(e.name), max(e.currency)
        FROM eodhd.symbol s JOIN eodhd.eod_download d USING (exchange_code, code)
        LEFT JOIN eodhd.exchange e ON e.code = s.exchange_code
        WHERE s.type = 'Common Stock' AND d.n_rows > 0 GROUP BY s.exchange_code ORDER BY 2 DESC""")).all()
    out = []
    for ex, n, ok_at, name, cur in rows:
        st = file_status(ex)
        st["stale"] = bool(st["built"] and (st.get("version") != VERSION
                                            or (ok_at and st.get("source") != ok_at.isoformat())))
        out.append({"code": ex, "name": name, "currency": cur, "n_codes": n, **st, "semanal": ss.built(ex)})
    return out


def file_status(exchange: str) -> dict:
    p = path(exchange)
    if not p.exists():
        return {"built": False}
    md = pq.read_schema(p).metadata or {}
    stamp = json.loads(md.get(b"mdhub_stamp", b"{}"))
    return {"built": True, **stamp}


def build(db_factory: Callable[[], Session], exchange: str, log: Callable[[str], None] = print,
          progress: Callable[[int, int], None] | None = None, cancelled: Callable[[], bool] = lambda: False) -> dict:
    db = db_factory()
    try:
        codes = codes_for(db, exchange)
        meta = _meta(db, exchange)
        stamp_src = source_stamp(db, exchange)
    finally:
        db.close()
    if not codes:
        raise ValueError(f"{exchange}: no hay acciones (Common Stock) con precios descargados")
    log(f"{exchange}: {len(codes)} acciones con precios; se calcula por lotes de {BATCH}")
    # todo se va juntando lote a lote (tablas arrow por lote y agregados semanales ya reducidos), para no tener
    # millones de objetos Python en memoria al final (US: 2,7 millones de filas acción-mes)
    month_tabs: list[pa.Table] = []
    n_month = 0
    sem_acc: pd.DataFrame | None = None
    top_acc: pd.DataFrame | None = None
    t0 = datetime.now(timezone.utc)
    for i in range(0, len(codes), BATCH):
        if cancelled():
            raise RuntimeError("cancelado")
        batch = codes[i:i + BATCH]
        db = db_factory()
        try:
            rows = db.execute(_SQL, {"ex": exchange, "codes": batch}).all()
        finally:
            db.close()
        semanales = [r for r in rows if r.semana is not None]
        if semanales:
            agg, tp = ss.aggregate_batch(semanales, meta)
            sem_acc, top_acc = ss.merge(sem_acc, top_acc, agg, tp)
        del semanales
        cols: dict[str, list] = {f.name: [] for f in SCHEMA}
        for code, mes, semana, monto, dias, max_dia, limpio, n_at, _adj, _ult in rows:
            if semana is not None:
                continue
            sec, bolsa, nombre = meta.get(code, (SIN_SECTOR, None, None))
            for k, v in (("code", code), ("mes", mes), ("monto", float(monto)), ("dias", int(dias)),
                         ("max_dia", float(max_dia)), ("monto_limpio", float(limpio)), ("n_atipicos", int(n_at)),
                         ("sector", sec), ("bolsa", bolsa), ("nombre", nombre)):
                cols[k].append(v)
        del rows
        month_tabs.append(pa.table(cols, schema=SCHEMA))
        n_month += month_tabs[-1].num_rows
        del cols
        done = min(i + BATCH, len(codes))
        if progress:
            progress(done, len(codes))
        if done % (BATCH * 10) == 0 or done == len(codes):
            log(f"{done}/{len(codes)} acciones ({n_month} filas acción-mes)")
    table = pa.concat_tables(month_tabs)
    del month_tabs
    table = table.sort_by([("mes", "ascending"), ("code", "ascending")])
    stamp = {"built_at": t0.isoformat(), "source": stamp_src, "version": VERSION, "n_codes": len(codes),
             "n_rows": table.num_rows}
    table = table.replace_schema_metadata({b"mdhub_stamp": json.dumps(stamp).encode()})
    p = path(exchange)
    p.parent.mkdir(parents=True, exist_ok=True)
    # primero los semanales y al final el mensual (su sello es el que marca el cálculo como hecho)
    if sem_acc is not None:
        ss.write(exchange, sem_acc, top_acc, stamp)
    tmp = p.with_suffix(".tmp")
    pq.write_table(table, tmp)
    tmp.replace(p)  # el archivo anterior se reemplaza entero solo si el cálculo terminó
    _cache.pop(exchange, None)
    log(f"listo: {table.num_rows} filas acción-mes en {p.name}; semanal en {ss.path(exchange).name}")
    return stamp


# ── consultas ──

_cache: dict[str, tuple[float, pd.DataFrame]] = {}
_lock = threading.Lock()


def load(exchange: str) -> pd.DataFrame:
    p = path(exchange)
    if not p.exists():
        raise FileNotFoundError(f"{exchange}: falta calcular (botón Calcular)")
    mtime = p.stat().st_mtime
    with _lock:
        hit = _cache.get(exchange)
        if hit and hit[0] == mtime:
            return hit[1]
    df = pq.read_table(p).to_pandas()
    df["bolsa"] = df["bolsa"].fillna("(sin dato)")
    for c in ("sector", "bolsa", "mes"):
        df[c] = df[c].astype("category")
    with _lock:
        _cache[exchange] = (mtime, df)
    return df


def _filter(df: pd.DataFrame, bolsas: list[str] | None, desde: str | None, hasta: str | None) -> pd.DataFrame:
    m = pd.Series(True, index=df.index)
    if bolsas:
        m &= df["bolsa"].isin(bolsas)
    if desde:
        m &= df["mes"].astype(str) >= desde[:7]
    if hasta:
        m &= df["mes"].astype(str) <= hasta[:7]
    out = df[m].copy()
    out["mes"] = out["mes"].astype(str)
    return out


def _period(df: pd.DataFrame, freq: str) -> pd.Series:
    return df["mes"].str[:4] if freq == "anual" else df["mes"]


def bolsas(exchange: str) -> list[dict]:
    df = _use(load(exchange), True)
    g = df.groupby("bolsa", observed=True).agg(monto=("monto", "sum"), n=("code", "nunique"))
    tot = g["monto"].sum() or 1
    return [{"bolsa": b, "n_codes": int(r.n), "share": float(r.monto / tot),
             "principal": exchange != "US" or b in US_PRINCIPALES}
            for b, r in g.sort_values("monto", ascending=False).iterrows()]


def _use(df: pd.DataFrame, limpio: bool) -> pd.DataFrame:
    """limpio: el monto sin los días atípicos (> 100 veces lo normal de la acción) pasa a ser `monto`."""
    if limpio:
        df = df.assign(monto=df["monto_limpio"])
    return df[df["monto"] > 0]


def resumen(exchange: str, bolsas_sel: list[str] | None, freq: str = "anual", desde: str | None = None,
            hasta: str | None = None, limpio: bool = True) -> dict:
    df = _use(_filter(load(exchange), bolsas_sel, desde, hasta), limpio)
    if df.empty:
        return {"periodos": [], "sectores": [], "total": [], "diario": [], "dias": [], "monto": {}, "share": {},
                "n": {}, "share_prom": {}, "n_codes": 0}
    df["per"] = _period(df, freq)
    by = df.groupby(["per", "sector"], observed=True).agg(monto=("monto", "sum"), n=("code", "nunique"))
    periodos = sorted(df["per"].unique())
    total = df.groupby("per")["monto"].sum().reindex(periodos)
    # días hábiles de cada período: el máximo de días con transacciones de alguna acción en cada mes, sumado
    dias_mes = df.groupby("mes")["dias"].max()
    dias = dias_mes.groupby(dias_mes.index.str[:4] if freq == "anual" else dias_mes.index).sum().reindex(periodos)
    sectores = list(df.groupby("sector", observed=True)["monto"].sum().sort_values(ascending=False).index)
    monto, share, n, share_prom = {}, {}, {}, {}
    for s in sectores:
        ms = by.xs(s, level="sector")["monto"].reindex(periodos).fillna(0)
        ns = by.xs(s, level="sector")["n"].reindex(periodos).fillna(0)
        sh = (ms / total).fillna(0)
        monto[s] = [float(v) for v in ms]
        share[s] = [float(v) * 100 for v in sh]
        n[s] = [int(v) for v in ns]
        share_prom[s] = float(sh.mean() * 100)  # promedio simple de las participaciones del rango
    return {"periodos": periodos, "sectores": sectores, "total": [float(v) for v in total],
            "dias": [int(v) for v in dias], "diario": [float(t / d) if d else None for t, d in zip(total, dias)],
            "monto": monto, "share": share, "n": n, "share_prom": share_prom, "n_codes": int(df["code"].nunique())}


def top(exchange: str, bolsas_sel: list[str] | None, periodo: str, sector: str | None, limit: int = 25,
        limpio: bool = True) -> dict:
    """Acciones con más monto en un período (mes AAAA-MM o año AAAA), del sector o de todo el mercado."""
    freq = "anual" if len(periodo) == 4 else "mensual"
    df = _filter(load(exchange), bolsas_sel, None, None)
    df = df.assign(monto_total=df["monto"])
    df = _use(df, limpio)
    df = df[_period(df, freq) == periodo]
    total = float(df["monto"].sum())
    if sector:
        df = df[df["sector"] == sector]
    sec_total = float(df["monto"].sum())
    g = (df.groupby("code").agg(monto=("monto", "sum"), dias=("dias", "sum"), max_dia=("max_dia", "max"),
                                monto_total=("monto_total", "sum"), n_atipicos=("n_atipicos", "sum"),
                                nombre=("nombre", "first"), sector=("sector", "first"), bolsa=("bolsa", "first"))
         .sort_values("monto", ascending=False))
    rows = [{"code": c, "nombre": r.nombre, "sector": r.sector, "bolsa": r.bolsa, "monto": float(r.monto),
             "dias": int(r.dias), "max_dia": float(r.max_dia), "monto_total": float(r.monto_total),
             "n_atipicos": int(r.n_atipicos),
             "share_sector": float(r.monto / sec_total * 100) if sec_total else None,
             "share_total": float(r.monto / total * 100) if total else None} for c, r in g.head(limit).iterrows()]
    return {"periodo": periodo, "sector": sector, "total": total, "total_sector": sec_total,
            "n_codes": int(len(g)), "rows": rows}


def csv_export(exchange: str, bolsas_sel: list[str] | None, freq: str, desde: str | None, hasta: str | None,
               tabla: str = "sector", sep: str = ";", limpio: bool = True) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=sep)
    num = (lambda v: f"{v:.6f}".replace(".", ",")) if sep == ";" else (lambda v: f"{v:.6f}")
    if tabla == "accion":
        df = _filter(load(exchange), bolsas_sel, desde, hasta)
        w.writerow(["mes", "codigo", "nombre", "sector", "bolsa", "monto", "monto_sin_atipicos", "dias_atipicos",
                    "dias", "max_dia"])
        for r in df.sort_values(["mes", "monto"], ascending=[True, False]).itertuples():
            w.writerow([r.mes, r.code, r.nombre or "", r.sector, r.bolsa, num(r.monto), num(r.monto_limpio),
                        r.n_atipicos, r.dias, num(r.max_dia)])
        return buf.getvalue()
    res = resumen(exchange, bolsas_sel, freq, desde, hasta, limpio)
    w.writerow(["periodo", "sector", "monto", "participacion_pct", "desvio_vs_promedio_pp", "n_acciones",
                "monto_total_mercado", "dias"])
    for i, p in enumerate(res["periodos"]):
        for s in res["sectores"]:
            w.writerow([p, s, num(res["monto"][s][i]), num(res["share"][s][i]),
                        num(res["share"][s][i] - res["share_prom"][s]), res["n"][s][i], num(res["total"][i]),
                        res["dias"][i]])
    return buf.getvalue()
