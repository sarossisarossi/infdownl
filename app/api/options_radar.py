"""Opciones › Radar: cómo cambia, de un día al otro, la distribución que implican las opciones.

Solo usa fotos completas (`yahoo`): las reconstruidas no tienen bid/ask. Las opciones se tratan como europeas."""
import math
from collections import OrderedDict
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.analysis import options_radar as R
from app.analysis.sector_weights import WEIGHTS, WEIGHTS_AS_OF
from app.db import get_db
from app.ingest import options_yahoo as O

router = APIRouter(prefix="/options/radar", tags=["options-radar"])
SECTORS = [s for s in O.SYMBOLS if s != "SPY"]
_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
_MAX = 500


# ---- acceso a datos ---------------------------------------------------------------------------------------------
def snap(db: Session, symbol: str, day: date):
    return db.execute(text("SELECT * FROM option_snapshot WHERE symbol = :s AND trade_date = :d AND source = 'yahoo'"),
                      {"s": symbol, "d": day}).mappings().first()


def dates(db: Session) -> list[date]:
    """Días con foto completa de SPY, del más nuevo al más antiguo."""
    return [r[0] for r in db.execute(text(
        "SELECT trade_date FROM option_snapshot WHERE symbol = 'SPY' AND source = 'yahoo' ORDER BY trade_date DESC"))]


def prev_day(db: Session, day: date) -> date | None:
    return next((d for d in dates(db) if d < day), None)


def rows_of(db: Session, snap_id: int, expiration: date) -> list[dict]:
    return [dict(r) for r in db.execute(text(
        "SELECT type, strike, bid, ask, last, last_trade_at, volume, open_interest FROM option_quote "
        "WHERE snapshot_id = :i AND expiration = :e"), {"i": snap_id, "e": expiration}).mappings()]


def expirations_of(db: Session, snap_id: int) -> list[date]:
    return [r[0] for r in db.execute(text(
        "SELECT DISTINCT expiration FROM option_quote WHERE snapshot_id = :i ORDER BY 1"), {"i": snap_id})]


def fit_of(db: Session, sn, expiration: date, k: int = R.JITTERS) -> dict:
    """Modelo (con sorteos dentro del spread) de un vencimiento; guardado en memoria porque las fotos no cambian."""
    key = (sn["id"], expiration, k, sn["captured_at"])
    hit = _CACHE.get(key)
    if hit is not None:
        _CACHE.move_to_end(key)
        return hit
    rows = rows_of(db, sn["id"], expiration)
    b = R.bundle(rows, sn["trade_date"], expiration, float(sn["underlying_price"]), False, k)
    if "m" in b:
        b["rows"] = rows
    _CACHE[key] = b
    while len(_CACHE) > _MAX:
        _CACHE.popitem(last=False)
    return b


# ---- calidad ----------------------------------------------------------------------------------------------------
@lru_cache(maxsize=64)
def session_close(day: date):
    import exchange_calendars as xcals

    return xcals.get_calendar("XNYS").session_close(pd.Timestamp(day)).to_pydatetime()


def third_fridays(year: int) -> list[date]:
    out = []
    for m in (3, 6, 9, 12):
        d = date(year, m, 15)
        out.append(d + timedelta(days=(4 - d.weekday()) % 7))
    return out


def div_near(day: date, expiration: date) -> bool:
    """¿Hay un ex-dividendo estimado (tercer viernes de mar/jun/sep/dic) a ≤5 días antes del vencimiento? Ahí la call
    americana vale más que la europea y el supuesto europeo falla más."""
    ex = [d for y in (day.year, day.year + 1) for d in third_fridays(y)]
    return any(day < d <= expiration and (expiration - d).days <= 5 for d in ex)


def quality(sn, b: dict, expiration: date) -> dict:
    """Banderas de calidad de un vencimiento en un día."""
    if "m" not in b:
        return {"level": "sin datos", "reasons": [b.get("error", "sin datos")]}
    rows, m = b["rows"], b["m"]
    S = float(sn["underlying_price"])
    near = [r for r in rows if abs(r["strike"] / S - 1) <= 0.10]
    two = [r for r in near if r["bid"] and r["ask"] and r["bid"] > 0 and r["ask"] >= r["bid"]]
    share = len(two) / len(near) if near else 0.0
    atm = [(r["ask"] - r["bid"]) / ((r["ask"] + r["bid"]) / 2) for r in two if abs(r["strike"] / S - 1) <= 0.05]
    spread = float(np.median(atm)) if atm else None
    after = sn["captured_at"] > session_close(sn["trade_date"]) + timedelta(minutes=2)
    days = (expiration - sn["trade_date"]).days
    reasons = []
    if share < 0.5:
        reasons.append(f"solo {share * 100:.0f}% de los strikes tiene bid/ask")
    if spread is not None and spread > 0.15:
        reasons.append(f"spread ATM de {spread * 100:.0f}%")
    if after:
        reasons.append("la foto se tomó después del cierre")
    if m["coverage"] < 0.9:
        reasons.append(f"la densidad cubre {m['coverage'] * 100:.0f}% (strikes insuficientes)")
    if days <= 3:
        reasons.append("vence en 3 días o menos")
    if days > 90:
        reasons.append("plazo largo: la cola izquierda puede sesgarse por ejercicio anticipado")
    if div_near(sn["trade_date"], expiration):
        reasons.append("ex-dividendo cerca del vencimiento: el supuesto europeo falla más")
    bad = share < 0.5 or (spread is not None and spread > 0.15) or after or m["coverage"] < 0.9 or days <= 3
    return {"level": "baja" if bad else "ok", "reasons": reasons, "bidask_share": share, "spread_atm": spread, "after_close": after}


# ---- helpers de formato -------------------------------------------------------------------------------------------
def _f(v, d=1):
    return f"{v:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pc(v, d=1):
    return f"{_f(v * 100, d)}%"


def _pp(v, d=1):
    return f"{'+' if v >= 0 else '−'}{_f(abs(v) * 100, d)} pp"


def _clean(o):
    """JSON: NaN/inf a None, numpy a nativos."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, np.ndarray):
        return [_clean(v) for v in o.tolist()]
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not math.isfinite(float(o)) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    return o


# ---- resumen de todos los vencimientos de un día ----------------------------------------------------------------------
@router.get("/dates")
def radar_dates(db: Session = Depends(get_db)) -> dict:
    ds = dates(db)
    return {"dates": ds, "default_day": ds[0] if ds else None, "default_compare": ds[1] if len(ds) > 1 else None}


@router.get("/overview")
def overview(symbol: str, day: date, compare: date | None = None, db: Session = Depends(get_db)) -> dict:
    """Una fila por vencimiento: forma de la distribución hoy, y su cambio frente a la fecha de comparación."""
    sn = snap(db, symbol, day)
    if sn is None:
        raise HTTPException(404, "No hay foto completa de ese símbolo y día.")
    compare = compare or prev_day(db, day)
    sp = snap(db, symbol, compare) if compare else None
    prev_exps = set(expirations_of(db, sp["id"])) if sp else set()
    out = []
    for e in expirations_of(db, sn["id"]):
        days = (e - day).days
        if days < 1:
            continue
        a = fit_of(db, sn, e)
        row = {"expiration": e, "days": days, "quality": quality(sn, a, e)}
        if "m" not in a:
            row["error"] = a["error"]
            out.append(row)
            continue
        row["now"] = R.metrics(a["m"])
        if sp is not None and e in prev_exps:
            b = fit_of(db, sp, e)
            if "m" in b:
                row["prev"] = R.metrics(b["m"])
                row["prev_quality"] = quality(sp, b, e)
                row["rel"] = R.compare_rel(a, b)
                row["d_atm_iv"] = row["now"]["atm_iv"] - row["prev"]["atm_iv"]
                row["d_exp_move"] = row["now"]["exp_move"] - row["prev"]["exp_move"]
                row["d_skew25"] = None if None in (row["now"]["skew25"], row["prev"]["skew25"]) else row["now"]["skew25"] - row["prev"]["skew25"]
                row["d_curv"] = None if None in (row["now"]["curv"], row["prev"]["curv"]) else row["now"]["curv"] - row["prev"]["curv"]
        out.append(row)
    return _clean({"symbol": symbol, "name": O.NAMES.get(symbol), "day": day, "compare": compare, "spot": sn["underlying_price"],
                   "spot_prev": sp["underlying_price"] if sp else None, "expirations": out})


# ---- detalle de un vencimiento entre dos días ---------------------------------------------------------------------------
def _curve(m: dict) -> dict:
    keep = (m["cdf"] > 0.0005) & (m["cdf"] < 0.9995)
    return {"forward": m["forward"], "price": m["grid"][keep][::3], "pdf": m["pdf"][keep][::3], "cdf": m["cdf"][keep][::3]}


def _hist_rows(db: Session, symbol: str, day: date, expiration: date, n: int = 20) -> list[list[dict]]:
    """Filas del vencimiento de los días anteriores a `day` (hasta n)."""
    out = []
    for d in [x for x in dates(db) if x < day][:n]:
        s = snap(db, symbol, d)
        if s is not None:
            r = rows_of(db, s["id"], expiration)
            if r:
                out.append(r)
    return out


@router.get("/detail")
def detail(symbol: str, expiration: date, day: date, compare: date | None = None, db: Session = Depends(get_db)) -> dict:
    sn = snap(db, symbol, day)
    if sn is None:
        raise HTTPException(404, "No hay foto completa de ese símbolo y día.")
    a = fit_of(db, sn, expiration)
    if "m" not in a:
        raise HTTPException(422, a["error"])
    compare = compare or prev_day(db, day)
    sp = snap(db, symbol, compare) if compare else None
    b = fit_of(db, sp, expiration) if sp else None
    out = {"symbol": symbol, "expiration": expiration, "day": day, "compare": compare, "now": R.metrics(a["m"]),
           "quality": quality(sn, a, expiration), "curve_now": _curve(a["m"])}
    if b is None or "m" not in b:
        out["note"] = "No hay datos de ese vencimiento en la fecha de comparación."
        return _clean(out)
    out |= {"prev": R.metrics(b["m"]), "quality_prev": quality(sp, b, expiration), "curve_prev": _curve(b["m"]),
            "fixed": R.compare_fixed(a, b), "rel": R.compare_rel(a, b), "sigma": R.compare_sigma(a, b),
            "sigma0": a["m"]["atm_iv"]}
    ev = R.iv_evidence(R.otm_ivs(a["rows"], a["m"], day), R.otm_ivs(b["rows"], b["m"], compare))
    out["iv_strikes"] = ev
    hist = _hist_rows(db, symbol, day, expiration)
    F = a["m"]["forward"]
    out["flow"] = {s: R.flow(a["rows"], b["rows"], hist, F, s) for s in ("down", "up")}
    # volumen y OI por strike, hoy y antes
    by: dict[tuple, dict] = {}
    for tag, rows in (("now", a["rows"]), ("prev", b["rows"])):
        for r in rows:
            d = by.setdefault((float(r["strike"]), r["type"]), {"strike": float(r["strike"]), "type": r["type"]})
            d[f"vol_{tag}"] = r.get("volume") or 0
            d[f"oi_{tag}"] = r.get("open_interest") or 0
    out["strikes"] = sorted((v for v in by.values() if abs(v["strike"] / F - 1) <= 0.2), key=lambda v: (v["strike"], v["type"]))
    return _clean(out)


# ---- volatilidad a plazo constante y panel de mercado ---------------------------------------------------------------------
def cm_iv(db: Session, symbol: str, day: date, target: int) -> float | None:
    """ATM IV a `target` días (interpolando la varianza total entre los dos vencimientos que lo rodean)."""
    sn = snap(db, symbol, day)
    if sn is None:
        return None
    pts = []
    for e in expirations_of(db, sn["id"]):
        d = (e - day).days
        if d >= 5:
            pts.append((d, e))
    lo = [p for p in pts if p[0] <= target][-1:]
    hi = [p for p in pts if p[0] >= target][:1]
    cands = list({p[1]: p for p in lo + hi}.values())  # sin repetir si el vencimiento cae justo en el objetivo
    got = []
    for d, e in cands:
        b = fit_of(db, sn, e, 0)
        if "m" in b and b["m"]["coverage"] >= 0.8:
            got.append((b["m"]["T"], b["m"]["atm_iv"]))
    if not got:  # probar con el siguiente vencimiento más cercano
        for d, e in sorted(pts, key=lambda p: abs(p[0] - target))[:3]:
            b = fit_of(db, sn, e, 0)
            if "m" in b and b["m"]["coverage"] >= 0.8:
                got.append((b["m"]["T"], b["m"]["atm_iv"]))
                break
    if not got:
        return None
    t = target / 365
    if len(got) == 1:
        return got[0][1]
    (t1, v1), (t2, v2) = sorted(got)[:2]
    if t2 <= t1:
        return v1
    w = (v1 * v1 * t1) + ((v2 * v2 * t2) - (v1 * v1 * t1)) * (t - t1) / (t2 - t1)
    return math.sqrt(max(w, 1e-9) / t)


def implied_corr(ivs: dict[str, float | None], spy: float | None) -> tuple[float | None, int]:
    """Correlación implícita de los sectores: (σ_SPY² − Σ w²σ²) / ((Σ wσ)² − Σ w²σ²). Devuelve (valor, sectores usados)."""
    use = {s: v for s, v in ivs.items() if v and s in WEIGHTS}
    if spy is None or len(use) < 8:
        return None, len(use)
    tot = sum(WEIGHTS[s] for s in use)
    w = {s: WEIGHTS[s] / tot for s in use}
    a = sum((w[s] * use[s]) ** 2 for s in use)
    b = sum(w[s] * use[s] for s in use) ** 2
    return (spy * spy - a) / (b - a), len(use)


def close_of(db: Session, code: str, exchange: str, day: date) -> float | None:
    r = db.execute(text("SELECT close FROM eodhd.eod_price WHERE code = :c AND exchange_code = :x AND date <= :d "
                        "ORDER BY date DESC LIMIT 1"), {"c": code, "x": exchange, "d": day}).first()
    return float(r[0]) if r and r[0] is not None else None


def realized_vol(db: Session, code: str, exchange: str, day: date, n: int = 20) -> float | None:
    r = db.execute(text("SELECT adjusted_close FROM eodhd.eod_price WHERE code = :c AND exchange_code = :x AND date <= :d "
                        "AND adjusted_close > 0 ORDER BY date DESC LIMIT :n"), {"c": code, "x": exchange, "d": day, "n": n + 1}).all()
    px = np.array([float(x[0]) for x in r][::-1])
    if len(px) < n + 1:
        return None
    return float(np.std(np.diff(np.log(px)), ddof=1) * math.sqrt(252))


def _near30(db: Session, sn, day: date) -> date | None:
    """Vencimiento más cercano a 30 días con al menos 14."""
    c = [(abs((e - day).days - 30), e) for e in expirations_of(db, sn["id"]) if (e - day).days >= 14]
    return min(c)[1] if c else None


def sector_rank(db: Session, day: date, compare: date) -> list[dict]:
    """Cambio de las colas a ±1,5σ (con la σ ATM de hoy) de cada ETF en su vencimiento cercano a 30 días."""
    out = []
    for s in O.SYMBOLS:
        sn, sp = snap(db, s, day), snap(db, s, compare)
        if sn is None or sp is None:
            continue
        e = _near30(db, sn, day)
        if e is None:
            continue
        a, b = fit_of(db, sn, e), fit_of(db, sp, e)
        if "m" not in a or "m" not in b:
            continue
        sig = {r["k"]: r for r in R.compare_sigma(a, b)}
        ma, mb = R.metrics(a["m"]), R.metrics(b["m"])
        qa = quality(sn, a, e)
        out.append({"symbol": s, "name": O.NAMES[s], "expiration": e, "days": (e - day).days, "atm_iv": ma["atm_iv"],
                    "d_atm_iv": ma["atm_iv"] - mb["atm_iv"], "down": sig[-1.5], "up": sig[1.5],
                    "d_skew25": None if None in (ma["skew25"], mb["skew25"]) else ma["skew25"] - mb["skew25"],
                    "quality": qa["level"], "quality_reasons": qa["reasons"]})
    return out


@router.get("/market")
def market(day: date, compare: date | None = None, db: Session = Depends(get_db)) -> dict:
    compare = compare or prev_day(db, day)
    res: dict = {"day": day, "compare": compare, "weights": WEIGHTS, "weights_as_of": WEIGHTS_AS_OF}
    for tag, d in (("now", day), ("prev", compare)):
        if d is None:
            continue
        iv30 = {s: cm_iv(db, s, d, 30) for s in O.SYMBOLS}
        iv90 = cm_iv(db, "SPY", d, 90)
        corr, n = implied_corr({s: iv30[s] for s in SECTORS}, iv30["SPY"])
        res[tag] = {"iv30": iv30["SPY"], "iv90": iv90, "term": (iv30["SPY"] / iv90) if iv30["SPY"] and iv90 else None,
                    "corr": corr, "corr_n": n, "vix": close_of(db, "VIX", "INDX", d), "rv20": realized_vol(db, "SPY", "US", d),
                    "iv30_sectors": {s: iv30[s] for s in SECTORS}}
        r = res[tag]
        r["iv_rv"] = (r["iv30"] - r["rv20"]) if r["iv30"] and r["rv20"] else None
    if compare is not None:
        res["ranking"] = sector_rank(db, day, compare)
    return _clean(res)


# ---- reporte ---------------------------------------------------------------------------------------------------------
@router.get("/report")
def report(day: date, compare: date | None = None, symbol: str = "SPY", expiration: date | None = None,
           level: float | None = None, db: Session = Depends(get_db)) -> dict:
    """Lectura en palabras de cómo cambió una cola entre dos días, y de si el cambio parece de forma, de
    desplazamiento, amplio o puntual. Es una lectura de apoyo: no prueba quién compró ni la probabilidad real."""
    sn = snap(db, symbol, day)
    if sn is None:
        raise HTTPException(404, "No hay foto completa de ese símbolo y día.")
    compare = compare or prev_day(db, day)
    none = lambda msg: {"label": "Sin comparación", "reasons": [], "lines": [{"kind": "info", "text": msg}]}  # noqa: E731
    if compare is None:
        return none("Hace falta un día anterior con foto completa.")
    sp = snap(db, symbol, compare)
    expiration = expiration or _near30(db, sn, day)
    if sp is None or expiration is None:
        return none("No hay datos para comparar ese símbolo y vencimiento.")
    a, b = fit_of(db, sn, expiration), fit_of(db, sp, expiration)
    if "m" not in a or "m" not in b:
        return none(a.get("error") or b.get("error"))
    ma, mb = a["m"], b["m"]
    F, days = ma["forward"], (expiration - day).days
    h = R.headline(a, b, level)
    lvl = h["level"]
    below = lvl < 0
    K = F * (1 + lvl)
    pa, pb = h["now"], h["before"]
    fx = R.fixed_at(a, b, lvl)  # mismo nivel en precio fijo: total = desplazamiento + forma
    band = max(2 * (h["noise"] if h["noise"] == h["noise"] else 0.0), R.NOISE_FLOOR)
    sign = 1 if h["delta"] > 0 else -1

    # amplitud por vencimientos (mismo nivel relativo, mismo sentido, sobre el ruido)
    same = tot = 0
    for e in expirations_of(db, sn["id"]):
        if (e - day).days < 7 or e == expiration:
            continue
        x, y = fit_of(db, sn, e), fit_of(db, sp, e)
        if "m" not in x or "m" not in y or quality(sn, x, e)["level"] != "ok":
            continue
        r = {q["level"]: q for q in R.compare_rel(x, y)}[lvl]
        tot += 1
        nz = r["noise"] if r["noise"] == r["noise"] else 0.0
        same += 1 if (r["delta"] * sign > 0 and abs(r["delta"]) > max(2 * nz, R.NOISE_FLOOR)) else 0
    breadth_exp = (same / tot) if tot >= 3 else None

    # amplitud por strikes: la IV de la cola cambió más que el spread
    ev = R.iv_evidence(R.otm_ivs(a["rows"], ma, day), R.otm_ivs(b["rows"], mb, compare))
    zone = ev["down"] if below else ev["up"]
    breadth_strikes = ((zone["up"] if sign > 0 else zone["down"]) / zone["n"]) if zone else None

    # amplitud por sectores (cola a ±1,5σ de cada ETF): cuántos van en el mismo sentido y cuántos lo superan al ruido
    rank = [r for r in sector_rank(db, day, compare) if r["symbol"] != "SPY"]
    sec_frac = sec_same = sec_sig = None
    if len(rank) >= 5:
        side = "down" if below else "up"
        sec_same = sum(1 for r in rank if r[side]["delta"] * sign > 0)
        sec_sig = sum(1 for r in rank if r[side]["delta"] * sign > 0
                      and abs(r[side]["delta"]) > max(2 * (r[side]["noise"] if r[side]["noise"] == r[side]["noise"] else 0), R.NOISE_FLOOR))
        sec_frac = sec_same / len(rank)

    # flujo (contexto)
    fl = R.flow(a["rows"], b["rows"], _hist_rows(db, symbol, day, expiration), F, "down" if below else "up")
    label, reasons = R.classify(delta=h["delta"], noise=h["noise"], fixed_delta=fx["total"], breadth_exp=breadth_exp,
                                breadth_strikes=breadth_strikes, breadth_sectors=sec_frac, flow_ratio=fl["ratio"])

    typ = "puts" if below else "calls"
    qa, qb = quality(sn, a, expiration), quality(sp, b, expiration)
    lines = [
        {"kind": "head", "text": f"{symbol} · vence {expiration:%d-%m-%Y} ({days} días) · {compare:%d-%m} → {day:%d-%m}"},
        {"kind": "main", "text": f"Terminar {'bajo' if below else 'sobre'} {_f(100 * (1 + lvl), 0)}% del forward de cada día: {_pc(pb)} → {_pc(pa)} "
                                 f"implícito ({_pp(h['delta'])}; banda de ruido ±{_f(band * 100, 1)} pp). IV ATM {_pc(mb['atm_iv'])} → {_pc(ma['atm_iv'])}."},
        {"kind": "text", "text": f"En precio fijo ({_f(K, 0)}) el cambio es {_pp(fx['total'])}: {_pp(fx['shift'])} por el desplazamiento del forward "
                                 f"({_f(mb['forward'], 1)} → {_f(F, 1)}) y {_pp(fx['shape'])} por cambio de forma (incluye el paso del tiempo)."},
    ]
    if zone:
        lines.append({"kind": "text", "text": f"IV de {'los puts' if below else 'los calls'} más allá de ±3% del forward: cambió más que su spread en "
                                               f"{zone['up'] + zone['down']} de {zone['n']} strikes ({zone['up']} al alza, {zone['down']} a la baja)."})
    if breadth_exp is not None:
        lines.append({"kind": "text", "text": f"Mismo sentido y sobre el ruido en {same} de {tot} vencimientos"
                                               + (f"; {sec_same} de {len(rank)} sectores van en el mismo sentido ({sec_sig} sobre su ruido)." if sec_same is not None else ".")})
    if fl["vol_now"]:
        top = " y ".join(_f(t["strike"], 0) for t in fl["top"])
        oi = (f" Cambio del OI de la zona: {_f(fl['oi_now'] - fl['oi_prev'], 0)} (refleja lo transado el día anterior)."
              if fl["oi_prev"] is not None else "")
        ratio = f"{_f(fl['ratio'], 1)}×" if fl["ratio"] is not None else "—"
        lines.append({"kind": "flow", "text": f"Volumen de {typ} {'bajo' if below else 'sobre'} {'95' if below else '105'}% del forward: {ratio} su "
                                              f"referencia ({fl['basis']}); concentrado en {top}.{oi}"})
    mk = market(day, compare, db)
    if mk.get("now") and mk.get("prev"):
        parts = []
        if mk["now"]["vix"] and mk["prev"]["vix"]:
            parts.append(f"VIX {_f(mk['prev']['vix'], 1)} → {_f(mk['now']['vix'], 1)}")
        if mk["now"]["iv30"] and mk["now"]["rv20"]:
            parts.append(f"SPY: IV a 1 mes {_pc(mk['now']['iv30'])} frente a volatilidad realizada de 20 días {_pc(mk['now']['rv20'])}")
        if mk["now"]["corr"] is not None and mk["prev"]["corr"] is not None:
            parts.append(f"correlación implícita entre sectores {_f(mk['prev']['corr'], 2)} → {_f(mk['now']['corr'], 2)}")
        if parts:
            lines.append({"kind": "text", "text": "Contexto: " + "; ".join(parts) + "."})
    nxt = next((d for d in sorted(dates(db)) if d > day), None)
    if nxt is not None:
        sn2 = snap(db, symbol, nxt)
        c = fit_of(db, sn2, expiration) if sn2 else None
        if c and "m" in c:
            p2 = R.tail(c["m"], c["m"]["forward"] * (1 + lvl), -1 if below else 1)
            d2 = p2 - pa
            big = abs(d2) >= 0.5 * abs(h["delta"])
            how = "se revirtió" if d2 * sign < 0 and big else ("se extendió" if d2 * sign > 0 and big else "se mantuvo")
            lines.append({"kind": "text", "text": f"Al día siguiente ({nxt:%d-%m}): {_pc(pa)} → {_pc(p2)}; el cambio {how}."})
    for tag, q, d in (("hoy", qa, day), ("comparación", qb, compare)):
        bad = [r for r in q["reasons"] if not r.startswith(("plazo largo", "ex-dividendo"))]
        if q["level"] != "ok" and bad:
            lines.append({"kind": "warn", "text": f"Calidad baja el {d:%d-%m} ({tag}): " + "; ".join(bad) + ". Conviene tomar la lectura con cautela."})
    lines.append({"kind": "label", "text": f"Lectura: {label}. Las opciones no dicen quién compró ni cuál es la probabilidad real: "
                                           f"incluyen el premio que el mercado cobra por cubrirse."})
    return _clean({"label": label, "reasons": reasons, "lines": lines, "expiration": expiration, "quality": qa["level"], "quality_prev": qb["level"],
                   "focal": {"level": lvl, "before": pb, "now": pa, "delta": h["delta"], "noise": h["noise"], "band": band}})


# ---- open interest ------------------------------------------------------------------------------------------------
def _near(db: Session, sn, day: date, target: int, minimum: int) -> date | None:
    c = [(abs((e - day).days - target), e) for e in expirations_of(db, sn["id"]) if (e - day).days >= minimum]
    return min(c)[1] if c else None


def _oi_text(sym: str, c: dict, days: int) -> str:
    z = c["zones"]
    if c["stale"]:
        return "El OI es idéntico al del día anterior: Yahoo no lo actualizó, no hay cambio que leer."
    put, call, low, high = z["put"], z["call"], z["put_low"], z["call_high"]
    parts = []
    for name, g in (("puts", put), ("calls", call)):
        if g["pct"] is not None:
            parts.append(f"OI de {name} {'+' if g['delta'] >= 0 else '−'}{_pc(abs(g['pct']))} ({'+' if g['delta'] >= 0 else '−'}{_f(abs(g['delta']), 0)})")
    txt = ", ".join(parts)
    notes = []
    if low["pct"] is not None and abs(low["delta"]) >= 0.01 * max(put["prev"], 1) and abs(low["pct"]) >= 0.03:
        notes.append(f"en puts bajo 95 % {'+' if low['delta'] >= 0 else '−'}{_pc(abs(low['pct']))}")
    if high["pct"] is not None and abs(high["delta"]) >= 0.01 * max(call["prev"], 1) and abs(high["pct"]) >= 0.03:
        notes.append(f"en calls sobre 105 % {'+' if high['delta'] >= 0 else '−'}{_pc(abs(high['pct']))}")
    if notes:
        txt += "; " + ", ".join(notes)
    al = z["all"]
    if al["delta"] > 0 and al["vol_prev"] > 0:
        txt += f". El OI neto subió {_f(al['delta'], 0)} contratos con {_f(al['vol_prev'], 0)} transados el día previo: " \
               f"al menos {_pc(min(al['delta'] / al['vol_prev'], 1), 0)} de lo transado quedó como posición abierta"
    return txt


@router.get("/oi")
def oi(day: date, compare: date | None = None, db: Session = Depends(get_db)) -> dict:
    """Cambio del open interest de cada ETF en su vencimiento más cercano a 30 y a 90 días (el mismo vencimiento
    en ambos días). El OI de Yahoo es el del cierre anterior: el cambio de hoy contra ayer recoge lo operado ayer."""
    compare = compare or prev_day(db, day)
    res: dict = {"day": day, "compare": compare, "rows": []}
    if compare is None:
        return _clean(res)
    for s in O.SYMBOLS:
        sn, sp = snap(db, s, day), snap(db, s, compare)
        if sn is None or sp is None:
            continue
        for target, minimum in ((30, 14), (90, 60)):
            e = _near(db, sn, day, target, minimum)
            if e is None:
                continue
            now_rows, prev_rows = rows_of(db, sn["id"], e), rows_of(db, sp["id"], e)
            if not prev_rows:
                continue
            c = R.oi_change(now_rows, prev_rows, float(sn["underlying_price"]))
            res["rows"].append({"symbol": s, "name": O.NAMES[s], "target": target, "expiration": e, "days": (e - day).days,
                                **c, "text": _oi_text(s, c, (e - day).days)})
    return _clean(res)


# ---- lectura conjunta cola + OI -------------------------------------------------------------------------------------
def _sig(r: dict) -> bool:
    return abs(r["delta"]) > max(2 * (r.get("noise") or 0), R.NOISE_FLOOR)


def _joint_text(tail: dict | None, c: dict | None, low: bool) -> str:
    if c is None:
        return "Sin datos de OI."
    if c["stale"]:
        return "OI idéntico en todos los strikes: Yahoo no lo actualizó (o no hubo cambios); no se puede leer."
    z = c["zones"]
    pl, pt, cl = z["put_low"], z["put"], z["call_high"]
    o_put = pl["pct"] if pl["pct"] is not None and pl["n"] >= 3 else pt["pct"]
    o_put = o_put or 0.0
    o_call = z["call"]["pct"] or 0.0
    vol = z["all"]["vol_prev"]
    if tail is None:
        base = "Sin cola de la sesión previa para cruzar. "
        up = down = False
    else:
        up, down = tail["delta"] > 0 and _sig(tail), tail["delta"] < 0 and _sig(tail)
        base = ""
    if up and o_put >= 0.03 and vol > 0:
        t = "Cola bajista más cara y más OI de puts: posiciones nuevas de cobertura; demanda real de protección probable (el OI no dice compra o venta)."
    elif up and o_put <= -0.03:
        t = "Cola bajista más cara pero el OI de puts bajó: se cerraron posiciones; no parece cobertura nueva."
    elif up:
        t = "Cola bajista más cara sin cambio de OI de puts: ajuste de precios más que posiciones nuevas."
    elif down and o_put <= -0.03:
        t = "Cola bajista más barata y menos OI de puts: se deshicieron coberturas."
    elif down and o_put >= 0.03:
        t = "Cola bajista más barata con más OI de puts: pueden ser ventas de puts o cobertura a otro nivel."
    elif abs(o_put) >= 0.03 or abs(o_call) >= 0.03:
        t = "El OI cambió sin cambio claro de la cola: posicionamiento sin efecto en precios."
    else:
        t = "Sin cambio claro en la cola ni en el OI."
    return base + t + (" (calidad baja)" if low else "")


@router.get("/joint")
def joint(day: date, compare: date | None = None, db: Session = Depends(get_db)) -> dict:
    """Cruza, por ETF y en su vencimiento cercano a 30 días, el cambio de la cola de la sesión `compare` (contra su
    día anterior) con el cambio del OI de `day` contra `compare`: el OI de Yahoo de `day` recoge lo operado en
    `compare`, así que ese es el par que corresponde en el tiempo."""
    compare = compare or prev_day(db, day)
    res: dict = {"day": day, "compare": compare, "tail_from": None, "tail_to": None, "rows": []}
    if compare is None:
        return _clean(res)
    before = prev_day(db, compare)
    res["tail_from"], res["tail_to"] = before, compare
    rank = {r["symbol"]: r for r in sector_rank(db, compare, before)} if before else {}
    for s in O.SYMBOLS:
        sn, sp = snap(db, s, day), snap(db, s, compare)
        if sn is None or sp is None:
            continue
        r = rank.get(s)
        e = r["expiration"] if r else _near(db, sp, compare, 30, 14)
        if e is None:
            continue
        now_rows, prev_rows = rows_of(db, sn["id"], e), rows_of(db, sp["id"], e)
        if not now_rows or not prev_rows:
            continue
        c = R.oi_change(now_rows, prev_rows, float(sp["underlying_price"]))
        res["rows"].append({"symbol": s, "name": O.NAMES[s], "expiration": e, "days": (e - compare).days,
                            "tail": r and {"down": r["down"], "up": r["up"], "d_atm_iv": r["d_atm_iv"], "quality": r["quality"]},
                            "oi": {"put": c["zones"]["put"], "put_low": c["zones"]["put_low"], "call": c["zones"]["call"],
                                   "call_high": c["zones"]["call_high"], "all": c["zones"]["all"], "stale": c["stale"]},
                            "text": _joint_text(r and r["down"], c, bool(r) and r["quality"] == "baja")})
    return _clean(res)
