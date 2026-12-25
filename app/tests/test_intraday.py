"""Intradía: grilla de ventanas, qué falta pedir, Parquet (mezcla, años, agregación, splits) y la descarga.
Las pruebas con base usan la bolsa ficticia ZZTEST y solo tocan sus propias filas."""
import threading
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import text

from app.db import SessionLocal
from app.ingest import eodhd_intraday as I

D = date


def test_window_grid_is_fixed_and_spans_the_maximum():
    for iv, n in I.SPAN.items():
        a, b = I.window_of(D(2026, 12, 15), iv)
        assert (b - a).days + 1 == n and a <= D(2026, 12, 15) <= b
        assert I.window_of(a, iv) == (a, b) and I.window_of(b, iv) == (a, b)
        assert I.window_of(b + timedelta(days=1), iv)[0] == b + timedelta(days=1)  # contiguas, sin huecos


def test_to_params_covers_whole_days_within_the_max_range():
    a, b = I.window_of(D(2026, 12, 15), "1m")
    t0, t1 = I.to_params(a, b)
    assert t1 - t0 + 1 == 120 * 86400  # exactamente 120 días: EODHD acepta hasta 120 d (medido)
    assert datetime.fromtimestamp(t0, timezone.utc) == datetime(a.year, a.month, a.day, tzinfo=timezone.utc)


def test_pending_windows_respects_first_day_min_date_and_closed_days():
    last = D(2026, 12, 14)
    p = I.pending_windows(D(2026, 6, 1), D(2021, 1, 1), D(2026, 12, 15), "1m", {}, last)
    assert p[0][0] <= D(2026, 6, 1) <= p[0][1] and len(p) <= 3  # no se pide antes de que exista el ticker
    assert p[-1][2] == last  # la última ventana se pide solo hasta el último día cerrado
    assert I.pending_windows(None, D(2000, 1, 1), D(2001, 1, 1), "5m", {}, last) == []  # antes de 2020-10: no hay 5m
    assert I.pending_windows(D(2027, 1, 1), D(2026, 1, 1), D(2026, 12, 15), "1m", {}, last) == []


def test_pending_windows_skips_done_and_reopens_the_last_one():
    last = D(2026, 12, 14)
    full = I.pending_windows(None, D(2026, 1, 1), D(2026, 12, 15), "1m", {}, last)
    done = {ws: rt for ws, _, rt in full}
    assert I.pending_windows(None, D(2026, 1, 1), D(2026, 12, 15), "1m", done, last) == []  # todo pedido: nada
    # pasan 5 días: solo la ventana abierta (la última) vuelve a pedirse
    later = I.pending_windows(None, D(2026, 1, 1), D(2026, 12, 20), "1m", done, D(2026, 12, 19))
    assert [w[0] for w in later] == [full[-1][0]] and later[0][2] == D(2026, 12, 19)


def test_last_closed_day_waits_for_the_data_to_be_final():
    assert I.last_closed_day(datetime(2026, 12, 15, 9, tzinfo=timezone.utc)) == D(2026, 12, 14)
    assert I.last_closed_day(datetime(2026, 12, 15, 3, tzinfo=timezone.utc)) == D(2026, 12, 13)


def _rows(day: date, n=5, price=100.0, hour=14):
    t0 = int(datetime(day.year, day.month, day.day, hour, 30, tzinfo=timezone.utc).timestamp())
    return [{"timestamp": t0 + 60 * i, "open": price + i, "high": price + i + 1, "low": price + i - 1,
             "close": price + i + 0.5, "volume": 100 + i} for i in range(n)]


def test_to_frame_handles_null_volume_and_empty():
    df = I.to_frame([{"timestamp": 1, "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": None}])
    assert df["volume"].tolist() == [0] and str(df["ts"].dtype) == "int64"
    assert I.to_frame([]).empty


def test_write_bars_splits_by_year_merges_and_is_idempotent(tmp_path):
    df = I.to_frame(_rows(D(2025, 12, 31)) + _rows(D(2026, 1, 2)))
    I.write_bars(df, "1m", "ABC", tmp_path)
    assert sorted(p.name for p in (tmp_path / "1m" / "ABC").iterdir()) == ["2025.parquet", "2026.parquet"]
    I.write_bars(df, "1m", "ABC", tmp_path)  # repetir no duplica
    new = I.to_frame(_rows(D(2026, 1, 2), n=7, price=200))  # una ventana nueva pisa por ts (gana lo último)
    I.write_bars(new, "1m", "ABC", tmp_path)
    got = I.read_bars("1m", "ABC", 0, 4_000_000_000, tmp_path)
    assert len(got) == 5 + 7 and got["ts"].is_monotonic_increasing and got["ts"].is_unique
    assert got[got["ts"] == int(datetime(2026, 1, 2, 14, 30, tzinfo=timezone.utc).timestamp())]["open"].iloc[0] == 200
    assert not list(tmp_path.rglob("*.tmp*"))
    assert I.stored_intervals("ABC", tmp_path) == ["1m"]


def test_resample_aggregates_ohlcv_and_adjust_splits():
    df = I.to_frame(_rows(D(2026, 12, 14), n=10))
    r = I.resample(df, "5m")
    assert len(r) == 2
    assert r.iloc[0]["open"] == 100 and r.iloc[0]["close"] == 104.5 and r.iloc[0]["high"] == 105 and r.iloc[0]["low"] == 99
    assert r.iloc[0]["volume"] == sum(100 + i for i in range(5))
    x = I.adjust_splits(df, [(D(2026, 12, 15), 4.0, 1.0)])  # split 4 por 1 después de estas velas
    assert x["close"].iloc[0] == pytest.approx(df["close"].iloc[0] / 4) and x["volume"].iloc[0] == 400
    assert I.adjust_splits(df, [(D(2026, 12, 14), 4.0, 1.0)])["close"].iloc[0] == df["close"].iloc[0]  # el día del split ya está en base nueva


class _Resp:
    def __init__(self, code, body):
        self.status_code, self._b, self.text = code, body, str(body)

    def json(self):
        return self._b


class _Session:
    """EODHD falso: devuelve 5 velas por ventana, [] para 'VACIA', 404 para 'NOEXISTE'."""

    def __init__(self):
        self.urls = []

    def get(self, url, params=None, timeout=None):
        self.urls.append((url, params["interval"], params["from"], params["to"]))
        if "NOEXISTE" in url:
            return _Resp(404, "Ticker Not Found.")
        if "VACIA" in url:
            return _Resp(200, [])
        day = datetime.fromtimestamp(params["from"], timezone.utc).date() + timedelta(days=3)
        return _Resp(200, _rows(day))


class _Guard:
    remaining = 1000

    def take(self, cost):
        return True

    def adjust(self, d):
        pass

    def exhausted(self):
        pass


def test_run_download_saves_files_and_records_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(I, "_token", lambda: "SECRETO123")
    ex = "ZZTEST"
    a, b = I.window_of(D(2026, 12, 10), "1m")
    items = [("AAA", a, b, D(2026, 12, 14)), ("VACIA", a, b, D(2026, 12, 14)), ("NOEXISTE", a, b, D(2026, 12, 14))]
    sess = _Session()
    logs = []
    try:
        st = I.run_download(SessionLocal, items, "1m", log=logs.append, stop=threading.Event(), workers=2, rpm=10_000,
                            base=tmp_path, session_factory=lambda: sess, guard=_Guard(), exchange=ex)
        assert (st.done, st.empty, st.error, st.calls) == (1, 2, 0, 15)
        assert I.read_bars("1m", "AAA", 0, 4_000_000_000, tmp_path).shape[0] == 5
        assert not (tmp_path / "1m" / "VACIA").exists()
        assert all("SECRETO123" not in str(u) for u in sess.urls) and all("ZZTEST" in u[0] for u in sess.urls)
        db = SessionLocal()
        try:
            got = {r[0]: (r[1], r[2]) for r in db.execute(text(
                "SELECT code, status, n_rows FROM eodhd.intraday_window WHERE exchange_code = :e"), {"e": ex})}
        finally:
            db.close()
        assert got == {"AAA": ("done", 5), "VACIA": ("empty", 0), "NOEXISTE": ("empty", 0)}
    finally:
        db = SessionLocal()
        db.execute(text("DELETE FROM eodhd.intraday_window WHERE exchange_code = :e"), {"e": ex})
        db.commit()
        db.close()


def test_tope_diario_espera_a_medianoche_y_sigue():
    import threading
    from datetime import datetime, timezone

    clock = [datetime(2026, 12, 15, 23, 50, tzinfo=timezone.utc)]
    logs: list[str] = []

    def sleep(s):  # el tiempo corre solo cuando se espera
        from datetime import timedelta
        clock[0] += timedelta(seconds=max(s, 1))

    quota = lambda: {"remaining": 90_000, "next_reset": "2026-12-16T00:00:00+00:00", "daily_limit": 100_000}
    g = I.DailyCapGuard(10_000, logs.append, threading.Event(), daily_cap=15, used_today=lambda: 5 if clock[0].day == 15 else 0,
                        quota_fn=quota, now=lambda: clock[0], sleep=sleep)
    assert g.take(5) and g.take(5)  # 5 ya gastados + 10 = 15: tope exacto
    assert clock[0].day == 15
    assert g.take(5)  # supera el tope → espera hasta 00:02 GMT del día 16
    assert clock[0].day == 16 and (clock[0].hour, clock[0].minute) >= (0, 2)
    assert any("tope diario" in m for m in logs)


def test_tope_cero_es_sin_tope():
    import threading

    g = I.DailyCapGuard(0, lambda m: None, threading.Event(), daily_cap=0, used_today=lambda: 10**9,
                        quota_fn=lambda: {"remaining": 10**6, "next_reset": "2030-01-01T00:00:00+00:00"})
    assert all(g.take(5) for _ in range(50))
