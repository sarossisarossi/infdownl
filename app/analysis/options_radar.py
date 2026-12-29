"""Radar diario de opciones: cómo cambia, de un día al otro, la distribución que implican las opciones.

Todo opera sobre el modelo que entrega `options_density.fit` (sonrisa suavizada + densidad). Las opciones se tratan
como europeas; solo se usan las fuera del dinero y el forward sale de la paridad put-call cerca del precio.

Lo que se mide NO es la probabilidad real: incluye el premio que el mercado cobra por cubrirse. El volumen y el open
interest son contexto, no prueba de quién compró.
"""
import math
from datetime import date

import numpy as np

from app.analysis.options_density import _black, _ncdf, fit, implied_vol

REL = (-0.10, -0.05, -0.02, 0.02, 0.05, 0.10)  # niveles relativos al forward (retorno hasta el vencimiento)
SIG = (-2.0, -1.5, -1.0, 1.0, 1.5, 2.0)  # niveles en desviaciones de la volatilidad ATM de hoy, ajustados por plazo
PCT = (0.05, 0.25, 0.5, 0.75, 0.95)
JITTERS = 10


def prob_below(m: dict, K) -> np.ndarray | float:
    """P(S_T < K)."""
    return np.interp(K, m["grid"], m["cdf"], left=0.0, right=1.0)


def tail(m: dict, K: float, side: int) -> float:
    """Probabilidad de la cola: abajo de K si side < 0, arriba de K si side > 0."""
    p = float(prob_below(m, K))
    return p if side < 0 else 1.0 - p


def smile(m: dict, x):
    return np.polyval(m["coef"], np.clip(x, m["xmin"], m["xmax"]))


def _price(F, K, T, vol, D, call):
    return float(_black(F, np.array([K], float), T, np.array([vol], float), D, call)[0])


def metrics(m: dict) -> dict:
    """Resumen de un modelo ajustado."""
    F, T, D, atm = m["forward"], m["T"], m["discount"], m["atm_iv"]
    grid, pdf = m["grid"], m["pdf"]
    straddle = (_price(F, F, T, atm, D, True) + _price(F, F, T, atm, D, False)) / F
    # 25 delta: put (delta de call 0,75) y call (0,25) sobre la sonrisa ajustada
    xs = np.linspace(m["xmin"], m["xmax"], 400)
    iv = smile(m, xs)
    d1 = (-xs + 0.5 * iv * iv * T) / (iv * math.sqrt(T))
    dc = _ncdf(d1)
    skew25 = curv = None
    if dc.max() >= 0.75 and dc.min() <= 0.25:
        ip, ic = int(np.argmin(np.abs(dc - 0.75))), int(np.argmin(np.abs(dc - 0.25)))
        skew25 = float(iv[ip] - iv[ic])
        curv = float(0.5 * (iv[ip] + iv[ic]) - atm)
    ok = grid > 0
    elog = float(np.trapezoid(np.where(ok, np.log(np.where(ok, grid, 1) / F), 0.0) * pdf, grid))
    vswap = math.sqrt(max(-2 * elog, 0.0) / T)
    q = {f"p{int(p * 100)}": float(np.interp(p, m["cdf"], grid)) / F - 1 for p in PCT}
    return {"T": T, "days": round(T * 365), "forward": F, "atm_iv": atm, "exp_move": straddle, "skew25": skew25, "curv": curv,
            "vswap": vswap, "q": q, "n_strikes": m["n_strikes"], "coverage": m["coverage"], "negative_share": m["negative_share"],
            "p_rel": {str(a): tail(m, F * (1 + a), -1 if a < 0 else 1) for a in REL}}


def bundle(rows: list[dict], day: date, expiration: date, spot: float, trust_last: bool = False, k: int = JITTERS) -> dict:
    """Modelo base + `k` modelos con precios sorteados dentro de su bid/ask (para medir el ruido del spread)."""
    base = fit(rows, day, expiration, spot, trust_last)
    if "error" in base:
        return base
    rng = np.random.default_rng(7)
    jit = [m for m in (fit(rows, day, expiration, spot, trust_last, rng=rng) for _ in range(k)) if "error" not in m]
    return {"m": base, "jit": jit}


def sd_of(fn, b: dict) -> float:
    vals = [fn(m) for m in b["jit"]]
    vals = [v for v in vals if v is not None and not (isinstance(v, float) and math.isnan(v))]
    return float(np.std(vals)) if len(vals) >= 3 else float("nan")


def sd_diff(fn, a: dict, b: dict) -> float:
    """Ruido de la diferencia entre dos días (se suma como varianzas independientes)."""
    x, y = sd_of(fn, a), sd_of(fn, b)
    return math.sqrt(x * x + y * y) if not (math.isnan(x) or math.isnan(y)) else float("nan")


def round_step(price: float, ref: float) -> float:
    step = 5.0 if ref >= 400 else 1.0 if ref >= 100 else 0.5 if ref >= 40 else 0.25
    return round(price / step) * step


def compare_fixed(a: dict, b: dict) -> list[dict]:
    """Niveles de precio fijos (los de hoy): cuánto del cambio es desplazamiento del forward y cuánto cambio de forma.
    desplazamiento = lo que explicaría la distribución de ayer corrida al forward de hoy; forma = el resto (incluye
    el paso del tiempo y el cambio de volatilidad)."""
    ma, mb = a["m"], b["m"]
    rows = []
    for rel in (-0.10, -0.05, -0.02, 0.0, 0.02, 0.05, 0.10):
        K = round_step(ma["forward"] * (1 + rel), ma["forward"])
        pa, pb = float(prob_below(ma, K)), float(prob_below(mb, K))
        ref = float(prob_below(mb, K * mb["forward"] / ma["forward"]))
        sd = sd_diff(lambda m, K=K: float(prob_below(m, K)), a, b)
        rows.append({"K": K, "rel": K / ma["forward"] - 1, "before": pb, "now": pa, "delta": pa - pb, "shift": ref - pb,
                     "shape": pa - ref, "noise": sd})
    return rows


def compare_rel(a: dict, b: dict) -> list[dict]:
    """Niveles relativos al forward de cada día: miden la forma (colas), sin el desplazamiento."""
    out = []
    for r in REL:
        key = str(r)
        side = -1 if r < 0 else 1
        fn = lambda m, r=r, side=side: tail(m, m["forward"] * (1 + r), side)  # noqa: E731
        pa, pb = fn(a["m"]), fn(b["m"])
        out.append({"level": r, "before": pb, "now": pa, "delta": pa - pb, "noise": sd_diff(fn, a, b)})
    return out


def compare_sigma(a: dict, b: dict) -> list[dict]:
    """Niveles a k desviaciones de la volatilidad ATM de hoy, con el plazo de cada día: separa el cambio de forma del
    paso del tiempo, aunque mide también el cambio del nivel de volatilidad."""
    s0 = a["m"]["atm_iv"]
    out = []
    for k in SIG:
        side = -1 if k < 0 else 1
        fn = lambda m, k=k, side=side: tail(m, m["forward"] * math.exp(k * s0 * math.sqrt(m["T"])), side)  # noqa: E731
        pa, pb = fn(a["m"]), fn(b["m"])
        out.append({"k": k, "before": pb, "now": pa, "delta": pa - pb, "noise": sd_diff(fn, a, b)})
    return out


def otm_ivs(rows: list[dict], m: dict, day: date, trust_last: bool = False) -> list[dict]:
    """IV por strike de las opciones fuera del dinero, con la IV al bid y al ask (su semiancho es la incertidumbre)."""
    from app.analysis.options_density import usable_price

    F, T, D = m["forward"], m["T"], m["discount"]
    out = []
    for typ in ("P", "C"):
        sel = [r for r in rows if r["type"] == typ and ((r["strike"] < F) if typ == "P" else (r["strike"] >= F))]
        sel = [r for r in sel if usable_price(r, day, trust_last) is not None and usable_price(r, day, trust_last) >= 0.03]
        if not sel:
            continue
        K = np.array([float(r["strike"]) for r in sel])
        mid = np.array([usable_price(r, day, trust_last) for r in sel])
        iv = implied_vol(mid, F, K, T, D, typ == "C")
        two = np.array([bool(r.get("bid") and r.get("ask") and r["bid"] > 0 and r["ask"] >= r["bid"]) for r in sel])
        lo = np.where(two, [float(r.get("bid") or 0.01) for r in sel], mid)
        hi = np.where(two, [float(r.get("ask") or 0.01) for r in sel], mid)
        ivl = implied_vol(np.maximum(lo, 0.005), F, K, T, D, typ == "C")
        ivh = implied_vol(np.maximum(hi, 0.005), F, K, T, D, typ == "C")
        for i, r in enumerate(sel):
            if 0.011 < iv[i] < 2.9:
                out.append({"strike": float(K[i]), "x": math.log(K[i] / F), "type": typ, "iv": float(iv[i]),
                            "hw": float(max(ivh[i] - ivl[i], 0) / 2) if two[i] else None})
    return sorted(out, key=lambda r: r["strike"])


def iv_evidence(now: list[dict], prev: list[dict], x_edge: float = 0.03) -> dict:
    """Compara la IV por strike de hoy con la de ayer en la misma distancia al forward. Un cambio cuenta solo si
    supera la suma de los semianchos bid/ask de ambos días."""
    px = np.array([r["x"] for r in prev])
    if len(px) < 4:
        return {"rows": [], "down": None, "up": None}
    pv = np.array([r["iv"] for r in prev])
    ph = np.array([r["hw"] if r["hw"] is not None else np.nan for r in prev])
    rows = []
    for r in now:
        if r["x"] < px.min() or r["x"] > px.max():
            continue
        iv0 = float(np.interp(r["x"], px, pv))
        h0 = float(np.nanmean(ph[np.argsort(np.abs(px - r["x"]))[:3]])) if not np.isnan(ph).all() else None
        d = r["iv"] - iv0
        if r["hw"] is None or h0 is None or math.isnan(h0):
            sig = 0
        else:
            sig = (1 if d > 0 else -1) if abs(d) > r["hw"] + h0 else 0
        rows.append({**r, "iv_prev": iv0, "d_iv": d, "sig": sig})

    def zone(sel):
        sel = [r for r in sel if r["hw"] is not None]  # sin bid/ask no hay forma de saber si el cambio supera el spread
        n = len(sel)
        return None if n < 3 else {"n": n, "up": sum(1 for r in sel if r["sig"] > 0), "down": sum(1 for r in sel if r["sig"] < 0)}

    return {"rows": rows, "down": zone([r for r in rows if r["x"] < -x_edge and r["type"] == "P"]),
            "up": zone([r for r in rows if r["x"] > x_edge and r["type"] == "C"])}


def flow(now_rows: list[dict], prev_rows: list[dict] | None, hist: list[list[dict]], F: float, side: str, edge: float = 0.05) -> dict:
    """Volumen y open interest de la zona de cola (puts bajo F·(1-edge), o calls sobre F·(1+edge)), con los mismos
    strikes cada día. El OI de un día refleja lo transado el día anterior."""
    typ = "P" if side == "down" else "C"
    lim = F * (1 - edge) if side == "down" else F * (1 + edge)
    inzone = (lambda k: k < lim) if side == "down" else (lambda k: k > lim)

    def agg(rows, field):
        return sum((r.get(field) or 0) for r in rows if r["type"] == typ and inzone(r["strike"]))

    vol_now = agg(now_rows, "volume")
    per = {}
    for r in now_rows:
        if r["type"] == typ and inzone(r["strike"]) and (r.get("volume") or 0) > 0:
            per[float(r["strike"])] = per.get(float(r["strike"]), 0) + r["volume"]
    top = sorted(per.items(), key=lambda kv: -kv[1])[:2]
    vol_prev = agg(prev_rows, "volume") if prev_rows is not None else None
    hist_vols = [agg(h, "volume") for h in hist]
    n_hist = len(hist_vols)
    avg = float(np.mean(hist_vols)) if n_hist >= 3 else None
    base, basis = (avg, f"promedio de {n_hist} días") if avg else (vol_prev, "día anterior")
    return {"side": side, "limit": lim, "vol_now": vol_now, "vol_prev": vol_prev, "vol_avg": avg, "n_hist": n_hist,
            "ratio": (vol_now / base) if base else None, "basis": basis,
            "oi_now": agg(now_rows, "open_interest"), "oi_prev": agg(prev_rows, "open_interest") if prev_rows is not None else None,
            "top": [{"strike": k, "volume": v} for k, v in top],
            "top_share": (sum(v for _, v in top) / vol_now) if vol_now else None}


NOISE_FLOOR = 0.005  # 0,5 pp: el ruido del spread es chico, pero la foto no es exactamente simultánea día a día


def headline(a: dict, b: dict, level: float | None = None) -> dict:
    """El nivel relativo (por defecto solo colas de ±5 % y ±10 %) cuyo cambio es más grande frente a su ruido."""
    best = None
    for r in compare_rel(a, b):
        if level is not None and abs(r["level"] - level) > 1e-9:
            continue
        if level is None and (abs(r["level"]) < 0.05 or max(r["now"], r["before"]) < 0.01):
            continue
        z = abs(r["delta"]) / max(r["noise"] if not math.isnan(r["noise"]) else 0.0, NOISE_FLOOR)
        if best is None or z > best[0]:
            best = (z, r)
    if best is None:
        best = (0.0, next(r for r in compare_rel(a, b) if abs(r["level"] + 0.05) < 1e-9))
    return {**best[1], "z": best[0]}


def fixed_at(a: dict, b: dict, level: float) -> dict:
    """Descompone en el precio fijo K = forward de hoy · (1 + level) el cambio de la probabilidad de la cola:
    total = desplazamiento del forward + cambio de forma (incluye el paso del tiempo)."""
    ma, mb = a["m"], b["m"]
    K = ma["forward"] * (1 + level)
    sgn = 1.0 if level < 0 else -1.0  # cola bajista: P(S<K); cola alcista: P(S>K) = 1 - P(S<K)
    pa, pb = float(prob_below(ma, K)), float(prob_below(mb, K))
    ref = float(prob_below(mb, K * mb["forward"] / ma["forward"]))
    noise = sd_diff(lambda m: float(prob_below(m, K)), a, b)
    return {"K": K, "before": pb if sgn > 0 else 1 - pb, "now": pa if sgn > 0 else 1 - pa, "total": sgn * (pa - pb),
            "shift": sgn * (ref - pb), "shape": sgn * (pa - ref), "noise": noise}


def classify(*, delta: float, noise: float, fixed_delta: float | None, breadth_exp: float | None,
             breadth_strikes: float | None, breadth_sectors: float | None, flow_ratio: float | None) -> tuple[str, list[str]]:
    """Etiqueta de la lectura. `delta` es el cambio de la cola relativa al forward de cada día (forma) y `fixed_delta`
    el cambio en un precio fijo. Etiquetas: dentro del ruido; movimiento del subyacente (cambia el precio fijo pero no
    la forma); cambio amplio de percepción de riesgo; probable demanda puntual; cambio localizado sin flujo anómalo;
    mixto."""
    why: list[str] = []
    band = max(2 * (noise if noise == noise else 0.0), NOISE_FLOOR)
    if abs(delta) <= band:
        if fixed_delta is not None and abs(fixed_delta) > band:
            return "Movimiento del subyacente", [f"en precio fijo el cambio es {fixed_delta * 100:+.1f} pp, pero relativo al forward solo {delta * 100:+.1f} pp: la distribución se desplazó sin cambiar de forma"]
        return "Dentro del ruido", [f"el cambio ({delta * 100:+.1f} pp) no supera la banda de ruido (±{band * 100:.1f} pp)"]
    flow_high = flow_ratio is not None and flow_ratio >= 2
    if breadth_exp is not None:
        why.append(f"el mismo sentido en {breadth_exp * 100:.0f}% de los vencimientos")
    if breadth_strikes is not None:
        why.append(f"{breadth_strikes * 100:.0f}% de los strikes de la cola cambió su IV más que su spread")
    if breadth_sectors is not None:
        why.append(f"{breadth_sectors * 100:.0f}% de los sectores se movieron en el mismo sentido")
    if flow_ratio is not None:
        why.append(f"volumen en la zona {flow_ratio:.1f}".replace(".", ",") + "× su referencia")
    broad = (breadth_exp is not None and breadth_exp >= 0.5) and (breadth_strikes is None or breadth_strikes >= 0.5) \
        and (breadth_sectors is None or breadth_sectors >= 0.6)
    local = (breadth_exp is not None and breadth_exp < 0.35) or (breadth_strikes is not None and breadth_strikes < 0.35)
    if broad:
        return "Cambio amplio de percepción de riesgo", why
    if local and flow_high:
        return "Probable demanda puntual", why
    if local:
        return "Cambio localizado sin flujo anómalo", why
    return "Mixto", why


# ---- cambio del open interest ------------------------------------------------------------------------------------
def oi_change(now: list[dict], prev: list[dict], spot: float, top: int = 3) -> dict:
    """Cambio del OI de un vencimiento entre dos fotos, solo en los strikes que están en ambas (así un strike nuevo
    no infla el cambio). Separa puts/calls, la zona de cobertura (puts bajo 95 % del spot, calls sobre 105 %) y
    las zonas centrales; lista los strikes con mayor cambio. `vol_prev` es el volumen del día de la foto previa,
    que es el día cuyas operaciones recoge el OI de la foto nueva (Yahoo publica el OI al cierre anterior)."""
    def idx(rows):
        return {(r["type"], float(r["strike"])): r for r in rows}
    a, b = idx(now), idx(prev)
    keys = [k for k in a if k in b]
    z = {"all": [0, 0, 0, 0], "put": [0, 0, 0, 0], "call": [0, 0, 0, 0], "put_low": [0, 0, 0, 0], "call_high": [0, 0, 0, 0]}
    changed = 0
    strikes = []
    for t, k in keys:
        n, p = int(a[(t, k)]["open_interest"] or 0), int(b[(t, k)]["open_interest"] or 0)
        v = int(b[(t, k)]["volume"] or 0)
        if n != p:
            changed += 1
        groups = ["all", "put" if t == "P" else "call"]
        if t == "P" and k < 0.95 * spot:
            groups.append("put_low")
        if t == "C" and k > 1.05 * spot:
            groups.append("call_high")
        for g in groups:
            z[g][0] += n
            z[g][1] += p
            z[g][2] += v
            z[g][3] += 1
        strikes.append({"type": t, "strike": k, "now": n, "prev": p, "delta": n - p, "vol_prev": v})
    strikes.sort(key=lambda r: -abs(r["delta"]))

    def pack(g):
        n, p, v, c = z[g]
        return {"now": n, "prev": p, "delta": n - p, "pct": (n - p) / p if p else None, "vol_prev": v, "n": c}

    return {"zones": {g: pack(g) for g in z}, "n_strikes": len(keys), "n_changed": changed,
            "stale": bool(keys) and changed == 0, "top": strikes[:top],
            "pc_now": z["put"][0] / z["call"][0] if z["call"][0] else None,
            "pc_prev": z["put"][1] / z["call"][1] if z["call"][1] else None}
