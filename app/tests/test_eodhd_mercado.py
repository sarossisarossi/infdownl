"""Pestaña EODHD › Monedas e índices: series calculadas, variaciones, fin de mes, CSV y validación de claves.
Las pruebas con base usan una bolsa ficticia (ZZTEST) y solo tocan sus propias filas."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.ingest import eodhd_mercado as mk
from app.main import app
from app.models import EodhdEodPrice

EX = "ZZTEST"
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def db():
    s = SessionLocal()
    s.query(EodhdEodPrice).filter(EodhdEodPrice.exchange_code == EX).delete(synchronize_session=False)
    s.commit()
    try:
        yield s
    finally:
        s.query(EodhdEodPrice).filter(EodhdEodPrice.exchange_code == EX).delete(synchronize_session=False)
        s.commit()
        s.close()


def _put(db, code, pts):
    for d, c in pts:
        db.add(EodhdEodPrice(exchange_code=EX, code=code, date=d, close=c, fetched_at=NOW))
    db.commit()


def test_keys_and_downloadable():
    assert mk.split_key("forex:usdclp") == ("FOREX", "USDCLP")
    with pytest.raises(ValueError):
        mk.split_key("USDCLP")
    with pytest.raises(ValueError):
        mk.parse_extra("US:AAPL")  # solo FOREX / INDX
    assert mk.parse_extra("forex:chfclp, FOREX:USDCLP,FOREX:CHFCLP") == ["FOREX:CHFCLP"]  # sin fijas ni repetidas
    # una calculada pide sus dos patas, sin repetir el dólar
    assert mk.downloadable(["CALC:BRLCLP", "CALC:MXNCLP", "FOREX:USDCLP"]) == [
        ("FOREX", "USDCLP"), ("FOREX", "USDBRL"), ("FOREX", "USDMXN")]


def test_calc_series_uses_common_dates_and_month_end(db, monkeypatch):
    monkeypatch.setitem(mk.CALC, "CALC:XY", (f"{EX}:X", f"{EX}:Y"))
    _put(db, "X", [(date(2025, 1, 30), 1000.0), (date(2025, 1, 31), 1010.0), (date(2025, 2, 3), 990.0)])
    _put(db, "Y", [(date(2025, 1, 30), 5.0), (date(2025, 2, 3), 4.95)])  # sin el 31: ese día no hay cruce
    s = mk.series_data(db, ["CALC:XY"])["CALC:XY"]
    assert s == [(date(2025, 1, 30), 200.0), (date(2025, 2, 3), pytest.approx(200.0))]
    m = mk.monthly(db, [f"{EX}:X", "CALC:XY"])
    assert m["meses"] == ["2025-01", "2025-02"]
    assert m["series"][f"{EX}:X"] == [1010.0, 990.0]  # último día del mes
    assert m["series"]["CALC:XY"] == [200.0, pytest.approx(200.0)]
    assert mk.monthly(db, [f"{EX}:X"], date(2025, 2, 1))["meses"] == ["2025-02"]


def test_table_variations(db, monkeypatch):
    end = date.today() - timedelta(days=1)
    pts = [(end - timedelta(days=400), 80.0), (date(end.year - 1, 12, 31), 90.0),
           (end - timedelta(days=31), 95.0), (end - timedelta(days=1), 99.0), (end, 100.0)]
    pts = sorted(dict(pts).items())
    _put(db, "X", pts)
    monkeypatch.setattr(mk, "SERIES", [(f"{EX}:X", "Prueba", "Serie X")])
    [row] = mk.table(db, [])
    assert (row["name"], row["last"], row["last_date"]) == ("Serie X", 100.0, end)
    assert row["var_1d"] == pytest.approx(100 / 99 * 100 - 100)
    assert row["var_1m"] == pytest.approx(100 / 95 * 100 - 100)
    if end.month > 1 or end.day > 31:  # a principios de enero el cierre del año anterior es otro punto
        assert row["var_ytd"] == pytest.approx(100 / 90 * 100 - 100)
    assert row["var_12m"] == pytest.approx(25.0)  # 365 días atrás el último cierre es el de hace 400
    # nunca descargada por el job: filas y fecha inicial salen del registro de descarga, que no hay
    assert row["in_list"] is False and row["ok_at"] is None and row["n_rows"] == 0


def test_csv_daily_and_monthly(db):
    _put(db, "X", [(date(2025, 1, 30), 1.5), (date(2025, 1, 31), 2.25)])
    _put(db, "Y", [(date(2025, 1, 31), 10.0)])
    keys = [f"{EX}:X", f"{EX}:Y"]
    lines = mk.csv_export(db, keys, None, "diaria").splitlines()
    assert lines == [f"fecha;{EX}:X;{EX}:Y", "2025-01-30;1,500000;", "2025-01-31;2,250000;10,000000"]
    assert mk.csv_export(db, keys, None, "mensual", ",").splitlines()[1] == "2025-01,2.250000,10.000000"


def test_api_validates_keys_and_route_not_shadowed():
    c = TestClient(app)
    assert c.get("/api/eodhd/mercado", params={"extra": "US:AAPL"}).status_code == 400
    assert c.get("/api/eodhd/mercado/serie", params={"keys": "CALC:NOPE"}).status_code == 400
    # la descarga no la debe tomar /eodhd/{kind}/download (daría 422 por el kind)
    r = c.post("/api/eodhd/mercado/descargar", json={"keys": ["US:AAPL"]})
    assert r.status_code == 400 and "FOREX o INDX" in r.json()["detail"]
    r = c.post("/api/eodhd/mercado/descargar", json={"keys": ["FOREX:NOEXISTE123"]})
    assert r.status_code == 400 and "no están en las listas" in r.json()["detail"]


def test_daily_range_and_stats(db):
    pts = [(date(2024, 1, 1) + timedelta(days=i), 100.0 + i) for i in range(400)]
    pts[100] = (pts[100][0], 50.0)  # mínimo
    _put(db, "D", pts)
    d = mk.daily(db, f"{EX}:D", date(2024, 2, 1), date(2024, 12, 31))
    assert d["fechas"][0] == "2024-02-01" and d["fechas"][-1] == "2024-12-31"
    st = d["stats"]
    assert st["valor_inicio"] == 131.0 and st["valor_fin"] == 465.0
    assert st["variacion"] == pytest.approx((465 / 131 - 1) * 100)
    assert (st["min"], st["fecha_min"]) == (50.0, "2024-04-10") and st["fecha_max"] == "2024-12-31"
    assert st["anual"] is None and st["vol_anual"] > 0  # menos de un año: sin anualizar
    assert "stats" not in mk.daily(db, f"{EX}:D", date(2030, 1, 1))
    csv_txt = mk.csv_export(db, [f"{EX}:D"], date(2024, 1, 1), "diaria", ";", date(2024, 1, 3))
    assert csv_txt.splitlines()[1:] == ["2024-01-01;100,000000", "2024-01-02;101,000000", "2024-01-03;102,000000"]
