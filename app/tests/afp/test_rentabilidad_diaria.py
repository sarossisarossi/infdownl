"""AFP › Rentabilidad diaria: mismos nominales del mes valorizados cada día, encadenado = mensual, días estimados."""
from __future__ import annotations

import math
from datetime import date

import pytest

from app.afp import rentabilidad as R
from app.afp import rentabilidad_diaria as D
from app.extract.dividendos import _parse_ratio, normalize_descrip
from app.store.investment_evolution import parse_strike


def _px(*pts):
    return [{"fecha": d, "precio": p} for d, p in pts]


def _run(h, events=None, safp=None, eod=None, hasta=None):
    events = events or {}
    pr = lambda d: _parse_ratio(normalize_descrip(d))
    cols, _ = D.compute(h, safp or {}, lambda n, a, b: events.get(n, []), lambda *a: None, [], pr, parse_strike,
                     eod=eod, hasta=hasta)
    mcols = R.compute(h, safp or {}, lambda n, a, b: events.get(n, []), lambda *a: None, [], pr, parse_strike)[1]
    rows = [dict(zip(cols, v)) for v in zip(*cols.values())]
    mens = [dict(zip(mcols, v)) for v in zip(*mcols.values())]
    return rows, mens


def _chain(rows, afp, mes):
    return math.prod(1 + r["retorno"] for r in rows if r["afp"] == afp and r["mes"] == mes) - 1


D0, D1 = date(2024, 1, 31), date(2024, 2, 29)
H = {("hab", "A"): [(D0, {"AAA": (100.0, 10.0, None), "BBB": (50.0, 20.0, None)}),
                    (D1, {"AAA": (100.0, 12.0, None), "BBB": (50.0, 18.0, None)})],
     ("cap", "A"): [(D0, {"AAA": (10.0, 10.0, None)}), (D1, {"AAA": (10.0, 12.0, None)})]}
SAFP = {"AAA": _px((D0, 10.0), (date(2024, 2, 1), 11.0), (date(2024, 2, 2), 10.5), (D1, 12.0),
                   (date(2024, 3, 1), 12.6)),
        "BBB": _px((D0, 20.0), (date(2024, 2, 1), 19.0), (date(2024, 2, 2), 19.5), (D1, 18.0),
                   (date(2024, 3, 1), 18.0))}


def test_daily_chains_to_monthly_and_total():
    rows, mens = _run(H, safp=SAFP)
    hab = [r for r in rows if r["afp"] == "hab" and r["mes"] == "2024-02"]
    assert [r["fecha"] for r in hab] == [date(2024, 2, 1), date(2024, 2, 2), D1]
    # día 1: (100×11 + 50×19) / (100×10 + 50×20) − 1
    assert hab[0]["retorno"] == pytest.approx(2050 / 2000 - 1)
    m = {(r["afp"], r["mes"]): r["retorno"] for r in mens}
    assert _chain(rows, "hab", "2024-02") == pytest.approx(m[("hab", "2024-02")])
    assert _chain(rows, "cap", "2024-02") == pytest.approx(m[("cap", "2024-02")])
    # total = las dos carteras sumadas
    tot = [r for r in rows if r["afp"] == "total" and r["mes"] == "2024-02"]
    assert tot[0]["retorno"] == pytest.approx((110 * 11 + 50 * 19) / (110 * 10 + 50 * 20) - 1)
    assert all(r["cobertura"] == pytest.approx(1) for r in hab)


def test_estimated_days_after_last_cartera():
    rows, _ = _run(H, safp=SAFP)
    est = [r for r in rows if r["estimado"]]
    assert {r["afp"] for r in est} == {"hab", "cap", "total"}
    e = next(r for r in est if r["afp"] == "hab")
    assert e["fecha"] == date(2024, 3, 1) and e["cartera"] == D1 and e["mes"] is None
    # cartera de feb congelada, valorizada con SAFP: (100×12,6 + 50×18) / (100×12 + 50×18) − 1
    assert e["retorno"] == pytest.approx((1260 + 900) / 2100 - 1)


def test_dividend_enters_day_after_fec_lim_and_chain_matches():
    ev = {"AAA": [{"kind": "dividend", "fec_lim": date(2024, 2, 1), "tipo": "definitivo", "descrip": "DIV",
                   "paid_amount": 1.0}]}
    rows, mens = _run(H, events=ev, safp=SAFP)
    hab = {r["fecha"]: r for r in rows if r["afp"] == "hab" and r["mes"] == "2024-02"}
    # 1-feb aún con derecho: sin dividendo; 2-feb ya ex: el dividendo suma al valor
    assert hab[date(2024, 2, 1)]["retorno"] == pytest.approx(2050 / 2000 - 1)
    assert hab[date(2024, 2, 2)]["retorno"] == pytest.approx((100 * 11.5 + 50 * 19.5) / 2050 - 1)
    m = {(r["afp"], r["mes"]): r["retorno"] for r in mens}
    assert _chain(rows, "hab", "2024-02") == pytest.approx(m[("hab", "2024-02")])


def test_missing_price_keeps_last_value_and_lowers_coverage():
    safp = {**SAFP, "BBB": _px((D0, 20.0), (date(2024, 2, 1), 19.0), (D1, 18.0))}
    safp["AAA"] = SAFP["AAA"]
    # sin precio BBB el 2-feb: se usa el último hasta 7 días antes (19), así que la cobertura no baja
    rows, _ = _run(H, safp=safp)
    r = next(x for x in rows if x["afp"] == "hab" and x["fecha"] == date(2024, 2, 2))
    assert r["cobertura"] == pytest.approx(1) and r["retorno"] == pytest.approx((1050 + 950) / (1100 + 950) - 1)


def test_eodhd_control_uses_market_date():
    # el precio SAFP del 1-feb es del mercado del día hábil anterior (31-ene): se compara con EODHD 30→31-ene
    d_prev = date(2024, 1, 30)
    eod = {"AAA": ([d_prev, D0], [10.0, 11.0]), "BBB": ([d_prev, D0], [20.0, 19.0])}
    rows, _ = _run(H, safp=SAFP, eod=eod)
    r = next(x for x in rows if x["afp"] == "hab" and x["fecha"] == date(2024, 2, 1))
    assert r["fecha_mercado"] == D0
    assert r["retorno_eodhd"] == pytest.approx(r["retorno"]) and r["cobertura_eodhd"] == pytest.approx(1)


def test_alerts_list_stocks_whose_month_differs_from_eodhd():
    # mercado del 29-feb (cierre de las carteras) = 2-feb, el día SAFP anterior en este calendario de prueba
    eod = {"AAA": ([date(2024, 1, 30), date(2024, 2, 2)], [10.0, 10.0]),
           "BBB": ([date(2024, 1, 30), date(2024, 2, 2)], [20.0, 18.0])}
    pr = lambda d: _parse_ratio(normalize_descrip(d))
    _, al = D.compute(H, SAFP, lambda *a: [], lambda *a: None, [], pr, parse_strike, eod=eod)
    # AAA: SAFP +20 % (10 → 12), EODHD 0 %: alerta; BBB: −10 % en los dos, sin alerta
    assert al["nemo"] == ["AAA"] and al["dif"][0] == pytest.approx(0.2) and al["fondos"] == ["A"]
    assert al["n_carteras"] == [2] and al["peso_max"][0] == pytest.approx(1.0)


def test_stats_drawdown_and_beta():
    s = D._stats([0.1, -0.5, 0.2] + [0.0] * 30, [0.1, -0.5, 0.2] + [0.0] * 30)
    assert s["acumulado"] == pytest.approx(1.1 * 0.5 * 1.2 - 1)
    assert s["max_caida"] == pytest.approx(-0.5)
    assert s["corr_ipsa"] == pytest.approx(1) and s["beta_ipsa"] == pytest.approx(1) and s["te_anual"] == pytest.approx(0)


# ------------------------------------------------------------------ fuente "cierre"
def _ser(*pts):
    return ([d for d, _ in pts], [p for _, p in pts])


def test_cierre_priority_boletin_eodhd_pegado_safp():
    cx = R._Ctx({}, {"ZZZ": _px((date(2024, 2, 5), 7.0))}, lambda *a: [], [])
    bol = {"AAA": _ser((date(2024, 2, 1), 10.0), (date(2024, 2, 5), 11.0))}
    eod = {"AAA": _ser((date(2024, 2, 2), 10.5)), "ZZZ": _ser((date(2024, 1, 2), 6.0))}
    pr = R.Cierre(cx, bol, eod)
    assert pr.at("AAA", date(2024, 2, 1))[:2] == (10.0, "boletin")
    assert pr.at("AAA", date(2024, 2, 2))[:2] == (10.5, "eodhd")
    assert pr.at("AAA", date(2024, 2, 3))[:2] == (10.0, "boletin_pegado")   # sin límite de antigüedad
    assert pr.at("AAA", date(2025, 6, 1))[:2] == (11.0, "boletin_pegado")
    # sin boletín ni EODHD ese día: SAFP del día hábil siguiente (trae el mercado del día anterior)
    assert pr.at("ZZZ", date(2024, 2, 2))[:2] == (7.0, "safp")
    assert pr.at("ZZZ", date(2024, 2, 5)) is None
    assert pr.dias(min_eod=1) == [date(2024, 1, 2), date(2024, 2, 1), date(2024, 2, 2), date(2024, 2, 5)]


def test_cierre_alias_uses_new_name_first():
    cx = R._Ctx({}, {}, lambda *a: [], [{"pred": "OLD", "succ": "NEW", "fec_lim": date(2024, 2, 2)}])
    pr = R.Cierre(cx, {"OLD": _ser((date(2024, 2, 1), 5.0)), "NEW": _ser((date(2024, 2, 5), 9.0))}, {})
    assert pr.at("OLD", date(2024, 2, 1))[:3] == (5.0, "boletin", "OLD")
    assert pr.at("OLD", date(2024, 2, 5))[:3] == (9.0, "boletin", "NEW")


def test_cierre_alias_day_of_change_uses_old_close_before_new_fallback():
    # día del cambio (fecha del alias): el viejo aún cierra; el nuevo solo tiene SAFP del día siguiente (como ENERSIS)
    cx = R._Ctx({}, {"NEW": [{"fecha": date(2024, 2, 5), "precio": 5.5}]}, lambda *a: [],
                [{"pred": "OLD", "succ": "NEW", "fec_lim": date(2024, 2, 2)}])
    pr = R.Cierre(cx, {"OLD": _ser((date(2024, 2, 2), 10.0)), "NEW": _ser((date(2024, 2, 5), 5.4))}, {})
    assert pr.at("OLD", date(2024, 2, 2))[:3] == (10.0, "boletin", "OLD")
    assert pr.at("OLD", date(2024, 2, 5))[:3] == (5.4, "boletin", "NEW")
    # sin cierre de ninguno ese día: respaldo, primero el nombre nuevo (SAFP) antes que el viejo pegado
    assert pr.at("OLD", date(2024, 2, 3))[:3] == (5.5, "safp", "NEW")


BOL = {"AAA": _ser((D0, 10.2), (date(2024, 2, 1), 11.2), (D1, 12.2)),
       "BBB": _ser((D0, 20.4), (date(2024, 2, 2), 19.4))}
EODC = {"BBB": _ser((date(2024, 2, 1), 19.0), (D1, 18.2))}


def test_cierre_monthly_and_daily_chain():
    pr_ = lambda d: _parse_ratio(normalize_descrip(d))
    ev = {"AAA": [{"kind": "dividend", "fec_lim": date(2024, 2, 1), "tipo": "definitivo", "descrip": "DIV",
                   "paid_amount": 1.0}]}
    evf = lambda n, a, b: ev.get(n, [])
    det, res = R.compute(H, SAFP, evf, lambda *a: None, [], pr_, parse_strike, cierre=(BOL, EODC))
    m = {(r["afp"], r["mes"]): r for r in (dict(zip(res, v)) for v in zip(*res.values()))}
    hab = m[("hab", "2024-02")]
    # inicio con cierres del 31-ene; fin: AAA boletín 12,2 (+ dividendo 1), BBB EODHD 18,2
    v0, v1 = 100 * 10.2 + 50 * 20.4, 100 * (12.2 + 1.0) + 50 * 18.2
    assert hab["retorno"] == pytest.approx(v1 / v0 - 1)
    assert hab["f_boletin"] == pytest.approx(1220 / (1220 + 910)) and hab["f_eodhd"] == pytest.approx(910 / 2130)
    d = [dict(zip(det, v)) for v in zip(*det.values())]
    a = next(x for x in d if x["afp"] == "hab" and x["nemo"] == "AAA" and x["nivel"] == 0)
    assert (a["fuente_ini"], a["fuente_fin"], a["px_ini"]) == ("boletin", "boletin", 10.2)

    cols, _ = D.compute(H, SAFP, evf, lambda *a: None, [], pr_, parse_strike, cierre=(BOL, EODC))
    rows = [dict(zip(cols, v)) for v in zip(*cols.values())]
    dh = [r for r in rows if r["afp"] == "hab" and r["mes"] == "2024-02"]
    assert [r["fecha"] for r in dh] == [date(2024, 2, 1), date(2024, 2, 2), D1]
    assert all(r["fecha_mercado"] == r["fecha"] for r in dh)
    # 1-feb: AAA boletín (aún con derecho), BBB EODHD 19
    assert dh[0]["retorno"] == pytest.approx((100 * 11.2 + 50 * 19.0) / v0 - 1)
    # 2-feb: AAA boletín pegado 11,2 + dividendo (ya ex), BBB boletín 19,4
    assert dh[1]["retorno"] == pytest.approx((100 * 12.2 + 50 * 19.4) / (100 * 11.2 + 50 * 19.0) - 1)
    assert dh[1]["f_pegado"] == pytest.approx(1220 / (1220 + 970))
    assert _chain(rows, "hab", "2024-02") == pytest.approx(hab["retorno"])


def test_spinoff_that_replaces_the_stock_is_not_counted_twice_after_ex_day():
    # AAA se divide el 1-feb en 1 BBB + 1 CCC (como ENDESA → ENDESA-AM + ENDESA-CH) y deja de transarse
    fl = date(2024, 2, 1)
    ev = {"AAA": [{"kind": "action", "fec_lim": fl, "action_type": "spinoff", "ratio_new": 1.0, "ratio_old": 1.0,
                   "counterparty": c, "descrip": f"DIVISION {c}"} for c in ("BBB", "CCC")]}
    h = {("hab", "A"): [(D0, {"AAA": (100.0, 10.0, None)}),
                        (D1, {"BBB": (100.0, 6.0, None), "CCC": (100.0, 4.4, None)})]}
    safp = {"AAA": _px((D0, 10.0), (fl, 10.0)),
            "BBB": _px((date(2024, 2, 2), 6.0), (D1, 6.0)), "CCC": _px((date(2024, 2, 2), 4.4), (D1, 4.4))}
    rows, mens = _run(h, events=ev, safp=safp)
    hab = {r["fecha"]: r["retorno"] for r in rows if r["afp"] == "hab" and r["mes"] == "2024-02"}
    assert hab[fl] == pytest.approx(0)
    assert hab[date(2024, 2, 2)] == pytest.approx((600 + 440) / 1000 - 1)   # no (1000 + 600 + 440) / 1000
    assert hab[D1] == pytest.approx(0)
    m = {(r["afp"], r["mes"]): r["retorno"] for r in mens}
    assert _chain(rows, "hab", "2024-02") == pytest.approx(m[("hab", "2024-02")])
