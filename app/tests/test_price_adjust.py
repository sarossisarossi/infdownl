from datetime import date, timedelta

import pytest

from app.store.price_adjust import adjusting_events, apply_adjustments, resolve_events, with_corporate_actions


def series(start: date, prices: list[float]) -> list[dict]:
    return [{"fecha": start + timedelta(days=i), "precio": p, "moneda": "NO"} for i, p in enumerate(prices)]


def action(lim: date, tipo: str, rn: float, ro: float) -> dict:
    return {"kind": "action", "fec_lim": lim, "action_type": tipo, "descrip": tipo, "ratio_new": rn, "ratio_old": ro}


def test_forward_split_is_aligned_to_the_real_jump():
    s = series(date(2020, 1, 1), [100, 100, 100, 10, 10, 10])
    # fec_lim un día antes del salto real: se alinea al salto, no al día siguiente a fec_lim
    run = with_corporate_actions(lambda n: s, lambda n: [action(date(2020, 1, 2), "forward_split", 10, 1)])
    rows, events, _ = run("X")
    assert events[0]["applied"] and events[0]["effective_from"] == date(2020, 1, 4)
    assert [round(r["precio_ajustado"], 6) for r in rows] == [10, 10, 10, 10, 10, 10]


def test_split_without_visible_jump_is_not_applied():
    s = series(date(2020, 1, 1), [100.0] * 6)
    ev = resolve_events(s, adjusting_events([action(date(2020, 1, 3), "forward_split", 10, 1)]))
    assert not ev[0]["applied"] and "salto" in ev[0]["reason"]


def test_bonus_issue_applies_the_day_after_fec_lim():
    s = series(date(2020, 1, 1), [110, 110, 100, 100])
    run = with_corporate_actions(lambda n: s, lambda n: [action(date(2020, 1, 2), "bonus_issue", 0.1, 1)])
    rows, events, _ = run("X")
    assert events[0]["multiplier"] == 1.1 and events[0]["effective_from"] == date(2020, 1, 3)
    assert [round(r["precio_ajustado"], 6) for r in rows] == [100, 100, 100, 100]


def test_exchange_stitches_predecessor_in_successor_units():
    old = series(date(2020, 1, 1), [50, 50, 50])            # OLD hasta el 3
    new = series(date(2020, 1, 4), [100, 100, 100])         # NEW desde el 4; 1 OLD = 2 NEW
    link = {"pred": "OLD", "succ": "NEW", "fec_lim": date(2020, 1, 3), "ratio_new": 2, "ratio_old": 1, "descrip": "canje"}
    src = {"OLD": old, "NEW": new}
    run = with_corporate_actions(lambda n: src[n], lambda n: [], enlaces=lambda: [link])
    rows, _, splices = run("NEW")
    assert [r["origen"] for r in rows] == ["OLD"] * 3 + ["NEW"] * 3
    assert [r["precio"] for r in rows] == [25, 25, 25, 100, 100, 100]
    assert splices[0]["empalmado"]
    # mirando desde el antecesor, la serie queda en acciones del antecesor
    rows2, _, _ = run("OLD")
    assert [r["precio"] for r in rows2] == [50, 50, 50, 200, 200, 200]  # 1 OLD = 2 NEW a 100


def test_merger_into_existing_successor_is_not_stitched():
    old = series(date(2020, 1, 1), [50, 50, 50])
    new = series(date(2019, 12, 1), [100] * 40)              # NEW ya cotizaba antes del canje
    link = {"pred": "OLD", "succ": "NEW", "fec_lim": date(2020, 1, 3), "ratio_new": 2, "ratio_old": 1, "descrip": "fusion"}
    src = {"OLD": old, "NEW": new}
    rows, _, splices = with_corporate_actions(lambda n: src[n], lambda n: [], enlaces=lambda: [link])("NEW")
    assert {r["origen"] for r in rows} == {"NEW"} and not splices[0]["empalmado"]
    assert "ya cotizaba" in splices[0]["reason"]
    # desde el antecesor sí se prolonga hacia adelante, en acciones del antecesor
    rows2, _, _ = with_corporate_actions(lambda n: src[n], lambda n: [], enlaces=lambda: [link])("OLD")
    assert rows2[-1]["origen"] == "NEW" and rows2[-1]["precio"] == 200


def test_siblings_with_same_successor_do_not_duplicate_dates():
    a = series(date(2020, 1, 1), [10, 10]); b = series(date(2020, 1, 1), [20, 20, 20]); n = series(date(2020, 1, 3), [30, 30])
    links = [{"pred": p, "succ": "N", "fec_lim": date(2020, 1, 2), "ratio_new": 1, "ratio_old": 1, "descrip": ""} for p in ("A", "B")]
    src = {"A": a, "B": b, "N": n}
    run = with_corporate_actions(lambda x: src[x], lambda x: [], enlaces=lambda: links)
    rows, _, splices = run("A")
    fechas = [r["fecha"] for r in rows]
    assert len(fechas) == len(set(fechas))


def test_cash_dividend_adjusts_only_the_dividend_series():
    s = series(date(2020, 1, 1), [100, 100, 90, 90])      # dividendo de 10 con derecho hasta el día 2
    div = {"kind": "dividend", "fec_lim": date(2020, 1, 2), "tipo": "definitivo", "descrip": "DIV", "paid_amount": 10.0}
    rows, events, _ = with_corporate_actions(lambda n: s, lambda n: [div])("X")
    e = events[0]
    assert e["categoria"] == "dividendo" and e["applied"] and e["precio_cum"] == 100
    assert abs(e["multiplier"] - 100 / 90) < 1e-12 and e["effective_from"] == date(2020, 1, 3)
    assert [r["precio_ajustado"] for r in rows] == [100, 100, 90, 90]                 # sin dividendos: igual
    assert [round(r["precio_ajustado_div"], 6) for r in rows] == [90, 90, 90, 90]     # continua


def test_suspicious_or_optional_dividends_are_not_applied():
    s = series(date(2020, 1, 1), [100, 100, 100])
    evs = [
        {"kind": "dividend", "fec_lim": date(2020, 1, 2), "tipo": "optativo", "descrip": "O", "paid_amount": 5.0},
        {"kind": "dividend", "fec_lim": date(2020, 1, 2), "tipo": "definitivo", "descrip": "G", "paid_amount": 80.0},
    ]
    _, events, _ = with_corporate_actions(lambda n: s, lambda n: evs)("X")
    assert [e["applied"] for e in events] == [False, False]


def test_quality_flags_unexplained_step_and_accepts_clean_series():
    from app.store.price_quality import assess

    def rows_from(prices):
        return [{"fecha": date(2020, 1, 1) + timedelta(days=i), "precio": p, "precio_ajustado_div": p} for i, p in enumerate(prices)]

    clean = assess("A", rows_from([100 + (i % 3) for i in range(60)]), [], [])
    assert clean["estado"] == "bien" and clean["saltos_25"] == 0
    step = assess("B", rows_from([100] * 30 + [300] * 30), [], [])
    assert step["estado"] == "revisar" and step["top_saltos"][0]["tipo"] == "escalon"
    spike = assess("C", rows_from([100] * 30 + [300] + [100] * 30), [], [])
    assert spike["top_saltos"][0]["tipo"] == "pico"
    frozen = assess("D", rows_from([100.0] * 120), [], [])
    assert frozen["estado"] == "inactiva"


def test_renamed_predecessor_without_own_events_inherits_successor_history():
    old = series(date(2020, 1, 1), [100, 100, 100, 100])               # OLD hasta el 4
    new = series(date(2020, 1, 5), [100, 100])                          # NEW desde el 5
    link = {"pred": "OLD", "succ": "NEW", "fec_lim": date(2020, 1, 4), "ratio_new": 1, "ratio_old": 1, "descrip": "rename"}
    div = {"kind": "dividend", "fec_lim": date(2020, 1, 2), "tipo": "definitivo", "descrip": "DIV", "paid_amount": 10.0}
    after = {"kind": "dividend", "fec_lim": date(2020, 1, 5), "tipo": "definitivo", "descrip": "DIV2", "paid_amount": 10.0}
    events = {"OLD": [], "NEW": [div, after]}                            # todo el historial vive bajo NEW
    run = with_corporate_actions(lambda n: {"OLD": old, "NEW": new}[n], lambda n: events[n], enlaces=lambda: [link])
    _, evs, _ = run("NEW")
    by = {e["descrip"]: e for e in evs}
    assert by["DIV"]["nemo"] == "OLD" and by["DIV"]["heredado_de"] == "NEW" and by["DIV"]["applied"]
    assert by["DIV2"]["nemo"] == "NEW" and len(evs) == 2                 # sin duplicar

    # si el antecesor tiene eventos propios (series distintas), NO hereda
    events2 = {"OLD": [dict(div, descrip="PROPIO", fec_lim=date(2020, 1, 3))], "NEW": [div]}
    run2 = with_corporate_actions(lambda n: {"OLD": old, "NEW": new}[n], lambda n: events2[n], enlaces=lambda: [link])
    _, evs2, _ = run2("NEW")
    assert [e["descrip"] for e in evs2] == ["PROPIO"]


def test_rename_alias_unions_events_from_both_names():
    old = series(date(2020, 1, 1), [100, 100, 90, 90])           # OLD hasta el 4 (dividendo con derecho el día 2)
    new = series(date(2020, 1, 5), [95, 95, 95])                  # NEW desde el 5
    link = {"pred": "OLD", "succ": "NEW", "fec_lim": date(2020, 1, 4), "ratio_new": 1.0, "ratio_old": 1.0,
            "descrip": "alias", "rename": True}
    div = {"kind": "dividend", "fec_lim": date(2020, 1, 2), "tipo": "definitivo", "descrip": "DIV", "paid_amount": 10.0}
    src = {"OLD": old, "NEW": new}
    ev = {"OLD": [], "NEW": [div]}      # la bolsa guarda el dividendo solo bajo el nombre nuevo
    for pedido in ("OLD", "NEW"):
        rows, events, splices = with_corporate_actions(lambda n: src[n], lambda n: ev[n], enlaces=lambda: [link])(pedido)
        assert len(rows) == 7 and splices[0]["empalmado"]
        assert len(events) == 1 and events[0]["applied"]                   # una sola vez, sin duplicar
        assert round(rows[0]["precio_ajustado_div"], 6) == 90.0            # 100 / (100/90)


def test_alias_applies_even_if_successor_existed_before():
    old = series(date(2020, 1, 1), [50, 50, 50])
    new = series(date(2019, 12, 1), [100] * 40)
    link = {"pred": "OLD", "succ": "NEW", "fec_lim": date(2020, 1, 3), "ratio_new": 1.0, "ratio_old": 1.0, "descrip": "", "rename": True}
    src = {"OLD": old, "NEW": new}
    rows, _, splices = with_corporate_actions(lambda n: src[n], lambda n: [], enlaces=lambda: [link])("NEW")
    assert splices[0]["empalmado"] and rows[0]["origen"] == "OLD"


def test_rename_candidates_detects_frozen_old_and_new_starting_next_day():
    from app.store.rename_candidates import candidates

    ini = date(2020, 1, 1)
    base = series(ini, [10 + (i % 3) for i in range(40)])                       # existe desde el inicio
    old = series(ini, [20 + (i % 4) for i in range(20)] + [22] * 20)            # congelado desde el día 21
    new = series(date(2020, 1, 21), [23.05 + 0.1 * (i % 3) for i in range(20)])  # parte cuando se congela el viejo
    out = candidates({"BASE": base, "OLD": old, "NEW": new})
    assert [(c["old_nemo"], c["new_nemo"]) for c in out] == [("OLD", "NEW")]
    assert out[0]["confidence"] == "alta" and out[0]["last_date"] == date(2020, 1, 20)
    assert candidates({"BASE": base, "OLD": old, "NEW": new}, key=lambda n: n, taken={("OLD", "NEW")}) == []


def test_rename_inheritance_ignores_the_exchange_row_itself():
    old = series(date(2020, 1, 1), [100, 100, 90, 90])
    new = series(date(2020, 1, 5), [95, 95, 95])
    canje = {"kind": "action", "fec_lim": date(2020, 1, 4), "action_type": "exchange_other", "descrip": "CAMBIO DE NOMBRE",
             "ratio_new": 1.0, "ratio_old": 1.0}
    div = {"kind": "dividend", "fec_lim": date(2020, 1, 2), "tipo": "definitivo", "descrip": "DIV", "paid_amount": 10.0}
    link = {"pred": "OLD", "succ": "NEW", "fec_lim": date(2020, 1, 4), "ratio_new": 1.0, "ratio_old": 1.0, "descrip": "x"}
    src, ev = {"OLD": old, "NEW": new}, {"OLD": [canje], "NEW": [div]}
    rows, events, _ = with_corporate_actions(lambda n: src[n], lambda n: ev[n], enlaces=lambda: [link])("NEW")
    assert len(events) == 1 and events[0]["applied"] and events[0]["heredado_de"] == "NEW"


def test_split_with_bad_intermediate_print_uses_two_day_jump():
    # PUCOBRE-C 2002: 26886 → 2.6886 (dato malo, ÷10000) → 268.86 (÷100, el split real)
    s = series(date(2020, 1, 1), [26886, 26886, 2.6886, 268.86, 268.86])
    ev = resolve_events(s, adjusting_events([action(date(2020, 1, 3), "forward_split", 100, 1)]))
    assert ev[0]["applied"] and ev[0]["effective_from"] == date(2020, 1, 4)
    assert "2020-01-03" in ev[0]["reason"]


def test_one_day_jump_is_preferred_over_two_day_jump():
    s = series(date(2020, 1, 1), [100, 100, 10, 10, 10])
    ev = resolve_events(s, adjusting_events([action(date(2020, 1, 2), "forward_split", 10, 1)]))
    assert ev[0]["applied"] and ev[0]["effective_from"] == date(2020, 1, 3) and ev[0]["reason"] is None


def _spinoff(lim: date, cp: str) -> dict:
    return {**action(lim, "spinoff", 1, 1), "counterparty": cp}


def test_spinoff_adds_value_of_new_company():
    # 1 PADRE (100) -> 1 PADRE (40) + 1 HIJA (60): la serie ajustada queda continua
    src = {"PADRE": series(date(2020, 1, 1), [100, 100, 40, 41]), "HIJA": series(date(2020, 1, 3), [60, 61])}
    rows, events, _ = with_corporate_actions(lambda n: src[n], lambda n: [_spinoff(date(2020, 1, 2), "HIJA")] if n == "PADRE" else [])("PADRE")
    ev = events[0]
    assert ev["applied"] and ev["effective_from"] == date(2020, 1, 3)
    assert abs(ev["multiplier"] - 2.5) < 1e-9
    assert abs(rows[1]["precio_ajustado"] - 40) < 1e-9 and abs(rows[1]["precio_ajustado_div"] - 40) < 1e-9


def test_spinoff_without_price_drop_is_not_applied():
    src = {"PADRE": series(date(2020, 1, 1), [100, 100, 100, 100]), "HIJA": series(date(2020, 1, 3), [60, 61])}
    _, events, _ = with_corporate_actions(lambda n: src[n], lambda n: [_spinoff(date(2020, 1, 2), "HIJA")] if n == "PADRE" else [])("PADRE")
    assert not events[0]["applied"] and "no cae" in events[0]["reason"]


def test_spinoff_without_counterparty_prices_is_not_applied():
    src = {"PADRE": series(date(2020, 1, 1), [100, 100, 40])}
    _, events, _ = with_corporate_actions(lambda n: src[n], lambda n: [_spinoff(date(2020, 1, 2), "HIJA")], nombre=lambda n: n if n in src else None)("PADRE")
    assert not events[0]["applied"] and "sin precios de HIJA" in events[0]["reason"]


def test_spinoff_on_rename_day_is_checked_against_spliced_series():
    # Como ENERSIS → ENERSIS-AM (renombre) + ENERSIS-CH (división), el mismo día: el nombre viejo sigue
    # publicado después a 100 (= 60 + 40), pero la serie empalmada ya es el nombre nuevo a 60
    old = series(date(2020, 1, 1), [100, 100, 100, 100])
    new = series(date(2020, 1, 3), [60, 61])
    hija = series(date(2020, 1, 3), [40, 41])
    link = {"pred": "OLD", "succ": "NEW", "fec_lim": date(2020, 1, 2), "ratio_new": 1.0, "ratio_old": 1.0,
            "descrip": "alias", "rename": True}
    ev = {"OLD": [_spinoff(date(2020, 1, 2), "HIJA"), _spinoff(date(2020, 1, 2), "NEW")], "NEW": [], "HIJA": []}
    src = {"OLD": old, "NEW": new, "HIJA": hija}
    rows, events, _ = with_corporate_actions(lambda n: src[n], lambda n: ev[n], enlaces=lambda: [link])("NEW")
    aplicados = [e for e in events if e["applied"]]
    assert len(aplicados) == 1 and aplicados[0]["counterparty"] == "HIJA"       # la parte NEW es la misma serie
    assert abs(aplicados[0]["multiplier"] - 100 / 60) < 1e-9
    assert abs(rows[1]["precio_ajustado"] - 60) < 1e-9                         # continua: sin caída el día del cambio


def _rights(lim, pago, n, strike, **extra) -> dict:
    return {"kind": "action", "action_type": "rights_issue", "fec_lim": lim, "fec_pago": pago,
            "descrip": "EMIS PAGO", "n": n, "strike": strike, **extra}


def _run_rights(prices, ev):
    rows = series(date(2020, 1, 1), prices)
    out = resolve_events(rows, adjusting_events([ev]))
    return out[0], apply_adjustments(rows, out)


def test_rights_value_is_booked_on_the_ex_date_in_total_return_only():
    ev, rows = _run_rights([100, 90, 95, 110], _rights(date(2020, 1, 1), date(2020, 1, 4), 0.5, 80.0))
    assert ev["applied"] and ev["monto"] == 15.0  # 0,5 × (110 − 80)
    assert rows[1]["precio_ajustado_div"] / rows[0]["precio_ajustado_div"] == pytest.approx((90 + 15) / 100)
    assert rows[0]["precio_ajustado"] == 100


def test_rights_out_of_the_money_changes_nothing():
    ev, rows = _run_rights([100, 90, 95, 70], _rights(date(2020, 1, 1), date(2020, 1, 4), 0.5, 80.0))
    assert ev["applied"] and ev["monto"] == 0 and rows[0]["precio_ajustado_div"] == 100


def test_absurd_rights_value_waits_for_a_manual_one():
    base = _rights(date(2020, 1, 1), date(2020, 1, 4), 100.0, 10.0)
    ev, rows = _run_rights([200, 35, 40, 29], base)
    assert not ev["applied"] and "por revisar" in ev["reason"] and rows[0]["precio_ajustado_div"] == 200
    ev, _ = _run_rights([200, 35, 40, 29], {**base, "valor_manual": 0.0})
    assert ev["applied"] and ev["multiplier"] == 1


def test_rights_without_price_at_the_end_of_the_option_is_not_applied():
    ev, _ = _run_rights([100, 90], _rights(date(2020, 1, 1), date(2020, 2, 1), 0.5, 80.0))
    assert not ev["applied"]
