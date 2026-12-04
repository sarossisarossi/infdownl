"""Fundamentales EODHD: parseo, archivos raw, carga idempotente, saltar lo hecho, reanudar y cuota.

Las pruebas con base usan la bolsa ficticia ZZTEST y solo tocan sus propias filas."""
import copy
import json
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from app.db import SessionLocal
from app.ingest import eodhd_fund as F

EX = "ZZTEST"
FIX = json.loads((Path(__file__).parent / "fixtures" / "eodhd_fund_aapl.json").read_text())
TOKEN = "SECRETO123"


def _fix():
    return copy.deepcopy(FIX)


# ------------------------------------------------------------------------------------------------ parseo

def test_num_and_day_are_null_safe():
    assert F.num("114477000000.00") == 114477000000.0
    assert F.num(5) == 5.0 and F.num("-1.5") == -1.5
    for v in (None, "", "None", "null", "NA", "-", "abc", "nan", "inf", True):
        assert F.num(v) is None, v
    assert F.day("2026-09-30") == date(2026, 9, 30)
    assert F.day("2026-09-30 00:00:00") == date(2026, 9, 30)
    for v in (None, "", "0000-00-00", "2026-Q3", "x"):
        assert F.day(v) is None, v


def test_parse_real_fixture():
    p = F.parse(_fix())
    assert p.n_periods == 12  # 3 estados × (2 anuales + 2 trimestrales)
    assert {(s["statement"], s["period_type"]) for s in p.statements} == {
        (st, pt) for st in ("balance_sheet", "income_statement", "cash_flow") for pt in ("yearly", "quarterly")}
    inc = [s for s in p.statements if s["statement"] == "income_statement" and s["period_type"] == "quarterly"]
    last = max(inc, key=lambda s: s["period_end"])
    assert last["period_end"] == date(2026, 9, 30) and last["total_revenue"] == 114477000000.0
    assert last["total_assets"] is None  # columna de otro estado
    assert "totalRevenue" not in last["data"] and "costOfRevenue" not in last["data"]  # promovidas, no repetidas
    assert last["currency"] == "USD" and last["filing_date"] == date(2026, 11, 3)
    bal = [s for s in p.statements if s["statement"] == "balance_sheet"]
    assert all(s["cash_and_equivalents"] is not None for s in bal)  # `cash`, con respaldo cashAndEquivalents
    assert p.general["sector"] == "Technology" and p.general["cik"] == "0000320193"
    assert p.general["description"] and p.general["employees"] == 167000
    assert p.general["ipo_date"] == date(1980, 12, 12) and p.general["is_delisted"] is False
    assert "Officers" in p.general["data"] and "Sector" not in p.general["data"]
    assert len(p.shares) == 4 and all(s["shares"] for s in p.shares)
    assert {e["kind"] for e in p.earnings} == {"history", "annual"} and len(p.earnings) == 5
    nxt = [e for e in p.earnings if e["kind"] == "history" and e["eps_actual"] is None]
    assert nxt and nxt[0]["eps_estimate"] is not None  # próximo reporte: solo estimado
    assert p.snapshot["highlights"]["MarketCapitalization"] > 0 and p.snapshot["earnings_trend"]


def test_parse_tolerates_garbage_and_currency_per_period():
    p = F.parse({"General": {"Code": "X", "FullTimeEmployees": 0}, "Financials": "NA", "Earnings": "NA",
                 "outstandingShares": "NA", "Highlights": "NA"})
    assert p.n_periods == 0 and p.shares == [] and p.earnings == [] and p.snapshot["highlights"] is None
    assert p.general["employees"] is None  # 0 = sin dato
    assert F.parse([]).general is None and F.parse(None).n_periods == 0
    d = _fix()
    q = d["Financials"]["Income_Statement"]["quarterly"]
    k = sorted(q)[0]
    q[k]["currency_symbol"] = "CLP"
    q[k]["totalRevenue"] = "None"
    q["basura"] = "NA"
    p = F.parse(d)
    row = [s for s in p.statements if s["statement"] == "income_statement" and s["period_end"] == F.day(k)
           and s["period_type"] == "quarterly"][0]
    assert row["currency"] == "CLP" and row["total_revenue"] is None
    assert p.n_periods == 12


def test_parse_tickers():
    assert F.parse_tickers("AAPL.US, SQM-B.SN\nBRK.B.US") == [("US", "AAPL"), ("SN", "SQM-B"), ("US", "BRK.B")]
    with pytest.raises(F.EodhdError):
        F.parse_tickers("AAPL")


# ------------------------------------------------------------------------------------------ archivos raw

def test_write_raw_is_atomic_and_readable(tmp_path):
    n = F.write_raw(EX, "A/B", b'{"x": 1}', tmp_path)
    assert n > 0 and F.read_raw(EX, "A/B", tmp_path) == {"x": 1}
    F.write_raw(EX, "A/B", b'{"x": 2}', tmp_path)
    assert F.read_raw(EX, "A/B", tmp_path) == {"x": 2}
    files = [p.name for p in (tmp_path / EX).iterdir()]
    assert files == ["A%2FB.json.gz"]  # sin temporales y sin subcarpetas por la barra


# ------------------------------------------------------------------------------------------- con base

def _cleanup(db):
    for t in ("fund_statement", "fund_shares", "fund_earnings", "fund_snapshot", "fund_general", "fund_download"):
        db.execute(text(f"DELETE FROM eodhd.{t} WHERE exchange_code = :ex"), {"ex": EX})
    db.commit()


@pytest.fixture
def db():
    s = SessionLocal()
    _cleanup(s)
    yield s
    s.rollback()
    _cleanup(s)
    s.close()


def _count(db, table, active=True):
    return db.execute(text(f"SELECT count(*) FROM eodhd.{table} WHERE exchange_code = :ex"
                           + (" AND removed_at IS NULL" if active else "")), {"ex": EX}).scalar()


def test_load_is_idempotent_and_marks_removed_without_deleting(db):
    t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
    F.load_parsed(db, EX, "AAPL", F.parse(_fix()), fetched_at=t0, now=t0)
    db.commit()
    assert (_count(db, "fund_statement"), _count(db, "fund_shares"), _count(db, "fund_earnings")) == (12, 4, 5)
    assert db.execute(text("SELECT sector FROM eodhd.fund_general WHERE exchange_code = :ex"), {"ex": EX}).scalar() \
        == "Technology"

    t1 = t0 + timedelta(days=1)
    F.load_parsed(db, EX, "AAPL", F.parse(_fix()), fetched_at=t1, now=t1)  # misma ficha: nada cambia
    db.commit()
    assert _count(db, "fund_statement", active=False) == 12 and _count(db, "fund_statement") == 12

    d = _fix()  # EODHD deja de entregar un trimestre: se marca, no se borra
    q = d["Financials"]["Balance_Sheet"]["quarterly"]
    gone = sorted(q)[0]
    del q[gone]
    t2 = t0 + timedelta(days=2)
    out = F.load_parsed(db, EX, "AAPL", F.parse(d), fetched_at=t2, now=t2)
    db.commit()
    assert out["removed"] == 1 and _count(db, "fund_statement", active=False) == 12
    r = db.execute(text("SELECT removed_at, first_seen_at FROM eodhd.fund_statement WHERE exchange_code = :ex "
                        "AND statement = 'balance_sheet' AND period_type = 'quarterly' AND period_end = :pe"),
                   {"ex": EX, "pe": F.day(gone)}).one()
    assert r[0] == t2 and r[1] == t0

    t3 = t0 + timedelta(days=3)  # vuelve a aparecer: se limpia removed_at y se conserva first_seen_at
    F.load_parsed(db, EX, "AAPL", F.parse(_fix()), fetched_at=t3, now=t3)
    db.commit()
    assert _count(db, "fund_statement") == 12
    assert db.execute(text("SELECT min(first_seen_at) FROM eodhd.fund_statement WHERE exchange_code = :ex"),
                      {"ex": EX}).scalar() == t0


def test_pending_skips_done_and_limits_retries(db):
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    ok = F.FetchResult("done", 200, content=b"{}", calls=10)
    F.record(db, EX, "DONE", ok, now)
    for _ in range(F.MAX_NO_DATA):
        F.record(db, EX, "NODATA3", F.FetchResult("no_data", 404, error="x", calls=10), now - timedelta(days=5))
    F.record(db, EX, "NODATA1", F.FetchResult("no_data", 404, error="x", calls=10), now - timedelta(days=5))
    F.record(db, EX, "ERRSOON", F.FetchResult("error", 500, error="x"), now)  # reintento en 1 h
    F.record(db, EX, "ERROLD", F.FetchResult("error", 500, error="x"), now - timedelta(days=1))
    db.commit()
    items = [(EX, c) for c in ("NEW", "DONE", "NODATA3", "NODATA1", "ERRSOON", "ERROLD")]
    assert F.pending(db, items, now=now) == [(EX, "NEW"), (EX, "NODATA1"), (EX, "ERROLD")]
    assert F.pending(db, items, force=True, now=now) == items
    r = db.execute(text("SELECT status, attempts, calls FROM eodhd.fund_download WHERE exchange_code = :ex "
                        "AND code = 'NODATA3'"), {"ex": EX}).one()
    assert tuple(r) == ("no_data", 3, 30)


def test_failed_refresh_keeps_done_and_its_data(db):
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    F.record(db, EX, "A", F.FetchResult("done", 200, content=b"{}", calls=10), now, gz_bytes=5,
             parsed=F.parse(_fix()))
    F.record(db, EX, "A", F.FetchResult("error", 503, error="HTTP 503"), now + timedelta(days=30))
    db.commit()
    r = db.execute(text("SELECT status, ok_at, error, n_periods, last_period FROM eodhd.fund_download "
                        "WHERE exchange_code = :ex AND code = 'A'"), {"ex": EX}).one()
    assert r[0] == "done" and r[1] == now and r[2] == "HTTP 503" and r[3] == 12
    assert r[4] == date(2026, 9, 30)


# ------------------------------------------------------------------------------------ descarga simulada

class Resp:
    def __init__(self, status, body: bytes | str):
        self.status_code = status
        self.content = body.encode() if isinstance(body, str) else body
        self.text = self.content.decode()


class FakeSession:
    """Responde según el ticker de la URL. `on_call(n)` se llama antes de cada respuesta."""

    def __init__(self, answers: dict, calls: dict, on_call=None):
        self.answers, self.calls, self.on_call = answers, calls, on_call

    def get(self, url, params=None, timeout=None):
        assert params["api_token"] == TOKEN and params["filter"] == F.FILTER
        code = url.rsplit("/", 1)[1].rsplit(".", 1)[0]
        self.calls[code] = self.calls.get(code, 0) + 1
        if self.on_call:
            self.on_call(sum(self.calls.values()))
        ans = self.answers[code]
        return ans.pop(0) if isinstance(ans, list) else ans


class FakeGuard(F.QuotaGuard):
    def __init__(self, stop, log):
        super().__init__(reserve=0, log=log, stop=stop, quota_fn=lambda: {
            "remaining": 1_000_000, "next_reset": "2026-12-03T00:00:00+00:00"})


def test_run_fetch_resumes_without_repeating_and_loads(db, tmp_path, monkeypatch):
    monkeypatch.setattr(F, "_token", lambda: TOKEN)
    body = json.dumps(_fix())
    answers = {"A": Resp(200, body), "B": Resp(404, "Symbol not found"), "C": Resp(200, body)}
    calls, logs = {}, []
    stop = threading.Event()
    items = [(EX, "A"), (EX, "B"), (EX, "C")]

    # primera corrida: se "corta" (Ctrl+C) durante la 2.ª ficha; esa termina y no se pide la 3.ª
    st = F.run_fetch(SessionLocal, F.pending(db, items), log=logs.append, stop=stop, workers=1, rpm=1000,
                     session_factory=lambda: FakeSession(answers, calls, lambda n: n == 2 and stop.set()),
                     guard=FakeGuard(stop, logs.append), raw_base=tmp_path, sleep=lambda s: None)
    assert (st.done, st.no_data, st.loaded) == (1, 1, 1) and calls == {"A": 1, "B": 1}
    db.expire_all()
    assert F.pending(db, items) == [(EX, "C")]  # B (404) reintenta mañana, no ahora

    stop2 = threading.Event()  # segunda corrida: sigue donde quedó
    st = F.run_fetch(SessionLocal, F.pending(db, items), log=logs.append, stop=stop2, workers=2, rpm=1000,
                     session_factory=lambda: FakeSession(answers, calls), guard=FakeGuard(stop2, logs.append),
                     raw_base=tmp_path, sleep=lambda s: None)
    assert st.done == 1 and calls == {"A": 1, "B": 1, "C": 1}
    db.expire_all()
    assert F.pending(db, items) == []
    assert sorted(p.name for p in (tmp_path / EX).iterdir()) == ["A.json.gz", "C.json.gz"]
    rows = db.execute(text("SELECT code, status, calls, loaded_at IS NOT NULL, n_periods FROM eodhd.fund_download "
                           "WHERE exchange_code = :ex ORDER BY code"), {"ex": EX}).all()
    assert [tuple(r) for r in rows] == [("A", "done", 10, True, 12), ("B", "no_data", 10, False, None),
                                        ("C", "done", 10, True, 12)]
    assert _count(db, "fund_statement") == 24
    assert not any(TOKEN in m for m in logs)


def test_fetch_one_statuses_and_token_never_leaks():
    t = [0.0]  # reloj simulado: el 429 llena la ventana del limitador sin esperar un minuto real
    lim = F.RateLimiter(1000, 60.0, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    calls = {}
    s = FakeSession({"T401": Resp(401, f"bad api_token={TOKEN}"), "T402": Resp(402, "limit"),
                     "T5": [Resp(500, "x"), Resp(429, "x"), Resp(200, '{"General": {"Code": "T5"}}')],
                     "TE": Resp(200, "{}"), "TX": [Resp(503, "x")] * 5}, calls)
    r = F.fetch_one(s, TOKEN, EX, "T401", lim, sleep=lambda x: None)
    assert r.status == "fatal" and TOKEN not in r.error and "***" in r.error
    assert F.fetch_one(s, TOKEN, EX, "T402", lim, sleep=lambda x: None).status == "quota"
    r = F.fetch_one(s, TOKEN, EX, "T5", lim, sleep=lambda x: None)
    assert r.status == "done" and r.calls == 10 and calls["T5"] == 3
    assert F.fetch_one(s, TOKEN, EX, "TE", lim, sleep=lambda x: None).status == "no_data"
    r = F.fetch_one(s, TOKEN, EX, "TX", lim, sleep=lambda x: None)
    assert r.status == "error" and calls["TX"] == 5 and r.calls == 0


# ----------------------------------------------------------------------------------------------- cuota

class Clock:
    def __init__(self, t):
        self.t = t

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += timedelta(seconds=s)


def test_quota_guard_waits_for_reset_then_continues():
    clock = Clock(datetime(2026, 12, 2, 23, 0, tzinfo=timezone.utc))
    answers = [{"remaining": 15, "next_reset": "2026-12-03T00:00:00+00:00"},
               {"remaining": 100_000, "next_reset": "2026-12-04T00:00:00+00:00"}]
    logs = []
    g = F.QuotaGuard(reserve=10, log=logs.append, stop=threading.Event(), quota_fn=lambda: answers.pop(0),
                     now=clock.now, sleep=clock.sleep)
    assert g.take(10) is True  # 15 - 10 = 5 < reserva: espera la renovación + 5 min
    assert clock.t >= datetime(2026, 12, 3, 0, 5, tzinfo=timezone.utc)
    assert any("esperando la renovación" in m for m in logs) and g.spent == 10


def test_quota_guard_respects_window_and_total_cap():
    clock = Clock(datetime(2026, 12, 2, 23, 0, tzinfo=timezone.utc))
    stop = threading.Event()
    g = F.QuotaGuard(reserve=10, log=lambda m: None, stop=stop, until=datetime(2026, 12, 3, tzinfo=timezone.utc),
                     quota_fn=lambda: {"remaining": 15, "next_reset": "2026-12-03T00:00:00+00:00"},
                     now=clock.now, sleep=clock.sleep)
    assert g.take(10) is False and stop.is_set()  # la ventana termina antes de la renovación
    stop = threading.Event()
    g = F.QuotaGuard(reserve=0, log=lambda m: None, stop=stop, max_calls=20,
                     quota_fn=lambda: {"remaining": 10_000, "next_reset": "2026-12-03T00:00:00+00:00"})
    assert g.take(10) and g.take(10) and g.take(10) is False and stop.is_set()


def test_universe_exchange_filters_type_and_status(db):
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    rows = [("VIG", "Common Stock", False), ("DES", "Common Stock", True), ("FON", "ETF", False),
            ("PRE", "Preferred Stock", False)]
    try:
        for code, typ, dl in rows:
            db.execute(text("INSERT INTO eodhd.symbol (exchange_code, code, name, type, delisted, first_seen_at, "
                            "last_seen_at) VALUES (:ex, :c, :c, :t, :d, :now, :now)"),
                       {"ex": EX, "c": code, "t": typ, "d": dl, "now": now})
        db.commit()
        assert F.universe_exchange(db, EX, "active") == [(EX, "VIG")]
        assert F.universe_exchange(db, EX, "delisted") == [(EX, "DES")]
        assert F.universe_exchange(db, EX, "all") == [(EX, "VIG"), (EX, "DES")]  # vigentes primero
        assert F.universe_exchange(db, EX, "active", include_preferred=True) == [(EX, "PRE"), (EX, "VIG")]
        with pytest.raises(F.EodhdError):
            F.universe_exchange(db, EX, "otro")
    finally:
        db.rollback()
        db.execute(text("DELETE FROM eodhd.symbol WHERE exchange_code = :ex"), {"ex": EX})
        db.commit()


def test_earnings_calendar_one_row_per_company_latest_report():
    """Calendario: 1 llamada por cada 7 días; una fila por empresa (el último reporte del rango); sin bolsa se ignora."""
    from datetime import date as _d

    pages = [
        {"earnings": [{"code": "AAPL.US", "report_date": "2026-10-30", "date": "2026-09-30", "before_after_market": "AfterMarket"},
                      {"code": "SINBOLSA", "report_date": "2026-10-30"},
                      {"code": "COLBUN.SN", "report_date": "2026-10-28", "date": "2026-09-30", "before_after_market": None}]},
        {"earnings": [{"code": "AAPL.US", "report_date": "2026-11-05", "date": "2026-09-30", "before_after_market": "BeforeMarket"}]},
    ]
    calls = []

    class R:
        status_code = 200

        def __init__(self, d):
            self.d = d

        def json(self):
            return self.d

    class S:
        def get(self, url, params=None, timeout=None):
            calls.append((params["from"], params["to"]))
            return R(pages[len(calls) - 1])

    out = F.earnings_calendar(_d(2026, 10, 27), _d(2026, 11, 9), session=S())
    assert calls == [("2026-10-27", "2026-11-02"), ("2026-11-03", "2026-11-09")]
    assert F.calendar_calls(_d(2026, 10, 27), _d(2026, 11, 9)) == 2
    by = {(r["exchange_code"], r["code"]): r for r in out}
    assert set(by) == {("US", "AAPL"), ("SN", "COLBUN")}
    assert by[("US", "AAPL")]["report_date"] == _d(2026, 11, 5)
    assert by[("US", "AAPL")]["before_after_market"] == "BeforeMarket"  # la del último reporte


def test_quarter_gaps(db):
    """Hueco en medio, fecha que trae el flujo y no el balance, y semestrales sin marcar."""
    from datetime import date as _d

    def put(code, st, days):
        for p in days:
            db.execute(text("INSERT INTO eodhd.fund_statement (exchange_code, code, statement, period_type, period_end, "
                            "data, source, first_seen_at, last_seen_at, loaded_at) VALUES (:ex, :c, :st, 'quarterly', :p, '{}', "
                            "'test', now(), now(), now())"), {"ex": EX, "c": code, "st": st, "p": p})
    q = [_d(2025, 3, 31), _d(2025, 6, 30), _d(2025, 9, 30), _d(2025, 12, 31), _d(2026, 3, 31), _d(2026, 6, 30)]
    put("GAP", "income_statement", [d for d in q if d != _d(2025, 9, 30)])
    put("GAP", "balance_sheet", q[:-1])
    put("GAP", "cash_flow", q)
    put("SEMI", "income_statement", [_d(2025, 6, 30), _d(2025, 12, 31), _d(2026, 6, 30)])
    put("OK", "income_statement", q)
    db.commit()
    g = F.quarter_gaps(db, [(EX, "GAP"), (EX, "SEMI"), (EX, "OK")], today=_d(2026, 12, 3))
    assert g == {(EX, "GAP"): {"income_statement": [_d(2025, 9, 30)], "balance_sheet": [_d(2026, 6, 30)]}}
    assert F._quarter_after(_d(2025, 11, 30)) == _d(2026, 2, 28)
