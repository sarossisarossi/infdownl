"""Estados nuevos: situación de cada ficha (¿ya trae el trimestre?), reintentos y copia con fecha."""
import gzip
from datetime import date, datetime, timedelta, timezone

from app.ingest import eodhd_fund as F
from app.store import fund_updates as U

NOW = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
T = date(2026, 9, 30)


def _c(**kw):
    base = dict(ok_at=datetime(2026, 12, 8, tzinfo=timezone.utc), report_date=date(2026, 11, 10), target=T,
                inc=date(2026, 6, 30), bal=date(2026, 6, 30), attempts=0, last_attempt=None, now=NOW)
    base.update(kw)
    return U.classify(**base)


def test_expected_quarter_respects_the_filing_deadline():
    assert U.expected_quarter(date(2026, 12, 15)) == date(2026, 9, 30)  # 30-09 + 60 d = 29-11 ya pasó
    assert U.expected_quarter(date(2026, 11, 20)) == date(2026, 6, 30)  # aún no vence el de septiembre
    assert U.expected_quarter(date(2027, 3, 5)) == date(2026, 12, 31)  # 31-12 + 60 d = 1-03


def test_has_period_needs_income_and_balance_with_tolerance():
    assert U.has_period(date(2026, 9, 30), date(2026, 9, 30), T)
    assert U.has_period(date(2026, 9, 26), date(2026, 9, 27), T)  # 52/53 semanas
    assert not U.has_period(date(2026, 9, 30), date(2026, 6, 30), T)  # falta el balance
    assert not U.has_period(None, date(2026, 9, 30), T)


def test_classify_cases():
    assert _c(inc=T, bal=T)[0] == "al_dia"
    assert _c(ok_at=datetime(2026, 11, 5, tzinfo=timezone.utc))[0] == "por_bajar"  # ficha anterior al reporte
    assert _c(ok_at=None)[0] == "sin_ficha"
    # bajada el mismo día del reporte: ya fue un intento; no se vuelve a ofrecer hasta pasar RETRY_DAYS
    same = _c(ok_at=datetime(2026, 11, 10, 18, tzinfo=timezone.utc), now=datetime(2026, 11, 10, 20, tzinfo=timezone.utc))
    assert same[0] == "espera"
    assert _c()[0] == "falta"  # bajada después del reporte y aún sin el trimestre
    assert _c(inc=None, bal=None)[0] == "sin_datos"
    # bajada hoy: espera RETRY_DAYS antes de insistir
    sit, nxt = _c(ok_at=NOW - timedelta(days=1))
    assert sit == "espera" and nxt == NOW - timedelta(days=1) + timedelta(days=U.RETRY_DAYS)
    assert _c(last_attempt=NOW - timedelta(days=1))[0] == "espera"
    assert _c(last_attempt=NOW - timedelta(days=4))[0] == "falta"
    assert _c(attempts=U.MAX_ATTEMPTS)[0] == "sin_respuesta"
    # Chile sin calendario (sin fecha de reporte): nunca "por_bajar"
    assert _c(report_date=None)[0] == "falta"


def test_write_history_keeps_every_day(tmp_path):
    F.write_history("ZZ", "ABC.X", b'{"a": 1}', date(2026, 12, 8), tmp_path)
    F.write_history("ZZ", "ABC.X", b'{"a": 2}', date(2026, 12, 15), tmp_path)
    p1, p2 = F.history_path("ZZ", "ABC.X", date(2026, 12, 8), tmp_path), F.history_path("ZZ", "ABC.X", date(2026, 12, 15), tmp_path)
    assert gzip.decompress(p1.read_bytes()) == b'{"a": 1}' and gzip.decompress(p2.read_bytes()) == b'{"a": 2}'
    assert not list(tmp_path.rglob("*.tmp*"))
    assert p1.parent.parent.parent.name == "history"  # no se mezcla con las fichas vigentes {EXCH}/{CODE}.json.gz


def test_build_with_a_fake_calendar_only_sees_known_us_sn(monkeypatch):
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        cal = [{"exchange_code": "ZZTEST", "code": "X", "report_date": date(2026, 12, 10), "period_end": T,
                "before_after_market": None}]
        out = U.build(db, 7, today=date(2026, 12, 15), now=NOW, calendar=cal)
        assert all(r["exchange_code"] in U.MARKETS for r in out["rows"])  # lo de otras bolsas no entra
        assert out["expected_sn"] == T and out["calendar_calls"] == 1
    finally:
        db.close()
