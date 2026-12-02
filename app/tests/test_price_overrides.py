from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.db import SessionLocal
from app.models import DividendChangeLog, PriceOverride
from app.store import safp_prices
from app.store.manual_registry import export_registry, import_registry
from app.store.price_quality import spikes

D = date(2020, 1, 1)


def _rows(ps, start=D):
    return [{"fecha": start + timedelta(days=i), "precio": p, "precio_ajustado_div": p} for i, p in enumerate(ps)]


def test_apply_overrides_replaces_and_excludes():
    rows = _rows([10, 20, 30])
    ovs = {"X_Y": {D: SimpleNamespace(action="replace", precio=11.0),
                   D + timedelta(days=1): SimpleNamespace(action="exclude", precio=None)}}
    out = safp_prices.apply_overrides("X Y", rows, ovs)  # el nemo se compara normalizado
    assert [(r["fecha"], r["precio"]) for r in out] == [(D, 11.0), (D + timedelta(days=2), 30)]
    assert out[0]["corregido"] and out[0]["precio_safp"] == 10
    assert safp_prices.apply_overrides("OTRO", rows, ovs) is rows


def test_spikes_detects_bad_print_and_suggests_shifted_decimal():
    # ajustado continuo salvo el día malo; el crudo tiene la coma corrida dos lugares
    rows = [{"fecha": D + timedelta(days=i), "precio": p, "precio_ajustado_div": a}
            for i, (p, a) in enumerate([(268.0, 268.0), (268.86, 268.86), (2.6886, 2.6886), (268.86, 268.86)])]
    (s,) = spikes("X", rows)
    assert s["fecha"] == D + timedelta(days=2) and s["sugerido"] == pytest.approx(268.86) and "coma" in s["motivo"]


def test_spikes_multi_day_and_ignores_level_changes():
    assert sorted(s["fecha"] for s in spikes("X", _rows([100, 100, 300, 310, 100, 100]))) == [D + timedelta(days=2), D + timedelta(days=3)]
    assert spikes("X", _rows([100, 100, 300, 300, 300, 300])) == []  # escalón: no vuelve, no es pico


NEMO, FECHA = "PUCOBRE-C", date(2002, 5, 29)  # día real con precio SAFP 26886


def _cleanup(db):
    db.query(PriceOverride).filter_by(nemo=NEMO, fecha=FECHA).delete(synchronize_session=False)
    db.query(DividendChangeLog).filter(DividendChangeLog.target_table == "price_override",
                                       DividendChangeLog.effective_date == FECHA).delete(synchronize_session=False)
    db.commit()


def test_set_revoke_validation_audit_and_registry():
    db = SessionLocal()
    try:
        _cleanup(db)
        with pytest.raises(ValueError):
            safp_prices.set_override(db, NEMO, FECHA, "replace", None, None)
        with pytest.raises(ValueError):
            safp_prices.set_override(db, NEMO, date(2002, 5, 26), "replace", 1.0, None)  # domingo: sin precio SAFP
        o = safp_prices.set_override(db, NEMO, FECHA, "replace", 268.86, "test")
        assert o.precio_original == 26886 and o.revoked_at is None
        day = [r for r in safp_prices.prices(db, NEMO) if r["fecha"] == FECHA][0]
        assert day["precio"] == 268.86 and day["corregido"]
        exported = [x for x in export_registry(db)["price_overrides"] if x["nemo"] == NEMO and x["fecha"] == "2002-05-29"]
        assert len(exported) == 1
        assert safp_prices.revoke_override(db, o.id).revoked_at is not None
        assert safp_prices.revoke_override(db, o.id) is None
        assert [r for r in safp_prices.prices(db, NEMO) if r["fecha"] == FECHA][0]["precio"] == 26886
        data = {"version": 1, "price_overrides": exported}
        assert import_registry(db, data, apply=True)["counts"]["price_overrides"] == {"created": 1}
        assert import_registry(db, data)["counts"]["price_overrides"] == {"exists": 1}
        changes = [l.change_type for l in db.query(DividendChangeLog).filter(
            DividendChangeLog.target_table == "price_override", DividendChangeLog.effective_date == FECHA)
            .order_by(DividendChangeLog.id)]
        assert changes == ["price_override_set", "price_override_revoke", "price_override_set"]
    finally:
        _cleanup(db)
        db.close()
