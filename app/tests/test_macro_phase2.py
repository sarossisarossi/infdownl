"""Macro fase 2: calendario (FRED y FOMC), datos atrasados, tareas automáticas y API de actualización."""
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import SessionLocal
from app.ingest import macro as M
from app.ingest import macro_calendar as C
from app.ingest.macro_catalog import Entry
from app.jobs import automation as A
from app.main import app

FOMC_HTML = """<div>2027 FOMC Meetings</div><div>January</div><div>26-27</div><div>March</div><div>16-17*</div>
<div>2026 FOMC Meetings</div><div>October</div><div>27-28</div><div>December</div><div>8-9*</div><div>Minutes</div>"""


def test_parse_fomc_decision_day_and_projection_marker():
    rows, bad = C.parse_fomc(FOMC_HTML)
    got = {(r["date"], r["note"]) for r in rows}
    assert (date(2027, 1, 27), None) in got and (date(2027, 3, 17), "con proyecciones económicas") in got
    assert (date(2026, 12, 9), "con proyecciones económicas") in got and (date(2026, 10, 28), None) in got
    assert next(r for r in rows if r["date"] == date(2027, 1, 27))["start"] == date(2027, 1, 26)
    assert bad == []
    _, bad = C.parse_fomc("<div>2028 FOMC Meetings</div><div>sin fechas</div>")
    assert bad == ["2028"]  # un año que no se puede leer se informa, no se ignora


@pytest.fixture
def db():
    s = SessionLocal()

    def clean():
        s.execute(text("DELETE FROM macro.observation WHERE indicator_id IN (SELECT id FROM macro.indicator WHERE code LIKE 'ZZTEST_%')"))
        s.execute(text("DELETE FROM macro.indicator WHERE code LIKE 'ZZTEST_%'"))
        s.execute(text("DELETE FROM macro.release_date WHERE release_id = 999999"))
        s.execute(text("DELETE FROM macro.release WHERE id = 999999"))
        s.execute(text("DELETE FROM macro.calendar_event WHERE kind = 'zztest'"))
        s.commit()
    clean()
    try:
        yield s
    finally:
        s.rollback()
        clean()
        s.close()


def test_refresh_fomc_inserts_once(db):
    n1 = C.refresh_fomc(db, log=lambda m: None, fetch=lambda: FOMC_HTML)
    n2 = C.refresh_fomc(db, log=lambda m: None, fetch=lambda: FOMC_HTML)
    assert n2 == 0 and n1 >= 0
    assert db.execute(text("SELECT count(*) FROM macro.calendar_event WHERE kind = 'fomc' AND date = '2027-01-27'")).scalar() == 1


def test_refresh_releases_with_fake_client(db):
    from app.models import MacroIndicator
    M.ensure_indicator(db, Entry("ZZTEST_REL", "labor", "fred", "ZZTEST", "full", "prueba"))
    ind = db.query(MacroIndicator).filter_by(code="ZZTEST_REL").one()
    db.add(__import__("app.models", fromlist=["MacroRelease"]).MacroRelease(id=999999, name="falsa", updated_at=datetime.now(timezone.utc)))
    db.flush()
    ind.release_id = 999999
    db.commit()

    class Fake:
        def get(self, path, **kw):
            return {"releases": [{"name": "falsa", "link": None}]}

        def release_dates(self, rid, start, end=None):
            return [date(2027, 1, 8), date(2027, 1, 8), date(2027, 2, 5)] if rid == 999999 else []
    C.refresh_releases(db, Fake(), log=lambda m: None)
    C.refresh_releases(db, Fake(), log=lambda m: None)  # repetir no duplica
    assert db.execute(text("SELECT count(*) FROM macro.release_date WHERE release_id = 999999")).scalar() == 2


def test_health_flags_stale_and_missing(db):
    from app.models import MacroIndicator, MacroObservation
    for code, freq, last in (("ZZTEST_OK", "M", date(2026, 11, 1)), ("ZZTEST_OLD", "M", date(2026, 3, 1)), ("ZZTEST_EMPTY", "D", None)):
        ind = M.ensure_indicator(db, Entry(code, "labor", "fred", code, "full", code))
        ind.frequency_short = freq
        if last:
            db.add(MacroObservation(indicator_id=ind.id, observation_date=last, realtime_start=last, realtime_end=M.OPEN, value=1.0,
                                    fetched_at=datetime.now(timezone.utc)))
    db.commit()
    bad = {p["code"]: p for p in M.health(db, today=date(2026, 12, 29)) if p["code"].startswith("ZZTEST_")}
    assert set(bad) == {"ZZTEST_OLD", "ZZTEST_EMPTY"}
    assert "atrasada" in bad["ZZTEST_OLD"]["problems"][0] and bad["ZZTEST_EMPTY"]["problems"] == ["sin datos"]


def test_automation_tasks_registered_and_scheduled():
    assert {"macro", "macro_calendar"} <= set(A.TASKS)
    c = TestClient(app)
    ids = {t["id"]: t for t in c.get("/api/automation").json()["tasks"]}
    assert ids["macro"]["hour"] == 6 and ids["macro"]["minute"] == 30 and ids["macro_calendar"]["days"] == "mon"
    assert c.get("/api/automation/macro/preview").json()["calls"] == 0


def test_update_api_validates_without_running():
    c = TestClient(app)
    assert c.post("/api/macro/update", json={"category": "nope"}).status_code == 400
    assert c.post("/api/macro/update/NO_EXISTE").status_code == 404
    cal = c.get("/api/macro/calendar").json()
    assert "consensus" in cal and isinstance(cal["events"], list)
