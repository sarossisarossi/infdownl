from datetime import datetime, timedelta, timezone

import pytest

from app.db import SessionLocal
from app.ingest import eodhd as ing
from app.models import EodhdExchange, EodhdFetchLog, EodhdSymbol

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
EX = "ZZTEST"  # bolsa ficticia: las pruebas solo tocan sus propias filas


class FakeDb:
    def __init__(self):
        self.added = []

    def add(self, o):
        self.added.append(o)


def _ex(code, name="X"):
    return {"Code": code, "Name": name, "OperatingMIC": "M", "Country": "C", "Currency": "USD",
            "CountryISO2": "CC", "CountryISO3": "CCC"}


def test_sync_marks_removed_reappeared_and_updated_without_deleting():
    db = FakeDb()
    existing = {}
    n = ing._sync(db, EodhdExchange, existing, {"US": _ex("US"), "LSE": _ex("LSE")}, ing.EXCHANGE_FIELDS,
                  lambda k: EodhdExchange(code=k), T0)
    assert n["n_new"] == 2 and all(o.first_seen_at == T0 and o.last_seen_at == T0 for o in db.added)
    existing = {o.code: o for o in db.added}

    t1 = T0 + timedelta(days=1)
    n = ing._sync(db, EodhdExchange, existing, {"US": _ex("US", "USA Stocks")}, ing.EXCHANGE_FIELDS,
                  lambda k: EodhdExchange(code=k), t1)
    assert (n["n_updated"], n["n_removed"], n["n_new"]) == (1, 1, 0)
    assert existing["LSE"].removed_at == t1 and existing["LSE"].last_seen_at == T0  # se conserva la fila
    assert existing["US"].name == "USA Stocks" and existing["US"].first_seen_at == T0

    t2 = T0 + timedelta(days=2)
    n = ing._sync(db, EodhdExchange, existing, {"US": _ex("US", "USA Stocks"), "LSE": _ex("LSE")},
                  ing.EXCHANGE_FIELDS, lambda k: EodhdExchange(code=k), t2)
    assert (n["n_reappeared"], n["n_removed"], n["n_updated"]) == (1, 0, 0)
    assert existing["LSE"].removed_at is None and existing["LSE"].last_seen_at == t2


def test_empty_response_changes_nothing():
    with pytest.raises(ing.EodhdError):
        ing.sync_exchanges(FakeDb(), [])
    with pytest.raises(ing.EodhdError):
        ing.sync_symbols(FakeDb(), EX, [{"Code": ""}], [{"Code": "OLD"}])  # sin vigentes: no se toca nada


def test_error_messages_never_contain_token(monkeypatch):
    class R:
        status_code = 401
        text = "invalid api_token=SECRETO123"

    monkeypatch.setattr(ing, "_token", lambda: "SECRETO123")
    monkeypatch.setattr(ing.requests, "get", lambda *a, **k: R())
    with pytest.raises(ing.EodhdError) as e:
        ing.fetch_json("exchanges-list/")
    assert "SECRETO123" not in str(e.value) and "***" in str(e.value)


def _cleanup(db):
    db.query(EodhdSymbol).filter(EodhdSymbol.exchange_code == EX).delete(synchronize_session=False)
    db.query(EodhdFetchLog).filter(EodhdFetchLog.exchange_code == EX).delete(synchronize_session=False)
    db.commit()


def test_sync_symbols_db_roundtrip():
    db = SessionLocal()
    try:
        _cleanup(db)
        sym = lambda c, n="N": {"Code": c, "Name": n, "Country": "X", "Exchange": EX, "Currency": "USD",
                                "Type": "Common Stock", "Isin": None}
        r = ing.sync_symbols(db, EX, [sym("AAA"), sym("BBB"), sym("AAA", "dup")], [sym("OLD"), sym("AAA")], now=T0)
        assert (r["n_total"], r["n_new"], r["n_delisted"]) == (3, 3, 1)
        flags = {s.code: s.delisted for s in db.query(EodhdSymbol).filter(EodhdSymbol.exchange_code == EX)}
        assert flags == {"AAA": False, "BBB": False, "OLD": True}  # en ambas listas = vigente
        r = ing.sync_symbols(db, EX, [sym("AAA"), sym("BBB")], [sym("OLD")], now=T0 + timedelta(hours=1))
        assert (r["n_new"], r["n_updated"], r["n_removed"]) == (0, 0, 0)
        r = ing.sync_symbols(db, EX, [sym("AAA")], [sym("OLD"), sym("BBB")], now=T0 + timedelta(days=1))
        assert (r["n_removed"], r["n_updated"]) == (0, 1)  # BBB pasó a deslistado: cambio, no eliminación
        r = ing.sync_symbols(db, EX, [sym("AAA")], [], now=T0 + timedelta(days=2))
        assert r["n_removed"] == 2
        rows = {s.code: s for s in db.query(EodhdSymbol).filter(EodhdSymbol.exchange_code == EX)}
        assert set(rows) == {"AAA", "BBB", "OLD"} and rows["BBB"].removed_at is not None and rows["BBB"].delisted
        assert rows["AAA"].name == "N"
        assert db.query(EodhdFetchLog).filter(EodhdFetchLog.exchange_code == EX).count() == 4
    finally:
        _cleanup(db)
        db.close()


# ── precios diarios ──
from app.ingest import eodhd_eod as eod  # noqa: E402
from app.models import EodhdEodDownload, EodhdEodPrice  # noqa: E402


def _cleanup_eod(db):
    db.query(EodhdEodPrice).filter(EodhdEodPrice.exchange_code == EX).delete(synchronize_session=False)
    db.query(EodhdEodDownload).filter(EodhdEodDownload.exchange_code == EX).delete(synchronize_session=False)
    db.commit()


def test_download_many_upserts_records_errors_and_hides_token(monkeypatch):
    calls = []

    def fake_fetch(session, token, ex, code, retries=3):
        calls.append(code)
        if code == "BAD":
            raise ing.EodhdError("HTTP 404: not found")
        close = 10.0 if len(calls) < 3 else 11.0
        return [{"date": "2024-01-02", "open": 1, "high": 2, "low": 0.5, "close": close, "adjusted_close": 9.5,
                 "volume": 100}, {"date": "2024-01-03", "close": "12", "volume": None}]

    monkeypatch.setattr(eod, "_token", lambda: "SECRETO123")
    monkeypatch.setattr(eod, "fetch_eod", fake_fetch)
    logs = []
    db = SessionLocal()
    try:
        _cleanup_eod(db)
        r = eod.download_many(SessionLocal, EX, ["AAA", "BAD", "AAA"], log=logs.append)
        assert (r["total"], r["ok"], r["errores"], r["filas"]) == (2, 1, 1, 2)  # AAA repetido se baja una vez
        r = eod.download_many(SessionLocal, EX, ["AAA"], log=logs.append)  # 2ª descarga: actualiza, no duplica
        prices = db.query(EodhdEodPrice).filter_by(exchange_code=EX, code="AAA").order_by(EodhdEodPrice.date).all()
        assert [(p.date.isoformat(), p.close) for p in prices] == [("2024-01-02", 11.0), ("2024-01-03", 12.0)]
        st = {s.code: s for s in db.query(EodhdEodDownload).filter_by(exchange_code=EX)}
        assert st["AAA"].ok_at and st["AAA"].n_rows == 2 and st["AAA"].error is None
        assert st["BAD"].ok_at is None and "404" in st["BAD"].error
        assert not any("SECRETO123" in m for m in logs)
    finally:
        _cleanup_eod(db)
        db.close()


def test_fetch_eod_fatal_on_auth_and_hides_token():
    class R:
        status_code = 402
        text = "quota exceeded for api_token=SECRETO123"

    class S:
        def get(self, *a, **k):
            return R()

    with pytest.raises(eod.FatalEodhdError) as e:
        eod.fetch_eod(S(), "SECRETO123", "US", "MCD")
    assert "SECRETO123" not in str(e.value)


def test_rate_limiter_never_exceeds_window():
    t = [0.0]
    calls = []

    def sleep(s):
        t[0] += s

    lim = ing.RateLimiter(5, 60.0, clock=lambda: t[0], sleep=sleep)
    for _ in range(12):
        lim.acquire()
        calls.append(t[0])
    # en cualquier ventana de 60 s hay como máximo 5 llamadas
    assert all(sum(1 for c in calls if s <= c < s + 60) <= 5 for s in calls)
    assert calls[5] >= 60 and calls[10] >= 120
    lim.penalize()
    before = t[0]
    lim.acquire()
    assert t[0] >= before + 60  # tras un 429 se espera la ventana completa


def test_download_many_parallel_counts_and_cancel(monkeypatch):
    monkeypatch.setattr(eod, "_token", lambda: "X")
    monkeypatch.setattr(eod, "fetch_eod", lambda *a, **k: [{"date": "2024-01-02", "close": 1}])
    db = SessionLocal()
    try:
        _cleanup_eod(db)
        prog = []
        r = eod.download_many(SessionLocal, EX, [f"T{i}" for i in range(25)], log=lambda m: None,
                              progress=lambda d, n: prog.append((d, n)), workers=4)
        assert (r["ok"], r["errores"], r["filas"]) == (25, 0, 25) and prog[-1] == (25, 25)
        assert db.query(EodhdEodDownload).filter_by(exchange_code=EX).count() == 25
        logs = []
        r = eod.download_many(SessionLocal, EX, [f"C{i}" for i in range(25)], log=logs.append,
                              cancelled=lambda: True, workers=4)
        assert r["ok"] == 0 and any("cancelado" in m for m in logs)
    finally:
        _cleanup_eod(db)
        db.close()


from app.models import EodhdDivDownload, EodhdDividend  # noqa: E402


def _cleanup_div(db):
    db.query(EodhdDividend).filter(EodhdDividend.exchange_code == EX).delete(synchronize_session=False)
    db.query(EodhdDivDownload).filter(EodhdDivDownload.exchange_code == EX).delete(synchronize_session=False)
    db.commit()


def test_download_div_marks_removed_reappears_and_keeps_same_day(monkeypatch):
    resp = {"n": 0}

    def fake_div(session, token, ex, code, retries=3):
        resp["n"] += 1
        if code == "NONE":
            return []
        a = {"date": "2024-05-10", "declarationDate": "2024-04-30", "recordDate": None, "paymentDate": "2024-05-14",
             "period": "Quarterly", "value": 0.27, "unadjustedValue": 0.27, "currency": "USD"}
        b = {"date": "2024-05-10", "value": 1.0, "unadjustedValue": 1.0, "currency": "USD"}  # especial, mismo día
        c = {"date": "2023-01-02", "value": "0.5", "unadjustedValue": 2, "currency": "USD"}
        return {1: [a, b, c], 2: [a], 3: [a, b, c]}[resp["n"]]

    monkeypatch.setattr(eod, "_token", lambda: "X")
    monkeypatch.setattr(eod, "fetch_div", fake_div)
    monkeypatch.setattr(eod, "fetch_eod", lambda *a, **k: pytest.fail("no debe pedir precios"))
    db = SessionLocal()
    q = lambda: {(d.date.isoformat(), d.seq): d for d in db.query(EodhdDividend).filter_by(exchange_code=EX, code="AAA")}  # noqa: E731
    try:
        _cleanup_div(db)
        r = eod.download_many(SessionLocal, EX, ["AAA"], log=lambda m: None, kind="div")
        assert (r["ok"], r["filas"]) == (1, 3)
        rows = q()
        assert set(rows) == {("2024-05-10", 0), ("2024-05-10", 1), ("2023-01-02", 0)}
        a = rows[("2024-05-10", 0)]
        assert (a.value, a.period, a.payment_date.isoformat(), a.record_date) == (0.27, "Quarterly", "2024-05-14", None)
        assert rows[("2023-01-02", 0)].unadjusted_value == 2.0
        first_seen = a.first_seen_at
        logs = []
        eod.download_many(SessionLocal, EX, ["AAA"], log=logs.append, kind="div")  # 2ª: solo viene `a`
        db.expire_all()
        rows = q()
        assert len(rows) == 3  # no se borra nada
        assert rows[("2024-05-10", 0)].removed_at is None and rows[("2024-05-10", 0)].first_seen_at == first_seen
        assert rows[("2024-05-10", 1)].removed_at and rows[("2023-01-02", 0)].removed_at
        assert any("2 ya no vienen" in m for m in logs)
        eod.download_many(SessionLocal, EX, ["AAA"], log=lambda m: None, kind="div")  # 3ª: reaparecen
        db.expire_all()
        assert all(d.removed_at is None for d in q().values())
        eod.download_many(SessionLocal, EX, ["NONE"], log=lambda m: None, kind="div")  # sin dividendos: ok, 0
        st = {s.code: s for s in db.query(EodhdDivDownload).filter_by(exchange_code=EX)}
        assert st["AAA"].n_rows == 3 and st["NONE"].ok_at and st["NONE"].n_rows == 0 and st["NONE"].error is None
        assert db.query(EodhdEodDownload).filter_by(exchange_code=EX).count() == 0  # no toca el estado de precios
    finally:
        _cleanup_div(db)
        db.close()


def test_empty_div_response_marks_nothing():
    db = SessionLocal()
    try:
        _cleanup_div(db)
        from datetime import datetime, timedelta, timezone
        t0 = datetime.now(timezone.utc)
        eod.save_div(db, EX, "AAA", [{"date": "2024-01-02", "value": 1}], t0)
        r = eod.save_div(db, EX, "AAA", [], t0 + timedelta(minutes=1))
        db.commit()
        assert r["n_rows"] == 0 and r["n_removed"] == 0
        assert db.query(EodhdDividend).filter_by(exchange_code=EX, code="AAA").one().removed_at is None
    finally:
        _cleanup_div(db)
        db.close()


def test_placeholder_rule_exact_value_and_clean_view():
    from datetime import datetime, timezone
    from sqlalchemy import text
    assert eod.is_placeholder(99999.99999) and not eod.is_placeholder(99999.0)
    assert not eod.is_placeholder(76000000.0) and not eod.is_placeholder(None)  # montos grandes reales no
    db = SessionLocal()
    try:
        _cleanup_div(db)
        eod.save_div(db, EX, "AAA", [{"date": "2019-03-14", "value": 99999.99999, "unadjustedValue": 420.016},
                                     {"date": "2015-05-04", "value": 76, "unadjustedValue": 76000000}],
                     datetime.now(timezone.utc))
        db.commit()
        raw = db.execute(text("SELECT value FROM eodhd.dividend WHERE exchange_code=:e AND date='2019-03-14'"),
                         {"e": EX}).scalar()
        assert raw == 99999.99999  # se guarda tal cual
        rows = dict(((str(d), (v, u, vi, ui)) for d, v, u, vi, ui in db.execute(text(
            "SELECT date, value, unadjusted_value, value_invalid, unadjusted_invalid FROM eodhd.dividend_clean "
            "WHERE exchange_code=:e"), {"e": EX})))
        assert rows["2019-03-14"] == (None, 420.016, True, False)
        assert rows["2015-05-04"] == (76.0, 76000000.0, False, False)
    finally:
        _cleanup_div(db)
        db.close()


from datetime import date as _d  # noqa: E402

from app.ingest import eodhd_bulk as bulk  # noqa: E402
from app.models import EodhdBulkDownload, EodhdSplit  # noqa: E402


def test_trading_days_use_exchange_calendars():
    days, cal = bulk.trading_days("US", _d(2026, 11, 20), _d(2026, 11, 30))
    assert "XNYS" in cal and _d(2026, 11, 26) not in days  # Thanksgiving
    assert days == [_d(2026, 11, 20), _d(2026, 11, 23), _d(2026, 11, 24), _d(2026, 11, 25), _d(2026, 11, 27),
                    _d(2026, 11, 30)]
    sn, _ = bulk.trading_days("SN", _d(2025, 4, 28), _d(2025, 5, 5))
    assert _d(2025, 5, 1) not in sn and _d(2025, 5, 2) in sn
    other, cal = bulk.trading_days("ZZTEST", _d(2026, 11, 26), _d(2026, 11, 30))
    assert other == [_d(2026, 11, 26), _d(2026, 11, 27), _d(2026, 11, 30)] and "lunes a viernes" in cal
    nocal, _ = bulk.trading_days("US", _d(2026, 11, 26), _d(2026, 11, 26), use_calendar=False)
    assert nocal == [_d(2026, 11, 26)]
    assert bulk.parse_split("1.000000/50.000000") == (1.0, 50.0) and bulk.parse_split("x") == (None, None)


def _cleanup_bulk(db):
    _cleanup_eod(db)
    _cleanup_div(db)
    db.query(EodhdSplit).filter(EodhdSplit.exchange_code == EX).delete(synchronize_session=False)
    db.query(EodhdBulkDownload).filter(EodhdBulkDownload.exchange_code == EX).delete(synchronize_session=False)
    db.commit()


def test_download_bulk_appends_to_ticker_tables_and_keeps_adjusted_value(monkeypatch):
    from datetime import datetime, timezone

    data = {
        "eod": [{"code": "AAA", "exchange_short_name": EX, "date": "2026-11-27", "open": 1, "high": 2, "low": 0.5,
                 "close": 1.5, "adjusted_close": 1.4, "volume": 10},
                {"code": "BBB", "exchange_short_name": EX, "date": "2026-11-27", "close": 3}],
        "dividends": [{"code": "AAA", "exchange": EX, "date": "2024-05-10", "dividend": "0.30", "currency": "USD",
                       "declarationDate": None, "recordDate": "2024-05-10", "paymentDate": "2024-05-14",
                       "period": "Quarterly", "unadjustedValue": "0.3000000000"},
                      {"code": "CCC", "exchange": EX, "date": "2024-05-10", "dividend": "1.5", "currency": "USD",
                       "unadjustedValue": "1.5"}],
        "splits": [{"code": "AAA", "exchange": EX, "date": "2026-11-27", "split": "2.000000/1.000000"}],
    }
    monkeypatch.setattr(bulk, "_token", lambda: "X")
    monkeypatch.setattr(bulk, "fetch_bulk", lambda s, t, ex, day, kind, retries=3: data[kind])
    db = SessionLocal()
    try:
        _cleanup_bulk(db)
        # AAA ya tenía el dividendo bajado por ticker (valor ajustado 0.15, sin fechas) y un precio de ese día
        eod.save_div(db, EX, "AAA", [{"date": "2024-05-10", "value": 0.15, "unadjustedValue": 0.3}],
                     datetime.now(timezone.utc))
        eod.save_eod(db, EX, "AAA", [{"date": "2026-11-27", "close": 9}], datetime.now(timezone.utc))
        db.commit()
        p = bulk.plan(db, EX, _d(2026, 11, 27), _d(2026, 11, 27), ["splits", "eod", "dividends"], True)
        assert p["todo"] == [(_d(2026, 11, 27), "eod"), (_d(2026, 11, 27), "dividends"), (_d(2026, 11, 27), "splits")]
        assert p["n_calls"] == 300
        logs = []
        r = bulk.download_bulk(SessionLocal, EX, p["todo"], log=logs.append)
        assert (r["ok"], r["errores"], r["filas"], r["nuevas"]) == (3, 0, 5, 3)  # nuevas: BBB, CCC y el split; AAA ya estaba
        db.expire_all()
        prices = {p.code: p.close for p in db.query(EodhdEodPrice).filter_by(exchange_code=EX)}
        assert prices == {"AAA": 1.5, "BBB": 3.0}  # el bulk actualiza el precio
        divs = {d.code: d for d in db.query(EodhdDividend).filter_by(exchange_code=EX)}
        a = divs["AAA"]
        assert a.value == 0.15  # se conserva el ajustado de la descarga por ticker
        assert (a.payment_date, a.period, a.declaration_date) == (_d(2024, 5, 14), "Quarterly", None)
        assert divs["CCC"].value == 1.5
        sp = db.query(EodhdSplit).filter_by(exchange_code=EX).one()
        assert (sp.code, sp.ratio_new, sp.ratio_old) == ("AAA", 2.0, 1.0)
        # segunda vez: todo saltado
        p2 = bulk.plan(db, EX, _d(2026, 11, 27), _d(2026, 11, 27), ["eod", "dividends", "splits"], True)
        assert p2["n_requests"] == 0 and p2["n_skipped"] == 3
    finally:
        _cleanup_bulk(db)
        db.close()


def test_bulk_placeholder_value_is_replaced_by_bulk():
    from datetime import datetime, timezone
    db = SessionLocal()
    try:
        _cleanup_bulk(db)
        now = datetime.now(timezone.utc)
        eod.save_div(db, EX, "AAA", [{"date": "2019-03-14", "value": 99999.99999, "unadjustedValue": 420.0}], now)
        bulk.save_bulk_dividends(db, EX, [{"code": "AAA", "date": "2019-03-14", "dividend": "0.1007",
                                           "unadjustedValue": "0.1007"}], now)
        db.commit()
        d = db.query(EodhdDividend).filter_by(exchange_code=EX, code="AAA").one()
        assert d.value == 0.1007
    finally:
        _cleanup_bulk(db)
        db.close()


def test_rate_limiter_weight_counts_bulk_as_100():
    t = [0.0]
    lim = ing.RateLimiter(950, 60.0, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    times = []
    for _ in range(20):
        lim.acquire(100)
        times.append(t[0])
    assert times[8] == 0 and times[9] >= 60 and times[18] >= 120  # 9 por minuto


def test_quota_renewed_after_midnight_gmt():
    from datetime import datetime, timezone
    from app.ingest.eodhd_bulk import quota_from_user
    d = {"apiRequests": 99921, "dailyRateLimit": 100000, "extraLimit": 0, "apiRequestsDate": "2026-12-01"}
    q = quota_from_user(d, now=datetime(2026, 12, 1, 23, 59, tzinfo=timezone.utc))
    assert (q["renewed"], q["remaining"], q["date"]) == (False, 79, "2026-12-01")
    assert q["next_reset"].startswith("2026-12-02T00:00")
    q = quota_from_user(d, now=datetime(2026, 12, 2, 0, 1, tzinfo=timezone.utc))
    assert (q["renewed"], q["used"], q["remaining"], q["date"], q["counter_date"]) == (True, 0, 100000, "2026-12-02", "2026-12-01")
