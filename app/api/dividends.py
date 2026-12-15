"""Read/manage endpoints for the dividendos data loaded by
app.store.dividendos_loader: browse dividends, surface special cases
(manual_review corporate actions, fx-pending rows, unresolved counterparty
nemos), and persist manual corrections either row-level (survives reloads via
classification_source='manual') or as descrip_norm-keyed overrides (applied on
every reload).
"""

import csv
import io
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.api.schemas import (
    CorporateActionListOut,
    CorporateActionOut,
    CorporateActionOverrideIn,
    CorporateActionOverrideOut,
    CorporateActionReviewRequest,
    DividendCreate,
    DividendListOut,
    DividendOut,
    DividendOverrideIn,
    DividendOverrideOut,
    DividendsSummary,
    TypeCount,
)
from app.db import get_db
from app.extract.dividendos import normalize_descrip, normalize_nemo
from app.models import (
    CorporateActionOverride,
    DividendChangeLog,
    RowClassificationOverride,
    CorporateActionReview,
    CorporateActionType,
    Dividend,
    DividendOverride,
    DividendType,
    Stock,
)

from app.store.stock_lookup import find_stock
from app.store.manual_validation import (
    ManualInputError,
    validate_corporate_action,
    validate_dividend,
    validate_nemo,
)

router = APIRouter()

MAX_LIST_LIMIT = 10000


def _stock_ids_for(db: Session, nemo: str) -> list[int]:
    """Stock ids whose ticker matches `nemo` after normalization. Stored
    tickers can contain a space (e.g. 'SM-CHILE B'), which normalize_nemo
    turns into '_', so compare both sides normalized."""
    def loose(x: str) -> str:
        return "".join(ch for ch in x.upper() if ch.isalnum())
    target = loose(nemo)
    return [sid for sid, n in db.query(Stock.id, Stock.nemo) if loose(n) == target]


def _stock_nemo_set(db: Session) -> set[str]:
    return {normalize_nemo(nemo) for (nemo,) in db.query(Stock.nemo)}


def _dividend_type_id(db: Session, code: str) -> int:
    t = db.query(DividendType).filter(DividendType.code == code).one_or_none()
    if t is None:
        raise HTTPException(status_code=400, detail=f"unknown dividend type: {code}")
    return t.id


def _corp_action_type_id(db: Session, code: str) -> int:
    t = db.query(CorporateActionType).filter(CorporateActionType.code == code).one_or_none()
    if t is None:
        raise HTTPException(status_code=400, detail=f"unknown corporate action type: {code}")
    return t.id


@router.get("/dividends/summary", response_model=DividendsSummary)
def dividends_summary(db: Session = Depends(get_db)):
    manual_review_id = (
        db.query(CorporateActionType.id).filter(CorporateActionType.code == "manual_review").scalar()
    )

    nemos = _stock_nemo_set(db)
    excl_corp = _excluded_keys(db, "corporate_actions_review")

    def is_excluded(nemo: str, descrip: str, fec_lim) -> bool:
        return (normalize_nemo(nemo), normalize_descrip(descrip), fec_lim) in excl_corp

    # Excluded rows (row_classification_override) are hidden everywhere, so they
    # do not count as pending either.
    unresolved = sum(
        1
        for counterparty, nemo, descrip, fec_lim in db.query(
            CorporateActionReview.counterparty_nemo, Stock.nemo,
            CorporateActionReview.descrip_vc, CorporateActionReview.fec_lim,
        ).join(Stock, Stock.id == CorporateActionReview.stock_id).filter(
            CorporateActionReview.counterparty_nemo.isnot(None)
        )
        if normalize_nemo(counterparty) not in nemos and not is_excluded(nemo, descrip, fec_lim)
    )
    manual_review_pending = sum(
        1
        for nemo, descrip, fec_lim in db.query(
            Stock.nemo, CorporateActionReview.descrip_vc, CorporateActionReview.fec_lim
        ).join(Stock, Stock.id == CorporateActionReview.stock_id).filter(
            CorporateActionReview.action_type_id == manual_review_id,
            CorporateActionReview.reviewed_at.is_(None),
        )
        if not is_excluded(nemo, descrip, fec_lim)
    )

    by_div_type = (
        db.query(DividendType.code, func.count(Dividend.id))
        .join(Dividend, Dividend.tipo_id == DividendType.id)
        .group_by(DividendType.code)
        .order_by(func.count(Dividend.id).desc())
        .all()
    )
    by_action_type = (
        db.query(CorporateActionType.code, func.count(CorporateActionReview.id))
        .join(CorporateActionReview, CorporateActionReview.action_type_id == CorporateActionType.id)
        .group_by(CorporateActionType.code)
        .order_by(func.count(CorporateActionReview.id).desc())
        .all()
    )

    return DividendsSummary(
        dividends=db.query(func.count(Dividend.id)).scalar(),
        corporate_actions=db.query(func.count(CorporateActionReview.id)).scalar(),
        manual_review_pending=manual_review_pending,
        fx_pending=db.query(func.count(Dividend.id)).filter(Dividend.fx_pending.is_(True)).scalar(),
        unresolved_counterparties=unresolved,
        dividend_overrides=db.query(func.count(DividendOverride.descrip_norm)).scalar(),
        corporate_action_overrides=db.query(func.count(CorporateActionOverride.descrip_norm)).scalar(),
        by_dividend_type=[TypeCount(code=c, count=n) for c, n in by_div_type],
        by_action_type=[TypeCount(code=c, count=n) for c, n in by_action_type],
    )


@router.get("/dividends/stocks", response_model=list[str])
def dividend_stocks(db: Session = Depends(get_db)):
    """Every ticker that has at least one dividend or corporate-action row."""
    div_ids = db.query(Dividend.stock_id).distinct()
    corp_ids = db.query(CorporateActionReview.stock_id).distinct()
    ids = {i for (i,) in div_ids} | {i for (i,) in corp_ids}
    return sorted(nemo for (nemo,) in db.query(Stock.nemo).filter(Stock.id.in_(ids)).order_by(Stock.nemo))


@router.get("/dividends/nemos", response_model=list[str])
def dividend_nemos(db: Session = Depends(get_db)):
    rows = (
        db.query(Stock.nemo)
        .join(Dividend, Dividend.stock_id == Stock.id)
        .distinct()
        .order_by(Stock.nemo)
        .all()
    )
    return [nemo for (nemo,) in rows]


@router.get("/dividends/types", response_model=dict[str, list[str]])
def dividend_types(db: Session = Depends(get_db)):
    return {
        "dividend_types": [t.code for t in db.query(DividendType).order_by(DividendType.code)],
        "corporate_action_types": [
            t.code for t in db.query(CorporateActionType).order_by(CorporateActionType.code)
        ],
    }


def _dividend_query(
    db: Session,
    nemo: str | None,
    tipo: str | None,
    date_from: date | None,
    date_to: date | None,
    fx_pending: bool | None,
    source: str | None,
):
    query = (
        db.query(Dividend, Stock.nemo, DividendType.code)
        .join(Stock, Stock.id == Dividend.stock_id)
        .join(DividendType, DividendType.id == Dividend.tipo_id)
    )
    if nemo:
        query = query.filter(Stock.id.in_(_stock_ids_for(db, nemo)))
    if tipo:
        query = query.filter(DividendType.code == tipo)
    if date_from:
        query = query.filter(Dividend.fec_lim >= date_from)
    if date_to:
        query = query.filter(Dividend.fec_lim <= date_to)
    if fx_pending is not None:
        query = query.filter(Dividend.fx_pending.is_(fx_pending))
    if source:
        query = query.filter(Dividend.classification_source == source)
    return query


@router.get("/dividends", response_model=DividendListOut)
def list_dividends(
    nemo: str | None = None,
    tipo: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    fx_pending: bool | None = None,
    source: str | None = None,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    limit = min(limit, MAX_LIST_LIMIT)
    query = _dividend_query(db, nemo, tipo, date_from, date_to, fx_pending, source)

    total = query.count()
    rows = (
        query.order_by(Dividend.fec_lim.desc(), Stock.nemo, Dividend.dedup_seq)
        .offset(offset)
        .limit(limit)
        .all()
    )
    excl_div = _excluded_keys(db, "dividends")
    return DividendListOut(
        total=total,
        rows=[
            DividendOut(
                id=d.id,
                excluded=(normalize_nemo(stock_nemo), normalize_descrip(d.descrip_vc), d.fec_lim) in excl_div,
                nemo=stock_nemo,
                tipo=tipo_code,
                descrip_vc=d.descrip_vc,
                fec_lim=d.fec_lim,
                fec_pago=d.fec_pago,
                declared_currency=d.declared_currency,
                declared_amount=d.declared_amount,
                paid_amount=d.paid_amount,
                fx_pending=d.fx_pending,
                num_acc_ant=d.num_acc_ant,
                num_acc_der=d.num_acc_der,
                num_acc_nue=d.num_acc_nue,
                pre_ant_vc=d.pre_ant_vc,
                pre_ex_vc=d.pre_ex_vc,
                dedup_seq=d.dedup_seq,
                source_file=d.source_file,
                classification_source=d.classification_source,
            )
            for d, stock_nemo, tipo_code in rows
        ],
    )


EXPORT_CSV_COLUMNS = [
    "id", "nemo", "fec_lim", "fec_pago", "tipo", "descrip_vc", "declared_currency", "declared_amount",
    "paid_amount", "fx_pending", "num_acc_ant", "num_acc_der", "num_acc_nue", "pre_ant_vc",
    "pre_ex_vc", "dedup_seq", "source_file", "classification_source",
]


@router.get("/dividends/export.csv")
def export_dividends_csv(
    nemo: str | None = None,
    tipo: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    fx_pending: bool | None = None,
    source: str | None = None,
    db: Session = Depends(get_db),
):
    """All dividend rows matching the filters, as a CSV download. Same
    filters and columns as the dividends page's Export CSV button, but
    without the 10,000-row page limit."""
    query = _dividend_query(db, nemo, tipo, date_from, date_to, fx_pending, source)
    return _dividends_csv(query, nemo, db=db)


@router.get("/dividends/mr/export.csv")
def export_manual_review_dividends_csv(
    nemo: str | None = None,
    tipo: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    """Dividends that need a look: type 'generico' (no type word in the
    source) or classified manually, as a CSV download."""
    query = _dividend_query(db, nemo, tipo, date_from, date_to, None, None).filter(
        or_(DividendType.code == "generico", Dividend.classification_source == "manual")
    )
    return _dividends_csv(query, nemo, "dividends_mr", db=db)


def _dividends_csv(query, nemo: str | None, base_name: str = "dividends", db: Session | None = None) -> Response:
    rows = query.order_by(Dividend.fec_lim.desc(), Stock.nemo, Dividend.dedup_seq).all()
    if db is not None:
        excluded = _excluded_keys(db, "dividends")
        rows = [r for r in rows if (normalize_nemo(r[1]), normalize_descrip(r[0].descrip_vc), r[0].fec_lim) not in excluded]

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(EXPORT_CSV_COLUMNS)
    for d, stock_nemo, tipo_code in rows:
        writer.writerow([
            d.id, stock_nemo, d.fec_lim, d.fec_pago or "", tipo_code, d.descrip_vc,
            d.declared_currency or "", "" if d.declared_amount is None else d.declared_amount,
            "" if d.paid_amount is None else d.paid_amount, d.fx_pending,
            d.num_acc_ant, d.num_acc_der, d.num_acc_nue, d.pre_ant_vc, d.pre_ex_vc,
            d.dedup_seq, d.source_file, d.classification_source,
        ])

    filename = f"{base_name}{'_' + normalize_nemo(nemo) if nemo else ''}.csv"
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


CORP_EXPORT_CSV_COLUMNS = [
    "id", "nemo", "action_type", "descrip_vc", "fec_lim", "fec_pago", "ratio_new", "ratio_old",
    "counterparty_nemo", "num_acc_ant", "num_acc_der", "num_acc_nue", "dedup_seq",
    "source_file", "captured_at", "classification_source", "reviewed_at",
]


@router.get("/dividends/corporate-actions/mr/export.csv")
def export_manual_review_csv(nemo: str | None = None, db: Session = Depends(get_db)):
    """Corporate actions classified manual_review, as a CSV download."""
    return _corporate_actions_csv(db, nemo, "manual_review")


@router.get("/dividends/corporate-actions/export.csv")
def export_corporate_actions_csv(
    nemo: str | None = None,
    action_type: str | None = None,
    db: Session = Depends(get_db),
):
    """Corporate actions as a CSV download. All types unless action_type is given."""
    return _corporate_actions_csv(db, nemo, action_type)


def _corporate_actions_csv(db: Session, nemo: str | None, action_type: str | None) -> Response:
    query = (
        db.query(CorporateActionReview, Stock.nemo, CorporateActionType.code)
        .join(Stock, Stock.id == CorporateActionReview.stock_id)
        .join(CorporateActionType, CorporateActionType.id == CorporateActionReview.action_type_id)
    )
    if nemo:
        query = query.filter(Stock.id.in_(_stock_ids_for(db, nemo)))
    if action_type:
        query = query.filter(CorporateActionType.code == action_type)
    rows = query.order_by(CorporateActionReview.fec_lim.desc(), Stock.nemo, CorporateActionReview.dedup_seq).all()
    excluded = _excluded_keys(db, "corporate_actions_review")
    rows = [r for r in rows if (normalize_nemo(r[1]), normalize_descrip(r[0].descrip_vc), r[0].fec_lim) not in excluded]

    def blank(v):
        return "" if v is None else v

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CORP_EXPORT_CSV_COLUMNS)
    for r, stock_nemo, code in rows:
        writer.writerow([
            r.id, stock_nemo, code, r.descrip_vc, r.fec_lim, blank(r.fec_pago), blank(r.ratio_new),
            blank(r.ratio_old), blank(r.counterparty_nemo), r.num_acc_ant, r.num_acc_der, r.num_acc_nue,
            r.dedup_seq, r.source_file, r.captured_at.isoformat() if r.captured_at else "",
            r.classification_source, blank(r.reviewed_at.isoformat() if r.reviewed_at else None),
        ])

    suffix = f"_{action_type}" if action_type else "_all"
    filename = f"corporate_actions{suffix}{'_' + normalize_nemo(nemo) if nemo else ''}.csv"
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class DividendTipoIn(BaseModel):
    tipo: str
    note: str | None = None


@router.patch("/dividends/{dividend_id}/tipo")
def set_dividend_tipo(dividend_id: int, body: DividendTipoIn, db: Session = Depends(get_db)):
    """Set the type of one dividend row after manual review. The row is marked
    classification_source='manual' (reloads never overwrite it) and a
    dividend_change_log entry is written."""
    row = db.get(Dividend, dividend_id)
    if row is None:
        raise HTTPException(status_code=404, detail="dividend not found")
    new_tipo_id = _dividend_type_id(db, body.tipo)
    old = db.get(DividendType, row.tipo_id).code
    nemo = db.get(Stock, row.stock_id).nemo
    now = datetime.utcnow()
    row.tipo_id = new_tipo_id
    row.classification_source = "manual"
    row.reviewed_at = now
    db.add(DividendChangeLog(
        target_table="dividends", target_nemo=nemo, target_descrip=row.descrip_vc,
        effective_date=row.fec_lim, change_type="set_tipo", old_value=old, new_value=body.tipo,
        note=body.note or f"Revisión manual, dividend id {row.id}",
    ))
    db.commit()
    return {"id": row.id, "nemo": nemo, "fec_lim": row.fec_lim, "descrip_vc": row.descrip_vc,
            "tipo_old": old, "tipo_new": body.tipo, "classification_source": "manual"}


class DividendCurrencyIn(BaseModel):
    declared_currency: str
    note: str | None = None


@router.patch("/dividends/{dividend_id}/currency")
def set_dividend_currency(dividend_id: int, body: DividendCurrencyIn, db: Session = Depends(get_db)):
    """Set the declared currency of one dividend after manual review (for rows
    whose description has no currency symbol). Marked manual and logged."""
    row = db.get(Dividend, dividend_id)
    if row is None:
        raise HTTPException(status_code=404, detail="dividend not found")
    old = row.declared_currency
    nemo = db.get(Stock, row.stock_id).nemo
    row.declared_currency = body.declared_currency.upper()
    row.classification_source = "manual"
    row.reviewed_at = datetime.utcnow()
    db.add(DividendChangeLog(
        target_table="dividends", target_nemo=nemo, target_descrip=row.descrip_vc,
        effective_date=row.fec_lim, change_type="set_currency", old_value=old or "(vacía)",
        new_value=row.declared_currency, note=body.note or f"Revisión manual, dividend id {row.id}",
    ))
    db.commit()
    return {"id": row.id, "nemo": nemo, "fec_lim": row.fec_lim, "currency_old": old,
            "currency_new": row.declared_currency, "classification_source": "manual"}


class DividendAmountIn(BaseModel):
    declared_amount: float | None = None  # if omitted, the paid_amount of the row is used
    note: str | None = None


@router.patch("/dividends/{dividend_id}/declared-amount")
def set_dividend_declared_amount(dividend_id: int, body: DividendAmountIn, db: Session = Depends(get_db)):
    """Set the declared amount of one dividend after manual review. If no amount
    is given, the row's paid_amount is copied (use when the paid amount is
    already in the declared currency). Marked manual and logged."""
    row = db.get(Dividend, dividend_id)
    if row is None:
        raise HTTPException(status_code=404, detail="dividend not found")
    amount = body.declared_amount if body.declared_amount is not None else row.paid_amount
    if amount is None:
        raise HTTPException(status_code=400, detail="no amount given and the row has no paid_amount")
    old = row.declared_amount
    nemo = db.get(Stock, row.stock_id).nemo
    row.declared_amount = amount
    row.classification_source = "manual"
    row.reviewed_at = datetime.utcnow()
    db.add(DividendChangeLog(
        target_table="dividends", target_nemo=nemo, target_descrip=row.descrip_vc,
        effective_date=row.fec_lim, change_type="set_declared_amount",
        old_value="(vacío)" if old is None else str(old), new_value=str(amount),
        note=body.note or f"Revisión manual, dividend id {row.id}",
    ))
    db.commit()
    return {"id": row.id, "nemo": nemo, "fec_lim": row.fec_lim, "declared_amount_old": old,
            "declared_amount_new": amount, "classification_source": "manual"}


@router.post("/dividends", response_model=DividendOut, status_code=201)
def create_dividend(body: DividendCreate, db: Session = Depends(get_db)):
    tipo_id = _dividend_type_id(db, body.tipo)
    try:
        v = validate_dividend(
            nemo=body.nemo, descrip=body.descrip_vc, fec_lim=body.fec_lim, fec_pago=body.fec_pago,
            declared_currency=body.declared_currency, declared_amount=body.declared_amount,
            paid_amount=body.paid_amount,
        )
    except ManualInputError as e:
        raise HTTPException(status_code=400, detail=str(e))

    norm = v["nemo"]
    stock = find_stock(db, norm)
    if stock is None:
        stock = Stock(nemo=norm, start_date=date(1900, 1, 1), sector=None, origin="manual")
        db.add(stock)
        db.flush()

    descrip = v["descrip"]
    if not body.allow_duplicate and stock.id is not None:
        same = db.query(Dividend).filter(
            Dividend.stock_id == stock.id, Dividend.fec_lim == body.fec_lim, Dividend.descrip_vc == descrip,
            Dividend.tipo_id == tipo_id, Dividend.fec_pago.is_(body.fec_pago) if body.fec_pago is None
            else Dividend.fec_pago == body.fec_pago,
        ).all()
        if any(_same_num(d.declared_amount, v["declared_amount"]) and d.declared_currency == v["declared_currency"]
               and _same_num(d.paid_amount, v["paid_amount"]) for d in same):
            raise HTTPException(
                status_code=409,
                detail=f"ya existe un dividendo idéntico de {stock.nemo} ({body.fec_lim}, {descrip}); "
                       "si es otro pago idéntico, marque 'es otro pago idéntico'",
            )
    max_seq = (
        db.query(func.max(Dividend.dedup_seq))
        .filter(
            Dividend.stock_id == stock.id,
            Dividend.fec_lim == body.fec_lim,
            Dividend.descrip_vc == descrip,
        )
        .scalar()
    )
    dividend = Dividend(
        stock_id=stock.id,
        tipo_id=tipo_id,
        descrip_vc=descrip,
        fec_lim=body.fec_lim,
        fec_pago=body.fec_pago,
        declared_currency=v["declared_currency"],
        declared_amount=v["declared_amount"],
        paid_amount=v["paid_amount"],
        fx_pending=body.fx_pending,
        num_acc_ant=body.num_acc_ant,
        num_acc_der=body.num_acc_der,
        num_acc_nue=body.num_acc_nue,
        pre_ant_vc=body.pre_ant_vc,
        pre_ex_vc=body.pre_ex_vc,
        dedup_seq=0 if max_seq is None else max_seq + 1,
        source_file="manual_ui",
        captured_at=datetime.utcnow(),
        classification_source="manual",
        reviewed_at=datetime.utcnow(),
    )
    db.add(dividend)
    db.add(DividendChangeLog(
        target_table="dividends", target_nemo=stock.nemo, target_descrip=descrip,
        effective_date=body.fec_lim, change_type="add_row", old_value=None,
        new_value=(
            f"{body.tipo}; declarado {v['declared_amount']} {v['declared_currency']}; "
            f"pagado CLP {v['paid_amount']}; dedup_seq {dividend.dedup_seq}"
        ),
        note="Alta manual de dividendo",
    ))
    db.commit()
    db.refresh(dividend)
    return DividendOut(
        id=dividend.id,
        nemo=stock.nemo,
        tipo=body.tipo,
        descrip_vc=dividend.descrip_vc,
        fec_lim=dividend.fec_lim,
        fec_pago=dividend.fec_pago,
        declared_currency=dividend.declared_currency,
        declared_amount=dividend.declared_amount,
        paid_amount=dividend.paid_amount,
        fx_pending=dividend.fx_pending,
        num_acc_ant=dividend.num_acc_ant,
        num_acc_der=dividend.num_acc_der,
        num_acc_nue=dividend.num_acc_nue,
        pre_ant_vc=dividend.pre_ant_vc,
        pre_ex_vc=dividend.pre_ex_vc,
        dedup_seq=dividend.dedup_seq,
        source_file=dividend.source_file,
        classification_source=dividend.classification_source,
    )


def _corp_action_out(
    row: CorporateActionReview, nemo: str, code: str, stock_nemos: set[str], excluded: bool = False
) -> CorporateActionOut:
    resolved = (
        row.counterparty_nemo is not None and normalize_nemo(row.counterparty_nemo) in stock_nemos
    )
    return CorporateActionOut(
        id=row.id,
        nemo=nemo,
        action_type=code,
        descrip_vc=row.descrip_vc,
        fec_lim=row.fec_lim,
        fec_pago=row.fec_pago,
        ratio_new=row.ratio_new,
        ratio_old=row.ratio_old,
        counterparty_nemo=row.counterparty_nemo,
        counterparty_resolved=resolved,
        classification_source=row.classification_source,
        reviewed_at=row.reviewed_at,
        source_file=row.source_file,
        num_acc_ant=row.num_acc_ant,
        num_acc_der=row.num_acc_der,
        num_acc_nue=row.num_acc_nue,
        dedup_seq=row.dedup_seq,
        captured_at=row.captured_at,
        excluded=excluded,
    )


@router.get("/dividends/corporate-actions", response_model=CorporateActionListOut)
def list_corporate_actions(
    nemo: str | None = None,
    action_type: str | None = None,
    pending_only: bool = False,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    limit = min(limit, MAX_LIST_LIMIT)
    query = (
        db.query(CorporateActionReview, Stock.nemo, CorporateActionType.code)
        .join(Stock, Stock.id == CorporateActionReview.stock_id)
        .join(CorporateActionType, CorporateActionType.id == CorporateActionReview.action_type_id)
    )
    if nemo:
        query = query.filter(Stock.id.in_(_stock_ids_for(db, nemo)))
    if action_type:
        query = query.filter(CorporateActionType.code == action_type)

    stock_nemos = _stock_nemo_set(db)
    excl_corp = _excluded_keys(db, "corporate_actions_review")

    def corp_out(r, stock_nemo, code):
        key = (normalize_nemo(stock_nemo), normalize_descrip(r.descrip_vc), r.fec_lim)
        return _corp_action_out(r, stock_nemo, code, stock_nemos, excluded=key in excl_corp)

    if pending_only:
        # "Needs attention" = not yet reviewed AND (classified manual_review
        # OR has a counterparty symbol that doesn't resolve to a stock).
        # Counterparty resolution needs normalize_nemo, so filter in Python.
        rows = query.filter(CorporateActionReview.reviewed_at.is_(None)).order_by(
            CorporateActionReview.fec_lim.desc()
        ).all()
        out = [corp_out(r, stock_nemo, code) for r, stock_nemo, code in rows]
        out = [
            o for o in out
            if not o.excluded
            and (
                o.action_type == "manual_review"
                or (o.counterparty_nemo is not None and not o.counterparty_resolved)
            )
        ]
        return CorporateActionListOut(total=len(out), rows=out[offset : offset + limit])

    total = query.count()
    rows = (
        query.order_by(CorporateActionReview.fec_lim.desc(), Stock.nemo)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return CorporateActionListOut(
        total=total,
        rows=[corp_out(r, stock_nemo, code) for r, stock_nemo, code in rows],
    )


@router.patch("/dividends/corporate-actions/{action_id}/review", response_model=CorporateActionOut)
def review_corporate_action(
    action_id: int, body: CorporateActionReviewRequest, db: Session = Depends(get_db)
):
    row = db.get(CorporateActionReview, action_id)
    if row is None:
        raise HTTPException(status_code=404, detail="corporate action not found")

    stock_nemo = db.get(Stock, row.stock_id).nemo
    old_code = db.get(CorporateActionType, row.action_type_id).code
    old_state = f"{old_code}; contraparte {row.counterparty_nemo}; ratio {row.ratio_new} / {row.ratio_old}"

    if body.action_type is not None:
        row.action_type_id = _corp_action_type_id(db, body.action_type)
    if body.ratio_new is not None:
        row.ratio_new = body.ratio_new
    if body.ratio_old is not None:
        row.ratio_old = body.ratio_old
    if body.counterparty_nemo is not None:
        # An empty string clears the counterparty (e.g. a word of the text that
        # was taken for a ticker); omitting the field leaves it unchanged.
        row.counterparty_nemo = normalize_nemo(body.counterparty_nemo) if body.counterparty_nemo.strip() else None
    row.classification_source = "manual"
    row.reviewed_at = datetime.utcnow()

    new_code = db.get(CorporateActionType, row.action_type_id).code
    db.add(DividendChangeLog(
        target_table="corporate_actions_review", target_nemo=stock_nemo, target_descrip=row.descrip_vc,
        effective_date=row.fec_lim, change_type="review", old_value=old_state,
        new_value=f"{new_code}; contraparte {row.counterparty_nemo}; ratio {row.ratio_new} / {row.ratio_old}",
        note=f"Revisión manual desde la interfaz, corporate action id {row.id}",
    ))
    db.commit()
    db.refresh(row)

    nemo = db.get(Stock, row.stock_id).nemo
    code = db.get(CorporateActionType, row.action_type_id).code
    return _corp_action_out(row, nemo, code, _stock_nemo_set(db))


class StockCreate(BaseModel):
    nemo: str
    start_date: date | None = None
    note: str | None = None


@router.post("/dividends/stocks", status_code=201)
def create_stock(body: StockCreate, db: Session = Depends(get_db)):
    """Add a ticker by hand (e.g. an -OSA instrument that no bulletin carries).
    Marked origin='manual_added' to tell it apart from tickers created by the
    loaders, and logged in dividend_change_log ('add_stock')."""
    try:
        nemo = validate_nemo(body.nemo)
    except ManualInputError as e:
        raise HTTPException(status_code=400, detail=str(e))
    existing = find_stock(db, nemo)
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"stock already exists: {existing.nemo}")
    start = body.start_date or date(1900, 1, 1)
    stock = Stock(nemo=nemo, start_date=start, sector=None, origin="manual_added")
    db.add(stock)
    db.add(DividendChangeLog(
        target_table="stocks", target_nemo=nemo, target_descrip=nemo, effective_date=start,
        change_type="add_stock", old_value=None, new_value="origin manual_added",
        note=body.note or "Alta manual de ticker",
    ))
    db.commit()
    db.refresh(stock)
    return {"id": stock.id, "nemo": stock.nemo, "start_date": stock.start_date, "origin": stock.origin}


MANUAL_SOURCE = "manual_ui"


@router.get("/dividends/manual-entries")
def manual_entries(db: Session = Depends(get_db)):
    """Lo ingresado desde la interfaz (con id, para poder borrarlo): tickers 'manual_added' y las filas
    de dividendos y acciones corporativas con source_file 'manual_ui'. Las filas del archivo fuente no salen."""
    from app.models import Price

    stocks = []
    for st in db.query(Stock).filter(Stock.origin == "manual_added").order_by(Stock.id):
        stocks.append({
            "id": st.id, "nemo": st.nemo,
            "dividends": db.query(Dividend).filter(Dividend.stock_id == st.id).count(),
            "corporate_actions": db.query(CorporateActionReview).filter(CorporateActionReview.stock_id == st.id).count(),
            "prices": db.query(Price).filter(Price.stock_id == st.id).count(),
        })
    divs = [
        {"id": d.id, "nemo": n, "fec_lim": d.fec_lim, "fec_pago": d.fec_pago, "descrip_vc": d.descrip_vc,
         "declared_amount": d.declared_amount, "declared_currency": d.declared_currency, "paid_amount": d.paid_amount}
        for d, n in db.query(Dividend, Stock.nemo).join(Stock, Stock.id == Dividend.stock_id)
        .filter(Dividend.source_file == MANUAL_SOURCE).order_by(Dividend.id)
    ]
    acts = [
        {"id": c.id, "nemo": n, "fec_lim": c.fec_lim, "fec_pago": c.fec_pago, "descrip_vc": c.descrip_vc,
         "action_type": t, "counterparty_nemo": c.counterparty_nemo, "ratio_new": c.ratio_new, "ratio_old": c.ratio_old}
        for c, n, t in db.query(CorporateActionReview, Stock.nemo, CorporateActionType.code)
        .join(Stock, Stock.id == CorporateActionReview.stock_id)
        .join(CorporateActionType, CorporateActionType.id == CorporateActionReview.action_type_id)
        .filter(CorporateActionReview.source_file == MANUAL_SOURCE).order_by(CorporateActionReview.id)
    ]
    return {"stocks": stocks, "dividends": divs, "corporate_actions": acts}


def _delete_manual_row(db: Session, row, table: str, summary: str) -> dict:
    if row.source_file != MANUAL_SOURCE:
        raise HTTPException(
            status_code=403,
            detail="solo se pueden borrar filas de carga manual; las del archivo fuente no se borran "
                   "(use la exclusión)",
        )
    nemo = db.get(Stock, row.stock_id).nemo
    db.add(DividendChangeLog(
        target_table=table, target_nemo=nemo, target_descrip=row.descrip_vc, effective_date=row.fec_lim,
        change_type="delete_row", old_value=summary, new_value=None,
        note="Borrado de una carga manual desde la interfaz",
    ))
    db.delete(row)
    db.commit()
    return {"deleted": True, "nemo": nemo, "descrip_vc": row.descrip_vc}


@router.delete("/dividends/manual/dividends/{dividend_id}")
def delete_manual_dividend(dividend_id: int, db: Session = Depends(get_db)):
    row = db.get(Dividend, dividend_id)
    if row is None:
        raise HTTPException(status_code=404, detail="dividend not found")
    return _delete_manual_row(
        db, row, "dividends",
        f"{row.fec_lim}; declarado {row.declared_amount} {row.declared_currency}; pagado CLP {row.paid_amount}; "
        f"dedup_seq {row.dedup_seq}",
    )


@router.delete("/dividends/manual/corporate-actions/{action_id}")
def delete_manual_corporate_action(action_id: int, db: Session = Depends(get_db)):
    row = db.get(CorporateActionReview, action_id)
    if row is None:
        raise HTTPException(status_code=404, detail="corporate action not found")
    code = db.get(CorporateActionType, row.action_type_id).code
    return _delete_manual_row(
        db, row, "corporate_actions_review",
        f"{code}; contraparte {row.counterparty_nemo}; ratio {row.ratio_new} / {row.ratio_old}; "
        f"dedup_seq {row.dedup_seq}",
    )


@router.delete("/dividends/manual/stocks/{stock_id}")
def delete_manual_stock(stock_id: int, db: Session = Depends(get_db)):
    """Borra un ticker de alta manual (origin 'manual_added') solo si no tiene filas ni precios."""
    from app.models import Price

    st = db.get(Stock, stock_id)
    if st is None:
        raise HTTPException(status_code=404, detail="stock not found")
    if st.origin != "manual_added":
        raise HTTPException(status_code=403, detail="solo se pueden borrar tickers de alta manual")
    counts = {
        "dividendos": db.query(Dividend).filter(Dividend.stock_id == st.id).count(),
        "acciones corporativas": db.query(CorporateActionReview).filter(CorporateActionReview.stock_id == st.id).count(),
        "precios": db.query(Price).filter(Price.stock_id == st.id).count(),
    }
    busy = {k: v for k, v in counts.items() if v}
    if busy:
        raise HTTPException(
            status_code=409,
            detail=f"{st.nemo} aún tiene " + ", ".join(f"{v} {k}" for k, v in busy.items())
                   + "; borre primero esas filas",
        )
    db.add(DividendChangeLog(
        target_table="stocks", target_nemo=st.nemo, target_descrip=st.nemo, effective_date=st.start_date,
        change_type="delete_stock", old_value="origin manual_added", new_value=None,
        note="Borrado de un ticker de carga manual desde la interfaz",
    ))
    nemo = st.nemo
    db.delete(st)
    db.commit()
    return {"deleted": True, "nemo": nemo}


@router.get("/dividends/manual-registry")
def manual_registry(db: Session = Depends(get_db)):
    """Everything done by hand, keyed by natural keys (not ids), as JSON."""
    from app.store.manual_registry import export_registry

    return export_registry(db)


class InvestmentEvolutionIn(BaseModel):
    nemo: str
    shares: int
    start_date: date
    end_date: date | None = None
    exercise: list[str] = []
    auto_exercise: bool = False
    skip: list[str] = []


@router.post("/dividends/investment-evolution")
def investment_evolution(body: InvestmentEvolutionIn, db: Session = Depends(get_db)):
    """Evolución de acciones, OSA y caja de una posición. Solo lectura (no escribe en la base)."""
    from app.store.investment_evolution import db_price_for, db_providers, evolve

    if body.shares <= 0:
        raise HTTPException(status_code=400, detail="shares must be greater than 0")
    if db.query(Stock).filter(Stock.nemo.in_(_stock_ids_nemos(db, body.nemo))).first() is None:
        raise HTTPException(status_code=400, detail=f"unknown stock: {body.nemo}")
    events_for, terms_for = db_providers(db)
    return evolve(events_for, terms_for, body.nemo, body.shares, body.start_date, body.end_date,
                  frozenset(body.exercise), auto_exercise=body.auto_exercise, skip=frozenset(body.skip),
                  price_for=db_price_for(db) if body.auto_exercise else None)


def _stock_ids_nemos(db: Session, nemo: str) -> list[str]:
    target = normalize_nemo(nemo)
    return [s.nemo for s in db.query(Stock) if normalize_nemo(s.nemo) == target]


class RightsTermsIn(BaseModel):
    nemo: str
    fec_lim: date
    descrip: str
    strike_price: float | None = None
    strike_currency: str | None = None
    ratio_new: float | None = None
    ratio_old: float | None = None
    valor_derecho: float | None = None  # si no viene en la petición, se conserva el anterior
    note: str | None = None


def _terms_text(o) -> str:
    if o is None:
        return "sin override"
    return (f"ejercicio {o.strike_price} {o.strike_currency}; ratio {o.ratio_new} / {o.ratio_old}; "
            f"valor del derecho {o.valor_derecho}")


@router.get("/dividends/rights-terms")
def list_rights_terms(nemo: str | None = None, db: Session = Depends(get_db)):
    from app.models import RightsIssueTermsOverride as T

    q = db.query(T)
    if nemo:
        q = q.filter(T.nemo == normalize_nemo(nemo))
    return [
        {"nemo": o.nemo, "fec_lim": o.fec_lim, "descrip_norm": o.descrip_norm, "strike_price": o.strike_price,
         "strike_currency": o.strike_currency, "ratio_new": o.ratio_new, "ratio_old": o.ratio_old, "valor_derecho": o.valor_derecho, "note": o.note}
        for o in q.order_by(T.nemo, T.fec_lim)
    ]


@router.put("/dividends/rights-terms")
def set_rights_terms(body: RightsTermsIn, db: Session = Depends(get_db)):
    """Guarda (crea o reemplaza) los términos de una emisión de pago corregidos a mano: precio de
    ejercicio, moneda y opcionalmente ratio. Nunca borra: cada cambio queda en dividend_change_log."""
    from app.models import RightsIssueTermsOverride as T

    if body.strike_price is not None and body.strike_price <= 0:
        raise HTTPException(status_code=400, detail="strike_price must be greater than 0")
    if body.strike_price is not None and not (body.strike_currency or "").strip():
        raise HTTPException(status_code=400, detail="strike_currency is required with strike_price")
    if (body.ratio_new is None) != (body.ratio_old is None):
        raise HTTPException(status_code=400, detail="ratio_new and ratio_old go together")
    if body.valor_derecho is not None and body.valor_derecho < 0:
        raise HTTPException(status_code=400, detail="valor_derecho cannot be negative")
    nemo, norm = normalize_nemo(body.nemo), normalize_descrip(body.descrip)
    o = db.query(T).filter(T.nemo == nemo, T.fec_lim == body.fec_lim, T.descrip_norm == norm).one_or_none()
    old = _terms_text(o)
    now = datetime.utcnow()
    if o is None:
        o = T(nemo=nemo, fec_lim=body.fec_lim, descrip_norm=norm, created_at=now)
        db.add(o)
    o.strike_price = body.strike_price
    o.strike_currency = body.strike_currency.strip().upper() if body.strike_currency else None
    o.ratio_new, o.ratio_old = body.ratio_new, body.ratio_old
    if "valor_derecho" in body.model_fields_set:
        o.valor_derecho = body.valor_derecho
    o.note = body.note
    o.updated_at = now
    db.add(DividendChangeLog(
        target_table="rights_issue_terms_override", target_nemo=nemo, target_descrip=body.descrip,
        effective_date=body.fec_lim, change_type="set_rights_terms", old_value=old, new_value=_terms_text(o),
        note=body.note or "Términos de emisión de pago editados desde la calculadora",
    ))
    db.commit()
    return {"nemo": nemo, "fec_lim": body.fec_lim, "descrip_norm": norm, "strike_price": o.strike_price,
            "strike_currency": o.strike_currency, "ratio_new": o.ratio_new, "ratio_old": o.ratio_old,
            "valor_derecho": o.valor_derecho}


class CorporateActionLeg(BaseModel):
    counterparty_nemo: str
    ratio_new: float
    ratio_old: float = 1.0


def _same_num(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) < 1e-9


class CorporateActionCreate(BaseModel):
    nemo: str
    action_type: str
    descrip_vc: str
    fec_lim: date
    fec_pago: date | None = None
    legs: list[CorporateActionLeg]
    note: str | None = None
    allow_duplicate: bool = False


@router.post("/dividends/corporate-actions", response_model=list[CorporateActionOut], status_code=201)
def create_corporate_action(body: CorporateActionCreate, db: Session = Depends(get_db)):
    """Add a corporate action by hand. One row is created per leg (e.g. an exchange
    that delivers two series: 1 HF-A + 99999 HF-B), all in one transaction. Rows are
    stored as classification_source='manual' (reloads never overwrite them), get the
    next free dedup_seq for (stock, fec_lim, descrip) and are logged in
    dividend_change_log (change_type 'add_row'). The origin stock must already exist."""
    type_id = _corp_action_type_id(db, body.action_type)
    try:
        origin, descrip, legs = validate_corporate_action(
            nemo=body.nemo, action_type=body.action_type, descrip=body.descrip_vc,
            fec_lim=body.fec_lim, fec_pago=body.fec_pago,
            legs=[(l.counterparty_nemo, l.ratio_new, l.ratio_old) for l in body.legs],
        )
    except ManualInputError as e:
        raise HTTPException(status_code=400, detail=str(e))
    stock = find_stock(db, origin)
    if stock is None:
        raise HTTPException(status_code=400, detail=f"unknown stock: {body.nemo}")

    if not body.allow_duplicate:
        existing = db.query(CorporateActionReview).filter(
            CorporateActionReview.stock_id == stock.id, CorporateActionReview.fec_lim == body.fec_lim,
            CorporateActionReview.descrip_vc == descrip, CorporateActionReview.action_type_id == type_id,
        ).all()
        dups = [
            cp_n for cp_n, rn, ro in legs for e in existing
            if e.counterparty_nemo == cp_n and _same_num(e.ratio_new, rn) and _same_num(e.ratio_old, ro)
        ]
        if dups:
            raise HTTPException(
                status_code=409,
                detail=f"ya existe esta fila para {stock.nemo} ({body.fec_lim}, {descrip}): contraparte "
                       f"{', '.join(dups)}; si es otra igual de verdad, marque 'es otra fila idéntica'",
            )
    max_seq = (
        db.query(func.max(CorporateActionReview.dedup_seq))
        .filter(
            CorporateActionReview.stock_id == stock.id,
            CorporateActionReview.fec_lim == body.fec_lim,
            CorporateActionReview.descrip_vc == descrip,
        )
        .scalar()
    )
    next_seq = 0 if max_seq is None else max_seq + 1
    now = datetime.utcnow()
    created: list[CorporateActionReview] = []
    for i, (cp_n, rn, ro) in enumerate(legs):
        row = CorporateActionReview(
            stock_id=stock.id,
            action_type_id=type_id,
            descrip_vc=descrip,
            fec_lim=body.fec_lim,
            dedup_seq=next_seq + i,
            fec_pago=body.fec_pago,
            ratio_new=rn,
            ratio_old=ro,
            counterparty_nemo=cp_n,
            num_acc_ant=0,
            num_acc_der=0,
            num_acc_nue=0,
            source_file="manual_ui",
            captured_at=now,
            classification_source="manual",
            reviewed_at=now,
        )
        db.add(row)
        created.append(row)
        db.add(DividendChangeLog(
            target_table="corporate_actions_review", target_nemo=stock.nemo, target_descrip=descrip,
            effective_date=body.fec_lim, change_type="add_row", old_value=None,
            new_value=(
                f"{body.action_type}; contraparte {row.counterparty_nemo}; "
                f"ratio {rn:g} / {ro:g}; dedup_seq {next_seq + i}"
            ),
            note=body.note or "Alta manual desde la interfaz",
        ))
    db.commit()

    nemos = _stock_nemo_set(db)
    for row in created:
        db.refresh(row)
    return [_corp_action_out(row, stock.nemo, body.action_type, nemos) for row in created]


@router.get("/dividends/overrides", response_model=list[DividendOverrideOut])
def list_dividend_overrides(db: Session = Depends(get_db)):
    return db.query(DividendOverride).order_by(DividendOverride.created_at.desc()).all()


@router.post("/dividends/overrides", response_model=DividendOverrideOut, status_code=201)
def create_dividend_override(body: DividendOverrideIn, db: Session = Depends(get_db)):
    _dividend_type_id(db, body.tipo_code)
    override = DividendOverride(
        descrip_norm=normalize_descrip(body.descrip),
        tipo_code=body.tipo_code,
        declared_currency=body.declared_currency,
        declared_amount=body.declared_amount,
        note=body.note,
    )
    merged = db.merge(override)
    db.commit()
    return merged


@router.delete("/dividends/overrides", status_code=204)
def delete_dividend_override(descrip_norm: str, db: Session = Depends(get_db)):
    row = db.get(DividendOverride, descrip_norm)
    if row is None:
        raise HTTPException(status_code=404, detail="override not found")
    db.delete(row)
    db.commit()


@router.get("/dividends/corporate-actions/overrides", response_model=list[CorporateActionOverrideOut])
def list_corp_action_overrides(db: Session = Depends(get_db)):
    return db.query(CorporateActionOverride).order_by(CorporateActionOverride.created_at.desc()).all()


@router.post(
    "/dividends/corporate-actions/overrides",
    response_model=CorporateActionOverrideOut,
    status_code=201,
)
def create_corp_action_override(body: CorporateActionOverrideIn, db: Session = Depends(get_db)):
    _corp_action_type_id(db, body.action_type_code)
    override = CorporateActionOverride(
        descrip_norm=normalize_descrip(body.descrip),
        action_type_code=body.action_type_code,
        ratio_new=body.ratio_new,
        ratio_old=body.ratio_old,
        counterparty_nemo=normalize_nemo(body.counterparty_nemo) if body.counterparty_nemo else None,
        note=body.note,
    )
    merged = db.merge(override)
    db.commit()
    return merged


@router.delete("/dividends/corporate-actions/overrides", status_code=204)
def delete_corp_action_override(descrip_norm: str, db: Session = Depends(get_db)):
    row = db.get(CorporateActionOverride, descrip_norm)
    if row is None:
        raise HTTPException(status_code=404, detail="override not found")
    db.delete(row)
    db.commit()


def _excluded_keys(db: Session, target: str) -> set:
    return {
        (o.nemo, o.descrip_norm, o.fec_lim)
        for o in db.query(RowClassificationOverride).filter(
            RowClassificationOverride.target_table == target,
            RowClassificationOverride.action == "exclude",
        )
    }


class RowOverrideIn(BaseModel):
    target_table: str  # 'dividends' or 'corporate_actions_review'
    nemo: str
    descrip: str
    fec_lim: date
    action: str = "exclude"
    note: str | None = None


@router.get("/dividends/row-overrides")
def list_row_overrides(db: Session = Depends(get_db)):
    rows = db.query(RowClassificationOverride).order_by(RowClassificationOverride.created_at.desc()).all()
    return [
        {"id": r.id, "target_table": r.target_table, "nemo": r.nemo, "descrip_norm": r.descrip_norm,
         "fec_lim": r.fec_lim, "action": r.action, "note": r.note, "created_at": r.created_at}
        for r in rows
    ]


@router.post("/dividends/row-overrides", status_code=201)
def create_row_override(body: RowOverrideIn, db: Session = Depends(get_db)):
    """Exclude one captured row (hidden from loads and exports, never deleted).
    Also writes a dividend_change_log entry, so the log stays complete."""
    if body.target_table not in ("dividends", "corporate_actions_review"):
        raise HTTPException(status_code=400, detail="target_table must be dividends or corporate_actions_review")
    if body.action != "exclude":
        raise HTTPException(status_code=400, detail="only action 'exclude' is supported")
    nemo = normalize_nemo(body.nemo)
    norm = normalize_descrip(body.descrip)
    existing = db.query(RowClassificationOverride).filter_by(
        target_table=body.target_table, nemo=nemo, descrip_norm=norm, fec_lim=body.fec_lim
    ).one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail=f"row already has override #{existing.id}")
    override = RowClassificationOverride(
        target_table=body.target_table, nemo=nemo, descrip_norm=norm, fec_lim=body.fec_lim,
        action=body.action, note=body.note,
    )
    db.add(override)
    db.add(DividendChangeLog(
        target_table=body.target_table, target_nemo=nemo, target_descrip=body.descrip,
        effective_date=body.fec_lim, change_type="exclude", old_value="visible",
        new_value="excluded", note=body.note,
    ))
    db.commit()
    db.refresh(override)
    return {"id": override.id, "target_table": override.target_table, "nemo": override.nemo,
            "descrip_norm": override.descrip_norm, "fec_lim": override.fec_lim, "action": override.action}


CHANGE_LOG_COLUMNS = [
    "id", "target_table", "target_nemo", "target_descrip", "effective_date", "change_type",
    "old_value", "new_value", "note", "recorded_at",
]


def _change_log_rows(db: Session, nemo: str | None, change_type: str | None):
    query = db.query(DividendChangeLog)
    if nemo:
        query = query.filter(DividendChangeLog.target_nemo == normalize_nemo(nemo))
    if change_type:
        query = query.filter(DividendChangeLog.change_type == change_type)
    return query.order_by(DividendChangeLog.effective_date.desc(), DividendChangeLog.id).all()


@router.get("/dividends/change-log")
def list_change_log(
    nemo: str | None = None,
    change_type: str | None = None,
    db: Session = Depends(get_db),
):
    """Record of manual changes to dividend and corporate-action data. Each row
    has the old and new value, the event date (effective_date) and when it
    was recorded. Rows are never deleted."""
    rows = _change_log_rows(db, nemo, change_type)
    return {
        "total": len(rows),
        "rows": [
            {
                "id": r.id,
                "target_table": r.target_table,
                "target_nemo": r.target_nemo,
                "target_descrip": r.target_descrip,
                "effective_date": r.effective_date,
                "change_type": r.change_type,
                "old_value": r.old_value,
                "new_value": r.new_value,
                "note": r.note,
                "recorded_at": r.recorded_at,
            }
            for r in rows
        ],
    }


@router.get("/dividends/change-log/export.csv")
def export_change_log_csv(
    nemo: str | None = None,
    change_type: str | None = None,
    db: Session = Depends(get_db),
):
    """The change log as a CSV download."""
    rows = _change_log_rows(db, nemo, change_type)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CHANGE_LOG_COLUMNS)
    for r in rows:
        writer.writerow([
            r.id, r.target_table, r.target_nemo, r.target_descrip,
            r.effective_date or "", r.change_type, r.old_value or "", r.new_value or "",
            r.note or "", r.recorded_at.isoformat() if r.recorded_at else "",
        ])
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="dividend_change_log.csv"'},
    )
