"""Load a cleaned bulletin DataFrame (from app.extract.bulletin) into the
`stocks`/`prices` tables. Ports datappl's mastersql.py load functions
(loaddatafromtmptostockar + loaddatafromtmptomastesr), replacing the
tmpCarga staging table + separately-run SQL steps with one idempotent upsert.
"""

import math

import pandas as pd
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import Price, Stock


def _none_if_nan(value):
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def get_or_create_stocks(db: Session, df: pd.DataFrame) -> tuple[dict[str, int], int]:
    """Ensure every Nemo in df has a `stocks` row; return ({nemo: stock_id}, created_count).

    Mirrors mastersql.py's loaddatafromtmptostockar: new tickers are created
    with StartDate = the earliest date seen for them in this load.
    """
    nemos = df["Nemo"].unique().tolist()
    existing = {s.nemo: s.id for s in db.query(Stock).filter(Stock.nemo.in_(nemos)).all()}

    new_nemos = [n for n in nemos if n not in existing]
    if new_nemos:
        start_dates = df.groupby("Nemo")["Fecha"].min()
        for nemo in new_nemos:
            db.add(Stock(nemo=nemo, start_date=start_dates[nemo]))
        db.commit()
        existing.update({s.nemo: s.id for s in db.query(Stock).filter(Stock.nemo.in_(new_nemos)).all()})

    return existing, len(new_nemos)


def load_bulletin_dataframe(db: Session, df: pd.DataFrame) -> dict:
    """Upsert a cleaned bulletin DataFrame into `prices`, keyed by
    (business_date, stock_id) -- idempotent, safe to re-run for the same date.
    """
    if df.empty:
        return {"stocks_created": 0, "rows_upserted": 0}

    nemo_to_id, stocks_created = get_or_create_stocks(db, df)

    rows = [
        {
            "business_date": r.Fecha,
            "stock_id": nemo_to_id[r.Nemo],
            "special": _none_if_nan(r.Special),
            "volumen": _none_if_nan(r.Volumen),
            "monto": _none_if_nan(r.Monto),
            "mayor": _none_if_nan(r.Mayor),
            "menor": _none_if_nan(r.Menor),
            "medio": _none_if_nan(r.Medio),
            "cierre": _none_if_nan(r.Cierre),
            "cond": _none_if_nan(r.Cond),
            "var": _none_if_nan(r.Var),
        }
        for r in df.itertuples(index=False)
    ]

    stmt = pg_insert(Price).values(rows)
    update_cols = {c: stmt.excluded[c] for c in rows[0] if c not in ("business_date", "stock_id")}
    stmt = stmt.on_conflict_do_update(constraint="uq_price_date_stock", set_=update_cols)
    db.execute(stmt)
    db.commit()

    return {"stocks_created": stocks_created, "rows_upserted": len(rows)}
