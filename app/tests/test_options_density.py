import math
from datetime import date, timedelta

from app.analysis.options_density import _black, density
import numpy as np


def synthetic(sigma, F=100.0, T=0.25, skew=0.0):
    """Cadena con precios Black-76 exactos (bid=ask) y, opcionalmente, una sonrisa inclinada."""
    D = math.exp(-0.04 * T)
    rows = []
    for k in range(60, 141):
        vol = sigma + skew * math.log(k / F)
        for typ in "CP":
            p = float(_black(F, np.array([float(k)]), T, np.array([vol]), D, typ == "C")[0])
            rows.append(dict(type=typ, strike=float(k), bid=p, ask=p, last=p, last_trade_at=None))
    return rows, D, T


def test_recupera_la_lognormal():
    rows, D, T = synthetic(0.20)
    day = date(2026, 1, 1)
    r = density(rows, day, day + timedelta(days=round(T * 365)), spot=100.0)
    sd_teorica = 100 * math.sqrt(math.exp(0.2**2 * T) - 1)
    assert abs(r["std"] - sd_teorica) / sd_teorica < 0.03
    assert abs(r["forward"] - 100.0) < 0.3
    assert abs(r["atm_iv"] - 0.20) < 0.005
    # P(S_T < 90) lognormal: N((ln(0.9) + 0.5 s² T) / (s √T))
    s = 0.2 * math.sqrt(T)
    teorica = 0.5 * (1 + math.erf((math.log(0.9) + 0.5 * s * s) / s / math.sqrt(2)))
    assert abs(r["prob_below"]["-0.1"] - teorica) < 0.01


def test_sonrisa_inclinada_alarga_la_cola_izquierda():
    plano, *_ = synthetic(0.20)
    inclinado, _, T = synthetic(0.20, skew=-0.4)
    day = date(2026, 1, 1)
    exp = day + timedelta(days=round(T * 365))
    a, b = density(plano, day, exp, 100.0), density(inclinado, day, exp, 100.0)
    assert b["p5"] < a["p5"] - 1  # cola izquierda más larga
    assert b["skew"] < a["skew"] < 1


def test_pocos_datos_devuelve_error():
    assert "error" in density([], date(2026, 1, 1), date(2026, 2, 1), 100.0)
