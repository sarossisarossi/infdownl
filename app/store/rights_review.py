"""Emisiones de pago y el valor del derecho que se les calcula, para revisar las dudosas.

Se calcula con las mismas reglas que Retornos (ver `price_adjust`), sobre dos series: boletín (sin
transacciones repite el último cierre) y AFP (SAFP).
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.extract.dividendos import normalize_nemo
from app.models import CorporateActionReview, CorporateActionType, Stock
from app.store import price_sources as ps
from app.store.price_adjust import adjusting_events, resolve_events

DESDE = date(2001, 1, 1)  # inicio de los precios SAFP


def status(event: dict) -> str:
    if event.get("valor_manual") is not None and event["applied"]:
        return "a mano"
    if event["applied"]:
        return "aplicado"
    return "revisar" if (event["reason"] or "").startswith("por revisar") else "no aplicado"


def rights_list(db: Session) -> list[dict]:
    from app.afp.rentabilidad import boletin_closes
    from app.store import safp_prices
    from app.store.investment_evolution import db_providers

    events_for, _ = db_providers(db)
    # solo las acciones que tienen alguna emisión: armar las series y leer eventos de todas es lo que tarda
    con_emision = {normalize_nemo(n) for (n,) in db.query(Stock.nemo).join(
        CorporateActionReview, CorporateActionReview.stock_id == Stock.id).join(
        CorporateActionType, CorporateActionType.id == CorporateActionReview.action_type_id).filter(
        CorporateActionType.code == "rights_issue", CorporateActionReview.fec_lim >= DESDE).distinct()}
    events = {n: [e for e in events_for(n, DESDE, None) if e.get("action_type") == "rights_issue"]
              for n in con_emision}
    boletin = boletin_closes(db)
    days = ps.market_days(boletin, {})
    sources = {
        "boletin": {normalize_nemo(n): ps.filled(v, days) for n, v in boletin.items()
                    if normalize_nemo(n) in con_emision},
        "afp": {normalize_nemo(n): v for n, v in safp_prices.all_prices(db, "ACC").items()},
    }
    out: dict[tuple, dict] = {}
    for fuente, series in sources.items():
        for nemo, rows in series.items():
            raw = events.get(nemo)
            if not raw:
                continue
            for e in resolve_events(rows, adjusting_events(raw)):
                item = out.setdefault((nemo, e["fec_lim"], e["descrip"]), {
                    "nemo": nemo, "fec_lim": e["fec_lim"], "fec_pago": e["fec_pago"], "descrip": e["descrip"],
                    "n": e["n"], "strike": e["strike"], "valor_manual": e["valor_manual"], "nota": e["nota"],
                    "boletin": None, "afp": None})
                item[fuente] = {
                    "estado": status(e), "valor": e["monto"], "precio": e["precio_cum"], "detalle": e["reason"],
                }
    return sorted(out.values(), key=lambda x: (x["fec_lim"], x["nemo"]), reverse=True)
