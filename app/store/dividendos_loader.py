"""Upsert app.extract.dividendos's two DataFrames into `dividends` /
`corporate_actions_review`, applying manual-override precedence and never
clobbering a row a human has already reclassified. Ports datappl's implicit
"one JSON file per ticker, full history each time" semantics into an
idempotent upsert, mirroring app.store.bulletin_loader's pattern.
"""

import math
from datetime import date, datetime, timezone

import pandas as pd
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.extract.dividendos import normalize_nemo
from app.store.stock_lookup import stocks_by_norm
from app.models import (
    CorporateActionOverride,
    CorporateActionReview,
    CorporateActionType,
    Dividend,
    DividendOverride,
    DividendSourceEmpty,
    RowClassificationOverride,
    DividendType,
    Stock,
)


def _none_if_nan(value):
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def get_or_create_stocks_for_dividendos(db: Session, nemos: list[str]) -> tuple[dict[str, int], int]:
    """nemos: raw 'own nemo' strings from the JSON rows (may use space or
    underscore). Returns ({normalize_nemo(nemo): stock_id}, created_count).

    Deliberately auto-creates missing stocks here (origin='auto_dividend'),
    reversing this archive's usual "never invent tickers" rule -- a
    confirmed, explicit decision, since every dividend/corporate-action row
    needs a stock_id FK. Matching normalizes space<->underscore both ways so
    a row's "LAS CONDES" correctly resolves against an existing "LAS_CONDES".
    """
    norm_to_raw = {normalize_nemo(n): n for n in nemos}
    existing = {k: v.id for k, v in stocks_by_norm(db).items()}

    new_norms = [n for n in norm_to_raw if n not in existing]
    if new_norms:
        for norm in new_norms:
            db.add(Stock(nemo=norm, start_date=date(1900, 1, 1), sector=None, origin="auto_dividend"))
        db.commit()
        existing.update({
            normalize_nemo(s.nemo): s.id
            for s in db.query(Stock).filter(Stock.nemo.in_(new_norms)).all()
        })

    return existing, len(new_norms)


def _type_code_maps(db: Session) -> tuple[dict[str, int], dict[str, int]]:
    div_types = {t.code: t.id for t in db.query(DividendType).all()}
    corp_types = {t.code: t.id for t in db.query(CorporateActionType).all()}
    return div_types, corp_types


def _apply_dividend_overrides(db: Session, df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    norms = df["descrip_norm"].unique().tolist()
    overrides = {
        o.descrip_norm: o
        for o in db.query(DividendOverride).filter(DividendOverride.descrip_norm.in_(norms))
    }
    if not overrides:
        return df
    df = df.copy()
    for i, row in df.iterrows():
        ov = overrides.get(row["descrip_norm"])
        if ov:
            df.at[i, "tipo"] = ov.tipo_code
            df.at[i, "declared_currency"] = ov.declared_currency
            df.at[i, "declared_amount"] = ov.declared_amount
            df.at[i, "classification_source"] = "manual"
    return df


def _apply_corp_action_overrides(db: Session, df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    norms = df["descrip_norm"].unique().tolist()
    overrides = {
        o.descrip_norm: o
        for o in db.query(CorporateActionOverride).filter(CorporateActionOverride.descrip_norm.in_(norms))
    }
    if not overrides:
        return df
    df = df.copy()
    for i, row in df.iterrows():
        ov = overrides.get(row["descrip_norm"])
        if ov:
            df.at[i, "action_type"] = ov.action_type_code
            df.at[i, "ratio_new"] = ov.ratio_new
            df.at[i, "ratio_old"] = ov.ratio_old
            df.at[i, "counterparty_nemo"] = ov.counterparty_nemo
            df.at[i, "classification_source"] = "manual"
    return df


def load_dividends_dataframe(db: Session, df: pd.DataFrame) -> dict:
    if df.empty:
        return {"stocks_created": 0, "rows_upserted": 0, "manual_review": 0}

    nemo_to_id, stocks_created = get_or_create_stocks_for_dividendos(db, df["nemo"].unique().tolist())
    div_types, _ = _type_code_maps(db)
    df = _apply_dividend_overrides(db, df)

    rows = [
        {
            "stock_id": nemo_to_id[r.nemo_norm],
            "tipo_id": div_types[r.tipo],
            "descrip_vc": r.descrip_vc,
            "fec_lim": r.fec_lim,
            "fec_pago": _none_if_nan(r.fec_pago),
            "declared_currency": _none_if_nan(r.declared_currency),
            "declared_amount": _none_if_nan(r.declared_amount),
            "paid_amount": _none_if_nan(r.paid_amount),
            "fx_pending": bool(r.fx_pending),
            "num_acc_ant": int(r.num_acc_ant),
            "num_acc_der": int(r.num_acc_der),
            "num_acc_nue": int(r.num_acc_nue),
            "pre_ant_vc": float(r.pre_ant_vc),
            "pre_ex_vc": float(r.pre_ex_vc),
            "dedup_seq": int(r.dedup_seq),
            "source_file": r.source_file,
            "captured_at": r.captured_at,
            "classification_source": r.classification_source,
        }
        for r in df.itertuples(index=False)
    ]

    stmt = pg_insert(Dividend).values(rows)
    mutable_cols = [
        c for c in rows[0]
        if c not in ("stock_id", "fec_lim", "descrip_vc", "dedup_seq", "tipo_id", "classification_source")
    ]
    update_cols = {c: stmt.excluded[c] for c in mutable_cols}
    stmt = stmt.on_conflict_do_update(
        constraint="uq_dividend_natural_key",
        set_=update_cols,
        where=(Dividend.classification_source != "manual"),
    )
    db.execute(stmt)
    db.commit()

    return {
        "stocks_created": stocks_created,
        "rows_upserted": len(rows),
        "manual_review": sum(1 for r in rows if r["classification_source"] == "manual"),
    }


def load_corporate_actions_dataframe(db: Session, df: pd.DataFrame) -> dict:
    if df.empty:
        return {"stocks_created": 0, "rows_upserted": 0, "manual_review": 0}

    nemo_to_id, stocks_created = get_or_create_stocks_for_dividendos(db, df["nemo"].unique().tolist())
    _, corp_types = _type_code_maps(db)
    df = _apply_corp_action_overrides(db, df)
    manual_review_count = int((df["action_type"] == "manual_review").sum())

    rows = [
        {
            "stock_id": nemo_to_id[r.nemo_norm],
            "action_type_id": corp_types[r.action_type],
            "descrip_vc": r.descrip_vc,
            "fec_lim": r.fec_lim,
            "dedup_seq": int(r.dedup_seq),
            "fec_pago": _none_if_nan(r.fec_pago),
            "ratio_new": _none_if_nan(r.ratio_new),
            "ratio_old": _none_if_nan(r.ratio_old),
            "counterparty_nemo": _none_if_nan(r.counterparty_nemo),
            "num_acc_ant": int(r.num_acc_ant),
            "num_acc_der": int(r.num_acc_der),
            "num_acc_nue": int(r.num_acc_nue),
            "source_file": r.source_file,
            "captured_at": r.captured_at,
            "classification_source": r.classification_source,
        }
        for r in df.itertuples(index=False)
    ]

    stmt = pg_insert(CorporateActionReview).values(rows)
    mutable_cols = [
        c for c in rows[0]
        if c not in ("stock_id", "fec_lim", "descrip_vc", "dedup_seq")
    ]
    update_cols = {c: stmt.excluded[c] for c in mutable_cols}
    stmt = stmt.on_conflict_do_update(
        constraint="uq_corp_action_natural_key",
        set_=update_cols,
        where=(CorporateActionReview.classification_source != "manual"),
    )
    db.execute(stmt)
    db.commit()

    return {
        "stocks_created": stocks_created,
        "rows_upserted": len(rows),
        "manual_review": manual_review_count,
    }



def record_empty_sources(db: Session, empty_sources: list[dict], nemos_with_data: set[str]) -> dict:
    """Upserts captures with an empty payload into dividend_source_empty, so
    the capture step can skip those tickers. A ticker that has a non-empty
    capture in this run is removed from the table instead."""
    now = datetime.now(timezone.utc)
    to_record = [e for e in empty_sources if e["nemo"] not in nemos_with_data]

    cleared = db.query(DividendSourceEmpty).filter(DividendSourceEmpty.nemo.in_(nemos_with_data)).delete(
        synchronize_session=False
    ) if nemos_with_data else 0

    if to_record:
        rows = [{**e, "reason": "empty_payload", "recorded_at": now} for e in to_record]
        stmt = pg_insert(DividendSourceEmpty).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[DividendSourceEmpty.nemo],
            set_={
                "source_file": stmt.excluded.source_file,
                "page_url": stmt.excluded.page_url,
                "request_url": stmt.excluded.request_url,
                "captured_at": stmt.excluded.captured_at,
                "reason": stmt.excluded.reason,
                "recorded_at": stmt.excluded.recorded_at,
            },
        )
        db.execute(stmt)
    db.commit()
    return {"recorded": len(to_record), "cleared": cleared}


def load_row_exclusions(db: Session) -> dict[str, set]:
    """Excluded rows, grouped by the table they belong to, as
    {target_table: {(nemo_norm, descrip_norm, fec_lim), ...}}."""
    out: dict[str, set] = {}
    for o in db.query(RowClassificationOverride).filter(RowClassificationOverride.action == "exclude"):
        out.setdefault(o.target_table, set()).add((o.nemo, o.descrip_norm, o.fec_lim))
    return out
