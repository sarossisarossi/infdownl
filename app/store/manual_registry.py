"""Registro de lo hecho a mano (tickers, filas, revisiones, overrides, exclusiones).

`export_registry` lee el estado manual actual de la base y lo devuelve como un dict
serializable a JSON. `import_registry` lo vuelve a aplicar sobre otra base (por ejemplo,
en otro computador). Las filas se identifican por su llave natural
(ticker, fec_lim, descripción, dedup_seq), nunca por `id`, porque los `id` cambian
entre bases.

Orden recomendado en un computador nuevo:
  1. alembic upgrade head
  2. cargar el archivo de dividendos (crea las filas capturadas)
  3. importar el registro (dry-run primero, luego --apply)
  4. volver a cargar el archivo de dividendos (aplica overrides a las filas capturadas)

El importador nunca borra ni pisa filas que ya están marcadas `manual` con otros valores:
las informa como conflicto. Cada cambio aplicado deja una fila en `dividend_change_log`.
"""
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.extract.dividendos import normalize_nemo
from app.store.end_dates import END_DATE_STOCK_ORIGIN
from app.store.stock_lookup import stocks_by_norm
from app.models import (
    CorporateActionOverride,
    CorporateActionReview,
    CorporateActionType,
    Dividend,
    DividendChangeLog,
    DividendOverride,
    DividendType,
    PriceOverride,
    RightsIssueTermsOverride,
    RowClassificationOverride,
    Stock,
)

REGISTRY_VERSION = 1
MANUAL_STOCK_ORIGIN = "manual_added"
MANUAL_SOURCE_FILE = "manual_ui"
RESTORE_NOTE = "Restaurado desde manual_registry.json"


def _iso(d) -> str | None:
    return d.isoformat() if d is not None else None


def _parse_date(v) -> date | None:
    return date.fromisoformat(v) if v else None


def export_registry(db: Session) -> dict:
    # Normalized names: a database whose tickers came from bulletins may hold "SM-CHILE B"
    # while a fresh one holds "SM-CHILE_B"; the registry must not depend on that.
    stocks = {s.id: normalize_nemo(s.nemo) for s in db.query(Stock)}
    div_types = {t.id: t.code for t in db.query(DividendType)}
    act_types = {t.id: t.code for t in db.query(CorporateActionType)}

    dividends = []
    for d in (
        db.query(Dividend)
        .filter(Dividend.classification_source == "manual")
        .order_by(Dividend.stock_id, Dividend.fec_lim, Dividend.descrip_vc, Dividend.dedup_seq)
    ):
        dividends.append({
            "nemo": stocks[d.stock_id], "fec_lim": _iso(d.fec_lim), "descrip_vc": d.descrip_vc,
            "dedup_seq": d.dedup_seq, "created": d.source_file == MANUAL_SOURCE_FILE,
            "tipo": div_types[d.tipo_id], "fec_pago": _iso(d.fec_pago),
            "declared_currency": d.declared_currency, "declared_amount": d.declared_amount,
            "paid_amount": d.paid_amount, "fx_pending": d.fx_pending,
            "num_acc_ant": d.num_acc_ant, "num_acc_der": d.num_acc_der, "num_acc_nue": d.num_acc_nue,
            "pre_ant_vc": d.pre_ant_vc, "pre_ex_vc": d.pre_ex_vc,
        })

    actions = []
    for a in (
        db.query(CorporateActionReview)
        .filter(CorporateActionReview.classification_source == "manual")
        .order_by(CorporateActionReview.stock_id, CorporateActionReview.fec_lim,
                  CorporateActionReview.descrip_vc, CorporateActionReview.dedup_seq)
    ):
        actions.append({
            "nemo": stocks[a.stock_id], "fec_lim": _iso(a.fec_lim), "descrip_vc": a.descrip_vc,
            "dedup_seq": a.dedup_seq, "created": a.source_file == MANUAL_SOURCE_FILE,
            "action_type": act_types[a.action_type_id], "fec_pago": _iso(a.fec_pago),
            "ratio_new": a.ratio_new, "ratio_old": a.ratio_old,
            "counterparty_nemo": a.counterparty_nemo,
        })

    return {
        "version": REGISTRY_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "stocks": [
            {"nemo": normalize_nemo(s.nemo), "start_date": _iso(s.start_date)}
            for s in db.query(Stock).filter(Stock.origin == MANUAL_STOCK_ORIGIN).order_by(Stock.nemo)
        ],
        "dividend_overrides": [
            {"descrip_norm": o.descrip_norm, "tipo_code": o.tipo_code,
             "declared_currency": o.declared_currency, "declared_amount": o.declared_amount, "note": o.note}
            for o in db.query(DividendOverride).order_by(DividendOverride.descrip_norm)
        ],
        "corporate_action_overrides": [
            {"descrip_norm": o.descrip_norm, "action_type_code": o.action_type_code,
             "ratio_new": o.ratio_new, "ratio_old": o.ratio_old,
             "counterparty_nemo": o.counterparty_nemo, "note": o.note}
            for o in db.query(CorporateActionOverride).order_by(CorporateActionOverride.descrip_norm)
        ],
        "row_exclusions": [
            {"target_table": o.target_table, "nemo": o.nemo, "descrip_norm": o.descrip_norm,
             "fec_lim": _iso(o.fec_lim), "action": o.action, "note": o.note}
            for o in db.query(RowClassificationOverride).order_by(
                RowClassificationOverride.target_table, RowClassificationOverride.nemo,
                RowClassificationOverride.fec_lim)
        ],
        "rights_terms": [
            {"nemo": o.nemo, "fec_lim": _iso(o.fec_lim), "descrip_norm": o.descrip_norm,
             "strike_price": o.strike_price, "strike_currency": o.strike_currency,
             "ratio_new": o.ratio_new, "ratio_old": o.ratio_old, "note": o.note}
            for o in db.query(RightsIssueTermsOverride).order_by(
                RightsIssueTermsOverride.nemo, RightsIssueTermsOverride.fec_lim)
        ],
        "dividends": dividends,
        "corporate_actions": actions,
        "price_overrides": [
            {"tipo": o.tipo, "nemo": o.nemo, "fecha": _iso(o.fecha), "action": o.action, "precio": o.precio,
             "precio_original": o.precio_original, "note": o.note}
            for o in db.query(PriceOverride).filter(PriceOverride.revoked_at.is_(None))
            .order_by(PriceOverride.nemo, PriceOverride.fecha)
        ],
        "stock_end_dates": [
            {"nemo": normalize_nemo(s.nemo), "end_date": _iso(s.end_date), "start_date": _iso(s.start_date),
             "origin": s.origin}
            for s in db.query(Stock).filter(Stock.end_date.isnot(None)).order_by(Stock.nemo)
        ],
    }


class _Report:
    def __init__(self):
        self.counts: dict[str, dict[str, int]] = {}
        self.details: list[str] = []

    def add(self, section: str, outcome: str, detail: str | None = None):
        self.counts.setdefault(section, {}).setdefault(outcome, 0)
        self.counts[section][outcome] += 1
        if detail and outcome in ("conflict", "missing_base", "missing_stock"):
            self.details.append(f"{section} {outcome}: {detail}")

    def as_dict(self) -> dict:
        return {"counts": self.counts, "details": self.details}


def _log(db: Session, apply: bool, **kw):
    if apply:
        db.add(DividendChangeLog(note=RESTORE_NOTE, **kw))


def import_registry(db: Session, data: dict, apply: bool = False) -> dict:
    """Aplica el registro. Con apply=False no escribe nada (no hace commit)."""
    if data.get("version") != REGISTRY_VERSION:
        raise ValueError(f"unsupported registry version: {data.get('version')}")
    rep = _Report()
    now = datetime.utcnow()
    stock_by_nemo = stocks_by_norm(db)
    div_type_id = {t.code: t.id for t in db.query(DividendType)}
    act_type_id = {t.code: t.id for t in db.query(CorporateActionType)}

    # 1. tickers
    for item in data.get("stocks", []):
        nemo = normalize_nemo(item["nemo"])
        if nemo in stock_by_nemo:
            rep.add("stocks", "exists")
            continue
        rep.add("stocks", "created")
        if apply:
            s = Stock(nemo=nemo, start_date=_parse_date(item["start_date"]) or date(1900, 1, 1),
                      sector=None, origin=MANUAL_STOCK_ORIGIN)
            db.add(s)
            db.flush()
            stock_by_nemo[nemo] = s
        _log(db, apply, target_table="stocks", target_nemo=nemo, target_descrip=nemo,
             effective_date=_parse_date(item["start_date"]), change_type="add_stock",
             old_value=None, new_value=f"origin {MANUAL_STOCK_ORIGIN}")

    # 2. overrides por descripción
    have = {o.descrip_norm for o in db.query(DividendOverride)}
    for o in data.get("dividend_overrides", []):
        if o["descrip_norm"] in have:
            rep.add("dividend_overrides", "exists")
            continue
        rep.add("dividend_overrides", "created")
        if apply:
            db.add(DividendOverride(**o))
        _log(db, apply, target_table="dividend_override", target_nemo="*", target_descrip=o["descrip_norm"],
             effective_date=None, change_type="restore_override", old_value=None, new_value=o["tipo_code"])
    have = {o.descrip_norm for o in db.query(CorporateActionOverride)}
    for o in data.get("corporate_action_overrides", []):
        if o["descrip_norm"] in have:
            rep.add("corporate_action_overrides", "exists")
            continue
        rep.add("corporate_action_overrides", "created")
        if apply:
            db.add(CorporateActionOverride(**o))
        _log(db, apply, target_table="corporate_action_override", target_nemo="*",
             target_descrip=o["descrip_norm"], effective_date=None, change_type="restore_override",
             old_value=None, new_value=o["action_type_code"])

    # 3. exclusiones de filas
    have = {(o.target_table, o.nemo, o.descrip_norm, o.fec_lim) for o in db.query(RowClassificationOverride)}
    for o in data.get("row_exclusions", []):
        key = (o["target_table"], o["nemo"], o["descrip_norm"], _parse_date(o["fec_lim"]))
        if key in have:
            rep.add("row_exclusions", "exists")
            continue
        rep.add("row_exclusions", "created")
        if apply:
            db.add(RowClassificationOverride(
                target_table=o["target_table"], nemo=o["nemo"], descrip_norm=o["descrip_norm"],
                fec_lim=_parse_date(o["fec_lim"]), action=o["action"], note=o.get("note")))
        _log(db, apply, target_table=o["target_table"], target_nemo=o["nemo"], target_descrip=o["descrip_norm"],
             effective_date=_parse_date(o["fec_lim"]), change_type="exclude", old_value="visible",
             new_value="excluded")

    # 3b. términos de emisiones de pago (precio de ejercicio, ratio)
    have_terms = {(o.nemo, o.fec_lim, o.descrip_norm): o for o in db.query(RightsIssueTermsOverride)}
    for o in data.get("rights_terms", []):
        key = (o["nemo"], _parse_date(o["fec_lim"]), o["descrip_norm"])
        cur = have_terms.get(key)
        wanted_terms = (o["strike_price"], o["strike_currency"], o["ratio_new"], o["ratio_old"])
        if cur is not None:
            same = (cur.strike_price, cur.strike_currency, cur.ratio_new, cur.ratio_old) == wanted_terms
            rep.add("rights_terms", "exists" if same else "conflict",
                    f"{o['nemo']} {o['fec_lim']} {o['descrip_norm']!r} ya tiene otros términos")
            continue
        rep.add("rights_terms", "created")
        if apply:
            now_ = datetime.utcnow()
            db.add(RightsIssueTermsOverride(
                nemo=o["nemo"], fec_lim=key[1], descrip_norm=o["descrip_norm"], strike_price=o["strike_price"],
                strike_currency=o["strike_currency"], ratio_new=o["ratio_new"], ratio_old=o["ratio_old"],
                note=o.get("note"), created_at=now_, updated_at=now_))
        _log(db, apply, target_table="rights_issue_terms_override", target_nemo=o["nemo"],
             target_descrip=o["descrip_norm"], effective_date=key[1], change_type="restore_rights_terms",
             old_value=None, new_value=f"ejercicio {o['strike_price']} {o['strike_currency']}; "
                                       f"ratio {o['ratio_new']} / {o['ratio_old']}")

    # 4. dividendos manuales
    for item in data.get("dividends", []):
        _restore_dividend(db, item, stock_by_nemo, div_type_id, rep, apply, now)

    # 5. acciones corporativas manuales
    for item in data.get("corporate_actions", []):
        _restore_action(db, item, stock_by_nemo, act_type_id, rep, apply, now)

    # 6. fechas de término (crea el ticker si solo existía en SAFP); no pisa una fecha distinta
    for item in data.get("stock_end_dates", []):
        nemo, end = normalize_nemo(item["nemo"]), _parse_date(item["end_date"])
        s = stock_by_nemo.get(nemo)
        if s is not None and s.end_date == end:
            rep.add("stock_end_dates", "exists")
            continue
        if s is not None and s.end_date is not None:
            rep.add("stock_end_dates", "conflict", f"{nemo}: base {s.end_date}, registro {end}")
            continue
        rep.add("stock_end_dates", "created")
        if apply:
            if s is None:
                s = Stock(nemo=nemo, start_date=_parse_date(item.get("start_date")) or date(1900, 1, 1),
                          sector=None, origin=item.get("origin") or END_DATE_STOCK_ORIGIN)
                db.add(s)
                stock_by_nemo[nemo] = s
            s.end_date = end
        _log(db, apply, target_table="stocks", target_nemo=nemo, target_descrip=f"fecha de término {nemo}",
             effective_date=end, change_type="end_date_set", old_value=None, new_value=_iso(end))

    # 7. precios corregidos (no pisa una corrección distinta ya vigente)
    have = {(o.tipo, o.nemo, o.fecha): o for o in db.query(PriceOverride)}
    for item in data.get("price_overrides", []):
        k = (item.get("tipo", "ACC"), normalize_nemo(item["nemo"]), _parse_date(item["fecha"]))
        o = have.get(k)
        if o is not None and o.revoked_at is None:
            same = o.action == item["action"] and o.precio == item.get("precio")
            rep.add("price_overrides", "exists" if same else "conflict",
                    None if same else f"{k[1]} {k[2]}: base {o.action} {o.precio}, registro {item['action']} {item.get('precio')}")
            continue
        rep.add("price_overrides", "created")
        if apply:
            if o is None:
                o = PriceOverride(tipo=k[0], nemo=k[1], fecha=k[2])
                db.add(o)
            o.action, o.precio, o.precio_original = item["action"], item.get("precio"), item.get("precio_original")
            o.note, o.created_at, o.revoked_at = item.get("note"), now, None
        _log(db, apply, target_table="price_override", target_nemo=k[1],
             target_descrip=f"precio SAFP {k[1]} {item['fecha']}", effective_date=k[2],
             change_type="price_override_set", old_value=None,
             new_value="excluido" if item["action"] == "exclude" else str(item.get("precio")))

    if apply:
        db.commit()
    else:
        db.rollback()
    return {"applied": apply, **rep.as_dict()}


def _describe(item: dict) -> str:
    return f"{item['nemo']} {item['fec_lim']} {item['descrip_vc']!r} seq {item['dedup_seq']}"


def _restore_dividend(db, item, stock_by_nemo, type_id, rep, apply, now):
    stock = stock_by_nemo.get(normalize_nemo(item["nemo"]))
    if stock is None:
        rep.add("dividends", "missing_stock", _describe(item))
        return
    fec_lim = _parse_date(item["fec_lim"])
    row = db.query(Dividend).filter_by(
        stock_id=stock.id, fec_lim=fec_lim, descrip_vc=item["descrip_vc"], dedup_seq=item["dedup_seq"]
    ).one_or_none()
    wanted = {"tipo_id": type_id[item["tipo"]], "declared_currency": item["declared_currency"],
              "declared_amount": item["declared_amount"]}

    if row is None:
        if not item["created"]:
            rep.add("dividends", "missing_base", _describe(item))  # falta cargar el archivo base
            return
        rep.add("dividends", "created")
        if apply:
            db.add(Dividend(
                stock_id=stock.id, descrip_vc=item["descrip_vc"], fec_lim=fec_lim,
                fec_pago=_parse_date(item["fec_pago"]), paid_amount=item["paid_amount"],
                fx_pending=item["fx_pending"], num_acc_ant=item["num_acc_ant"],
                num_acc_der=item["num_acc_der"], num_acc_nue=item["num_acc_nue"],
                pre_ant_vc=item["pre_ant_vc"], pre_ex_vc=item["pre_ex_vc"], dedup_seq=item["dedup_seq"],
                source_file=MANUAL_SOURCE_FILE, captured_at=now, classification_source="manual",
                reviewed_at=now, **wanted))
        _log(db, apply, target_table="dividends", target_nemo=stock.nemo, target_descrip=item["descrip_vc"],
             effective_date=fec_lim, change_type="add_row", old_value=None, new_value=item["tipo"])
        return

    current = {k: getattr(row, k) for k in wanted}
    if current == wanted:
        if row.classification_source == "manual":
            rep.add("dividends", "same")
            return
        # same values, but the review mark was lost: keep it so reloads never overwrite the row
        rep.add("dividends", "marked_manual")
        old_src = row.classification_source
        if apply:
            row.classification_source = "manual"
            row.reviewed_at = now
        _log(db, apply, target_table="dividends", target_nemo=stock.nemo, target_descrip=item["descrip_vc"],
             effective_date=fec_lim, change_type="restore", old_value=old_src,
             new_value="manual (valores sin cambio)")
        return
    if row.classification_source == "manual":
        rep.add("dividends", "conflict", f"{_describe(item)} ya es manual con otros valores")
        return
    rep.add("dividends", "updated")
    old = f"{row.tipo_id}/{row.declared_currency}/{row.declared_amount}"
    if apply:
        for k, v in wanted.items():
            setattr(row, k, v)
        row.classification_source = "manual"
        row.reviewed_at = now
    _log(db, apply, target_table="dividends", target_nemo=stock.nemo, target_descrip=item["descrip_vc"],
         effective_date=fec_lim, change_type="restore", old_value=old,
         new_value=f"{item['tipo']}/{item['declared_currency']}/{item['declared_amount']}")


def _restore_action(db, item, stock_by_nemo, type_id, rep, apply, now):
    stock = stock_by_nemo.get(normalize_nemo(item["nemo"]))
    if stock is None:
        rep.add("corporate_actions", "missing_stock", _describe(item))
        return
    fec_lim = _parse_date(item["fec_lim"])
    row = db.query(CorporateActionReview).filter_by(
        stock_id=stock.id, fec_lim=fec_lim, descrip_vc=item["descrip_vc"], dedup_seq=item["dedup_seq"]
    ).one_or_none()
    wanted = {"action_type_id": type_id[item["action_type"]], "ratio_new": item["ratio_new"],
              "ratio_old": item["ratio_old"], "counterparty_nemo": item["counterparty_nemo"]}

    if row is None:
        if not item["created"]:
            rep.add("corporate_actions", "missing_base", _describe(item))
            return
        rep.add("corporate_actions", "created")
        if apply:
            db.add(CorporateActionReview(
                stock_id=stock.id, descrip_vc=item["descrip_vc"], fec_lim=fec_lim,
                fec_pago=_parse_date(item["fec_pago"]), dedup_seq=item["dedup_seq"],
                num_acc_ant=0, num_acc_der=0, num_acc_nue=0, source_file=MANUAL_SOURCE_FILE,
                captured_at=now, classification_source="manual", reviewed_at=now, **wanted))
        _log(db, apply, target_table="corporate_actions_review", target_nemo=stock.nemo,
             target_descrip=item["descrip_vc"], effective_date=fec_lim, change_type="add_row",
             old_value=None,
             new_value=f"{item['action_type']}; contraparte {item['counterparty_nemo']}; "
                       f"ratio {item['ratio_new']} / {item['ratio_old']}")
        return

    current = {k: getattr(row, k) for k in wanted}
    if current == wanted:
        if row.classification_source == "manual":
            rep.add("corporate_actions", "same")
            return
        rep.add("corporate_actions", "marked_manual")
        old_src = row.classification_source
        if apply:
            row.classification_source = "manual"
            row.reviewed_at = now
        _log(db, apply, target_table="corporate_actions_review", target_nemo=stock.nemo,
             target_descrip=item["descrip_vc"], effective_date=fec_lim, change_type="restore",
             old_value=old_src, new_value="manual (valores sin cambio)")
        return
    if row.classification_source == "manual":
        rep.add("corporate_actions", "conflict", f"{_describe(item)} ya es manual con otros valores")
        return
    rep.add("corporate_actions", "updated")
    old = f"{row.action_type_id}; contraparte {row.counterparty_nemo}; ratio {row.ratio_new} / {row.ratio_old}"
    if apply:
        for k, v in wanted.items():
            setattr(row, k, v)
        row.classification_source = "manual"
        row.reviewed_at = now
    _log(db, apply, target_table="corporate_actions_review", target_nemo=stock.nemo,
         target_descrip=item["descrip_vc"], effective_date=fec_lim, change_type="restore", old_value=old,
         new_value=f"{item['action_type']}; contraparte {item['counterparty_nemo']}; "
                   f"ratio {item['ratio_new']} / {item['ratio_old']}")
