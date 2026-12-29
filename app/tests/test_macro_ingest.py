"""Módulo Macro: cliente FRED (paginación, reintentos, errores sin la clave), parseo, mezcla de revisiones y carga
incremental contra la base. Las pruebas con base usan indicadores ficticios (código ZZTEST_*) y solo tocan sus filas."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.db import SessionLocal
from app.ingest import fred as F
from app.ingest import macro as M
from app.models import MacroIndicator

O = M.OPEN


# ---- parseo ----------------------------------------------------------------------------------------------------------
def test_parse_value_and_obs_keep_bad_rows_apart():
    assert F.parse_value(".") is None and F.parse_value("") is None and F.parse_value("3.5") == 3.5
    ok, bad = F.parse_obs([
        {"date": "2020-04-01", "realtime_start": "2020-05-08", "realtime_end": "9999-12-31", "value": "14.7"},
        {"date": "2020-05-01", "realtime_start": "2020-06-05", "realtime_end": "9999-12-31", "value": "."},
        {"date": "malo", "realtime_start": "2020-06-05", "realtime_end": "9999-12-31", "value": "1"},
    ])
    assert len(ok) == 2 and ok[1]["value"] is None and len(bad) == 1
    assert ok[0]["observation_date"] == date(2020, 4, 1) and ok[0]["realtime_end"] == O


def test_parse_last_updated():
    d = M.parse_last_updated("2026-12-05 07:51:02-06")
    assert d == datetime(2026, 12, 5, 13, 51, 2, tzinfo=timezone.utc)
    assert M.parse_last_updated(None) is None and M.parse_last_updated("x") is None


# ---- cliente ---------------------------------------------------------------------------------------------------------
class Resp:
    def __init__(self, code, body=None, text=""):
        self.status_code, self._b, self.text = code, body, text

    def json(self):
        return self._b


class Sess:
    def __init__(self, seq):
        self.seq, self.params = list(seq), []

    def get(self, url, params=None, timeout=None):
        self.params.append(params)
        r = self.seq.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def key(monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "fred_api_key", "k" * 32)
    monkeypatch.setattr(get_settings(), "fred_max_requests_per_minute", 10_000)


def test_client_paginates_and_retries(key):
    page = lambda obs, n: Resp(200, {"count": n, "observations": obs})  # noqa: E731
    o = {"date": "2020-01-01", "realtime_start": "2020-02-01", "realtime_end": "9999-12-31", "value": "1"}
    s = Sess([Resp(503, text="busy"), page([o, o], 3), Resp(429, text="slow"), page([o], 3)])
    c = F.FredClient(session=s, sleep=lambda x: None)
    assert len(c.observations("X")) == 3
    assert [p.get("offset") for p in s.params] == [0, 0, 2, 2]
    assert all(p["api_key"] == "k" * 32 and p["file_type"] == "json" for p in s.params)


def test_client_400_not_retried_and_key_masked(key):
    s = Sess([Resp(400, text="Bad Request. api_key=" + "k" * 32 + " The series does not exist.")])
    c = F.FredClient(session=s, sleep=lambda x: None)
    with pytest.raises(F.FredNotFound) as e:
        c.series("NOPE")
    assert "k" * 32 not in str(e.value) and "***" in str(e.value) and len(s.params) == 1


def test_client_without_key_fails_clearly(monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "fred_api_key", None)
    with pytest.raises(F.FredError, match="FRED_API_KEY"):
        F.FredClient(session=Sess([]), sleep=lambda x: None).series("X")


# ---- mezcla ---------------------------------------------------------------------------------------------------------
def r(d, s, e, v):
    return {"observation_date": d, "realtime_start": s, "realtime_end": e, "value": v}


D1, D2 = date(2026, 10, 1), date(2026, 11, 1)


def test_merge_continuation_revision_new_and_conflict():
    ex = {D1: (date(2026, 11, 7), 100.0), D2: (date(2026, 12, 5), 110.0)}
    fetched = [
        r(D1, date(2026, 12, 1), date(2026, 12, 4), 100.0),  # sigue igual hasta el 4 (FRED recorta el inicio a la ventana)
        r(D1, date(2026, 12, 5), O, 101.0),                  # revisado el 5-dic
        r(D2, date(2026, 12, 1), O, 999.0),                  # conflicto: otro valor vigente antes de nuestro inicio
        r(date(2026, 12, 1), date(2027, 1, 9), O, 120.0),    # fecha nueva
    ]
    p = M.merge(ex, fetched, initial=False)
    assert p["new"] == 1 and p["revised"] == 1 and p["conflict"] == 1
    assert p["closes"] == [(D1, date(2026, 11, 7), date(2026, 12, 4))]
    assert [(x["observation_date"], x["value"]) for x in p["inserts"]] == [(D1, 101.0), (date(2026, 12, 1), 120.0)]


def test_merge_value_change_closes_day_before():
    ex = {D1: (date(2026, 11, 7), 100.0)}
    p = M.merge(ex, [r(D1, date(2026, 12, 20), O, 102.0)], initial=False)
    assert p["closes"] == [(D1, date(2026, 11, 7), date(2026, 12, 19))] and p["revised"] == 1


def test_merge_same_value_is_noop():
    p = M.merge({D1: (date(2026, 11, 7), 100.0)}, [r(D1, date(2026, 12, 20), O, 100.0)], initial=False)
    assert p["inserts"] == [] and p["closes"] == [] and p["new"] == p["revised"] == 0


# ---- contra la base ----------------------------------------------------------------------------------------------------
CODE = "ZZTEST_MACRO"


@pytest.fixture
def db():
    s = SessionLocal()

    def clean():
        s.execute(text("DELETE FROM macro.observation WHERE indicator_id IN (SELECT id FROM macro.indicator WHERE code LIKE 'ZZTEST_%')"))
        s.execute(text("DELETE FROM macro.update_log WHERE indicator_code LIKE 'ZZTEST_%'"))
        s.execute(text("DELETE FROM macro.indicator WHERE code LIKE 'ZZTEST_%'"))
        s.commit()
    clean()
    try:
        yield s
    finally:
        s.rollback()
        clean()
        s.close()


class FakeClient:
    def __init__(self, obs, updated="2026-12-05 07:51:02-06"):
        self.obs, self.updated, self.calls, self.asked = obs, updated, 0, []

    def series(self, sid):
        self.calls += 1
        return {"units": "Percent", "units_short": "%", "frequency": "Monthly", "frequency_short": "M",
                "seasonal_adjustment_short": "SA", "observation_start": "2020-01-01", "observation_end": "2026-11-01",
                "last_updated": self.updated, "notes": "n"}

    def release_of(self, sid):
        self.calls += 1
        return None

    def observations(self, sid, **kw):
        self.calls += 1
        self.asked.append(kw)
        return self.obs


def _ind(db, mode):
    from app.ingest.macro_catalog import Entry
    ind = M.ensure_indicator(db, Entry(CODE, "labor", "fred", "ZZTEST", mode, "prueba"))
    db.commit()
    return ind


def _rows(db):
    return db.execute(text("SELECT observation_date, realtime_start, realtime_end, value FROM macro.observation o "
                           "JOIN macro.indicator i ON i.id = o.indicator_id WHERE i.code = :c ORDER BY 1, 2"), {"c": CODE}).all()


def test_full_initial_then_incremental_revision_no_duplicates(db):
    ind = _ind(db, "full")
    v = [{"date": "2026-10-01", "realtime_start": "2026-11-07", "realtime_end": "2026-12-04", "value": "100"},
         {"date": "2026-10-01", "realtime_start": "2026-12-05", "realtime_end": "9999-12-31", "value": "101"},
         {"date": "2026-11-01", "realtime_start": "2026-12-05", "realtime_end": "9999-12-31", "value": "110"}]
    lg = M.update_indicator(db, FakeClient(v), ind)
    assert (lg.status, lg.mode, lg.rows_new) == ("ok", "initial", 2)
    assert len(_rows(db)) == 3
    assert FakeClient(v).asked == []  # sanity
    # sin cambios en FRED: no se piden observaciones
    c = FakeClient(v)
    lg = M.update_indicator(db, c, db.get(MacroIndicator, ind.id))
    assert lg.status == "skipped" and c.asked == []
    # FRED actualizó: llega una revisión de nov-2026 y un mes nuevo; la ventana empieza en la última descarga buena
    v2 = [{"date": "2026-10-01", "realtime_start": "2027-01-01", "realtime_end": "9999-12-31", "value": "101"},
          {"date": "2026-11-01", "realtime_start": "2027-01-01", "realtime_end": "2027-01-08", "value": "110"},
          {"date": "2026-11-01", "realtime_start": "2027-01-09", "realtime_end": "9999-12-31", "value": "111"},
          {"date": "2026-12-01", "realtime_start": "2027-01-09", "realtime_end": "9999-12-31", "value": "120"}]
    c = FakeClient(v2, updated="2099-01-09 07:30:00-06")
    lg = M.update_indicator(db, c, db.get(MacroIndicator, ind.id))
    assert (lg.status, lg.rows_new, lg.rows_revised, lg.rows_closed) == ("ok", 1, 1, 1)
    assert c.asked[0]["realtime_end"] == "9999-12-31" and c.asked[0]["realtime_start"] != F.ALL_START
    rows = _rows(db)
    assert len(rows) == 5  # 3 + revisión + mes nuevo; nada duplicado ni pisado
    assert [x for x in rows if x[0] == date(2026, 11, 1)] == [
        (date(2026, 11, 1), date(2026, 12, 5), date(2027, 1, 8), 110.0), (date(2026, 11, 1), date(2027, 1, 9), O, 111.0)]
    # repetir la misma respuesta no cambia nada
    lg = M.update_indicator(db, FakeClient(v2, updated="2099-01-10 07:30:00-06"), db.get(MacroIndicator, ind.id))
    assert (lg.rows_new, lg.rows_revised) == (0, 0) and len(_rows(db)) == 5


def test_current_mode_tracks_revisions_from_now(db):
    ind = _ind(db, "current")
    today = date.today().isoformat()
    v = [{"date": "2026-10-01", "realtime_start": today, "realtime_end": today, "value": "1.0"}]
    M.update_indicator(db, FakeClient(v), ind)
    assert _rows(db)[0][2] == O  # el vigente queda abierto
    lg = M.update_indicator(db, FakeClient(v, updated="2099-01-01 00:00:00-06"), db.get(MacroIndicator, ind.id))
    assert (lg.rows_new, lg.rows_revised, lg.rows_conflict) == (0, 0, 0)


def test_error_is_logged_and_not_raised(db):
    ind = _ind(db, "full")

    class Boom(FakeClient):
        def series(self, sid):
            raise F.FredNotFound("series ZZTEST: no existe")
    lg = M.update_indicator(db, Boom([]), ind)
    assert lg.status == "error" and "no existe" in lg.message
    assert db.get(MacroIndicator, ind.id).last_error
    n = db.execute(text("SELECT count(*) FROM macro.update_log WHERE indicator_code = :c AND status = 'error'"), {"c": CODE}).scalar()
    assert n == 1
