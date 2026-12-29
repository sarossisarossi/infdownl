"""Distribución de probabilidad que implican los precios de las opciones de un vencimiento (neutral al riesgo).

Método (Breeden-Litzenberger sobre una sonrisa de volatilidad suavizada):
1. Precio de cada contrato: punto medio bid/ask si es razonable; si no, el último precio transado ese día.
2. Forward y descuento desde la paridad put-call de los strikes cercanos al precio (call - put = D·(F - K)).
3. Volatilidad implícita (Black-76) de las opciones fuera del dinero: puts bajo el forward, calls sobre él.
4. Sonrisa suavizada: polinomio de grado 4 en ln(K/F), con más peso cerca del dinero.
5. Precios de call sobre una grilla fina de strikes; la densidad es e^{rT}·d²C/dK² (segunda diferencia).

Es la densidad "del mercado" (incluye el premio por riesgo): no es una predicción de lo que ocurrirá. Fuera del
rango de strikes observado la volatilidad se supone plana; `coverage` es la masa que cae dentro del rango observado.
"""
import math
from datetime import date

import numpy as np

_erf = np.frompyfunc(math.erf, 1, 1)


def _ncdf(x):
    return 0.5 * (1.0 + _erf(x / math.sqrt(2.0)).astype(float))


def _black(F, K, T, vol, D, is_call):
    """Black-76 con forward F y factor de descuento D, vectorizado en K y vol."""
    sd = np.maximum(vol * math.sqrt(T), 1e-9)
    d1 = (np.log(F / K) + 0.5 * sd * sd) / sd
    d2 = d1 - sd
    call = D * (F * _ncdf(d1) - K * _ncdf(d2))
    return call if is_call else call - D * (F - K)  # put por paridad


def implied_vol(price, F, K, T, D, is_call):
    lo, hi = np.full_like(price, 0.01), np.full_like(price, 3.0)
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        up = _black(F, K, T, mid, D, is_call) > price
        hi = np.where(up, mid, hi)
        lo = np.where(up, lo, mid)
    return 0.5 * (lo + hi)


def usable_price(r: dict, day: date, trust_last: bool, rng=None) -> float | None:
    """Precio de un contrato. Con `rng` (numpy Generator) se sortea un punto entre bid y ask: sirve para medir cuánto
    se mueve el resultado solo por el ruido del spread."""
    bid, ask, last = r.get("bid"), r.get("ask"), r.get("last")
    if bid and ask and bid > 0 and ask >= bid and (ask - bid) <= 0.5 * (ask + bid):
        if rng is not None:
            return float(bid + rng.random() * (ask - bid))
        return 0.5 * (ask + bid)
    if last and last > 0:
        t = r.get("last_trade_at")
        if trust_last or (t is not None and t.date() == day):
            return float(last)
    return None


def fit(rows: list[dict], day: date, expiration: date, spot: float, trust_last: bool = False, rng=None) -> dict:
    """Ajusta la sonrisa y la densidad de un vencimiento. rows: contratos (type C/P, strike, bid, ask, last,
    last_trade_at). Devuelve el modelo completo (grilla, pdf, cdf, sonrisa) o {"error": motivo}."""
    T = (expiration - day).days / 365.0
    if T <= 0:
        return {"error": "el vencimiento ya pasó"}
    px: dict[str, dict[float, float]] = {"C": {}, "P": {}}
    for r in rows:
        p = usable_price(r, day, trust_last, rng)
        if p is not None:
            px[r["type"]][float(r["strike"])] = p
    # forward y descuento: strikes con call y put a ±8% del precio
    pairs = sorted(k for k in px["C"] if k in px["P"] and abs(k / spot - 1) <= 0.08)
    if len(pairs) < 3:
        return {"error": "faltan strikes con call y put cerca del precio para estimar el forward"}
    K = np.array(pairs)
    y = np.array([px["C"][k] - px["P"][k] for k in pairs])
    D = -np.polyfit(K, y, 1)[0] if len(pairs) >= 5 else float("nan")
    if not 0.9 <= D <= 1.0:
        D = math.exp(-0.04 * T)
    F = float(np.median(K + y / D))
    # volatilidad implícita fuera del dinero
    ks, ivs = [], []
    for typ, ok in (("P", lambda k: k < F), ("C", lambda k: k >= F)):
        kk = np.array([k for k in sorted(px[typ]) if ok(k) and px[typ][k] >= 0.03])
        if len(kk):
            pp = np.array([px[typ][k] for k in kk])
            iv = implied_vol(pp, F, kk, T, D, typ == "C")
            good = (iv > 0.011) & (iv < 2.9)
            ks += list(kk[good])
            ivs += list(iv[good])
    if len(ks) < 8:
        return {"error": f"solo {len(ks)} strikes con volatilidad implícita utilizable (se necesitan 8)"}
    ks, ivs = np.array(ks), np.array(ivs)
    x = np.log(ks / F)
    # solo hasta ±3,5 desviaciones: más lejos los strikes casi no se transan y su IV es ruido
    sig0 = float(np.median(ivs[np.abs(x) < 0.03])) if (np.abs(x) < 0.03).any() else float(np.median(ivs))
    near = np.abs(x) <= max(0.06, 3.5 * sig0 * math.sqrt(T))
    ks, ivs, x = ks[near], ivs[near], x[near]
    if len(ks) < 8:
        return {"error": f"solo {len(ks)} strikes con volatilidad implícita utilizable (se necesitan 8)"}
    w = np.exp(-((x / 0.15) ** 2)) + 0.1
    coef = np.polyfit(x, ivs, 4, w=w)
    atm_iv = float(np.polyval(coef, 0.0))
    reach = 5 * max(atm_iv, 0.05) * math.sqrt(T)  # la grilla llega a ±5 desviaciones: las colas sin strikes usan vol plana
    grid = np.linspace(min(ks.min(), F * math.exp(-reach)), max(ks.max(), F * math.exp(reach)), 800)
    vol = np.clip(np.polyval(coef, np.clip(np.log(grid / F), x.min(), x.max())), 0.02, 2.0)
    call = _black(F, grid, T, vol, D, True)
    h = grid[1] - grid[0]
    pdf = np.zeros_like(grid)
    pdf[1:-1] = (call[:-2] - 2 * call[1:-1] + call[2:]) / (h * h) / D
    neg = float(-np.minimum(pdf, 0).sum() / max(np.abs(pdf).sum(), 1e-12))
    pdf = np.maximum(pdf, 0)
    mass = float(np.trapezoid(pdf, grid))
    if mass <= 0:
        return {"error": "la densidad salió vacía"}
    pdf /= mass
    cdf = np.concatenate([[0], np.cumsum(0.5 * (pdf[1:] + pdf[:-1]) * h)])
    cdf /= cdf[-1]
    coverage = float(np.interp(ks.max(), grid, cdf) - np.interp(ks.min(), grid, cdf))
    return {"T": T, "forward": F, "discount": D, "spot": spot, "coef": coef, "xmin": float(x.min()), "xmax": float(x.max()),
            "ks": ks, "ivs": ivs, "atm_iv": atm_iv, "grid": grid, "pdf": pdf, "cdf": cdf, "coverage": coverage,
            "negative_share": neg, "n_strikes": int(len(ks))}


def density(rows: list[dict], day: date, expiration: date, spot: float, trust_last: bool = False) -> dict:
    """Curva y estadísticas de un vencimiento, o {"error": motivo} si no alcanzan los datos."""
    m = fit(rows, day, expiration, spot, trust_last)
    if "error" in m:
        return m
    T, F, D, atm_iv, grid, pdf, cdf = m["T"], m["forward"], m["discount"], m["atm_iv"], m["grid"], m["pdf"], m["cdf"]
    coverage, neg = m["coverage"], m["negative_share"]
    ks = m["ks"]
    q = lambda p: float(np.interp(p, cdf, grid))  # noqa: E731
    mean = float(np.trapezoid(grid * pdf, grid))
    sd = math.sqrt(float(np.trapezoid((grid - mean) ** 2 * pdf, grid)))
    skew = float(np.trapezoid((grid - mean) ** 3 * pdf, grid)) / sd**3
    below = lambda pct: float(np.interp(spot * (1 + pct), grid, cdf))  # noqa: E731
    keep = (cdf > 0.0005) & (cdf < 0.9995)
    return {
        "T": T, "forward": F, "discount": D, "spot": spot, "mean": mean, "std": sd, "std_pct": sd / spot, "move_1sd": (q(0.8413) - q(0.1587)) / 2 / spot, "skew": skew,
        "atm_iv": atm_iv, "coverage": coverage, "negative_share": neg, "n_strikes": m["n_strikes"],
        "p5": q(0.05), "p25": q(0.25), "p50": q(0.5), "p75": q(0.75), "p95": q(0.95),
        "prob_below": {str(p): below(p) for p in (-0.10, -0.05, -0.02, 0.0)},
        "prob_above": {str(p): 1 - below(p) for p in (0.02, 0.05, 0.10)},
        "x": [round(float(v), 3) for v in grid[keep][::3]], "pdf": [float(v) for v in pdf[keep][::3]],
    }
