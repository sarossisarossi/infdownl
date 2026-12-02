from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import DividendChangeLog, Stock
from app.store.end_dates import (END_DATE_STOCK_ORIGIN, clear_end_date, frozen_tail, never_moved, set_end_date,
                                 suggestions)
from app.store.manual_registry import export_registry, import_registry

D0 = date(2020, 1, 1)
NEMO = "ZZENDDATE"


def _rows(prices, start=D0):
    return [{"fecha": start + timedelta(days=i), "precio": p} for i, p in enumerate(prices)]


def test_never_moved_and_frozen_tail():
    assert never_moved(_rows([5, 5, 5]))
    assert not never_moved(_rows([5, 6, 6]))
    assert frozen_tail(_rows([5, 5, 5])) is None
    assert frozen_tail(_rows([5, 6, 7, 7, 7])) == (D0 + timedelta(days=2), 7)


def test_suggestions_threshold_skip_and_only_series_alive_until_last_day():
    series = {
        "FROZEN": _rows([1, 2] + [3] * 200),  # congelado 199 días hasta el final
        "RECENT": _rows([1, 2] + [3] * 30 + [4]),  # se movió al final
        "SHORT": _rows([1] * 150 + [2] * 50, start=D0 + timedelta(days=2)),  # congelado < 90 días
        "ENDED": _rows([1, 2, 3]),  # la serie termina antes del último día: no está congelada hasta hoy
        "FLAT": _rows([3] * 202),  # nunca cambió
    }
    out = suggestions(series)
    assert [(s["nemo"], s["end_date"], s["dias_congelado"]) for s in out] == [("FROZEN", D0 + timedelta(days=2), 199)]
    assert suggestions(series, skip={"FROZEN"}) == []


def _cleanup(db):
    db.query(Stock).filter(Stock.nemo == NEMO).delete(synchronize_session=False)
    db.query(DividendChangeLog).filter(DividendChangeLog.target_nemo == NEMO).delete(synchronize_session=False)
    db.commit()


def test_set_clear_audit_and_registry_roundtrip():
    db = SessionLocal()
    try:
        _cleanup(db)
        s = set_end_date(db, NEMO, date(2010, 5, 31), date(2001, 1, 3), "test")
        assert (s.end_date, s.origin, s.start_date) == (date(2010, 5, 31), END_DATE_STOCK_ORIGIN, date(2001, 1, 3))
        exported = [e for e in export_registry(db)["stock_end_dates"] if e["nemo"] == NEMO]
        assert exported == [{"nemo": NEMO, "end_date": "2010-05-31", "start_date": "2001-01-03",
                             "origin": END_DATE_STOCK_ORIGIN}]
        assert clear_end_date(db, NEMO).end_date is None
        assert clear_end_date(db, NEMO) is None  # ya no tiene: no registra nada
        logs = [l.change_type for l in db.query(DividendChangeLog).filter(DividendChangeLog.target_nemo == NEMO)
                .order_by(DividendChangeLog.id)]
        assert logs == ["end_date_set", "end_date_clear"]
        # reimportar el registro restaura la fecha; una fecha distinta ya registrada es conflicto
        data = {"version": 1, "stock_end_dates": exported}
        assert import_registry(db, data, apply=True)["counts"]["stock_end_dates"] == {"created": 1}
        assert db.query(Stock).filter(Stock.nemo == NEMO).one().end_date == date(2010, 5, 31)
        assert import_registry(db, data)["counts"]["stock_end_dates"] == {"exists": 1}
        other = {"version": 1, "stock_end_dates": [{**exported[0], "end_date": "2011-01-01"}]}
        assert import_registry(db, other)["counts"]["stock_end_dates"] == {"conflict": 1}
    finally:
        _cleanup(db)
        db.close()


def test_api_rejects_unknown_nemo_and_missing_end_date():
    client = TestClient(app)
    assert client.post("/api/safp/acc/end-dates", json={"nemo": NEMO, "end_date": "2010-01-01"}).status_code == 400
    assert client.post(f"/api/safp/acc/end-dates/{NEMO}/clear").status_code == 404
