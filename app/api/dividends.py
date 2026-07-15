"""Read/manage endpoints for the dividendos data loaded by
app.store.dividendos_loader: browse dividends, surface special cases
(manual_review corporate actions, fx-pending rows, unresolved counterparty
nemos), and persist manual corrections either row-level (survives reloads via
classification_source='manual') or as descrip_norm-keyed overrides (applied on
every reload).
"""

from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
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
    CorporateActionReview,
    CorporateActionType,
    Dividend,
    DividendOverride,
    DividendType,
    Stock,
)

router = APIRouter()

MAX_LIST_LIMIT = 10000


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
    unresolved = sum(
        1
        for (counterparty,) in db.query(CorporateActionReview.counterparty_nemo).filter(
            CorporateActionReview.counterparty_nemo.isnot(None)
        )
        if normalize_nemo(counterparty) not in nemos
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
        manual_review_pending=db.query(func.count(CorporateActionReview.id))
        .filter(
            CorporateActionReview.action_type_id == manual_review_id,
            CorporateActionReview.reviewed_at.is_(None),
        )
        .scalar(),
        fx_pending=db.query(func.count(Dividend.id)).filter(Dividend.fx_pending.is_(True)).scalar(),
        unresolved_counterparties=unresolved,
        dividend_overrides=db.query(func.count(DividendOverride.descrip_norm)).scalar(),
        corporate_action_overrides=db.query(func.count(CorporateActionOverride.descrip_norm)).scalar(),
        by_dividend_type=[TypeCount(code=c, count=n) for c, n in by_div_type],
        by_action_type=[TypeCount(code=c, count=n) for c, n in by_action_type],
    )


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
    query = (
        db.query(Dividend, Stock.nemo, DividendType.code)
        .join(Stock, Stock.id == Dividend.stock_id)
        .join(DividendType, DividendType.id == Dividend.tipo_id)
    )
    if nemo:
        query = query.filter(Stock.nemo == normalize_nemo(nemo))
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

    total = query.count()
    rows = (
        query.order_by(Dividend.fec_lim.desc(), Stock.nemo, Dividend.dedup_seq)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return DividendListOut(
        total=total,
        rows=[
            DividendOut(
                id=d.id,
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


@router.post("/dividends", response_model=DividendOut, status_code=201)
def create_dividend(body: DividendCreate, db: Session = Depends(get_db)):
    tipo_id = _dividend_type_id(db, body.tipo)

    norm = normalize_nemo(body.nemo)
    stock = db.query(Stock).filter(Stock.nemo == norm).one_or_none()
    if stock is None:
        stock = Stock(nemo=norm, start_date=date(1900, 1, 1), sector=None, origin="manual")
        db.add(stock)
        db.flush()

    descrip = body.descrip_vc.strip()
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
        declared_currency=body.declared_currency,
        declared_amount=body.declared_amount,
        paid_amount=body.paid_amount,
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


def _corp_action_out(row: CorporateActionReview, nemo: str, code: str, stock_nemos: set[str]) -> CorporateActionOut:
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
        query = query.filter(Stock.nemo == normalize_nemo(nemo))
    if action_type:
        query = query.filter(CorporateActionType.code == action_type)

    stock_nemos = _stock_nemo_set(db)

    if pending_only:
        # "Needs attention" = not yet reviewed AND (classified manual_review
        # OR has a counterparty symbol that doesn't resolve to a stock).
        # Counterparty resolution needs normalize_nemo, so filter in Python.
        rows = query.filter(CorporateActionReview.reviewed_at.is_(None)).order_by(
            CorporateActionReview.fec_lim.desc()
        ).all()
        out = [
            _corp_action_out(r, stock_nemo, code, stock_nemos)
            for r, stock_nemo, code in rows
        ]
        out = [
            o for o in out
            if o.action_type == "manual_review"
            or (o.counterparty_nemo is not None and not o.counterparty_resolved)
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
        rows=[_corp_action_out(r, stock_nemo, code, stock_nemos) for r, stock_nemo, code in rows],
    )


@router.patch("/dividends/corporate-actions/{action_id}/review", response_model=CorporateActionOut)
def review_corporate_action(
    action_id: int, body: CorporateActionReviewRequest, db: Session = Depends(get_db)
):
    row = db.get(CorporateActionReview, action_id)
    if row is None:
        raise HTTPException(status_code=404, detail="corporate action not found")

    if body.action_type is not None:
        row.action_type_id = _corp_action_type_id(db, body.action_type)
    if body.ratio_new is not None:
        row.ratio_new = body.ratio_new
    if body.ratio_old is not None:
        row.ratio_old = body.ratio_old
    if body.counterparty_nemo is not None:
        row.counterparty_nemo = normalize_nemo(body.counterparty_nemo)
    row.classification_source = "manual"
    row.reviewed_at = datetime.utcnow()
    db.commit()
    db.refresh(row)

    nemo = db.get(Stock, row.stock_id).nemo
    code = db.get(CorporateActionType, row.action_type_id).code
    return _corp_action_out(row, nemo, code, _stock_nemo_set(db))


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
