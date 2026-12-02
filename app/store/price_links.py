"""Canjes registrados (corporate_actions_review, tipo exchange_other) como enlaces entre nemos.

Quien tenía `pred` recibe `ratio_new / ratio_old` acciones de `succ` (contraparte). Es la misma
interpretación que usa `investment_evolution`. Las filas excluidas no cuentan.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.extract.dividendos import normalize_descrip, normalize_nemo
from app.models import CorporateActionReview, CorporateActionType, NemoAlias, RowClassificationOverride, Stock


def db_exchange_links(db: Session) -> list[dict]:
    excluded = {
        (o.target_table, o.nemo, o.descrip_norm, o.fec_lim)
        for o in db.query(RowClassificationOverride).filter(RowClassificationOverride.action == "exclude")
    }
    q = (
        db.query(CorporateActionReview, Stock.nemo)
        .join(Stock, Stock.id == CorporateActionReview.stock_id)
        .join(CorporateActionType, CorporateActionType.id == CorporateActionReview.action_type_id)
        .filter(CorporateActionType.code == "exchange_other", CorporateActionReview.counterparty_nemo.isnot(None))
    )
    out = []
    for r, nemo in q:
        pred, succ = normalize_nemo(nemo), normalize_nemo(r.counterparty_nemo)
        if pred == succ or not r.ratio_new or not r.ratio_old:
            continue
        if ("corporate_actions_review", pred, normalize_descrip(r.descrip_vc), r.fec_lim) in excluded:
            continue
        out.append({"pred": pred, "succ": succ, "fec_lim": r.fec_lim, "ratio_new": r.ratio_new,
                    "ratio_old": r.ratio_old, "descrip": r.descrip_vc})
    # Dos filas del mismo pred y fecha son un canje a varias series (p. ej. HF-A y HF-B): no es un
    # simple cambio de nombre, no se une.
    seen: dict[tuple, int] = {}
    for l in out:
        seen[(l["pred"], l["fec_lim"])] = seen.get((l["pred"], l["fec_lim"]), 0) + 1
    return [l for l in out if seen[(l["pred"], l["fec_lim"])] == 1]


def db_alias_links(db: Session) -> list[dict]:
    """Cambios de nombre registrados (nemo_alias vigentes) como enlaces 1:1 con `rename=True`."""
    return [
        {"pred": a.old_nemo, "succ": a.new_nemo, "fec_lim": a.last_date, "ratio_new": 1.0, "ratio_old": 1.0,
         "descrip": f"cambio de nombre {a.old_nemo} → {a.new_nemo}", "rename": True, "alias_id": a.id}
        for a in db.query(NemoAlias).filter(NemoAlias.revoked_at.is_(None)).order_by(NemoAlias.id)
    ]


def db_all_links(db: Session) -> list[dict]:
    """Alias + canjes. Si un par está como alias y como canje, manda el alias."""
    aliases = db_alias_links(db)
    taken = {(a["pred"], a["succ"]) for a in aliases}
    return aliases + [l for l in db_exchange_links(db) if (l["pred"], l["succ"]) not in taken]
