from datetime import date

import pytest

from app.store.manual_validation import (
    ManualInputError,
    validate_amount,
    validate_corporate_action,
    validate_currency,
    validate_dates,
    validate_descrip,
    validate_dividend,
    validate_nemo,
    validate_ratio,
)


@pytest.mark.parametrize("raw,expected", [
    ("chile-s", "CHILE-S"),
    ("  chile-t ", "CHILE-T"),
    ("SM-CHILE B", "SM-CHILE_B"),
    ("CHILE-OSA", "CHILE-OSA"),
    ("A.B", "A.B"),
])
def test_nemo_normalizes(raw, expected):
    assert validate_nemo(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "-CHILE", "CHILE$", "CHILÉ", "A" * 31, "CH/ILE"])
def test_nemo_rejects(raw):
    with pytest.raises(ManualInputError):
        validate_nemo(raw)


def test_descrip():
    assert validate_descrip("  CANJE  ") == "CANJE"
    with pytest.raises(ManualInputError):
        validate_descrip("   ")
    with pytest.raises(ManualInputError):
        validate_descrip("x" * 201)


def test_currency():
    assert validate_currency(None) is None
    assert validate_currency("  ") is None
    assert validate_currency("usd") == "USD"
    assert validate_currency("uf") == "UF"
    for bad in ("US$", "D", "DOLARES", "12"):
        with pytest.raises(ManualInputError):
            validate_currency(bad)


def test_amount():
    assert validate_amount(None, "x") is None
    assert validate_amount(0, "x") == 0.0
    assert validate_amount(1.5, "x") == 1.5
    for bad in (-0.1, float("nan"), float("inf"), 1e13, True, "3"):
        with pytest.raises(ManualInputError):
            validate_amount(bad, "x")
    with pytest.raises(ManualInputError):
        validate_amount(0, "x", allow_zero=False)


def test_ratio():
    assert validate_ratio(1, "r") == 1.0
    assert validate_ratio(0.0359841, "r") == 0.0359841
    for bad in (0, -1, float("nan"), float("inf"), 1e10, True):
        with pytest.raises(ManualInputError):
            validate_ratio(bad, "r")


def test_dates():
    validate_dates(date(2012, 11, 29), None)
    validate_dates(date(2012, 11, 29), date(2012, 11, 29))
    validate_dates(date(2012, 11, 29), date(2013, 1, 3))
    with pytest.raises(ManualInputError, match="anterior"):
        validate_dates(date(2013, 1, 3), date(2012, 11, 29))
    with pytest.raises(ManualInputError):
        validate_dates(date(1800, 1, 1), None)
    with pytest.raises(ManualInputError):
        validate_dates(date(2101, 1, 1), None)


def _div(**kw):
    base = dict(nemo="chile", descrip="DIV", fec_lim=date(2000, 1, 1), fec_pago=None,
                declared_currency=None, declared_amount=None, paid_amount=None)
    base.update(kw)
    return validate_dividend(**base)


def test_dividend_ok_and_normalized():
    out = _div(declared_currency="usd", declared_amount=0.01, paid_amount=9.5)
    assert out["nemo"] == "CHILE" and out["declared_currency"] == "USD" and out["paid_amount"] == 9.5


def test_dividend_declared_amount_needs_currency():
    with pytest.raises(ManualInputError, match="moneda"):
        _div(declared_amount=1.0)
    assert _div(paid_amount=3.0)["declared_amount"] is None  # solo pagado en CLP está bien


def test_dividend_negative_amount():
    with pytest.raises(ManualInputError):
        _div(paid_amount=-1)


def _ca(legs, action="exchange_other", **kw):
    base = dict(nemo="chile-s", action_type=action, descrip="CONVERSION", fec_lim=date(2013, 1, 1),
                fec_pago=None, legs=legs)
    base.update(kw)
    return validate_corporate_action(**base)


def test_action_ok_normalizes():
    origin, descrip, legs = _ca([("chile", 1, 1)])
    assert origin == "CHILE-S" and legs == [("CHILE", 1.0, 1.0)]


def test_action_needs_legs():
    with pytest.raises(ManualInputError, match="al menos una"):
        _ca([])


def test_action_counterparty_same_ticker():
    with pytest.raises(ManualInputError, match="mismo ticker"):
        _ca([("CHILE-S", 1, 1)])
    # un split sí puede apuntar al mismo ticker
    _ca([("CHILE-S", 10, 1)], action="forward_split")


def test_action_duplicate_counterparty_and_bad_ratio():
    with pytest.raises(ManualInputError, match="repetida"):
        _ca([("CHILE", 1, 1), ("chile", 2, 1)])
    with pytest.raises(ManualInputError, match="ratio"):
        _ca([("CHILE", 0, 1)])
    with pytest.raises(ManualInputError, match="ratio"):
        _ca([("CHILE", 1, -1)])


def test_action_two_series_ok():
    _, _, legs = _ca([("HF-A", 1, 1), ("HF-B", 99999, 1)], nemo="HF")
    assert len(legs) == 2


def test_action_date_order():
    with pytest.raises(ManualInputError, match="anterior"):
        _ca([("CHILE", 1, 1)], fec_pago=date(2012, 1, 1))
