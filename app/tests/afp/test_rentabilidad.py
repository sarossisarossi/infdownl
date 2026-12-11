"""AFP › Rentabilidad: valorización de la cartera a inicio de mes con dividendos y acciones corporativas."""
from __future__ import annotations

from datetime import date

import pytest

from app.afp import rentabilidad as R
from app.extract.dividendos import _parse_ratio, normalize_descrip
from app.store.investment_evolution import parse_strike

D0, D1 = date(2012, 2, 28), date(2012, 3, 30)


def _run(events, prices, observed=None, cum=None, main_gone=False, n0=100.0, p0=10.0, nemo="AAA"):
    return R.stock_month(nemo, n0, p0, events, prices.get, lambda n, d: (cum or {}).get(n),
                         lambda cp: (observed or {}).get(cp), lambda *a: None,
                         lambda d: _parse_ratio(normalize_descrip(d)), parse_strike, main_gone=main_gone)


def _div(amount, fl=date(2012, 3, 10), tipo="definitivo"):
    return {"kind": "dividend", "fec_lim": fl, "tipo": tipo, "descrip": "DIV", "paid_amount": amount}


def _act(tipo, rn, ro, cp=None, descrip="EV", fl=date(2012, 3, 10)):
    return {"kind": "action", "fec_lim": fl, "action_type": tipo, "ratio_new": rn, "ratio_old": ro,
            "counterparty": cp, "descrip": descrip}


def test_plain_price_change_and_dividend():
    m = _run([_div(0.5)], {"AAA": 11.0})["main"]
    assert m["v0"] == 1000 and m["dividendos"] == 50 and m["v1"] == pytest.approx(1150)
    assert m["retorno"] == pytest.approx(0.15) and m["div_ps"] == pytest.approx(0.5)


def test_split_and_bonus_multiply_shares():
    r = _run([_act("forward_split", 2, 1), _act("bonus_issue", 1, 10, "AAA")], {"AAA": 4.6})
    m = r["main"]
    assert m["n1"] == pytest.approx(220) and m["v1"] == pytest.approx(220 * 4.6)
    assert [s["tipo"] for s in r["subs"]] == ["forward_split", "bonus_issue"]


def test_dividend_after_split_uses_new_share_count():
    m = _run([_act("forward_split", 2, 1, fl=date(2012, 3, 5)), _div(1.0, fl=date(2012, 3, 20))], {"AAA": 5.0})["main"]
    assert m["dividendos"] == pytest.approx(200) and m["div_ps"] == pytest.approx(2.0)


def test_stock_dividend_in_kind_ratio_checked_against_carteras():
    # VAPORES → SMSAAM: guardado "1 × 1,11686669" (0,895 por acción) pero las carteras muestran 1,1169 por acción
    ev = _act("stock_dividend_inkind", 1.0, 1.11686669, "SMSAAM", "DIV 1 VAPORES X 1,11686669 SMSAAM")
    r = _run([ev], {"VAPORES": 62.02398, "SMSAAM": 63.33249}, observed={"SMSAAM": 1.11687},
             n0=87_500_000, p0=112.9852, nemo="VAPORES")
    s = r["subs"][0]
    assert s["nemo"] == "SMSAAM" and s["nominales"] == pytest.approx(87_500_000 * 1.11686669)
    assert "al revés" in s["nota"]
    assert r["main"]["retorno"] == pytest.approx((62.02398 + 1.11686669 * 63.33249) / 112.9852 - 1)  # +17,5 %
    # sin dato en las carteras se usa el ratio guardado, tal cual
    r2 = _run([ev], {"VAPORES": 62.0, "SMSAAM": 63.0}, nemo="VAPORES")
    assert r2["subs"][0]["nominales"] == pytest.approx(100 / 1.11686669) and r2["subs"][0]["nota"] is None


def test_spinoff_with_two_series_and_parent_gone():
    # NITRATOS → POTASIOS-A y POTASIOS-B: el texto nombra las dos series; NITRATOS sale de todas las carteras
    ev = _act("spinoff", 0.01235, 1.0, "POTASIOS-A", "0,01235 POTASIOS-A 0.00082 POTASIOS-B X1")
    prices = {"NITRATOS": 5.25, "POTASIOS-A": 425.0, "POTASIOS-B": 380.0}
    r = _run([ev], prices, observed={"POTASIOS-A": 0.01235, "POTASIOS-B": 0.00082}, main_gone=True,
             n0=1000.0, p0=5.0, nemo="NITRATOS")
    assert [s["nemo"] for s in r["subs"]] == ["POTASIOS-A", "POTASIOS-B"]
    m = r["main"]
    assert m["n1"] == 0 and m["v1"] == pytest.approx(1000 * (0.01235 * 425 + 0.00082 * 380))
    # división normal: la acción original sigue en las carteras y se conserva
    r2 = _run([ev], prices, observed={"POTASIOS-A": 0.01235}, main_gone=False, n0=1000.0, p0=5.0, nemo="NITRATOS")
    assert r2["main"]["n1"] == 1000 and r2["main"]["v1"] == pytest.approx(1000 * (5.25 + 0.01235 * 425 + 0.00082 * 380))


def test_exchange_gives_up_original_and_ignores_own_name_in_text():
    ev = _act("exchange_other", 1, 1, "CHILE", "Canje 1 CHILE-T por 1 CHILE")
    r = _run([ev], {"CHILE": 72.5, "CHILE-T": 72.1}, n0=100, p0=70.0, nemo="CHILE-T")
    assert [s["nemo"] for s in r["subs"]] == ["CHILE"]
    assert r["main"]["n1"] == 0 and r["main"]["v1"] == pytest.approx(7250)


def test_rights_issue_valued_at_theoretical_ex_price():
    # IACSA 2011: 0,497 nuevas por acción a $103 con la acción a $1.400 → ex teórico 969,40
    ev = _act("rights_issue", None, None, descrip="EMIS PAGO 0,497 X 1 $ 103")
    r = _run([ev], {"IACSA": 969.346}, cum={"IACSA": 1400.0}, n0=1000, p0=1400.0, nemo="IACSA")
    terp = (1400 + 0.497 * 103) / 1.497
    assert r["main"]["derechos"] == pytest.approx(1000 * 0.497 * (terp - 103))
    assert r["main"]["retorno"] == pytest.approx((969.346 + 0.497 * (terp - 103)) / 1400 - 1)
    assert abs(r["main"]["retorno"]) < 0.001  # el precio final ≈ ex teórico: casi sin ganancia ni pérdida


def test_rights_issue_in_usd_is_not_valued():
    ev = _act("rights_issue", None, None, descrip="EMIS PAGO 2,05894944 X 1 US$ 0,2045")
    r = _run([ev], {"AAA": 9.0})
    assert r["main"]["derechos"] == 0 and "USD" in r["subs"][0]["nota"]


def test_missing_end_price_is_flagged_and_excluded():
    m = _run([], {})["main"]
    assert m["sin_precio"] and m["v1"] is None and m["retorno"] is None
    m2 = _run([_act("spinoff", 1, 1, "BBB")], {"AAA": 10.0})["main"]  # recibió BBB, sin precio
    assert m2["sin_precio"]


def _compute(holdings, events, safp=None, aliases=()):
    return R.compute(holdings, safp or {}, lambda nemo, since, until: events.get(nemo, []),
                     lambda *a: None, list(aliases), lambda d: _parse_ratio(normalize_descrip(d)), parse_strike)


def test_compute_event_window_and_totals():
    # fec_lim = último día con derecho: si cae en la fecha de la cartera final, es del mes siguiente
    h = {("hab", "A"): [(date(2022, 5, 31), {"ALM": (100.0, 30.0, "ALMENDRAL")}),
                        (date(2022, 6, 30), {"ALM": (100.0, 33.0, "ALMENDRAL")}),
                        (date(2022, 7, 29), {"ALM": (100.0, 22.0, "ALMENDRAL")})],
         ("cap", "A"): [(date(2022, 5, 31), {"ALM": (50.0, 30.0, None), "XXX": (10.0, 5.0, None)}),
                        (date(2022, 6, 30), {"ALM": (50.0, 33.0, None)})]}
    events = {"ALM": [_div(8.3, fl=date(2022, 6, 30))]}
    det, res = _compute(h, events)
    by = {(r_["afp"], r_["mes"]): r_ for r_ in (dict(zip(res, v)) for v in zip(*res.values()))}
    assert by[("hab", "2022-06")]["retorno"] == pytest.approx(0.1) and by[("hab", "2022-06")]["dividendos"] == 0
    assert by[("hab", "2022-07")]["dividendos"] == pytest.approx(830)
    assert by[("hab", "2022-07")]["retorno"] == pytest.approx((22 + 8.3) / 33 - 1)
    # XXX no está en ninguna cartera ni en SAFP al cierre: fuera del cálculo, con la cobertura informada
    cap = by[("cap", "2022-06")]
    assert cap["n_sin_precio"] == 1 and cap["cobertura"] == pytest.approx(1500 / 1550)
    assert cap["retorno"] == pytest.approx(0.1)


def test_compute_uses_safp_and_alias_when_no_cartera_price():
    h = {("hab", "A"): [(date(2012, 4, 30), {"GENER": (10.0, 100.0, None)}),
                        (date(2012, 5, 31), {"AESGENER": (10.0, 110.0, None)})]}
    alias = [{"pred": "GENER", "succ": "AESGENER", "fec_lim": date(2012, 5, 28)}]
    det, res = _compute(h, {}, aliases=alias)
    assert res["retorno"] == [pytest.approx(0.1)]
    assert "alias" in det["tipo"]
    h2 = {("hab", "A"): [(date(2012, 4, 30), {"ZZZ": (10.0, 100.0, None)}), (date(2012, 5, 31), {})]}
    det, res = _compute(h2, {}, safp={"ZZZ": [{"fecha": date(2012, 5, 29), "precio": 90.0}]})
    assert res["retorno"] == [pytest.approx(-0.1)]


def test_compute_skips_gaps():
    h = {("hab", "A"): [(date(2012, 1, 31), {"A": (1.0, 1.0, None)}), (date(2012, 3, 30), {"A": (1.0, 2.0, None)})]}
    det, res = _compute(h, {})
    assert res["mes"] == []


def test_ipsa_periodo_mismas_fechas():
    from datetime import date

    from app.afp.rentabilidad import ipsa_periodo

    ix = ([date(2026, 6, 29), date(2026, 6, 30), date(2026, 7, 30), date(2026, 7, 31)], [99.0, 100.0, 104.0, 102.0])
    p = ipsa_periodo(ix, date(2026, 6, 30), date(2026, 7, 31))
    assert p["retorno"] == pytest.approx(0.02) and p["fecha_ini"] == "2026-06-30"
    # fecha sin cierre (fin de semana): el último cierre anterior
    assert ipsa_periodo(ix, date(2026, 7, 1), date(2026, 8, 2))["retorno"] == pytest.approx(102 / 100 - 1)
    # más de 7 días sin dato: no se compara
    assert ipsa_periodo(ix, date(2026, 6, 30), date(2026, 8, 15)) is None
    assert ipsa_periodo(ix, date(2026, 1, 1), date(2026, 7, 31)) is None
