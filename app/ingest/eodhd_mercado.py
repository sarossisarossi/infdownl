"""Monedas e índices de EODHD (pestaña EODHD › Monedas e índices).

Una lista fija de series (pares de monedas en la bolsa virtual FOREX e índices en INDX) más las que el usuario
agregue, con su último valor y variaciones, la serie mensual para el gráfico y el CSV diario. Las series
"calculadas" (BRLCLP, MXNCLP) no existen en EODHD: se arman cruzando con el dólar en las fechas comunes.
Los precios se guardan en eodhd.eod_price como cualquier ticker (descarga = job eodhd_eod)."""
from __future__ import annotations

import csv
import io
import math
from bisect import bisect_right
from datetime import date, timedelta

from sqlalchemy import and_, or_, text
from sqlalchemy.orm import Session

from app.models import EodhdEodDownload, EodhdEodPrice, EodhdSymbol

# (clave, grupo, nombre). Clave = "BOLSA:CÓDIGO", o "CALC:CÓDIGO" para las calculadas.
SERIES: list[tuple[str, str, str]] = [
    ("FOREX:USDCLP", "Peso chileno", "Dólar en pesos (USD/CLP)"),
    ("FOREX:EURCLP", "Peso chileno", "Euro en pesos (EUR/CLP)"),
    ("FOREX:GBPCLP", "Peso chileno", "Libra en pesos (GBP/CLP)"),
    ("CALC:BRLCLP", "Peso chileno", "Real en pesos (BRL/CLP) = USDCLP / USDBRL"),
    ("CALC:MXNCLP", "Peso chileno", "Peso mexicano en pesos (MXN/CLP) = USDCLP / USDMXN"),
    ("FOREX:CLFCLP", "Peso chileno", "UF en pesos (CLF/CLP)"),
    ("FOREX:CLPUSD", "Contra el dólar", "Peso chileno en dólares (CLP/USD)"),
    ("FOREX:EURUSD", "Contra el dólar", "Euro (EUR/USD)"),
    ("FOREX:GBPUSD", "Contra el dólar", "Libra (GBP/USD)"),
    ("FOREX:BRLUSD", "Contra el dólar", "Real (BRL/USD)"),
    ("FOREX:USDBRL", "Contra el dólar", "Dólar en reales (USD/BRL)"),
    ("FOREX:MXNUSD", "Contra el dólar", "Peso mexicano (MXN/USD)"),
    ("FOREX:USDMXN", "Contra el dólar", "Dólar en pesos mexicanos (USD/MXN)"),
    ("FOREX:USDJPY", "Contra el dólar", "Dólar en yenes (USD/JPY)"),
    ("FOREX:USDCNY", "Contra el dólar", "Dólar en yuanes (USD/CNY)"),
    ("FOREX:USDCHF", "Contra el dólar", "Dólar en francos suizos (USD/CHF)"),
    ("INDX:DXY", "Dólar global", "Índice dólar DXY (US Dollar Currency Index)"),
    ("INDX:NYICDX", "Dólar global", "ICE U.S. Dollar Index"),
    ("INDX:SPIPSA", "Chile", "IPSA (precio, sin dividendos)"),
    ("INDX:SPCLXIGPA", "Chile", "IGPA"),
    ("INDX:GSPC", "EE.UU.", "S&P 500 (precio)"),
    ("INDX:SP500TR", "EE.UU.", "S&P 500 Total Return (con dividendos)"),
    ("INDX:SPXEW", "EE.UU.", "S&P 500 equiponderado"),
    ("INDX:NDX", "EE.UU.", "Nasdaq 100"),
    ("INDX:IXIC", "EE.UU.", "Nasdaq Composite"),
    ("INDX:DJI", "EE.UU.", "Dow Jones Industrial"),
    ("US:IWM", "EE.UU.", "Russell 2000 vía ETF IWM (EODHD no tiene el índice: es de licencia FTSE Russell)"),
    ("INDX:VIX", "EE.UU.", "VIX (volatilidad)"),
    ("INDX:GSPE", "S&P 500 por sector", "Energía"),
    ("INDX:SP500-15", "S&P 500 por sector", "Materiales"),
    ("INDX:SP500-20", "S&P 500 por sector", "Industriales"),
    ("INDX:SP500-25", "S&P 500 por sector", "Consumo discrecional"),
    ("INDX:SP500-30", "S&P 500 por sector", "Consumo básico"),
    ("INDX:SP500-35", "S&P 500 por sector", "Salud"),
    ("INDX:SP500-40", "S&P 500 por sector", "Financiero"),
    ("INDX:SP500-45", "S&P 500 por sector", "Tecnología"),
    ("INDX:S5TELS", "S&P 500 por sector", "Servicios de comunicación"),
    ("INDX:SP500-55", "S&P 500 por sector", "Utilities (servicios básicos)"),
    ("INDX:SP500-60", "S&P 500 por sector", "Inmobiliario"),
    ("INDX:STOXX50E", "Mundo", "Euro Stoxx 50"),
    ("INDX:GDAXI", "Mundo", "DAX (Alemania)"),
    ("INDX:FCHI", "Mundo", "CAC 40 (Francia)"),
    ("INDX:IBEX", "Mundo", "IBEX 35 (España)"),
    ("INDX:N225", "Mundo", "Nikkei 225 (Japón)"),
    ("INDX:HSI", "Mundo", "Hang Seng (Hong Kong)"),
    ("INDX:SSEC", "Mundo", "Shanghai Composite"),
    ("INDX:BVSP", "Mundo", "Bovespa (Brasil)"),
    ("INDX:MXX", "Mundo", "IPC (México)"),
    ("FOREX:XAUUSD", "Materias primas", "Oro (USD por onza, XAU/USD)"),
    ("FOREX:XAGUSD", "Materias primas", "Plata (USD por onza, XAG/USD)"),
    ("INDX:BCOMHG", "Materias primas", "Cobre (Bloomberg Copper Subindex)"),
    ("INDX:BCOMHGTR", "Materias primas", "Cobre, total return (Bloomberg)"),
]

# calculadas: clave -> (numerador, denominador)
CALC = {
    "CALC:BRLCLP": ("FOREX:USDCLP", "FOREX:USDBRL"),
    "CALC:MXNCLP": ("FOREX:USDCLP", "FOREX:USDMXN"),
}

ALLOWED_EXCHANGES = ("FOREX", "INDX")


def split_key(key: str) -> tuple[str, str]:
    ex, _, code = key.partition(":")
    if not ex or not code:
        raise ValueError(f"clave inválida: {key} (se espera BOLSA:CÓDIGO)")
    return ex.upper(), code.upper()


def parse_extra(extra: str | None) -> list[str]:
    """'FOREX:CHFCLP,INDX:GSPC' -> claves válidas (solo FOREX/INDX), sin repetir las fijas."""
    fixed = {k for k, _, _ in SERIES}
    out = []
    for raw in (extra or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        ex, code = split_key(raw)
        if ex not in ALLOWED_EXCHANGES:
            raise ValueError(f"solo se aceptan FOREX o INDX: {raw}")
        k = f"{ex}:{code}"
        if k not in fixed and k not in out:
            out.append(k)
    return out


def downloadable(keys: list[str]) -> list[tuple[str, str]]:
    """(bolsa, código) que hay que bajar para esas claves (las calculadas piden sus dos patas)."""
    out: list[tuple[str, str]] = []
    for k in keys:
        for kk in CALC.get(k, (k,)):
            t = split_key(kk)
            if t not in out:
                out.append(t)
    return out


def _pairs_filter(model, pairs: list[tuple[str, str]]):
    """(bolsa = X AND código IN (…)) OR …: usa el índice de la clave primaria (un IN de tuplas no lo usa)."""
    by_ex: dict[str, list[str]] = {}
    for ex, code in pairs:
        by_ex.setdefault(ex, []).append(code)
    return or_(*[and_(model.exchange_code == ex, model.code.in_(cs)) for ex, cs in by_ex.items()])


def _closes(db: Session, pairs: list[tuple[str, str]], desde: date | None = None) -> dict[str, list[tuple[date, float]]]:
    if not pairs:
        return {}
    q = (db.query(EodhdEodPrice.exchange_code, EodhdEodPrice.code, EodhdEodPrice.date, EodhdEodPrice.close)
         .filter(_pairs_filter(EodhdEodPrice, pairs), EodhdEodPrice.close.isnot(None), EodhdEodPrice.close > 0))
    if desde is not None:
        q = q.filter(EodhdEodPrice.date >= desde)
    out: dict[str, list[tuple[date, float]]] = {}
    for ex, code, d, c in q.order_by(EodhdEodPrice.exchange_code, EodhdEodPrice.code, EodhdEodPrice.date):
        out.setdefault(f"{ex}:{code}", []).append((d, float(c)))
    return out


def series_data(db: Session, keys: list[str], desde: date | None = None) -> dict[str, list[tuple[date, float]]]:
    """Cierres diarios por clave, en orden de fecha (las calculadas en las fechas que tienen ambas patas)."""
    raw = _closes(db, downloadable(keys), desde)
    out = {}
    for k in keys:
        if k in CALC:
            a, b = CALC[k]
            db_ = dict(raw.get(b, []))
            out[k] = [(d, v / db_[d]) for d, v in raw.get(a, []) if d in db_]
        else:
            out[k] = raw.get(k, [])
    return out


def _value_at(pts: list[tuple[date, float]], dates: list[date], d: date) -> float | None:
    """Último cierre en o antes de `d`."""
    i = bisect_right(dates, d)
    return pts[i - 1][1] if i else None


def _var(now: float, before: float | None) -> float | None:
    return None if before is None else (now / before - 1) * 100


def table(db: Session, extra: list[str]) -> list[dict]:
    keys = [k for k, _, _ in SERIES] + extra
    pairs = downloadable(keys)
    # para las variaciones basta el último año y algo (no se lee la historia completa)
    data = series_data(db, keys, date.today() - timedelta(days=800)) if pairs else {k: [] for k in keys}

    names = {f"{ex}:{c}": (n, dl) for ex, c, n, dl in
             db.query(EodhdSymbol.exchange_code, EodhdSymbol.code, EodhdSymbol.name, EodhdSymbol.delisted)
             .filter(_pairs_filter(EodhdSymbol, pairs))}
    status = {f"{s.exchange_code}:{s.code}": s for s in
              db.query(EodhdEodDownload).filter(_pairs_filter(EodhdEodDownload, pairs))}
    # filas y primera fecha: las de la última descarga (contarlas en eod_price recorre cientos de miles de filas)
    agg = {k: (st.n_rows, st.first_date) for k, st in status.items() if st.ok_at}
    meta = {k: (g, n) for k, g, n in SERIES}
    out = []
    for k in keys:
        group, name = meta.get(k, ("Agregadas", None))
        legs = CALC.get(k, (k,))
        sts = [status.get(x) for x in legs]
        pts = data[k]
        row = {
            "key": k, "group": group, "calc": k in CALC,
            "name": name or (names.get(k) or (None,))[0] or k,
            "in_list": all(x in names for x in legs),
            "delisted": any((names.get(x) or (None, False))[1] for x in legs),
            "ok_at": min((s.ok_at for s in sts if s and s.ok_at), default=None) if all(s and s.ok_at for s in sts) else None,
            "error": next((s.error for s in sts if s and s.error), None),
            # calculadas: lo que tenga la pata más corta (aproximado: no cuenta los días sin las dos)
            "n_rows": min((agg.get(x, (0, None))[0] for x in legs), default=0),
            "first_date": max((agg[x][1] for x in legs if x in agg), default=None) if all(x in agg for x in legs) else None,
            "last_date": None, "last": None, "var_1d": None, "var_1m": None, "var_ytd": None, "var_12m": None,
        }
        if pts:
            dates = [d for d, _ in pts]
            d1, v1 = pts[-1]
            row.update(last_date=d1, last=v1,
                       var_1d=_var(v1, pts[-2][1]) if len(pts) > 1 else None,
                       var_1m=_var(v1, _value_at(pts, dates, d1 - timedelta(days=30))),
                       var_ytd=_var(v1, _value_at(pts, dates, date(d1.year - 1, 12, 31))),
                       var_12m=_var(v1, _value_at(pts, dates, d1 - timedelta(days=365))))
        out.append(row)
    return out


_MONTH_SQL = text("""
    SELECT DISTINCT ON (to_char(date, 'YYYY-MM')) to_char(date, 'YYYY-MM') AS mes, close
    FROM eodhd.eod_price
    WHERE exchange_code = :ex AND code = :code AND close > 0 AND (CAST(:desde AS date) IS NULL OR date >= :desde)
    ORDER BY to_char(date, 'YYYY-MM'), date DESC""")
def monthly(db: Session, keys: list[str], desde: date | None = None) -> dict:
    """Cierre del último día de cada mes (calculado en la base: no se trae la serie diaria);
    meses = unión de los meses con dato (desde `desde`). Las calculadas usan el último día con ambas patas."""
    per: dict[str, dict[str, float]] = {}
    for k in keys:
        if k in CALC:  # cruce diario en Python (en SQL el planificador, con estadísticas viejas, usa un bucle anidado)
            m: dict[str, float] = {}
            for d, v in series_data(db, [k], desde)[k]:
                m[d.strftime("%Y-%m")] = v  # en orden: queda el último del mes
            per[k] = m
            continue
        else:
            ex, code = split_key(k)
            rows = db.execute(_MONTH_SQL, {"ex": ex, "code": code, "desde": desde})
        per[k] = {m: float(v) for m, v in rows}
    meses = sorted({m for v in per.values() for m in v})
    return {"meses": meses, "series": {k: [per[k].get(m) for m in meses] for k in keys}}


def daily(db: Session, key: str, desde: date | None = None, hasta: date | None = None) -> dict:
    """Cierres diarios de una serie entre desde y hasta (ambos incluidos), con estadísticas del tramo."""
    pts = [(d, v) for d, v in series_data(db, [key], desde)[key] if hasta is None or d <= hasta]
    out = {"key": key, "fechas": [d.isoformat() for d, _ in pts], "valores": [v for _, v in pts]}
    if pts:
        vals = [v for _, v in pts]
        imax = max(range(len(vals)), key=vals.__getitem__)
        imin = min(range(len(vals)), key=vals.__getitem__)
        rets = [math.log(b / a) for a, b in zip(vals, vals[1:]) if a > 0 and b > 0]
        vol = None
        if len(rets) > 20:
            m = sum(rets) / len(rets)
            vol = math.sqrt(sum((r - m) ** 2 for r in rets) / (len(rets) - 1) * 252) * 100
        years = (pts[-1][0] - pts[0][0]).days / 365.25
        out["stats"] = {
            "inicio": pts[0][0].isoformat(), "valor_inicio": vals[0], "fin": pts[-1][0].isoformat(), "valor_fin": vals[-1],
            "variacion": (vals[-1] / vals[0] - 1) * 100 if vals[0] else None,
            "anual": ((vals[-1] / vals[0]) ** (1 / years) - 1) * 100 if vals[0] > 0 and vals[-1] > 0 and years >= 1 else None,
            "max": vals[imax], "fecha_max": pts[imax][0].isoformat(), "min": vals[imin], "fecha_min": pts[imin][0].isoformat(),
            "vol_anual": vol, "n": len(pts)}
    return out


def csv_export(db: Session, keys: list[str], desde: date | None, freq: str, sep: str = ";",
               hasta: date | None = None) -> str:
    """CSV ancho: fecha + una columna por serie (diario o fin de mes). Coma decimal si sep=';'."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=sep)
    w.writerow(["fecha", *keys])
    fmt = (lambda v: "" if v is None else f"{v:.6f}".replace(".", ",")) if sep == ";" else \
          (lambda v: "" if v is None else f"{v:.6f}")
    if freq == "mensual":
        m = monthly(db, keys, desde)
        for i, mes in enumerate(m["meses"]):
            if hasta and mes > hasta.isoformat()[:7]:
                break
            w.writerow([mes, *[fmt(m["series"][k][i]) for k in keys]])
    else:
        data = {k: dict(pts) for k, pts in series_data(db, keys, desde).items()}
        for d in sorted({d for v in data.values() for d in v}):
            if hasta and d > hasta:
                break
            w.writerow([d.isoformat(), *[fmt(data[k].get(d)) for k in keys]])
    return buf.getvalue()
