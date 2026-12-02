"""Pruebas del motor de evolución de inversión (lógica pura, sin base de datos)."""
from datetime import date

import pytest

from app.store.investment_evolution import evolve, floor_qty, lot_key, parse_strike

D = date


def make_provider(events_by_ticker):
    def events_for(ticker, since, until):
        out = []
        for ev in events_by_ticker.get(ticker, []):
            if ev["fec_lim"] < since or (until is not None and ev["fec_lim"] > until):
                continue
            out.append(dict(ev))
        return out
    return events_for


def no_terms(*_):
    return None


def act(fec_lim, action_type, descrip, rn=None, ro=None, cp=None, fec_pago=None, seq=0):
    return {"kind": "action", "fec_lim": fec_lim, "fec_pago": fec_pago, "action_type": action_type,
            "descrip": descrip, "ratio_new": rn, "ratio_old": ro, "counterparty": cp, "dedup_seq": seq}


def div(fec_lim, paid, fec_pago=None, tipo="definitivo"):
    return {"kind": "dividend", "fec_lim": fec_lim, "fec_pago": fec_pago, "tipo": tipo,
            "descrip": f"DIVIDENDO {paid}", "paid_amount": paid}


@pytest.mark.parametrize("text,expected", [
    ("EMIS PAGO INF 1 X 6,7889 $ 22000", (22000, "CLP")),
    ("EMIS PAGO 0,03598412 X 1 $ 40,5", (40.5, "CLP")),
    ("EMIS PAG 0,04474769744 CHILE-T X 1 $ 64", (64, "CLP")),
    ("EMI PROPIA 0,10814437 POTASIOS-A X 1 $78", (78, "CLP")),
    ("EM 0,446048 X 1 A UF. 0,18198", (0.18198, "UF")),
    ("EMI 0,6300547 X1UF.0,017227351", (0.017227351, "UF")),
    ("EMIS 0,25 X 1 PAGADA A US$ 0,65043", (0.65043, "USD")),
    ("EMISION 0,1285300832 X 1 LIB", (None, None)),
])
def test_parse_strike(text, expected):
    assert parse_strike(text) == expected


def test_floor_qty_rounds_down_exactly():
    assert floor_qty(100, 1, 6.7889) == 14          # 14,73 -> 14
    assert floor_qty(100, 0.1285300832, 1) == 12    # 12,85 -> 12
    assert floor_qty(10000, 0.0001, 1) == 1         # sin ruido de coma flotante
    assert floor_qty(3, 1, 4500) == 0


def test_start_row_and_bonus_issue_at_cost_zero():
    ev = {"AAA": [act(D(2023, 7, 8), "bonus_issue", "EMISION 0,1285300832 X 1 LIB", 0.1285300832, 1, "AAA")]}
    r = evolve(make_provider(ev), no_terms, "AAA", 100, D(2023, 1, 1))
    assert r["rows"][0]["kind"] == "start" and r["rows"][0]["holdings"] == {"AAA": 100}
    assert r["final"]["holdings"] == {"AAA": 112}
    assert r["final"]["cash"] == {}


def test_event_on_start_date_counts_and_day_after_does_not():
    ev = {"AAA": [div(D(2023, 5, 10), 10.0)]}
    on = evolve(make_provider(ev), no_terms, "AAA", 100, D(2023, 5, 10))
    after = evolve(make_provider(ev), no_terms, "AAA", 100, D(2023, 5, 11))
    assert on["final"]["cash"] == {"CLP": 1000.0}
    assert after["final"]["cash"] == {}


def test_dividend_is_credited_on_payment_date_in_clp():
    ev = {"AAA": [div(D(2023, 5, 10), 2.5, fec_pago=D(2023, 5, 20))]}
    r = evolve(make_provider(ev), no_terms, "AAA", 40, D(2023, 1, 1))
    pay = [x for x in r["rows"] if x["kind"] == "dividend"][0]
    assert pay["date"] == "2023-05-20" and pay["delta_cash"] == {"CLP": 100.0}


OSA = act(D(2023, 9, 14), "rights_issue", "EMIS PAGO INF 1 X 6,7889 $ 22000", 1, 6.7889, "AAA-OSA", D(2023, 10, 21))


def test_osa_not_exercised_is_sold_and_marked_unavailable():
    r = evolve(make_provider({"AAA": [OSA]}), no_terms, "AAA", 100, D(2023, 1, 1))
    kinds = [x["kind"] for x in r["rows"]]
    assert kinds == ["start", "osa_received", "osa_sold"]
    assert r["rows"][1]["delta_osa"] == 14 and r["rows"][1]["osa"] == 14
    assert r["rows"][2]["unavailable"] is True and r["rows"][2]["osa"] == 0
    assert r["final"]["holdings"] == {"AAA": 100} and r["final"]["cash"] == {}
    assert r["lots"][0]["strike"] == 22000 and r["lots"][0]["exercised"] is False


def test_osa_exercised_pays_cash_and_adds_shares_on_payment_date():
    key = lot_key("AAA", D(2023, 9, 14), OSA["descrip"], 0)
    r = evolve(make_provider({"AAA": [OSA]}), no_terms, "AAA", 100, D(2023, 1, 1), exercise=frozenset({key}))
    ex = [x for x in r["rows"] if x["kind"] == "osa_exercise"][0]
    assert ex["date"] == "2023-10-21" and ex["delta_shares"] == {"AAA": 14}
    assert ex["delta_cash"] == {"CLP": -308000.0}           # 14 x 22000
    assert r["final"]["holdings"] == {"AAA": 114} and r["final"]["osa"] == 0
    assert r["final"]["cash"] == {"CLP": -308000.0}


def test_exercise_in_uf_keeps_multicurrency_cash():
    uf = act(D(2020, 1, 10), "rights_issue", "EM 0,5 X 1 A UF. 0,2", 0.5, 1, None, D(2020, 2, 1))
    key = lot_key("AAA", D(2020, 1, 10), uf["descrip"], 0)
    r = evolve(make_provider({"AAA": [div(D(2020, 3, 1), 1.0), uf]}), no_terms, "AAA", 100, D(2020, 1, 1), exercise=frozenset({key}))
    assert r["final"]["cash"]["UF"] == -10.0       # 50 OSA x 0,2 UF
    assert r["final"]["holdings"]["AAA"] == 150
    assert r["final"]["cash"]["CLP"] == 150.0      # dividendo sobre 150 acciones ya ejercidas
    assert set(r["currencies"]) == {"UF", "CLP"}


def test_terms_override_replaces_text_values():
    key = lot_key("AAA", D(2023, 9, 14), OSA["descrip"], 0)
    terms = lambda t, d, desc: {"strike_price": 100.0, "strike_currency": "USD", "ratio_new": 1, "ratio_old": 10}
    r = evolve(make_provider({"AAA": [OSA]}), terms, "AAA", 100, D(2023, 1, 1), exercise=frozenset({key}))
    assert r["final"]["holdings"] == {"AAA": 110} and r["final"]["cash"] == {"USD": -1000.0}
    assert r["lots"][0]["strike_source"] == "override" and r["lots"][0]["ratio_source"] == "override"


def test_exercise_without_strike_is_not_exercised():
    sin = act(D(2020, 1, 10), "rights_issue", "EMISION PAGO 1 X 5", 1, 5, None, D(2020, 2, 1))
    key = lot_key("AAA", D(2020, 1, 10), sin["descrip"], 0)
    r = evolve(make_provider({"AAA": [sin]}), no_terms, "AAA", 100, D(2020, 1, 1), exercise=frozenset({key}))
    assert r["lots"][0]["strike"] is None and r["lots"][0]["exercised"] is False
    assert r["final"]["holdings"] == {"AAA": 100}


def test_split_and_reverse_split():
    fw = {"AAA": [act(D(2021, 1, 1), "forward_split", "CANJE 10 NUEVA X 1 ANTIGUA", 10, 1)]}
    assert evolve(make_provider(fw), no_terms, "AAA", 7, D(2020, 1, 1))["final"]["holdings"] == {"AAA": 70}
    rv = {"AAA": [act(D(2021, 1, 1), "reverse_split", "CANJE 1 NUEVA X 4500 ANTIGUA", 1, 4500)]}
    assert evolve(make_provider(rv), no_terms, "AAA", 10000, D(2020, 1, 1))["final"]["holdings"] == {"AAA": 2}


def test_exchange_with_two_series_replaces_the_old_shares():
    hf = {"HF": [act(D(2023, 6, 5), "exchange_other", "CANJE X 1 SERIE HF-A Y 99999 SERIE HF-B", 1, 1, "HF-A"),
                 act(D(2023, 6, 5), "exchange_other", "CANJE X 1 SERIE HF-A Y 99999 SERIE HF-B", 99999, 1, "HF-B")]}
    r = evolve(make_provider(hf), no_terms, "HF", 3, D(2023, 1, 1))
    assert r["final"]["holdings"] == {"HF": 0, "HF-A": 3, "HF-B": 299997}
    assert len([x for x in r["rows"] if x["kind"] == "exchange"]) == 1


def test_spinoff_keeps_original_and_new_shares_get_their_own_events():
    ev = {"AAA": [act(D(2022, 1, 1), "spinoff", "DIVISION SOC 1 AAA X 1 BBB", 1, 1, "BBB")],
          "BBB": [div(D(2022, 6, 1), 3.0), div(D(2021, 6, 1), 99.0)]}   # el de 2021 es anterior: no cuenta
    r = evolve(make_provider(ev), no_terms, "AAA", 50, D(2021, 1, 1))
    assert r["final"]["holdings"] == {"AAA": 50, "BBB": 50}
    assert r["final"]["cash"] == {"CLP": 150.0}
    assert r["tickers"] == ["AAA", "BBB"]


def test_merger_and_incomplete_rows_do_not_change_shares_and_are_flagged():
    ev = {"AAA": [act(D(2022, 1, 1), "merger", "CANJE FUSION 0,7 AAA POR 1 ZZZ", None, None, None),
                  act(D(2022, 2, 1), "bonus_issue", "EMISION X", None, None, "AAA"),
                  act(D(2022, 3, 1), "forward_split", "CANJE 80240 X 1 OTRA", 80240, 1, "OTRA")]}
    r = evolve(make_provider(ev), no_terms, "AAA", 10, D(2021, 1, 1))
    assert r["final"]["holdings"] == {"AAA": 10}
    flagged = [x for x in r["rows"] if x["kind"] != "start"]
    assert len(flagged) == 3 and [x["calculated"] for x in flagged] == [True, False, False]


def test_events_before_holding_anything_are_ignored_and_end_date_cuts():
    ev = {"AAA": [div(D(2020, 1, 1), 5.0), div(D(2025, 1, 1), 5.0)]}
    r = evolve(make_provider(ev), no_terms, "AAA", 10, D(2021, 1, 1), D(2024, 1, 1))
    assert r["final"]["cash"] == {}


# ---- caso CHILE: la OSA entrega otra serie (CHILE-S) que luego se convierte a CHILE ----

CHILE_OSA = act(D(2011, 3, 25), "rights_issue", "EMIS PAGO 0,5 CHILE-S X 1 $ 62", 0.5, 1, "CHILE-OSA",
                fec_pago=D(2011, 4, 29))
KEY_S = lot_key("CHILE", D(2011, 3, 25), "EMIS PAGO 0,5 CHILE-S X 1 $ 62", 0)


def test_parse_target_series():
    from app.store.investment_evolution import parse_target
    assert parse_target("EMIS PAG 0,04474769744 CHILE-T X 1 $ 64", "CHILE") == "CHILE-T"
    assert parse_target("EMIS PAGO 0,03598412 X 1 $ 40,5", "CHILE") == "CHILE"
    assert parse_target("EMISION 0,1285300832 X 1 LIB", "BCI") == "BCI"


def test_exercise_delivers_the_named_series_as_new_column():
    ev = {"CHILE": [CHILE_OSA]}
    r = evolve(make_provider(ev), no_terms, "CHILE", 100, D(2011, 1, 1), exercise=frozenset({KEY_S}))
    assert r["tickers"] == ["CHILE", "CHILE-S"]
    ex = [x for x in r["rows"] if x["kind"] == "osa_exercise"][0]
    assert ex["delta_shares"] == {"CHILE-S": 50} and ex["holdings"] == {"CHILE": 100, "CHILE-S": 50}
    assert str(ex["delta_cash"]["CLP"]) in ("-3100.000", "-3100.0", "-3100")


def test_not_exercised_adds_no_column_shares():
    r = evolve(make_provider({"CHILE": [CHILE_OSA]}), no_terms, "CHILE", 100, D(2011, 1, 1))
    assert r["final"]["holdings"] == {"CHILE": 100}


def test_conversion_dated_before_entry_is_applied_on_entry_day():
    conv = act(D(2011, 4, 19), "exchange_other", "CANJE 1 CHILE-S POR 1 CHILE", 1, 1, "CHILE", fec_pago=D(2011, 4, 19))
    ev = {"CHILE": [CHILE_OSA], "CHILE-S": [conv]}
    r = evolve(make_provider(ev), no_terms, "CHILE", 100, D(2011, 1, 1), exercise=frozenset({KEY_S}))
    assert r["final"]["holdings"] == {"CHILE": 150}
    ex = [x for x in r["rows"] if x["kind"] == "exchange"][0]
    assert ex["date"] == "2011-04-29" and ex["delta_shares"] == {"CHILE-S": -50, "CHILE": 50}
    assert any("aplicado el día de entrada" in n for n in ex["notes"])


def test_event_of_series_before_the_rights_date_is_ignored():
    old = act(D(2011, 3, 1), "exchange_other", "CANJE 1 CHILE-S POR 1 CHILE", 1, 1, "CHILE")
    ev = {"CHILE": [CHILE_OSA], "CHILE-S": [old]}
    r = evolve(make_provider(ev), no_terms, "CHILE", 100, D(2011, 1, 1), exercise=frozenset({KEY_S}))
    assert r["final"]["holdings"] == {"CHILE": 100, "CHILE-S": 50}


def test_conversion_after_entry_keeps_its_own_date():
    conv = act(D(2013, 5, 29), "exchange_other", "CANJE 1 CHILE-S POR 1 CHILE", 1, 1, "CHILE")
    ev = {"CHILE": [CHILE_OSA], "CHILE-S": [conv]}
    r = evolve(make_provider(ev), no_terms, "CHILE", 100, D(2011, 1, 1), exercise=frozenset({KEY_S}))
    exch = [x for x in r["rows"] if x["kind"] == "exchange"][0]
    assert exch["date"] == "2013-05-29" and r["final"]["holdings"] == {"CHILE": 150}


# ---- ejercer todas las OSA en el dinero ----

def _auto(prices, **kw):
    def price_for(t, on):
        return prices.get(t)
    return evolve(make_provider({"CHILE": [CHILE_OSA]}), no_terms, "CHILE", 100, D(2011, 1, 1),
                  auto_exercise=True, price_for=price_for, **kw)


def _lot(r):
    return [x for x in r["rows"] if x["kind"] == "osa_received"][0]["lot"]


def test_auto_exercises_when_in_the_money():
    r = _auto({"CHILE-S": (70.0, D(2011, 4, 28))})
    lot = _lot(r)
    assert lot["exercised"] and lot["itm"] is True and lot["price"] == 70.0 and lot["price_date"] == "2011-04-28"
    assert r["final"]["holdings"] == {"CHILE": 100, "CHILE-S": 50}


def test_auto_does_not_exercise_when_out_of_or_at_the_money():
    for price in (50.0, 62.0):  # igual al precio de ejercicio: no está en el dinero
        r = _auto({"CHILE-S": (price, D(2011, 4, 28))})
        lot = _lot(r)
        assert not lot["exercised"] and lot["itm"] is False
        assert r["final"]["holdings"] == {"CHILE": 100}


def test_auto_exercises_when_there_is_no_price():
    r = _auto({})
    lot = _lot(r)
    assert lot["exercised"] and lot["itm"] is None and "sin precio" in lot["auto_note"]


def test_auto_exercises_when_strike_is_not_clp():
    uf = act(D(2011, 3, 25), "rights_issue", "EM 0,5 X 1 A UF. 0,18", 0.5, 1, "CHILE-OSA", fec_pago=D(2011, 4, 29))
    r = evolve(make_provider({"CHILE": [uf]}), no_terms, "CHILE", 100, D(2011, 1, 1), auto_exercise=True,
               price_for=lambda t, on: (1.0, on))
    lot = _lot(r)
    assert lot["exercised"] and lot["itm"] is None and "UF" in lot["auto_note"]


def test_auto_without_strike_cannot_exercise():
    free = act(D(2011, 3, 25), "rights_issue", "EMISION 0,5 X 1 LIB", 0.5, 1, "CHILE-OSA", fec_pago=D(2011, 4, 29))
    r = evolve(make_provider({"CHILE": [free]}), no_terms, "CHILE", 100, D(2011, 1, 1), auto_exercise=True,
               price_for=lambda t, on: (999.0, on))
    assert not _lot(r)["exercised"]


def test_skip_overrides_auto_and_explicit_exercise_overrides_otm():
    r = _auto({"CHILE-S": (70.0, D(2011, 4, 28))}, skip=frozenset({KEY_S}))
    assert not _lot(r)["exercised"]
    r2 = _auto({"CHILE-S": (50.0, D(2011, 4, 28))}, exercise=frozenset({KEY_S}))
    assert _lot(r2)["exercised"]


def test_without_auto_nothing_changes():
    r = evolve(make_provider({"CHILE": [CHILE_OSA]}), no_terms, "CHILE", 100, D(2011, 1, 1))
    assert not _lot(r)["exercised"] and _lot(r)["itm"] is None
