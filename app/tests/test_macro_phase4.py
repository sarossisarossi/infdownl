"""Macro fase 4: API del tablero, ficha de indicador y observaciones (lecturas contra los datos ya cargados)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import SessionLocal
from app.main import app

client = TestClient(app)


@pytest.fixture(scope="module", autouse=True)
def _loaded():
    with SessionLocal() as db:
        if not db.execute(text("SELECT count(*) FROM macro.observation")).scalar():
            pytest.skip("macro sin datos cargados")


def test_dashboard_sections_and_cards():
    d = client.get("/api/macro/dashboard").json()
    assert {s["key"] for s in d["sections"]} == {"liquidity", "inflation", "labor", "growth", "rates", "market"}
    cards = {c["code"]: c for s in d["sections"] for c in s["cards"]}
    assert 0 <= d["recession"]["score"] <= 100 and d["regime"]["name"] in d["regimes"].values()
    c = cards["CPI"]
    assert c["mode"] == "yoy" and 0 < c["latest"] < 15 and c["obs_date"] > c["prev_date"] and c["published"] >= c["obs_date"]
    assert cards["SP500"]["published"] > cards["SP500"]["obs_date"]  # mercado: día hábil siguiente
    assert cards["PAYROLLS"]["mode"] == "chg"


def test_observations_transforms_asof_and_csv():
    r = client.get("/api/macro/observations", params={"codes": "UNEMPLOYMENT", "asof": "2020-05-09", "start": "2020-03-01"}).json()
    pts = {p["date"]: p["value"] for p in r["series"]["UNEMPLOYMENT"]["points"]}
    assert pts["2020-04-01"] == pytest.approx(14.7)  # primera publicación del 8-may-2020; hoy vale 14,8
    now = client.get("/api/macro/observations", params={"codes": "UNEMPLOYMENT", "start": "2020-04-01", "end": "2020-04-01"}).json()
    assert now["series"]["UNEMPLOYMENT"]["points"][0]["value"] == pytest.approx(14.8)
    y = client.get("/api/macro/observations", params={"codes": "CPI", "transform": "yoy", "start": "2022-06-01", "limit": 1}).json()
    assert y["series"]["CPI"]["points"][0]["value"] == pytest.approx(9.0, abs=0.2)
    calc = client.get("/api/macro/observations", params={"codes": "CPI.YOY", "start": "2022-06-01", "limit": 1}).json()
    assert calc["series"]["CPI.YOY"]["points"][0]["value"] == pytest.approx(9.0, abs=0.2)
    csv = client.get("/api/macro/observations", params={"codes": "UNEMPLOYMENT,CPI", "start": "2024-01-01", "format": "csv"})
    assert csv.headers["content-type"].startswith("text/csv") and csv.text.splitlines()[0] == "date,UNEMPLOYMENT,CPI"


def test_observations_errors_and_paging():
    assert client.get("/api/macro/observations", params={"codes": "NOPE"}).status_code == 404
    assert client.get("/api/macro/observations", params={"codes": "CPI", "transform": "x"}).status_code == 400
    a = client.get("/api/macro/observations", params={"codes": "SP500", "limit": 5, "offset": 0}).json()["series"]["SP500"]
    b = client.get("/api/macro/observations", params={"codes": "SP500", "limit": 5, "offset": 5}).json()["series"]["SP500"]
    assert len(a["points"]) == 5 and a["points"][-1]["date"] < b["points"][0]["date"] and a["total"] == b["total"] > 1000
    m = client.get("/api/macro/observations", params={"codes": "SP500", "max_points": 50}).json()["series"]["SP500"]
    assert len(m["points"]) <= 52 and m["points"][-1]["date"] == client.get("/api/macro/observations", params={"codes": "SP500"}).json()["series"]["SP500"]["points"][-1]["date"]


def test_indicator_detail_revisions_and_calcs():
    d = client.get("/api/macro/indicators/PAYROLLS").json()
    assert d["point_in_time"] and d["revisions"] and any(c["code"] == "MOM_CHG" for c in d["calculations"])
    assert d["latest"]["published"] > d["latest"]["date"]  # se publica después del período que mide
    assert client.get("/api/macro/indicators/NOPE").status_code == 404
    assert client.get("/api/macro/indicators/SP500").json()["revisions"] == []
