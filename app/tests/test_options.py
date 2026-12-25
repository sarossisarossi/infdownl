from datetime import date, datetime, timezone

import pandas as pd

from app.ingest import options_yahoo as O


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def test_target_session():
    # viernes 18-12-2026: la sesión va de 14:30 a 21:00 UTC
    assert O.target_session(utc(2026, 12, 18, 17, 0)) is None  # mercado abierto
    assert O.target_session(utc(2026, 12, 18, 20, 45)) == date(2026, 12, 18)  # 15:45 de Nueva York
    assert O.target_session(utc(2026, 12, 20, 12, 0)) == date(2026, 12, 18)  # domingo
    assert O.target_session(utc(2026, 12, 21, 12, 0)) == date(2026, 12, 18)  # lunes antes de abrir
    assert O.target_session(utc(2026, 12, 25, 18, 0)) == date(2026, 12, 24)  # feriado


def test_quote_rows_admite_vacios():
    df = pd.DataFrame([{"contractSymbol": "X", "expiration": "2027-01-15", "type": "C", "strike": 10, "close": 1.5,
                        "volume": float("nan")}] * 2)
    rows = O.quote_rows(df)
    assert len(rows) == 1
    assert rows[0]["last"] == 1.5 and rows[0]["volume"] is None and rows[0]["last_trade_at"] is None
