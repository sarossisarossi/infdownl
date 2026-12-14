"""Rentabilidad diaria de la cartera de acciones (ACC) de cada AFP, por fondo, y su validación.

Mismo método que la rentabilidad mensual (`rentabilidad.py`): la cartera al cierre del mes anterior (d0) se mantiene
con **los mismos nominales** y se valoriza cada día hábil t del mes con el precio SAFP de t (el último hasta 7 días
antes). Los dividendos y acciones corporativas entran el primer día después de su fecha límite (cuando el precio
queda ex): valor(t) = valor de `stock_month` con los eventos de [d0, t) y el precio de t. El último día del mes usa
el precio de las carteras, como la mensual, así que si todas las acciones tienen precio todos los días, encadenar
los días del mes da exactamente la rentabilidad mensual (control 1).

Retorno del día t: suma del valor en t / suma del valor en t−1. Una acción sin precio en t (ni hasta 7 días antes)
queda en su último valor, como en la valorización del fondo; `cobertura` = fracción del valor del día anterior que
sí tuvo precio. El total AFP suma las carteras de todas las AFP del fondo.

Los precios SAFP son los de valorización de las AFP (los mismos de las carteras a fin de mes), no precios de cierre:
el archivo del día d trae los precios del mercado del día hábil anterior (contra el IPSA la correlación diaria es
0,04 con la misma fecha y 0,85 corrida un día). Por eso cada fila lleva `fecha` (valorización, la de las carteras) y
`fecha_mercado` (día hábil SAFP anterior); EODHD y el IPSA se comparan con `fecha_mercado`.

Después de la última cartera publicada, esa cartera se mantiene congelada hasta el último día con precios SAFP: esos
días van marcados `estimado`. Cuando llega una cartera nueva, el archivo se rearma completo y los días estimados se
reemplazan por los calculados con la cartera real.

Control 2: la misma cartera, día a día (por fecha de mercado), con los precios ajustados de EODHD (bolsa SN,
`adjusted_close`, que ajusta por dividendos y splits): retorno = Σ valor(t−1) × retorno EODHD de la acción /
Σ valor(t−1), con las acciones que tienen precio EODHD ambos días. Las diferencias grandes apuntan a precios malos o
eventos mal cargados.

Fuente "cierre" (`rentabilidad.Cierre`): en vez de SAFP, el cierre del boletín → EODHD close → último cierre del
boletín → SAFP del día hábil siguiente. Las fechas ya son de mercado (`fecha_mercado` = `fecha`), el calendario es el
de los boletines y EODHD, y no hay caso especial el último día del mes. Cada fila trae qué fracción del valor salió de
cada fuente (`f_*`), y el control 3 compara el mes con la rentabilidad mensual con precios SAFP.
"""
from __future__ import annotations

import bisect
import json
import math
import threading
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from app.afp import rentabilidad as R
from app.afp import service

VERSION = 3
EOD_MAX_AGE = 7                       # días hacia atrás para el precio EODHD
TOL_MENSUAL = 1e-4                    # control 1: diferencia aceptada (0,01 pp) entre diaria encadenada y mensual
# control 2, por mes: |diaria encadenada − misma cartera con EODHD|. Con precios de cierre contra los de
# valorización SAFP la diferencia normal es ~0,5 pp (p90 1,3 pp desde 2015)
TOL_EODHD_OK, TOL_EODHD_REVISAR = 0.015, 0.03
COB_MIN = 0.95                        # cobertura mínima (fracción del valor con precio ese día)
ALERTA_DIF = 0.05                     # acción-mes: |retorno SAFP − retorno EODHD| > 5 pp se lista

SCHEMA = pa.schema([
    ("fondo", pa.string()), ("afp", pa.string()), ("fecha", pa.date32()), ("fecha_mercado", pa.date32()),
    ("cartera", pa.date32()),
    ("mes", pa.string()), ("estimado", pa.bool_()), ("retorno", pa.float64()), ("cobertura", pa.float64()),
    ("valor", pa.float64()), ("retorno_eodhd", pa.float64()), ("cobertura_eodhd", pa.float64()),
    # fracción del valor del día según la fuente del precio (solo en la fuente "cierre")
    ("f_boletin", pa.float64()), ("f_eodhd", pa.float64()), ("f_pegado", pa.float64()), ("f_safp", pa.float64()),
])
# acciones cuyo retorno del mes con precios SAFP (y eventos) difiere del de EODHD: apuntan a qué revisar
ALERTAS_SCHEMA = pa.schema([
    ("mes", pa.string()), ("nemo", pa.string()), ("fecha_ini", pa.date32()), ("fecha_fin", pa.date32()),
    ("retorno_safp", pa.float64()), ("retorno_eodhd", pa.float64()), ("dif", pa.float64()),
    ("peso_max", pa.float64()), ("n_carteras", pa.int32()), ("fondos", pa.string()),
])


# ------------------------------------------------------------------ cálculo (puro)
def _periods(holdings) -> list[tuple[str, str, date, date, dict, bool]]:
    """(afp, fondo, d0, d1, cartera en d0, estimado). d1 = None en el período estimado (hasta el último precio)."""
    last = max((rows[-1][0] for rows in holdings.values() if rows), default=None)
    out = []
    for (afp, fondo), rows in sorted(holdings.items()):
        for (d0, h0), (d1, _) in zip(rows, rows[1:]):
            if (d1.year * 12 + d1.month) - (d0.year * 12 + d0.month) == 1:
                out.append((afp, fondo, d0, d1, h0, False))
        if rows and rows[-1][0] == last:
            out.append((afp, fondo, last, None, rows[-1][1], True))
    return out


def _eod_on_or_before(eod: dict[str, tuple[list[date], list[float]]], nemo: str, d: date) -> float | None:
    s = eod.get(nemo)
    if not s:
        return None
    i = bisect.bisect_right(s[0], d) - 1
    return s[1][i] if i >= 0 and (d - s[0][i]).days <= EOD_MAX_AGE else None


def compute(holdings, safp: dict[str, list[dict]], events_for, terms_for, aliases: list[dict], parse_ratio,
            parse_strike, eod: dict[str, tuple[list[date], list[float]]] | None = None,
            hasta: date | None = None, cierre: tuple | None = None) -> tuple[dict, dict]:
    """Devuelve (columnas de SCHEMA, columnas de ALERTAS_SCHEMA). `eod`: {nemo: (fechas, adjusted_close)} de EODHD; `hasta`: último día
    del período estimado (por defecto, el último día con precios). `cierre` = (boletín, EODHD close) → fuente
    "cierre"; si no, precios SAFP."""
    eod = eod or {}
    cx = R._Ctx(holdings, safp, events_for, aliases)
    pr = R.Cierre(cx, *cierre) if cierre is not None else None
    dias = pr.dias() if pr else sorted({d for ds_ in cx.safp_dates.values() for d in ds_})
    hasta = hasta or (dias[-1] if dias else None)

    def mercado(d: date) -> date:
        if pr:
            return d                           # los cierres ya son del día de mercado
        # el precio SAFP fechado d es el del mercado del día hábil anterior (vector de valorización de d)
        i = bisect.bisect_left(dias, d)
        return dias[i - 1] if i else d - timedelta(days=1)

    def precio(nemo: str, t: date, last_day: bool) -> tuple[float | None, str | None]:
        if pr:
            r = pr.at(nemo, t)
            return (r[0], r[1]) if r else (None, None)
        return cx.price_at(nemo, t, cartera=last_day), None

    def p_inicial(nemo: str, d0: date, p_cartera: float) -> float:
        if pr:
            r = pr.at(nemo, d0)
            return r[0] if r else p_cartera
        return p_cartera

    # valor por acción inicial de (nemo, d0, d1) en cada día: se comparte entre AFP y fondos
    memo: dict[tuple, list[float | None]] = {}
    memo_f: dict[tuple, list[str | None]] = {}       # fuente del precio de la acción en cada día

    def per_share(nemo: str, d0: date, d1: date | None, days: list[date]) -> list[float | None]:
        key = (nemo, d0, d1)
        if key in memo:
            return memo[key]
        end = d1 or hasta
        month_evs = cx.evs(nemo, d0, end + timedelta(days=1))
        fls = [e["fec_lim"] for e in month_evs]
        p0 = p_inicial(nemo, d0, cx.cart_px.get((d0, nemo)) or 0.0)
        # la acción ya no está al cierre y las carteras muestran lo recibido: se entregó en el evento, y desde el día
        # ex deja de valer (si no, entre el día ex y el cierre se contaría dos veces: ella y lo recibido)
        gone = d1 is not None and (d1, nemo) not in cx.present
        cum = pr.price if pr else cx.safp_on_or_before
        vals: list[float | None] = []
        fts: list[str | None] = []
        for t in days:
            last_day = d1 is not None and t == d1 and not pr
            px, ft = precio(nemo, t, last_day)
            fts.append(ft)
            k = bisect.bisect_left(fls, t)          # eventos con fecha límite < t
            if not k:
                vals.append(px)
                continue
            r = R.stock_month(nemo, 1.0, p0, month_evs[:k],
                              lambda n, _t=t, _l=last_day: precio(n, _t, _l)[0], cum,
                              (lambda cp, _n=nemo: cx.observed(_n, cp, d0, d1)) if d1 else (lambda cp: None),
                              terms_for, parse_ratio, parse_strike, main_gone=gone)
            vals.append(r["main"]["v1"])
        memo[key] = vals
        memo_f[key] = fts
        return vals

    eod_memo: dict[tuple, list[float | None]] = {}

    def eod_px(nemo: str, d0: date, d1: date | None, days: list[date]) -> list[float | None]:
        # precio EODHD en d0 y en cada día (índice 0 = d0)
        key = (nemo, d0, d1)
        if key not in eod_memo:
            eod_memo[key] = [_eod_on_or_before(eod, nemo, mercado(t)) for t in [d0, *days]]
        return eod_memo[key]

    cols = {f.name: [] for f in SCHEMA}
    held: dict[tuple, list] = {}              # (nemo, d0, d1) → [peso máximo, n carteras, fondos]
    groups: dict[tuple, list] = {}            # (fondo, d0, d1) → [(afp, filas)] para el total
    for afp, fondo, d0, d1, h0, est in _periods(holdings):
        end = d1 or hasta
        if end is None or end <= d0:
            continue
        lo, hi = bisect.bisect_right(dias, d0), bisect.bisect_right(dias, end)
        days = dias[lo:hi]
        if not days:
            continue                           # antes de 2001 no hay precios SAFP diarios
        if d1 is not None and (not days or days[-1] != d1):
            days = days + [d1]                 # cierre del mes según las carteras, aunque SAFP no tenga ese día
        if not days:
            continue
        rows = []
        for nemo, (u, p, _) in h0.items():
            if u > 0 and p > 0:
                w = per_share(nemo, d0, d1, days)
                rows.append((nemo, u, p_inicial(nemo, d0, p), w, eod_px(nemo, d0, d1, days),
                             memo_f[(nemo, d0, d1)]))
        if not rows:
            continue
        if d1 is not None:
            v0 = sum(r[1] * r[2] for r in rows)
            for nemo, u, p, *_ in rows:
                h = held.setdefault((nemo, d0, d1), [0.0, 0, set()])
                h[0] = max(h[0], u * p / v0)
                h[1] += 1
                h[2].add(fondo)
        groups.setdefault((fondo, d0, d1, est), []).append((afp, rows, days))
        _emit(cols, fondo, afp, d0, d1, est, days, rows, mercado)
    for (fondo, d0, d1, est), items in groups.items():
        days = items[0][2]
        rows = [r for _, rs, ds_ in items if ds_ == days for r in rs]
        _emit(cols, fondo, "total", d0, d1, est, days, rows, mercado)

    alertas = {f.name: [] for f in ALERTAS_SCHEMA}
    for (nemo, d0, d1), (peso, n, fondos) in sorted(held.items(), key=lambda kv: (kv[0][2], kv[0][0])):
        w, q = memo.get((nemo, d0, d1)), eod_memo.get((nemo, d0, d1))
        p0 = p_inicial(nemo, d0, cx.cart_px.get((d0, nemo)) or 0.0)
        if not w or not q or w[-1] is None or not p0 or not q[0] or not q[-1]:
            continue
        rs, re_ = w[-1] / p0 - 1, q[-1] / q[0] - 1
        if abs(rs - re_) > ALERTA_DIF:
            for c, v in (("mes", f"{d1:%Y-%m}"), ("nemo", nemo), ("fecha_ini", d0), ("fecha_fin", d1),
                         ("retorno_safp", rs), ("retorno_eodhd", re_), ("dif", rs - re_), ("peso_max", peso),
                         ("n_carteras", n), ("fondos", "".join(sorted(fondos)))):
                alertas[c].append(v)
    return cols, alertas


def _emit(cols, fondo, afp, d0, d1, est, days, rows, mercado):
    """Retornos diarios de una cartera. Filas: (nemo, nominales, precio inicial, valor por acción en cada día,
    precio EODHD en d0 y en cada día, fuente del precio en cada día)."""
    prev = [r[1] * r[2] for r in rows]                    # valor de cada acción el día anterior (d0: inicial)
    mes = f"{d1:%Y-%m}" if d1 else None
    for k, t in enumerate(days):
        cur = [r[1] * r[3][k] if r[3][k] is not None else None for r in rows]
        # una acción sin precio hoy se mantiene en su último valor (así se valoriza en el fondo): el encadenado
        # cuadra con el mes, y la cobertura dice qué fracción del valor tuvo precio hoy
        base = sum(prev)
        hoy = [b if b is not None else a for a, b in zip(prev, cur)]
        con_precio = sum(a for a, b in zip(prev, cur) if b is not None)
        e_num = e_den = 0.0
        for r, a in zip(rows, prev):
            q0, q1 = r[4][k], r[4][k + 1]
            if q0 and q1:
                e_num += a * (q1 / q0 - 1)
                e_den += a
        tot = sum(hoy)
        por_fuente: dict[str, float] = {}
        for r, b in zip(rows, cur):
            if b is not None and r[5][k]:
                por_fuente[r[5][k]] = por_fuente.get(r[5][k], 0.0) + b
        fv = sum(por_fuente.values())
        for c, v in (("fondo", fondo), ("afp", afp), ("fecha", t), ("fecha_mercado", mercado(t)), ("cartera", d0), ("mes", mes), ("estimado", est),
                     ("retorno", tot / base - 1 if base else None), ("cobertura", con_precio / base if base else None),
                     ("valor", tot), ("retorno_eodhd", e_num / e_den if e_den else None),
                     ("cobertura_eodhd", e_den / base if base else None),
                     *((col, por_fuente.get(f, 0.0) / fv if fv else None) for f, col in R.FUENTE_COL.items())):
            cols[c].append(v)
        # una acción sin precio hoy conserva su último valor para mañana (no se pierde el tramo)
        prev = hoy


# ------------------------------------------------------------------ datos y archivo guardado
def _suf(fuente: str) -> str:
    return "" if fuente == "safp" else f"_{fuente}"


def path(output: Path, fuente: str = "safp") -> Path:
    return output.with_name(output.stem + f"_rentabilidad_diaria{_suf(fuente)}.parquet")


def path_alertas(output: Path, fuente: str = "safp") -> Path:
    return output.with_name(output.stem + f"_rentabilidad_diaria{_suf(fuente)}_alertas.parquet")


def version(db, fuente: str = "safp") -> str:
    """Huella de todo lo que entra: eventos y overrides (como la mensual), precios SAFP y EODHD."""
    from sqlalchemy import text

    from app.ingest import safp_consolidar

    eod = db.execute(text("select count(*)||':'||coalesce(max(date)::text,'')||':'||coalesce(max(fetched_at)::text,'') "
                          "from eodhd.eod_price where exchange_code = 'SN'")).scalar()
    safp_m = safp_consolidar.OUT.stat().st_mtime_ns if safp_consolidar.OUT.exists() else 0
    v = f"v{VERSION}.{R.VERSION}|{R.events_version(db)}|safp:{safp_m}|eod:{eod}"
    return v + f"|{R.precios_version(db)}" if fuente == "cierre" else v


def _stamp(output: Path, ver: str) -> str:
    return json.dumps({"source_mtime_ns": output.stat().st_mtime_ns, "version": ver})


def up_to_date(db, output: Path | None = None, fuente: str = "safp") -> bool:
    output = output or service.paths()[1]
    p = path(output, fuente)
    if not output.exists() or not p.exists() or not path_alertas(output, fuente).exists():
        return False
    try:
        meta = pq.read_schema(p).metadata or {}
    except Exception:
        return False
    return meta.get(b"mdhub_stamp", b"").decode() == _stamp(output, version(db, fuente))


def build(db, fuente: str = "safp") -> int:
    """Recalcula todo (incluidos los días estimados) y reemplaza el archivo. Devuelve las filas escritas."""
    from app.extract.dividendos import _parse_ratio, normalize_descrip
    from app.store import safp_prices
    from app.store.investment_evolution import db_providers, parse_strike
    from app.store.price_links import db_alias_links

    R._check(fuente)
    _, output = service.paths()
    ver = version(db, fuente)
    holdings = R._holdings()
    events_for, terms_for = db_providers(db)
    cierre = (R.boletin_closes(db), R.eod_series(db, "close")) if fuente == "cierre" else None
    cols, alertas = compute(holdings, safp_prices.all_prices(db) if holdings else {}, events_for, terms_for,
                            db_alias_links(db), lambda d: _parse_ratio(normalize_descrip(d)), parse_strike,
                            eod=R.eod_series(db, "adjusted_close"), cierre=cierre)
    meta = {b"mdhub_stamp": _stamp(output, ver).encode()}
    table = pa.table(cols, schema=SCHEMA.with_metadata(meta))
    table = table.sort_by([("fondo", "ascending"), ("afp", "ascending"), ("fecha", "ascending")])
    # alertas primero: el sello del archivo principal es el que dice que todo está al día
    for t, p in ((pa.table(alertas, schema=ALERTAS_SCHEMA.with_metadata(meta)), path_alertas(output, fuente)),
                 (table, path(output, fuente))):
        tmp = p.with_suffix(".parquet.tmp")
        pq.write_table(t, tmp, compression="zstd", row_group_size=50_000)
        tmp.replace(p)
    return table.num_rows


_lock = threading.Lock()


def ensure(db, fuente: str = "safp") -> Path:
    R._check(fuente)
    _, output = service.paths()
    if not output.exists():
        raise FileNotFoundError("no existe el parquet consolidado: primero hay que consolidar CarterasAFP")
    with _lock:
        if not up_to_date(db, output, fuente):
            build(db, fuente)
    return path(output, fuente)


def _load(db, fondo: str, fuente: str = "safp") -> list[dict]:
    p = ensure(db, fuente)
    rows = ds.dataset(str(p)).to_table(filter=ds.field("fondo") == fondo).to_pylist()
    if not rows:
        fondos = sorted(set(ds.dataset(str(p)).to_table(columns=["fondo"])["fondo"].to_pylist()))
        raise service.FilterError(f"fondo no válido: {fondo} (hay {', '.join(fondos)})")
    return rows


def _stats(rets: list[float | None], bench: list[float | None]) -> dict:
    """Acumulado, anualizado, volatilidad, máxima caída, y contra el IPSA: correlación, beta, tracking error."""
    acc, peak, mdd, n, xs = 1.0, 1.0, 0.0, 0, []
    for r in rets:
        if r is None:
            continue
        acc *= 1 + r
        peak = max(peak, acc)
        mdd = min(mdd, acc / peak - 1)
        n += 1
        xs.append(r)
    out = {"acumulado": acc - 1 if n else None, "n": n, "max_caida": mdd if n else None,
           "anual": acc ** (252 / n) - 1 if n >= 252 else None, "vol_anual": None, "mejor": max(xs, default=None),
           "peor": min(xs, default=None), "corr_ipsa": None, "beta_ipsa": None, "te_anual": None}
    if n > 2:
        m = sum(xs) / n
        out["vol_anual"] = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1) * 252)
    pairs = [(r, b) for r, b in zip(rets, bench) if r is not None and b is not None]
    if len(pairs) > 20:
        k = len(pairs)
        mr, mb = sum(p[0] for p in pairs) / k, sum(p[1] for p in pairs) / k
        cov = sum((p[0] - mr) * (p[1] - mb) for p in pairs) / (k - 1)
        vr = sum((p[0] - mr) ** 2 for p in pairs) / (k - 1)
        vb = sum((p[1] - mb) ** 2 for p in pairs) / (k - 1)
        if vr > 0 and vb > 0:
            out["corr_ipsa"] = cov / math.sqrt(vr * vb)
            out["beta_ipsa"] = cov / vb
        d = [p[0] - p[1] for p in pairs]
        md = sum(d) / k
        out["te_anual"] = math.sqrt(sum((x - md) ** 2 for x in d) / (k - 1) * 252)
    return out


def _ipsa_rets(db, fechas: list[date]) -> list[float | None]:
    """Retorno diario del IPSA alineado con las fechas (del cierre del día anterior de la lista a este)."""
    ix = R._ipsa(db)
    out: list[float | None] = []
    prev = None
    for d in fechas:
        cur = R._ipsa_at(ix, d)
        out.append(cur[1] / prev[1] - 1 if cur and prev and cur[0] != prev[0] else (0.0 if cur and prev else None))
        prev = cur
    return out


def serie(db, fondo: str, desde: date | None = None, hasta: date | None = None, fuente: str = "safp") -> dict:
    """Retornos diarios de cada AFP (y total) entre dos fechas de mercado, el IPSA en las mismas fechas y
    estadísticas. Las fechas son de mercado (el día cuyos precios se usan); la valorización es al día hábil siguiente."""
    rows = _load(db, fondo, fuente)
    todas = sorted({r["fecha_mercado"] for r in rows})
    lo = desde or (todas[-1] - timedelta(days=365))
    hi = hasta or todas[-1]
    fechas = [d for d in todas if lo <= d <= hi]
    idx = {d: i for i, d in enumerate(fechas)}
    afps: dict[str, list] = {}
    eodr: dict[str, list] = {}
    cob: dict[str, list] = {}
    est_desde = None
    for r in rows:
        if r["estimado"] and (est_desde is None or r["fecha_mercado"] < est_desde):
            est_desde = r["fecha_mercado"]
        i = idx.get(r["fecha_mercado"])
        if i is None:
            continue
        afps.setdefault(r["afp"], [None] * len(fechas))[i] = R._f(r["retorno"])
        eodr.setdefault(r["afp"], [None] * len(fechas))[i] = R._f(r["retorno_eodhd"])
        cob.setdefault(r["afp"], [None] * len(fechas))[i] = R._f(r["cobertura"])
    ipsa = _ipsa_rets(db, fechas)
    stats = {a: _stats(v, ipsa) for a, v in afps.items()}
    stats["ipsa"] = _stats(ipsa, ipsa)
    ult_cartera = max(r["cartera"] for r in rows)
    return {"fondo": fondo, "fuente": fuente, "fechas": [d.isoformat() for d in fechas], "primera": todas[0].isoformat(),
            "ultima": todas[-1].isoformat(), "estimado_desde": est_desde.isoformat() if est_desde else None,
            "ultima_cartera": ult_cartera.isoformat(), "afps": afps, "eodhd": eodr, "cobertura": cob,
            "ipsa": ipsa, "stats": stats}


def control(db, fondo: str, fuente: str = "safp") -> dict:
    """Validación mes a mes por AFP: diaria encadenada vs mensual (control 1) y vs la misma cartera con precios
    EODHD (control 2), con la cobertura de precios; y las acciones del fondo con diferencias SAFP/EODHD grandes."""
    rows = _load(db, fondo, fuente)

    def por_mes(f: str) -> dict:
        s = R.serie(db, fondo, f)
        return {(a, m): v for a, vals in s["afps"].items() for m, v in zip(s["meses"], vals)}
    mens = por_mes(fuente)
    # control 3 (fuente "cierre"): contra la rentabilidad mensual con precios SAFP
    ref = por_mes("safp") if fuente != "safp" else None
    acc: dict[tuple, dict] = {}
    for r in rows:
        key = (r["afp"], r["mes"] or "estimado")
        a = acc.setdefault(key, {"d": 1.0, "e": 1.0, "n": 0, "ne": 0, "cob": 1.0, "cobe": 0.0, "fv": {},
                                 "desde": r["fecha_mercado"], "hasta": r["fecha_mercado"]})
        if r.get("f_boletin") is not None:
            for col in R.FUENTE_COL.values():
                a["fv"][col] = a["fv"].get(col, 0.0) + (r[col] or 0.0)
        a["hasta"] = r["fecha_mercado"]
        if r["retorno"] is not None:
            a["d"] *= 1 + r["retorno"]
            a["n"] += 1
        a["cob"] = min(a["cob"], r["cobertura"] if r["cobertura"] is not None else 0.0)
        if r["retorno_eodhd"] is not None:
            a["e"] *= 1 + r["retorno_eodhd"]
            a["ne"] += 1
            a["cobe"] += r["cobertura_eodhd"] or 0.0
    out = []
    resumen = {"control_mensual": {}, "control_eodhd": {}, **({"control_safp": {}} if ref is not None else {})}
    for (afp, mes), a in sorted(acc.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        m = mens.get((afp, mes))
        diaria = a["d"] - 1 if a["n"] else None
        eodhd = a["e"] - 1 if a["ne"] else None
        cobe = a["cobe"] / a["n"] if a["n"] else 0.0         # cobertura EODHD promedio del mes
        dif_m = diaria - m if diaria is not None and m is not None else None
        if mes == "estimado":
            c1 = "estimado"
        elif dif_m is None:
            c1 = "sin_dato"
        else:
            c1 = "ok" if abs(dif_m) <= TOL_MENSUAL else ("revisar" if abs(dif_m) <= 10 * TOL_MENSUAL else "error")
        dif_e = diaria - eodhd if diaria is not None and eodhd is not None else None
        c2 = "sin_dato" if dif_e is None or cobe < 0.5 else (
            "ok" if abs(dif_e) <= TOL_EODHD_OK else "revisar" if abs(dif_e) <= TOL_EODHD_REVISAR else "error")
        extra = {}
        if ref is not None:
            rs = ref.get((afp, mes))
            dif_s = m - rs if m is not None and rs is not None else None
            c3 = "estimado" if mes == "estimado" else "sin_dato" if dif_s is None else (
                "ok" if abs(dif_s) <= TOL_EODHD_OK else "revisar" if abs(dif_s) <= TOL_EODHD_REVISAR else "error")
            extra = {"safp": R._f(rs), "dif_safp": R._f(dif_s), "control_safp": c3}
            resumen["control_safp"][c3] = resumen["control_safp"].get(c3, 0) + 1
        # fuentes del precio: promedio de los días del mes
        fuentes = {f: R._f(a["fv"][col] / a["n"]) for f, col in R.FUENTE_COL.items()} if a["fv"] and a["n"] else None
        for k, c in (("control_mensual", c1), ("control_eodhd", c2)):
            resumen[k][c] = resumen[k].get(c, 0) + 1
        out.append({"afp": afp, "mes": mes, "desde": a["desde"].isoformat(), "hasta": a["hasta"].isoformat(),
                    "dias": a["n"], "mensual": R._f(m), "diaria": R._f(diaria), "dif_mensual": R._f(dif_m),
                    "control_mensual": c1, "cobertura_min": R._f(a["cob"]), "cobertura_ok": a["cob"] >= COB_MIN,
                    "eodhd": R._f(eodhd), "dif_eodhd": R._f(dif_e), "cobertura_eodhd": R._f(cobe),
                    "control_eodhd": c2, "fuentes": fuentes, **extra})
    al = ds.dataset(str(path_alertas(service.paths()[1], fuente))).to_table().to_pylist()
    alertas = [{**x, "fecha_ini": x["fecha_ini"].isoformat(), "fecha_fin": x["fecha_fin"].isoformat(),
                "retorno_safp": R._f(x["retorno_safp"]), "retorno_eodhd": R._f(x["retorno_eodhd"]),
                "dif": R._f(x["dif"]), "peso_max": R._f(x["peso_max"])}
               for x in al if fondo in (x["fondos"] or "")]
    return {"fondo": fondo, "fuente": fuente, "tol_mensual": TOL_MENSUAL, "tol_eodhd": [TOL_EODHD_OK, TOL_EODHD_REVISAR],
            "cob_min": COB_MIN, "alerta_dif": ALERTA_DIF, "resumen": resumen, "filas": out, "alertas": alertas}


def csv_export(db, fondo: str | None = None, sep: str = ";", fuente: str = "safp"):
    import io

    import pyarrow.csv as pacsv

    p = ensure(db, fuente)
    dataset = ds.dataset(str(p), format="parquet")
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
