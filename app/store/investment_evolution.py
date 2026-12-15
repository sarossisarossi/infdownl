"""Evolución de una inversión en acciones: cuántas acciones, OSA y caja quedan tras cada evento.

Reglas (acordadas con el usuario):
- Solo cuentan acciones, OSA y caja; no hay precios.
- Se tiene derecho a un evento si se posee la acción el día `fec_lim` (empezar ese día cuenta; un día
  después no). Las cantidades (acciones liberadas, OSA, splits, canjes) se redondean HACIA ABAJO.
- Acciones liberadas y otras acciones recibidas entran a costo 0, el día `fec_pago` (o `fec_lim` si no hay).
- Emisión de pago (OSA): en `fec_lim` se reciben `acciones x ratio` OSA; una OSA da derecho a una acción.
  Si se marca "ejercer", en `fec_pago` se paga `OSA x precio de ejercicio` (caja negativa, en la moneda del
  precio: CLP, UF o USD) y entran las acciones. Si no se ejerce, la OSA se vende el día que se recibe y su
  valor queda "no disponible" (no hay precios).
- Dividendos en efectivo: `acciones x monto pagado (CLP)` a caja CLP en `fec_pago`.
- Splits: `acciones x ratio_new / ratio_old`. Canjes: se cambian todas las acciones por las del canje.
  Spin-offs y pagos en acciones de otra compañía: se reciben acciones de la contraparte. Fusiones: sin
  cambio para el sobreviviente (informativo). Si el dato está incompleto o es incoherente la fila se
  muestra "no calculado".
- El mismo día, primero se asientan los pagos pendientes y después los eventos con `fec_lim` de ese día.
- Las acciones de otra compañía recibidas (por ejemplo en un spin-off) también reciben sus propios eventos.

`evolve` es lógica pura: recibe funciones que entregan los eventos y los términos manuales, así se puede
probar sin base de datos. `db_providers` las construye desde la base.
"""
from __future__ import annotations

import heapq
import itertools
from datetime import date
from decimal import ROUND_FLOOR, Decimal
import re
from bisect import bisect_right
from typing import Callable

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.extract.dividendos import _parse_chilean_number, _parse_ratio, normalize_descrip, normalize_nemo
from app.store.stock_lookup import stocks_by_norm
from app.models import (
    CorporateActionReview,
    CorporateActionType,
    Dividend,
    DividendType,
    RightsIssueTermsOverride,
    RowClassificationOverride,
    Stock,
)

STRIKE_RE = re.compile(r"(US\$|UF\.?|\$)\s*(\d[\d.,]*)")
SPLIT_TYPES = ("forward_split", "reverse_split")
SHARE_PAY_TYPES = ("bonus_issue", "stock_dividend_inkind")


def _d(x) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(repr(float(x)))


def floor_qty(held: int, ratio_new, ratio_old) -> int:
    """floor(held x ratio_new / ratio_old), exact (no binary-float noise)."""
    return int((Decimal(held) * _d(ratio_new) / _d(ratio_old)).to_integral_value(rounding=ROUND_FLOOR))


TARGET_RE = re.compile(r"\b([A-Z][A-Z0-9]*[-_][A-Z0-9]+)\s+X\s", re.I)


def parse_target(descrip: str, default: str) -> str:
    """Activo que se recibe al ejercer: la serie nombrada antes de "X" (p. ej. CHILE-T); si no, el mismo."""
    m = TARGET_RE.search(descrip or "")
    return normalize_nemo(m.group(1)) if m else default


PRICE_MAX_AGE_DAYS = 7


def _auto_decision(target: str, pay: date, strike, cur, price_for):
    """(ejercer, nota, en_el_dinero, (precio, fecha)) para el modo «ejercer las que están en el dinero»."""
    if strike is None:
        return False, "sin precio de ejercicio: no se puede ejercer", None, None
    if cur != "CLP":
        return True, f"ejercida: precio de ejercicio en {cur}, sin conversión para comparar", None, None
    info = price_for(target, pay) if price_for else None
    if info is None:
        return True, f"ejercida: sin precio de {target} a la fecha", None, None
    price, price_date = info
    if price > strike:
        return True, f"en el dinero: {target} {price:g} > {strike:g} CLP ({price_date})", True, info
    return False, f"fuera del dinero: {target} {price:g} <= {strike:g} CLP ({price_date}): no se ejerce", False, info


def parse_strike(descrip: str) -> tuple[float | None, str | None]:
    """Precio de ejercicio y moneda desde el texto (último importe con $, US$ o UF)."""
    matches = list(STRIKE_RE.finditer(normalize_descrip(descrip)))
    if not matches:
        return None, None
    m = matches[-1]
    try:
        value = _parse_chilean_number(m.group(2).rstrip(".,"))
    except ValueError:
        return None, None
    if value is None:
        return None, None
    symbol = m.group(1)
    currency = "USD" if symbol.startswith("US") else "UF" if symbol.startswith("UF") else "CLP"
    return value, currency


def lot_key(ticker: str, fec_lim, descrip: str, seq: int) -> str:
    return f"{normalize_nemo(ticker)}|{fec_lim}|{normalize_descrip(descrip)}|{seq}"


def _q(x: Decimal) -> float:
    return float(x.quantize(Decimal("1e-8")))


def evolve(
    events_for: Callable[[str, date, date | None], list[dict]],
    terms_for: Callable[[str, date, str], dict | None],
    ticker: str,
    shares: int,
    start: date,
    end: date | None = None,
    exercise: frozenset[str] = frozenset(),
    auto_exercise: bool = False,
    skip: frozenset[str] = frozenset(),
    price_for: Callable[[str, date], tuple[float, date] | None] | None = None,
) -> dict:
    """auto_exercise: ejerce todas las OSA en el dinero. Compara el precio de la acción que se recibe
    (`price_for(ticker, fecha de pago)` -> (precio, fecha del precio)) con el precio de ejercicio; si no hay
    precio comparable (sin serie de precios o moneda distinta de CLP) ejerce igual. `exercise` fuerza el
    ejercicio de un lote y `skip` lo impide (solo tiene efecto con auto_exercise)."""
    ticker = normalize_nemo(ticker)
    holdings: dict[str, int] = {ticker: int(shares)}
    osa: dict[str, int] = {}
    cash: dict[str, Decimal] = {}
    rows: list[dict] = []
    lots: list[dict] = []
    tickers_seen: list[str] = [ticker]
    currencies: list[str] = []
    loaded: set[str] = set()
    heap: list = []
    counter = itertools.count()

    def push(d: date, prio: int, item: tuple):
        heapq.heappush(heap, (d, prio, next(counter), item))

    def load(t: str, since: date, entry: date | None = None):
        """Carga los eventos de `t` desde `since`. Si `entry` (fecha en que entran sus acciones a la
        cartera) es posterior, los eventos de entre `since` y `entry` se aplican en `entry`: p. ej. la
        conversión de CHILE-S a CHILE fechada antes del pago de la OSA que entrega esas acciones."""
        t = normalize_nemo(t)
        if t in loaded:
            return
        loaded.add(t)
        legs: dict[tuple, list[dict]] = {}
        for ev in events_for(t, since, end):
            ev = {**ev, "ticker": t}
            if entry is not None and ev["fec_lim"] < entry:
                ev["clamped_from"] = ev["fec_lim"]
                ev["fec_lim"] = entry
                ev["fec_pago"] = max(ev.get("fec_pago") or entry, entry)
            if ev["kind"] == "action" and ev["action_type"] == "exchange_other":
                legs.setdefault((ev["fec_lim"], normalize_descrip(ev["descrip"])), []).append(ev)
            else:
                push(ev["fec_lim"], 1, ("event", ev))
        for (fec_lim, _), group in legs.items():
            push(fec_lim, 1, ("event", {**group[0], "legs": group}))

    def snapshot_row(d: date, ticker_: str, kind: str, label: str, description: str, *,
                     d_shares: dict | None = None, d_osa: int = 0, d_cash: dict | None = None,
                     notes: list[str] | None = None, unavailable: bool = False, lot: dict | None = None,
                     calculated: bool = True):
        for t in holdings:
            if t not in tickers_seen:
                tickers_seen.append(t)
        for c in (d_cash or {}):
            if c not in currencies:
                currencies.append(c)
        rows.append({
            "date": d.isoformat(), "ticker": ticker_, "kind": kind, "label": label,
            "description": description, "calculated": calculated, "unavailable": unavailable,
            "delta_shares": d_shares or {}, "delta_osa": d_osa,
            "delta_cash": {c: _q(v) for c, v in (d_cash or {}).items()},
            "holdings": {t: n for t, n in holdings.items() if n or t == ticker},
            "osa": sum(osa.values()), "cash": {c: _q(v) for c, v in cash.items()},
            "notes": notes or [], "lot": lot,
        })

    def info(d: date, ev: dict, label: str, note: str, calculated: bool = True):
        snapshot_row(d, ev["ticker"], ev["kind"], label, ev["descrip"], notes=[note], calculated=calculated)

    def settle(d: date, ev: dict, kind: str, label: str, *, shares_delta: dict[str, int] | None = None,
               cash_delta: dict[str, Decimal] | None = None, osa_delta: int = 0, lot_k: str | None = None,
               notes: list[str] | None = None):
        notes = list(notes or [])
        if ev.get("clamped_from"):
            notes.append(f"evento del {ev['clamped_from']}, anterior a la entrada de estas acciones: aplicado el día de entrada")
        push(d, 0, ("settle", {"ev": ev, "kind": kind, "label": label, "shares": shares_delta or {},
                               "cash": cash_delta or {}, "osa": osa_delta, "lot": lot_k, "notes": notes}))

    load(ticker, start)
    snapshot_row(start, ticker, "start", "Inicio", f"{shares} acciones de {ticker}", d_shares={ticker: int(shares)})

    while heap:
        d, prio, _, item = heapq.heappop(heap)
        what, payload = item
        if what == "settle":
            st = payload
            for t, n in st["shares"].items():
                holdings[t] = holdings.get(t, 0) + n
                if n > 0 and t != ticker:
                    load(t, st["ev"]["fec_lim"], entry=d)
            for c, v in st["cash"].items():
                cash[c] = cash.get(c, Decimal(0)) + v
            if st["lot"] is not None:
                osa[st["lot"]] = osa.get(st["lot"], 0) + st["osa"]
            snapshot_row(d, st["ev"]["ticker"], st["kind"], st["label"], st["ev"]["descrip"],
                         d_shares=st["shares"], d_osa=st["osa"], d_cash=st["cash"], notes=st["notes"],
                         lot=next((l for l in lots if l["key"] == st["lot"]), None))
            continue

        ev = payload
        t = ev["ticker"]
        held = holdings.get(t, 0)
        if held <= 0:
            continue  # no se posee la acción ese día: no hay derecho
        pay = ev.get("fec_pago") or ev["fec_lim"]

        if ev["kind"] == "dividend":
            paid = ev.get("paid_amount")
            if not paid:
                info(d, ev, f"Dividendo {ev['tipo']}", "sin monto pagado: no calculado", calculated=False)
                continue
            amount = Decimal(held) * _d(paid)
            settle(pay, ev, "dividend", f"Dividendo {ev['tipo']}", cash_delta={"CLP": amount},
                   notes=[f"{held} acciones x {paid} CLP (derecho al {ev['fec_lim']})"])
            continue

        a = ev["action_type"]
        rn, ro = ev.get("ratio_new"), ev.get("ratio_old")
        cp = normalize_nemo(ev["counterparty"]) if ev.get("counterparty") else None
        ready = rn is not None and ro is not None and ro != 0 and rn > 0

        if a in SHARE_PAY_TYPES:
            target = cp or t
            if not ready:
                info(d, ev, "Acciones recibidas", "falta ratio: no calculado", calculated=False)
                continue
            qty = floor_qty(held, rn, ro)
            settle(pay, ev, "bonus" if a == "bonus_issue" else "stock_payment",
                   "Acciones liberadas" if a == "bonus_issue" else f"Acciones de {target}",
                   shares_delta={target: qty},
                   notes=[f"{held} x {rn:g} / {ro:g} = {qty} (hacia abajo), costo 0"])
        elif a in SPLIT_TYPES:
            if not ready or (cp and cp != t):
                info(d, ev, "Split", "ratio o contraparte dudosa: no calculado, revisar el dato", calculated=False)
                continue
            new_total = floor_qty(held, rn, ro)
            settle(pay, ev, "split", "Split", shares_delta={t: new_total - held},
                   notes=[f"{held} x {rn:g} / {ro:g} = {new_total} (hacia abajo)"])
        elif a == "spinoff":
            if not ready or not cp or cp == t:
                info(d, ev, "División", "sin ratio o contraparte válida: no calculado", calculated=False)
                continue
            qty = floor_qty(held, rn, ro)
            settle(pay, ev, "spinoff", f"División: acciones de {cp}", shares_delta={cp: qty},
                   notes=[f"{held} x {rn:g} / {ro:g} = {qty} (hacia abajo), costo 0"])
        elif a == "exchange_other":
            legs = ev.get("legs", [ev])
            usable = [l for l in legs if l.get("counterparty") and normalize_nemo(l["counterparty"]) != t
                      and l.get("ratio_new") is not None and l.get("ratio_old")]
            if not usable:
                info(d, ev, "Canje", "sin cambio en tus acciones o dato incompleto: no calculado", calculated=False)
                continue
            delta = {t: -held}
            notes = []
            for l in usable:
                c = normalize_nemo(l["counterparty"])
                q = floor_qty(held, l["ratio_new"], l["ratio_old"])
                delta[c] = delta.get(c, 0) + q
                notes.append(f"{held} x {l['ratio_new']:g} / {l['ratio_old']:g} = {q} {c} (hacia abajo)")
            if len(usable) < len(legs):
                notes.append("hay series del canje sin dato completo")
            settle(pay, ev, "exchange", "Canje", shares_delta=delta, notes=notes)
        elif a == "merger":
            info(d, ev, "Fusión / absorción", "sin cambio en tus acciones del sobreviviente")
        elif a == "rights_issue":
            seq = ev.get("dedup_seq", 0)
            key = lot_key(t, ev["fec_lim"], ev["descrip"], seq)
            terms = terms_for(t, ev["fec_lim"], ev["descrip"]) or {}
            t_rn, t_ro = terms.get("ratio_new"), terms.get("ratio_old")
            source = "override" if t_rn is not None and t_ro else None
            if source is None and ready:
                t_rn, t_ro, source = rn, ro, "guardado"
            if source is None:
                t_rn, t_ro = _parse_ratio(normalize_descrip(ev["descrip"]))
                source = "texto" if t_rn is not None and t_ro else None
            if source is None or not t_ro:
                info(d, ev, "Emisión de pago", "no se pudo obtener el ratio: no calculado", calculated=False)
                continue
            strike, cur = terms.get("strike_price"), terms.get("strike_currency")
            strike_src = "override" if strike is not None else None
            if strike is None:
                strike, cur = parse_strike(ev["descrip"])
                strike_src = "texto" if strike is not None else None
            qty = floor_qty(held, t_rn, t_ro)
            target = parse_target(ev["descrip"], t)
            price_info, auto_note, itm = None, None, None
            if key in exercise:
                want = True
            elif auto_exercise and key in skip:
                want = False
                auto_note = "no ejercida (desmarcada a mano)"
            elif auto_exercise:
                want, auto_note, itm, price_info = _auto_decision(target, pay, strike, cur, price_for)
            else:
                want = False
            exercised = want and strike is not None and qty > 0
            lot = {
                "key": key, "ticker": t, "osa_name": ev.get("counterparty") or f"{t}-OSA", "qty": qty,
                "fec_lim": ev["fec_lim"].isoformat(), "fec_pago": pay.isoformat(), "descrip": ev["descrip"],
                "ratio_new": t_rn, "ratio_old": t_ro, "ratio_source": source,
                "strike": strike, "currency": cur, "strike_source": strike_src, "exercised": exercised,
                "nemo": t, "target": target,
                "itm": itm, "price": price_info[0] if price_info else None,
                "price_date": price_info[1].isoformat() if price_info else None, "auto_note": auto_note,
            }
            lots.append(lot)
            osa[key] = qty
            notes = [f"{held} x {t_rn:g} / {t_ro:g} = {qty} OSA (hacia abajo)"]
            if auto_note:
                notes.append(auto_note)
            snapshot_row(d, t, "osa_received", f"OSA recibidas ({lot['osa_name']})", ev["descrip"],
                         d_osa=qty, notes=notes, lot=lot)
            if exercised:
                settle(pay, ev, "osa_exercise", "Ejercicio de OSA", shares_delta={target: qty},
                       cash_delta={cur: -(Decimal(qty) * _d(strike))}, osa_delta=-qty, lot_k=key,
                       notes=[f"{qty} OSA x {strike:g} {cur} por acción → {qty} {target}"])
            else:
                osa[key] = 0
                why = "sin precio de ejercicio" if strike is None and key in exercise else "no ejercida"
                snapshot_row(d, t, "osa_sold", "OSA vendidas el día de recepción", ev["descrip"], d_osa=-qty,
                             notes=[f"{why}: valor no disponible (sin precios)"], unavailable=True, lot=lot)
        else:
            info(d, ev, "Evento sin clasificar" if a == "manual_review" else a, "sin cálculo", calculated=False)

    final = {
        "holdings": {t: n for t, n in holdings.items() if n or t == ticker},
        "osa": sum(osa.values()),
        "cash": {c: _q(v) for c, v in cash.items()},
    }
    return {
        "ticker": ticker, "start_date": start.isoformat(), "initial_shares": int(shares),
        "tickers": tickers_seen, "currencies": currencies, "rows": rows, "lots": lots, "final": final,
    }


# ----------------------------------------------------------------------------- acceso a la base


def db_price_for(db: Session) -> Callable[[str, date], tuple[float, date] | None]:
    """Último cierre del ticker en la fecha o hasta PRICE_MAX_AGE_DAYS antes (precios sin ajustar)."""
    from datetime import timedelta

    from app.models import Price

    stock_by_norm = {k: v.id for k, v in stocks_by_norm(db).items()}

    def price_for(ticker: str, on: date):
        sid = stock_by_norm.get(normalize_nemo(ticker))
        if sid is None:
            return None
        row = (
            db.query(Price.business_date, Price.cierre)
            .filter(Price.stock_id == sid, Price.business_date <= on,
                    Price.business_date >= on - timedelta(days=PRICE_MAX_AGE_DAYS), Price.cierre > 0)
            .order_by(Price.business_date.desc())
            .first()
        )
        return (float(row.cierre), row.business_date) if row else None

    return price_for


_RATIO_RE = re.compile(r"(\d[\d.,]*)\s*X\s*(\d[\d.,]*)", re.I)
_REMANENTE_RE = re.compile(r"REMANENTE|\bREM\b", re.I)
FX_CODE = {"USD": "USDCLP", "UF": "CLFCLP"}


def rights_fields(nemo: str, descrip: str, fec_pago: date | None, ratio_new, ratio_old, terms: dict | None,
                  fx: Callable[[str, date], float | None]) -> dict:
    """Lo que necesita el ajuste de precios de una emisión de pago: `n` (acciones nuevas por antigua), `strike`
    en CLP (convertido a la fecha de término) y `motivo` si no se puede calcular. `terms`: correcciones a mano."""
    terms = terms or {}
    out = {"n": None, "strike": None, "motivo": None,
           "valor_manual": terms.get("valor_derecho"), "nota": terms.get("note")}
    rn, ro = terms.get("ratio_new"), terms.get("ratio_old")
    if not (rn and ro):
        rn, ro = ratio_new, ratio_old
    if not (rn and ro):
        rn, ro = _parse_ratio(normalize_descrip(descrip))
    if not (rn and ro):
        m = _RATIO_RE.search(descrip or "")
        rn, ro = (_parse_chilean_number(x.rstrip(".,")) for x in m.groups()) if m else (None, None)
    k, cur = terms.get("strike_price"), terms.get("strike_currency")
    if k is None:
        k, cur = parse_strike(descrip)
    if rn and ro:
        out["n"] = float(rn) / float(ro)
    if k is not None and cur != "CLP":
        rate = fx(cur, fec_pago) if fec_pago else None
        k = None if rate is None else k * rate
    out["strike"] = k
    if out["valor_manual"] is not None:
        return out
    if parse_target(descrip, normalize_nemo(nemo)) != normalize_nemo(nemo):
        out["motivo"] = "entrega otra serie: anotar el valor a mano"
    elif out["n"] is None:
        out["motivo"] = "no se pudo obtener el ratio"
    elif k is None:
        out["motivo"] = "sin precio de ejercicio (o sin tipo de cambio)"
    return out


def db_fx(db: Session) -> Callable[[str, date], float | None]:
    """Tipo de cambio a CLP desde EODHD (último dato hasta 10 días antes de la fecha)."""
    cache: dict[str, tuple[list, list]] = {}

    def fx(cur: str, day: date) -> float | None:
        code = FX_CODE.get(cur)
        if code is None:
            return None
        if code not in cache:
            # con exchange_code se usa el índice; sin él se recorre toda la tabla (30 s)
            rows = db.execute(text("select date, close from eodhd.eod_price where exchange_code = 'FOREX' "
                                   "and code = :c and close > 0 order by date"), {"c": code}).all()
            cache[code] = ([r[0] for r in rows], [float(r[1]) for r in rows])
        dates, values = cache[code]
        i = bisect_right(dates, day) - 1
        return values[i] if i >= 0 and (day - dates[i]).days <= 10 else None

    return fx


def db_providers(db: Session):
    """(events_for, terms_for) respaldadas por la base, sin las filas excluidas."""
    stock_by_norm = stocks_by_norm(db)
    div_type = {t.id: t.code for t in db.query(DividendType)}
    act_type = {t.id: t.code for t in db.query(CorporateActionType)}
    excluded = {
        (o.target_table, o.nemo, o.descrip_norm, o.fec_lim)
        for o in db.query(RowClassificationOverride).filter(RowClassificationOverride.action == "exclude")
    }
    terms = {
        (o.nemo, o.fec_lim, o.descrip_norm): {
            "strike_price": o.strike_price, "strike_currency": o.strike_currency,
            "ratio_new": o.ratio_new, "ratio_old": o.ratio_old,
            "valor_derecho": o.valor_derecho, "note": o.note,
        }
        for o in db.query(RightsIssueTermsOverride)
    }

    def is_excluded(table: str, nemo: str, descrip: str, fec_lim: date) -> bool:
        return (table, normalize_nemo(nemo), normalize_descrip(descrip), fec_lim) in excluded

    fx = db_fx(db)

    def events_for(ticker: str, since: date, until: date | None) -> list[dict]:
        stock = stock_by_norm.get(normalize_nemo(ticker))
        if stock is None:
            return []
        out: list[dict] = []
        dq = db.query(Dividend).filter(Dividend.stock_id == stock.id, Dividend.fec_lim >= since)
        aq = db.query(CorporateActionReview).filter(
            CorporateActionReview.stock_id == stock.id, CorporateActionReview.fec_lim >= since)
        if until is not None:
            dq = dq.filter(Dividend.fec_lim <= until)
            aq = aq.filter(CorporateActionReview.fec_lim <= until)
        for r in dq.order_by(Dividend.fec_lim, Dividend.dedup_seq):
            if is_excluded("dividends", stock.nemo, r.descrip_vc, r.fec_lim):
                continue
            out.append({"kind": "dividend", "fec_lim": r.fec_lim, "fec_pago": r.fec_pago,
                        "tipo": div_type[r.tipo_id], "descrip": r.descrip_vc, "paid_amount": r.paid_amount})
        for r in aq.order_by(CorporateActionReview.fec_lim, CorporateActionReview.dedup_seq):
            if is_excluded("corporate_actions_review", stock.nemo, r.descrip_vc, r.fec_lim):
                continue
            out.append({"kind": "action", "fec_lim": r.fec_lim, "fec_pago": r.fec_pago,
                        "action_type": act_type[r.action_type_id], "descrip": r.descrip_vc,
                        "ratio_new": r.ratio_new, "ratio_old": r.ratio_old,
                        "counterparty": r.counterparty_nemo, "dedup_seq": r.dedup_seq})
        _add_rights_fields(out, stock.nemo)
        return out

    def _add_rights_fields(out: list[dict], nemo: str) -> None:
        by_lim: dict[date, list[dict]] = {}
        for e in out:
            if e["kind"] == "action" and e["action_type"] == "rights_issue":
                t = terms.get((normalize_nemo(nemo), e["fec_lim"], normalize_descrip(e["descrip"])))
                e.update(rights_fields(nemo, e["descrip"], e["fec_pago"], e["ratio_new"], e["ratio_old"], t, fx))
                by_lim.setdefault(e["fec_lim"], []).append(e)
        # una emisión por fecha límite: la primera vuelta; las siguientes y los remanentes no se suman
        for rows in by_lim.values():
            main = [e for e in rows if not _REMANENTE_RE.search(e["descrip"])]
            main.sort(key=lambda e: (e["fec_pago"] or date.max, e["dedup_seq"]))
            for e in rows:
                if e["valor_manual"] is None and (not main or e is not main[0]):
                    e["motivo"] = "segunda vuelta o remanente: no se suma"

    def terms_for(ticker: str, fec_lim: date, descrip: str) -> dict | None:
        return terms.get((normalize_nemo(ticker), fec_lim, normalize_descrip(descrip)))

    return events_for, terms_for
