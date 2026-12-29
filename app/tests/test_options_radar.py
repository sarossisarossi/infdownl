import math
from datetime import date, timedelta

import numpy as np

from app.analysis import options_radar as R
from app.analysis.options_density import _black

DAY = date(2026, 12, 22)


def chain(F, days, vol_fn, spread=0.01):
    """Cadena sintética europea (D=1) con una sonrisa dada."""
    T = days / 365
    rows = []
    for K in np.arange(round(F * 0.7), round(F * 1.3) + 1, 1.0):
        v = vol_fn(math.log(K / F))
        for typ in ("C", "P"):
            p = float(_black(F, np.array([K]), T, np.array([v]), 1.0, typ == "C")[0])
            half = max(p * spread, 0.005)
            rows.append({"type": typ, "strike": float(K), "bid": max(p - half, 0.001), "ask": p + half, "last": p,
                         "last_trade_at": None, "volume": 10, "open_interest": 100})
    return rows, DAY + timedelta(days=days)


def make(F, days, vol_fn):
    rows, exp = chain(F, days, vol_fn)
    return R.bundle(rows, DAY, exp, F)


def test_pure_shift_is_not_shape():
    flat = lambda x: 0.20  # noqa: E731
    a, b = make(100.0, 30, flat), make(103.0, 30, flat)  # mismo plazo, forward 3 % más alto
    assert "m" in a and "m" in b
    fixed = {round(r["rel"], 2): r for r in R.compare_fixed(a, b)}
    r = fixed[-0.05]
    assert abs(r["delta"]) > 0.02  # el nivel fijo cambia mucho
    assert abs(r["shape"]) < 0.004  # pero casi todo es desplazamiento
    rel = R.compare_rel(a, b)
    assert all(abs(x["delta"]) < 0.004 for x in rel)


def test_tail_change_shows_in_relative_levels():
    flat = lambda x: 0.20  # noqa: E731
    fat = lambda x: 0.20 + 0.8 * max(-x - 0.02, 0)  # puts de la cola bajista más caros
    a, b = make(100.0, 30, fat), make(100.0, 30, flat)
    # con la sonrisa más empinada hacia abajo la cola lejana (−10 %) engorda; la cercana (−5 %) puede ceder masa al centro
    down = {x["level"]: x for x in R.compare_rel(a, b)}[-0.10]
    assert down["delta"] > 0.01
    assert down["delta"] > 2 * down["noise"]
    up = {x["level"]: x for x in R.compare_rel(a, b)}[0.10]
    assert abs(up["delta"]) < abs(down["delta"])


def test_noise_band_is_small_for_tight_spreads():
    a = make(100.0, 30, lambda x: 0.2)
    sd = R.sd_of(lambda m: R.tail(m, 95.0, -1), a)
    assert 0 <= sd < 0.01


def test_iv_evidence_counts_significant_strikes():
    flat = lambda x: 0.20  # noqa: E731
    fat = lambda x: 0.20 + 0.8 * max(-x - 0.02, 0)  # noqa: E731
    ra, ea = chain(100.0, 30, fat)
    rb, eb = chain(100.0, 30, flat)
    a, b = R.bundle(ra, DAY, ea, 100.0), R.bundle(rb, DAY, eb, 100.0)
    ev = R.iv_evidence(R.otm_ivs(ra, a["m"], DAY), R.otm_ivs(rb, b["m"], DAY))
    assert ev["down"]["n"] >= 6
    assert ev["down"]["up"] / ev["down"]["n"] > 0.5
    assert ev["up"]["up"] == 0  # los calls no cambiaron


def test_metrics_basic():
    a = make(100.0, 30, lambda x: 0.2)
    m = R.metrics(a["m"])
    assert abs(m["atm_iv"] - 0.2) < 0.005
    assert abs(m["exp_move"] - 0.8 * 0.2 * math.sqrt(30 / 365)) < 0.004  # straddle ≈ 0,8 σ√T
    assert abs(m["vswap"] - 0.2) < 0.01
    assert abs(m["skew25"]) < 0.01


def test_classify():
    f = lambda **k: R.classify(**{"fixed_delta": None, "breadth_exp": None, "breadth_strikes": None, "breadth_sectors": None, "flow_ratio": None, **k})  # noqa: E731
    assert f(delta=0.003, noise=0.001, fixed_delta=0.003)[0] == "Dentro del ruido"
    assert f(delta=0.003, noise=0.001, fixed_delta=0.08)[0] == "Movimiento del subyacente"
    assert f(delta=0.08, noise=0.01, breadth_exp=0.8, breadth_strikes=0.7, breadth_sectors=0.8, flow_ratio=3)[0] == "Cambio amplio de percepción de riesgo"
    assert f(delta=0.08, noise=0.01, breadth_exp=0.1, breadth_strikes=0.2, breadth_sectors=0.1, flow_ratio=4)[0] == "Probable demanda puntual"
    assert f(delta=0.08, noise=0.01, breadth_exp=0.1, breadth_strikes=0.2, breadth_sectors=0.1, flow_ratio=1.0)[0] == "Cambio localizado sin flujo anómalo"
    assert f(delta=0.08, noise=0.01, breadth_exp=0.5, breadth_strikes=0.4, breadth_sectors=0.3, flow_ratio=1.0)[0] == "Mixto"


def test_fixed_decomposition_adds_up():
    flat = lambda x: 0.20  # noqa: E731
    a, b = make(100.0, 30, flat), make(103.0, 31, flat)
    for lvl in (-0.05, 0.05):
        r = R.fixed_at(a, b, lvl)
        assert abs(r["total"] - (r["shift"] + r["shape"])) < 1e-9
        assert abs(r["now"] - r["before"] - r["total"]) < 1e-9


def test_flow_zone():
    rows = [{"type": "P", "strike": float(k), "volume": v, "open_interest": 10} for k, v in ((90, 100), (91, 300), (92, 0), (99, 50))]
    prev = [{"type": "P", "strike": float(k), "volume": 50, "open_interest": 5} for k in (90, 91, 92, 99)]
    f = R.flow(rows, prev, [prev] * 3, 100.0, "down")
    assert f["vol_now"] == 400 and f["n_hist"] == 3
    assert abs(f["ratio"] - 400 / 150) < 1e-9
    assert [t["strike"] for t in f["top"]] == [91.0, 90.0]
    assert f["oi_now"] - f["oi_prev"] == 15


def test_oi_change_zones_and_stale():
    def row(t, k, oi, vol=0):
        return {"type": t, "strike": k, "open_interest": oi, "volume": vol}
    prev = [row("P", 90, 100, 50), row("P", 100, 200), row("C", 100, 300), row("C", 110, 100)]
    now = [row("P", 90, 160), row("P", 100, 200), row("C", 100, 280), row("C", 110, 100), row("C", 120, 999)]
    c = R.oi_change(now, prev, 100.0)
    assert c["n_strikes"] == 4  # el strike nuevo (C 120) no cuenta
    assert c["zones"]["put"]["delta"] == 60 and c["zones"]["put_low"]["delta"] == 60
    assert c["zones"]["call"]["delta"] == -20 and c["zones"]["call_high"]["delta"] == 0
    assert c["zones"]["all"]["vol_prev"] == 50 and c["top"][0]["strike"] == 90
    assert not c["stale"]
    assert R.oi_change(prev, prev, 100.0)["stale"]
