from datetime import date

import pytest

from app.store.monthly_returns import monthly_returns


def _r(d, adj, raw=None, origen="X"):
    return {"fecha": d, "precio": raw if raw is not None else adj, "precio_ajustado_div": adj, "origen": origen}


def test_uses_last_close_of_each_month_and_skips_first_month():
    rows = [_r(date(2024, 1, 5), 90), _r(date(2024, 1, 31), 100), _r(date(2024, 2, 15), 105),
            _r(date(2024, 2, 29), 110), _r(date(2024, 3, 28), 99)]
    out = monthly_returns(rows)
    assert [o["mes"] for o in out] == [date(2024, 2, 1), date(2024, 3, 1)]
    assert out[0]["retorno_total"] == pytest.approx(0.10)
    assert out[1]["retorno_total"] == pytest.approx(-0.10)
    assert (out[0]["fecha_ini"], out[0]["fecha_fin"]) == (date(2024, 1, 31), date(2024, 2, 29))


def test_gap_month_spans_to_last_available_close():
    out = monthly_returns([_r(date(2024, 1, 31), 100), _r(date(2024, 4, 30), 120)])
    assert len(out) == 1 and out[0]["fecha_ini"] == date(2024, 1, 31)
    assert out[0]["retorno_total"] == pytest.approx(0.20)


def test_ignores_missing_or_zero_prices_and_counts_frozen_days():
    rows = [_r(date(2024, 1, 31), 100), _r(date(2024, 2, 1), None), _r(date(2024, 2, 2), 0),
            _r(date(2024, 2, 5), 100), _r(date(2024, 2, 6), 100)]
    out = monthly_returns(rows)
    assert out[0]["retorno_total"] == 0 and out[0]["n_dias"] == 2 and out[0]["n_cambios"] == 0


def test_api_endpoints_respond():
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    s = client.get("/api/returns/monthly/summary")
    assert s.status_code == 200 and {"nemos", "meses", "filas", "computed_at", "next_run"} <= s.json().keys()
    assert client.get("/api/returns/monthly/extremes?umbral=0").status_code == 422
    assert client.get("/api/returns/monthly/extremes?umbral=0.5").status_code == 200
    assert client.get("/api/returns/monthly/by-nemo/ZZNOEXISTE").status_code == 404
    assert client.get("/api/returns/monthly/by-month/1990-01-01").json() == []
