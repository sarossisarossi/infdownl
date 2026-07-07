from datetime import date

import pandas as pd

from app.db import SessionLocal
from app.models import Price, Stock
from app.store.bulletin_loader import load_bulletin_dataframe

# Synthetic tickers + a far-future date so this test never collides with the
# real historical archive backfilled into this same dev database (a real
# "AESGENER"/2018-02-01 fixture broke once the archive was actually loaded).
TEST_DATE = date(2099, 1, 1)
TEST_NEMOS = ["ZZTEST1", "ZZTEST2"]


def _fake_bulletin_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Fecha": [TEST_DATE, TEST_DATE],
            "Nemo": TEST_NEMOS,
            "Special": ["(I)", None],
            "Volumen": [1000, 2000],
            "Monto": [500000.0, 900000.0],
            "Mayor": [520.0, 460.0],
            "Menor": [480.0, 440.0],
            "Medio": [500.0, 450.0],
            "Cierre": [510.0, 450.0],
            "Cond": ["T", "T"],
            "Var": [1.5, -0.5],
        }
    )


def test_load_bulletin_dataframe_is_idempotent():
    df = _fake_bulletin_df()

    db = SessionLocal()
    try:
        result1 = load_bulletin_dataframe(db, df)
        assert result1["rows_upserted"] == len(df)
        assert result1["stocks_created"] == len(df)  # both tickers are new

        result2 = load_bulletin_dataframe(db, df)
        assert result2["rows_upserted"] == len(df)
        assert result2["stocks_created"] == 0  # tickers already exist from the first load

        stock_count = db.query(Stock).filter(Stock.nemo.in_(TEST_NEMOS)).count()
        assert stock_count == len(TEST_NEMOS)  # no duplicate stock rows from the second load

        price_count = db.query(Price).join(Stock).filter(Price.business_date == TEST_DATE).count()
        assert price_count == len(TEST_NEMOS)  # no duplicate price rows from the second load

        price = db.query(Price).join(Stock).filter(Stock.nemo == "ZZTEST1", Price.business_date == TEST_DATE).one()
        assert price.cierre == 510.0
        assert price.special == "(I)"
    finally:
        db.query(Price).filter(Price.business_date == TEST_DATE).delete(synchronize_session=False)
        db.query(Stock).filter(Stock.nemo.in_(TEST_NEMOS)).delete(synchronize_session=False)
        db.commit()
        db.close()
