from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.extract.dividendos import normalize_descrip
from app.main import app
from app.models import (
    CorporateActionOverride,
    CorporateActionReview,
    CorporateActionType,
    Dividend,
    DividendOverride,
    Stock,
)

# Synthetic ticker + far-future dates so these tests never collide with the
# real dividendosbolsa archive loaded into this same dev database.
TEST_NEMO = "ZZAPIDIVTEST"
TEST_FEC_LIM = "2098-06-01"
TEST_DESCRIP = "DIVIDENDO DEF. APITEST $ 10"
TEST_CA_DESCRIP = "CANJE APITEST 1 X 1 ZZOTHER"


def _cleanup(db):
    stock = db.query(Stock).filter(Stock.nemo == TEST_NEMO).one_or_none()
    if stock:
        db.query(Dividend).filter(Dividend.stock_id == stock.id).delete(synchronize_session=False)
        db.query(CorporateActionReview).filter(CorporateActionReview.stock_id == stock.id).delete(
            synchronize_session=False
        )
        db.delete(stock)
    db.query(DividendOverride).filter(
        DividendOverride.descrip_norm == normalize_descrip(TEST_DESCRIP)
    ).delete(synchronize_session=False)
    db.query(CorporateActionOverride).filter(
        CorporateActionOverride.descrip_norm == normalize_descrip(TEST_CA_DESCRIP)
    ).delete(synchronize_session=False)
    db.commit()


def test_summary_shape():
    client = TestClient(app)
    res = client.get("/api/dividends/summary")
    assert res.status_code == 200
    body = res.json()
    for key in (
        "dividends",
        "corporate_actions",
        "manual_review_pending",
        "fx_pending",
        "unresolved_counterparties",
        "dividend_overrides",
        "corporate_action_overrides",
    ):
        assert isinstance(body[key], int)
    assert isinstance(body["by_dividend_type"], list)
    assert isinstance(body["by_action_type"], list)


def test_types_lists_seeded_codes():
    client = TestClient(app)
    body = client.get("/api/dividends/types").json()
    assert "definitivo" in body["dividend_types"]
    assert "manual_review" in body["corporate_action_types"]


def test_create_manual_dividend_and_list_filter():
    client = TestClient(app)
    db = SessionLocal()
    try:
        _cleanup(db)

        res = client.post("/api/dividends", json={
            "nemo": TEST_NEMO,
            "tipo": "definitivo",
            "descrip_vc": TEST_DESCRIP,
            "fec_lim": TEST_FEC_LIM,
            "paid_amount": 10.0,
        })
        assert res.status_code == 201, res.text
        created = res.json()
        assert created["nemo"] == TEST_NEMO
        assert created["classification_source"] == "manual"
        assert created["source_file"] == "manual_ui"
        assert created["dedup_seq"] == 0

        # same natural key again -> dedup_seq increments instead of erroring
        res2 = client.post("/api/dividends", json={
            "nemo": TEST_NEMO,
            "tipo": "definitivo",
            "descrip_vc": TEST_DESCRIP,
            "fec_lim": TEST_FEC_LIM,
            "paid_amount": 0.5,
        })
        assert res2.status_code == 201, res2.text
        assert res2.json()["dedup_seq"] == 1

        listed = client.get(f"/api/dividends?nemo={TEST_NEMO}").json()
        assert listed["total"] == 2
        assert {r["dedup_seq"] for r in listed["rows"]} == {0, 1}
        assert all(r["tipo"] == "definitivo" for r in listed["rows"])

        # tipo filter excludes them
        none = client.get(f"/api/dividends?nemo={TEST_NEMO}&tipo=provisorio").json()
        assert none["total"] == 0
    finally:
        _cleanup(db)
        db.close()


def test_create_dividend_unknown_tipo_rejected():
    client = TestClient(app)
    res = client.post("/api/dividends", json={
        "nemo": TEST_NEMO,
        "tipo": "not_a_type",
        "descrip_vc": TEST_DESCRIP,
        "fec_lim": TEST_FEC_LIM,
    })
    assert res.status_code == 400


def test_dividend_override_roundtrip_normalizes_descrip():
    client = TestClient(app)
    db = SessionLocal()
    try:
        _cleanup(db)

        res = client.post("/api/dividends/overrides", json={
            "descrip": "  dividendo   def. apitest $ 10 ",
            "tipo_code": "reparto_capital",
            "note": "api test",
        })
        assert res.status_code == 201, res.text
        assert res.json()["descrip_norm"] == normalize_descrip(TEST_DESCRIP)

        listed = client.get("/api/dividends/overrides").json()
        assert any(o["descrip_norm"] == normalize_descrip(TEST_DESCRIP) for o in listed)

        res = client.delete(
            "/api/dividends/overrides", params={"descrip_norm": normalize_descrip(TEST_DESCRIP)}
        )
        assert res.status_code == 204
        listed = client.get("/api/dividends/overrides").json()
        assert not any(o["descrip_norm"] == normalize_descrip(TEST_DESCRIP) for o in listed)
    finally:
        _cleanup(db)
        db.close()


def test_corp_action_override_normalizes_counterparty():
    client = TestClient(app)
    db = SessionLocal()
    try:
        _cleanup(db)

        res = client.post("/api/dividends/corporate-actions/overrides", json={
            "descrip": TEST_CA_DESCRIP,
            "action_type_code": "exchange_other",
            "ratio_new": 1.0,
            "ratio_old": 1.0,
            "counterparty_nemo": "zz other",
        })
        assert res.status_code == 201, res.text
        assert res.json()["counterparty_nemo"] == "ZZ_OTHER"
    finally:
        _cleanup(db)
        db.close()


def test_review_corporate_action_marks_manual():
    client = TestClient(app)
    db = SessionLocal()
    try:
        _cleanup(db)

        stock = Stock(nemo=TEST_NEMO, start_date=date(1900, 1, 1), origin="manual")
        db.add(stock)
        db.flush()
        manual_review_id = (
            db.query(CorporateActionType.id).filter(CorporateActionType.code == "manual_review").scalar()
        )
        row = CorporateActionReview(
            stock_id=stock.id,
            action_type_id=manual_review_id,
            descrip_vc=TEST_CA_DESCRIP,
            fec_lim=date(2098, 6, 1),
            num_acc_ant=0,
            num_acc_der=0,
            num_acc_nue=0,
            source_file="apitest.json",
            captured_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        db.add(row)
        db.commit()
        action_id = row.id

        res = client.patch(f"/api/dividends/corporate-actions/{action_id}/review", json={
            "action_type": "spinoff",
            "ratio_new": 0.5,
            "ratio_old": 1.0,
            "counterparty_nemo": "zz other",
        })
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["action_type"] == "spinoff"
        assert body["classification_source"] == "manual"
        assert body["reviewed_at"] is not None
        assert body["counterparty_nemo"] == "ZZ_OTHER"

        # no longer surfaces in the pending queue
        pending = client.get(
            f"/api/dividends/corporate-actions?nemo={TEST_NEMO}&pending_only=true"
        ).json()
        assert pending["total"] == 0
    finally:
        _cleanup(db)
        db.close()


def test_review_unknown_action_404():
    client = TestClient(app)
    res = client.patch("/api/dividends/corporate-actions/999999999/review", json={})
    assert res.status_code == 404
