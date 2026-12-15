from datetime import date

from app.store.investment_evolution import rights_fields

PAGO = date(2022, 10, 12)


def test_terms_from_text_with_fx():
    f = rights_fields("LTM", "EP.  121,716588767 X1 US$ 0.01083865799", PAGO, None, None, None, lambda c, d: 900.0)
    assert abs(f["n"] - 121.716588767) < 1e-9 and abs(f["strike"] - 0.01083865799 * 900) < 1e-9
    assert f["motivo"] is None


def test_manual_terms_win_and_missing_strike_is_explained():
    f = rights_fields("X", "EMIS PAGO 1 X 4", PAGO, None, None, None, lambda c, d: None)
    assert f["n"] == 0.25 and "precio de ejercicio" in f["motivo"]
    f = rights_fields("X", "EMIS PAGO 1 X 4", PAGO, None, None, {"valor_derecho": 0.0, "note": "a mano"},
                      lambda c, d: None)
    assert f["valor_manual"] == 0.0 and f["motivo"] is None
