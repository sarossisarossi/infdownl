from datetime import date, datetime, timezone

import pandas as pd

from app.db import SessionLocal
from app.extract.dividendos import normalize_descrip, normalize_nemo
from app.models import Dividend, DividendOverride, Stock
from app.store.dividendos_loader import (
    get_or_create_stocks_for_dividendos,
    load_dividends_dataframe,
)

# Synthetic ticker + far-future date so this test never collides with the
# real dividendosbolsa archive loaded into this same dev database.
TEST_NEMO = "ZZDIVTEST1"
TEST_FEC_LIM = date(2099, 1, 1)
TEST_DESCRIP = "DIVIDENDO DEF. TEST $ 10"


def _fake_dividends_df(paid_amount: float = 10.0, fec_pago=date(2099, 1, 10)) -> pd.DataFrame:
    return pd.DataFrame([{
        "nemo": TEST_NEMO,
        "nemo_norm": normalize_nemo(TEST_NEMO),
        "descrip_vc": TEST_DESCRIP,
        "descrip_norm": normalize_descrip(TEST_DESCRIP),
        "fec_lim": TEST_FEC_LIM,
        "fec_pago": fec_pago,
        "num_acc_ant": 0,
        "num_acc_der": 1000,
        "num_acc_nue": 0,
        "source_file": "ZZDIVTEST1.json",
        "captured_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "classification_source": "auto",
        "tipo": "definitivo",
        "declared_currency": "CLP",
        "declared_amount": paid_amount,
        "paid_amount": paid_amount,
        "fx_pending": False,
        "pre_ant_vc": 0.0,
        "pre_ex_vc": 0.0,
        "dedup_seq": 0,
    }])


def _cleanup(db):
    db.query(Dividend).filter(Dividend.descrip_vc == TEST_DESCRIP).delete(synchronize_session=False)
    db.query(DividendOverride).filter(
        DividendOverride.descrip_norm == normalize_descrip(TEST_DESCRIP)
    ).delete(synchronize_session=False)
    db.query(Stock).filter(Stock.nemo.in_([TEST_NEMO, normalize_nemo(TEST_NEMO), "ZZ_DIV_TEST"])).delete(
        synchronize_session=False
    )
    db.commit()


def test_load_dividends_dataframe_is_idempotent():
    db = SessionLocal()
    try:
        _cleanup(db)
        df = _fake_dividends_df()

        result1 = load_dividends_dataframe(db, df)
        assert result1["rows_upserted"] == 1
        assert result1["stocks_created"] == 1

        result2 = load_dividends_dataframe(db, df)
        assert result2["rows_upserted"] == 1
        assert result2["stocks_created"] == 0

        count = db.query(Dividend).filter(Dividend.descrip_vc == TEST_DESCRIP).count()
        assert count == 1

        # mutable field re-run semantics: a later load with a changed paid_amount updates the row
        df2 = _fake_dividends_df(paid_amount=99.0)
        load_dividends_dataframe(db, df2)
        row = db.query(Dividend).filter(Dividend.descrip_vc == TEST_DESCRIP).one()
        assert row.paid_amount == 99.0
    finally:
        _cleanup(db)
        db.close()


def test_load_dividends_dataframe_protects_manual_override_rows():
    db = SessionLocal()
    try:
        _cleanup(db)
        descrip_norm = normalize_descrip(TEST_DESCRIP)
        db.add(DividendOverride(
            descrip_norm=descrip_norm,
            tipo_code="reparto_capital",
            declared_currency="USD",
            declared_amount=42.0,
            note="test override",
        ))
        db.commit()

        df = _fake_dividends_df(paid_amount=10.0)
        load_dividends_dataframe(db, df)

        row = db.query(Dividend).filter(Dividend.descrip_vc == TEST_DESCRIP).one()
        assert row.classification_source == "manual"
        assert row.declared_currency == "USD"
        assert row.declared_amount == 42.0

        # a later run with different upstream data must NOT overwrite the manual row
        df2 = _fake_dividends_df(paid_amount=999.0)
        load_dividends_dataframe(db, df2)
        row = db.query(Dividend).filter(Dividend.descrip_vc == TEST_DESCRIP).one()
        assert row.paid_amount == 10.0
        assert row.declared_currency == "USD"
        assert row.classification_source == "manual"
    finally:
        _cleanup(db)
        db.close()


def test_get_or_create_stocks_for_dividendos_normalizes_space_underscore():
    db = SessionLocal()
    try:
        db.query(Stock).filter(Stock.nemo.in_(["ZZ_DIV_TEST"])).delete(synchronize_session=False)
        db.commit()

        ids1, created1 = get_or_create_stocks_for_dividendos(db, ["ZZ DIV TEST"])
        assert created1 == 1

        ids2, created2 = get_or_create_stocks_for_dividendos(db, ["ZZ_DIV_TEST"])
        assert created2 == 0
        assert ids1[normalize_nemo("ZZ DIV TEST")] == ids2[normalize_nemo("ZZ_DIV_TEST")]

        stock_count = db.query(Stock).filter(Stock.nemo == "ZZ_DIV_TEST").count()
        assert stock_count == 1
    finally:
        db.query(Stock).filter(Stock.nemo == "ZZ_DIV_TEST").delete(synchronize_session=False)
        db.commit()
        db.close()


def test_get_or_create_stocks_for_dividendos_auto_creates_with_origin():
    db = SessionLocal()
    try:
        db.query(Stock).filter(Stock.nemo == TEST_NEMO).delete(synchronize_session=False)
        db.commit()

        get_or_create_stocks_for_dividendos(db, [TEST_NEMO])
        stock = db.query(Stock).filter(Stock.nemo == TEST_NEMO).one()
        assert stock.origin == "auto_dividend"
        assert stock.start_date == date(1900, 1, 1)
    finally:
        db.query(Stock).filter(Stock.nemo == TEST_NEMO).delete(synchronize_session=False)
        db.commit()
        db.close()
