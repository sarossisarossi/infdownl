"""Altas manuales por la API: validación (400), auditoría y registro."""
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import CorporateActionReview, Dividend, DividendChangeLog, Stock

NEMOS = ("ZZMANUALA", "ZZMANUALB", "ZZMANUAL C", "ZZMANUAL_C")


def _cleanup(db):
    for n in NEMOS:
        stock = db.query(Stock).filter(Stock.nemo == n).one_or_none()
        if stock:
            db.query(Dividend).filter(Dividend.stock_id == stock.id).delete(synchronize_session=False)
            db.query(CorporateActionReview).filter(CorporateActionReview.stock_id == stock.id).delete(
                synchronize_session=False
            )
            db.delete(stock)
        db.query(DividendChangeLog).filter(DividendChangeLog.target_nemo == n).delete(synchronize_session=False)
    db.commit()


def _log_types(db, nemo):
    return [r.change_type for r in db.query(DividendChangeLog).filter(DividendChangeLog.target_nemo == nemo)]


def test_stock_validation_and_audit():
    client, db = TestClient(app), SessionLocal()
    try:
        _cleanup(db)
        for bad in ("", "  ", "ZZ$MAL", "ZZ" + "A" * 40):
            assert client.post("/api/dividends/stocks", json={"nemo": bad}).status_code == 400
        ok = client.post("/api/dividends/stocks", json={"nemo": "zzmanuala"})
        assert ok.status_code == 201 and ok.json()["nemo"] == "ZZMANUALA"
        assert ok.json()["origin"] == "manual_added"
        assert client.post("/api/dividends/stocks", json={"nemo": "ZZMANUALA"}).status_code == 409
        assert _log_types(db, "ZZMANUALA") == ["add_stock"]
    finally:
        _cleanup(db)
        db.close()


def test_dividend_validation_and_audit():
    client, db = TestClient(app), SessionLocal()
    try:
        _cleanup(db)
        body = {"nemo": "ZZMANUALA", "tipo": "definitivo", "descrip_vc": "DIV TEST", "fec_lim": "2098-03-01"}
        bad = [
            {"paid_amount": -1},
            {"fec_pago": "2098-02-01"},
            {"declared_amount": 1.0},  # sin moneda
            {"declared_currency": "US$", "declared_amount": 1.0},
            {"descrip_vc": "  "},
            {"nemo": "ZZ$"},
        ]
        for extra in bad:
            assert client.post("/api/dividends", json={**body, **extra}).status_code == 400, extra
        assert db.query(Stock).filter(Stock.nemo == "ZZMANUALA").count() == 0  # nada quedó a medias

        ok = client.post("/api/dividends", json={
            **body, "declared_currency": "usd", "declared_amount": 0.01, "paid_amount": 9.5, "fec_pago": "2098-03-10",
        })
        assert ok.status_code == 201, ok.text
        assert ok.json()["declared_currency"] == "USD" and ok.json()["paid_amount"] == 9.5
        assert "add_row" in _log_types(db, "ZZMANUALA")
    finally:
        _cleanup(db)
        db.close()


def test_corporate_action_validation_and_audit():
    client, db = TestClient(app), SessionLocal()
    try:
        _cleanup(db)
        client.post("/api/dividends/stocks", json={"nemo": "ZZMANUALA"})
        body = {
            "nemo": "ZZMANUALA", "action_type": "exchange_other", "descrip_vc": "CONVERSION TEST",
            "fec_lim": "2098-04-01", "legs": [{"counterparty_nemo": "ZZMANUALB", "ratio_new": 1, "ratio_old": 1}],
        }
        bad = [
            {"legs": []},
            {"legs": [{"counterparty_nemo": "ZZMANUALB", "ratio_new": 0, "ratio_old": 1}]},
            {"legs": [{"counterparty_nemo": "ZZMANUALA", "ratio_new": 1, "ratio_old": 1}]},  # mismo ticker
            {"legs": [{"counterparty_nemo": "ZZMANUALB", "ratio_new": 1}, {"counterparty_nemo": "zzmanualb", "ratio_new": 2}]},
            {"fec_pago": "2098-01-01"},
            {"action_type": "nope"},
            {"nemo": "ZZNOEXISTE"},
        ]
        for extra in bad:
            res = client.post("/api/dividends/corporate-actions", json={**body, **extra})
            assert res.status_code == 400, (extra, res.text)
        stock = db.query(Stock).filter(Stock.nemo == "ZZMANUALA").one()
        assert db.query(CorporateActionReview).filter_by(stock_id=stock.id).count() == 0

        res = client.post("/api/dividends/corporate-actions", json=body)
        assert res.status_code == 201, res.text
        assert res.json()[0]["counterparty_nemo"] == "ZZMANUALB" and res.json()[0]["classification_source"] == "manual"
        assert "add_row" in _log_types(db, "ZZMANUALA")
    finally:
        _cleanup(db)
        db.close()


def test_manual_rows_appear_in_registry():
    client, db = TestClient(app), SessionLocal()
    try:
        _cleanup(db)
        client.post("/api/dividends/stocks", json={"nemo": "ZZMANUALA"})
        client.post("/api/dividends", json={
            "nemo": "ZZMANUALA", "tipo": "definitivo", "descrip_vc": "DIV REG", "fec_lim": "2098-05-01", "paid_amount": 2,
        })
        reg = client.get("/api/dividends/manual-registry").json()
        assert any(s["nemo"] == "ZZMANUALA" for s in reg["stocks"])
        assert any(d["nemo"] == "ZZMANUALA" for d in reg["dividends"])
    finally:
        _cleanup(db)
        db.close()


def test_identical_dividend_is_rejected_unless_allowed():
    client, db = TestClient(app), SessionLocal()
    try:
        _cleanup(db)
        body = {"nemo": "ZZMANUALA", "tipo": "definitivo", "descrip_vc": "DIV DUP", "fec_lim": "2098-06-01",
                "declared_currency": "CLP", "declared_amount": 3.5, "paid_amount": 3.5}
        assert client.post("/api/dividends", json=body).status_code == 201
        dup = client.post("/api/dividends", json=body)
        assert dup.status_code == 409 and "ya existe" in dup.text
        stock = db.query(Stock).filter(Stock.nemo == "ZZMANUALA").one()
        assert db.query(Dividend).filter_by(stock_id=stock.id).count() == 1

        # mismos datos clave pero otro monto: es otro pago, se acepta
        assert client.post("/api/dividends", json={**body, "paid_amount": 4.0, "declared_amount": 4.0}).status_code == 201
        # pago idéntico de verdad: con la opción explícita
        ok = client.post("/api/dividends", json={**body, "allow_duplicate": True})
        assert ok.status_code == 201 and ok.json()["dedup_seq"] == 2
    finally:
        _cleanup(db)
        db.close()


def test_identical_corporate_action_leg_is_rejected_but_new_series_is_accepted():
    client, db = TestClient(app), SessionLocal()
    try:
        _cleanup(db)
        client.post("/api/dividends/stocks", json={"nemo": "ZZMANUALA"})
        leg_a = {"counterparty_nemo": "ZZMANUALB", "ratio_new": 1, "ratio_old": 1}
        body = {"nemo": "ZZMANUALA", "action_type": "exchange_other", "descrip_vc": "CANJE DUP",
                "fec_lim": "2098-07-01", "legs": [leg_a]}
        assert client.post("/api/dividends/corporate-actions", json=body).status_code == 201
        dup = client.post("/api/dividends/corporate-actions", json=body)
        assert dup.status_code == 409 and "ZZMANUALB" in dup.text

        # otra serie del mismo evento: no es duplicado
        other = {**body, "legs": [{"counterparty_nemo": "ZZMANUALC", "ratio_new": 99999, "ratio_old": 1}]}
        assert client.post("/api/dividends/corporate-actions", json=other).status_code == 201
        # misma contraparte con otro ratio: tampoco
        diff = {**body, "legs": [{**leg_a, "ratio_new": 2}]}
        assert client.post("/api/dividends/corporate-actions", json=diff).status_code == 201
        # explícito
        ok = client.post("/api/dividends/corporate-actions", json={**body, "allow_duplicate": True})
        assert ok.status_code == 201
        stock = db.query(Stock).filter(Stock.nemo == "ZZMANUALA").one()
        assert db.query(CorporateActionReview).filter_by(stock_id=stock.id).count() == 4
    finally:
        _cleanup(db)
        db.close()


def test_investment_evolution_auto_exercise_endpoint_flags():
    """El endpoint acepta auto_exercise/skip y devuelve el estado de cada lote (BCI real, solo lectura)."""
    client = TestClient(app)
    base = {"nemo": "BCI", "shares": 1000, "start_date": "2016-03-01", "exercise": []}
    off = client.post("/api/dividends/investment-evolution", json=base).json()
    on = client.post("/api/dividends/investment-evolution", json={**base, "auto_exercise": True}).json()
    lots_off, lots_on = off["lots"], on["lots"]
    assert lots_off and not any(l["exercised"] for l in lots_off)
    assert any(l["exercised"] for l in lots_on)
    assert all(l["itm"] in (True, False, None) for l in lots_on)
    key = next(l["key"] for l in lots_on if l["exercised"])
    skipped = client.post("/api/dividends/investment-evolution", json={**base, "auto_exercise": True, "skip": [key]}).json()
    assert not next(l for l in skipped["lots"] if l["key"] == key)["exercised"]


def test_legacy_ticker_with_space_is_found_by_normalized_name():
    """Un ticker antiguo con espacio ('ZZMANUAL C') se reconoce al escribirlo normalizado y no se duplica."""
    from app.store.stock_lookup import find_stock, stocks_by_norm

    client, db = TestClient(app), SessionLocal()
    try:
        _cleanup(db)
        legacy = Stock(nemo="ZZMANUAL C", start_date=__import__("datetime").date(1900, 1, 1), origin="manual")
        db.add(legacy)
        db.commit()
        assert find_stock(db, "zzmanual_c").id == legacy.id
        assert find_stock(db, "ZZMANUAL C").id == legacy.id

        # crear el mismo ticker normalizado: 409, no se crea un duplicado
        dup = client.post("/api/dividends/stocks", json={"nemo": "ZZMANUAL_C"})
        assert dup.status_code == 409 and "ZZMANUAL C" in dup.text
        assert db.query(Stock).filter(Stock.nemo == "ZZMANUAL_C").count() == 0

        # la acción corporativa con el nombre normalizado cae en el ticker antiguo
        res = client.post("/api/dividends/corporate-actions", json={
            "nemo": "ZZMANUAL_C", "action_type": "exchange_other", "descrip_vc": "CANJE LEGACY",
            "fec_lim": "2098-08-01", "legs": [{"counterparty_nemo": "ZZMANUALB", "ratio_new": 1, "ratio_old": 1}],
        })
        assert res.status_code == 201, res.text
        assert db.query(CorporateActionReview).filter_by(stock_id=legacy.id).count() == 1

        # y el dividendo también (no crea un ticker nuevo)
        res = client.post("/api/dividends", json={
            "nemo": "zzmanual c", "tipo": "definitivo", "descrip_vc": "DIV LEGACY", "fec_lim": "2098-08-01", "paid_amount": 1,
        })
        assert res.status_code == 201, res.text
        assert db.query(Stock).filter(Stock.nemo.like("ZZMANUAL%C")).count() == 1
    finally:
        _cleanup(db)
        db.close()


def test_if_both_spellings_exist_the_oldest_wins():
    from app.store.stock_lookup import stocks_by_norm

    db = SessionLocal()
    try:
        _cleanup(db)
        old = Stock(nemo="ZZMANUAL C", start_date=__import__("datetime").date(1900, 1, 1), origin="manual")
        db.add(old)
        db.commit()
        new = Stock(nemo="ZZMANUAL_C", start_date=__import__("datetime").date(1900, 1, 1), origin="manual_added")
        db.add(new)
        db.commit()
        assert old.id < new.id
        assert stocks_by_norm(db)["ZZMANUAL_C"].id == old.id
    finally:
        _cleanup(db)
        db.close()


def test_delete_manual_rows_and_stock_with_audit_and_guards():
    from datetime import date

    client, db = TestClient(app), SessionLocal()
    try:
        _cleanup(db)
        client.post("/api/dividends/stocks", json={"nemo": "ZZMANUALA"})
        div = client.post("/api/dividends", json={"nemo": "ZZMANUALA", "tipo": "definitivo", "descrip_vc": "DIV DEL",
                                                    "fec_lim": "2098-09-01", "paid_amount": 2}).json()
        act = client.post("/api/dividends/corporate-actions", json={
            "nemo": "ZZMANUALA", "action_type": "exchange_other", "descrip_vc": "CANJE DEL", "fec_lim": "2098-09-01",
            "legs": [{"counterparty_nemo": "ZZMANUALB", "ratio_new": 1, "ratio_old": 1}]}).json()[0]
        stock = db.query(Stock).filter(Stock.nemo == "ZZMANUALA").one()

        entries = client.get("/api/dividends/manual-entries").json()
        assert any(d["id"] == div["id"] for d in entries["dividends"])
        assert any(a["id"] == act["id"] for a in entries["corporate_actions"])
        assert any(s["id"] == stock.id for s in entries["stocks"])

        # el ticker con filas no se borra
        busy = client.delete(f"/api/dividends/manual/stocks/{stock.id}")
        assert busy.status_code == 409 and "borre primero" in busy.text

        assert client.delete(f"/api/dividends/manual/dividends/{div['id']}").status_code == 200
        assert client.delete(f"/api/dividends/manual/corporate-actions/{act['id']}").status_code == 200
        assert client.delete(f"/api/dividends/manual/dividends/{div['id']}").status_code == 404
        assert client.delete(f"/api/dividends/manual/stocks/{stock.id}").status_code == 200
        assert db.query(Stock).filter(Stock.nemo == "ZZMANUALA").count() == 0
        # el historial conserva todo (nunca se borra)
        assert _log_types(db, "ZZMANUALA") == ["add_stock", "add_row", "add_row", "delete_row", "delete_row", "delete_stock"]
    finally:
        _cleanup(db)
        db.close()


def test_rows_from_source_files_and_loader_tickers_cannot_be_deleted():
    from datetime import date

    client, db = TestClient(app), SessionLocal()
    try:
        _cleanup(db)
        from app.models import CorporateActionType, DividendType

        st = Stock(nemo="ZZMANUALB", start_date=date(1900, 1, 1), origin="manual")
        db.add(st)
        db.flush()
        d = Dividend(stock_id=st.id, tipo_id=db.query(DividendType).first().id, descrip_vc="DIV FUENTE",
                     fec_lim=date(2098, 9, 2), dedup_seq=0, source_file="ZZMANUALB.json",
                     num_acc_ant=0, num_acc_der=0, num_acc_nue=0, pre_ant_vc=0, pre_ex_vc=0,
                     captured_at=__import__("datetime").datetime.utcnow(), classification_source="auto")
        c = CorporateActionReview(stock_id=st.id, action_type_id=db.query(CorporateActionType).first().id,
                                  descrip_vc="CA FUENTE", fec_lim=date(2098, 9, 2), dedup_seq=0, num_acc_ant=0,
                                  num_acc_der=0, num_acc_nue=0, source_file="ZZMANUALB.json",
                                  captured_at=__import__("datetime").datetime.utcnow(), classification_source="auto")
        db.add_all([d, c])
        db.commit()
        assert client.delete(f"/api/dividends/manual/dividends/{d.id}").status_code == 403
        assert client.delete(f"/api/dividends/manual/corporate-actions/{c.id}").status_code == 403
        assert client.delete(f"/api/dividends/manual/stocks/{st.id}").status_code == 403
        assert db.get(Dividend, d.id) is not None and db.get(CorporateActionReview, c.id) is not None
        listed = client.get("/api/dividends/manual-entries").json()
        assert not any(x["id"] == d.id for x in listed["dividends"])
        assert not any(x["id"] == c.id for x in listed["corporate_actions"])
    finally:
        _cleanup(db)
        db.close()
