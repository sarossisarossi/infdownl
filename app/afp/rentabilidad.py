"""Rentabilidad mensual de la cartera de acciones (ACC) de cada AFP, por fondo.

Para el mes m: se toma la cartera al cierre del mes anterior (fecha d0: nominales y precio) y se valoriza al cierre
del mes (fecha d1) **con los mismos nominales** (no considera compras ni ventas del mes):

    valor final = nominales × precio final + dividendos + lo recibido por acciones corporativas

Eventos con fecha límite (último día con derecho) en (d0, d1]:
- dividendos en efectivo (y "optativo", tomado como efectivo): nominales × monto pagado (CLP);
- split / liberadas de la misma acción: los nominales se multiplican por el factor;
- división, dividendo en acciones, liberadas de otra sociedad y canje: se reciben nominales × ratio de la acción
  contraparte, valorizadas a su precio final (fila debajo de la acción). En el canje la acción original se entrega;
- emisión de pago (OSA): valor teórico del derecho = ratio × máx(precio ex − precio de suscripción, 0) por acción,
  con el precio ex = primer precio SAFP después de la fecha límite. Solo si la suscripción es en pesos;
- fusión y eventos sin clasificar: se anotan, sin cálculo.

El ratio de las divisiones, dividendos en acciones y canjes se contrasta con lo que muestran las carteras (acciones
recibidas / nominales iniciales, mediana entre AFP y fondos): si calza con el ratio guardado al revés, se usa el de
las carteras y se avisa.

Precio final: el de las carteras de las AFP en d1 (es el mismo para todas); si ninguna la tiene, el último precio
SAFP hasta 7 días antes de d1; si la acción cambió de nombre en el mes (alias), el del nombre nuevo. Una acción
sin precio final queda fuera del cálculo y se informa la cobertura (valor inicial valorizado / valor inicial).

Los resultados se guardan junto al parquet consolidado (resumen por AFP y detalle por acción) y se rearman si el
parquet o los eventos de la base cambiaron.
"""
from __future__ import annotations

import bisect
import json
import re
import statistics
import threading
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from app.afp import service

CASH = ("provisorio", "definitivo", "adicional", "eventual", "reparto_capital", "optativo")
SPLITS = ("forward_split", "reverse_split")
RECEIVE = ("spinoff", "stock_dividend_inkind", "exchange_other")
RATIO_TOL = 0.03          # diferencia relativa para considerar que el ratio observado calza
PRICE_MAX_AGE = 7         # días hacia atrás para el precio SAFP de cierre
VERSION = 3               # cambia si cambia el cálculo o el formato de los archivos (fuerza rearmarlos)
# Fuente de precios: "safp" = precios de valorización SAFP (los de las carteras); "cierre" = cierre del boletín
# bursátil → cierre EODHD del día → último cierre del boletín (aunque sea viejo) → SAFP del día hábil siguiente
FUENTES = ("safp", "cierre")
FUENTE_LABEL = {"safp": "precios SAFP", "cierre": "precios de cierre"}

TIPO_LABEL = {
    "forward_split": "Split", "reverse_split": "Split inverso", "bonus_issue": "Liberadas",
    "spinoff": "División", "stock_dividend_inkind": "Dividendo en acciones", "exchange_other": "Canje",
    "rights_issue": "Emisión de pago (derecho)", "merger": "Fusión", "manual_review": "Evento sin clasificar",
    "alias": "Cambio de nombre",
}


def _close(a: float, b: float) -> bool:
    return b != 0 and abs(a / b - 1) <= RATIO_TOL


# ------------------------------------------------------------------ cálculo de una acción en un mes (puro)
def stock_month(nemo: str, n0: float, p0: float, events: list[dict],
                price_end: Callable[[str], float | None],
                price_cum: Callable[[str, date], float | None],
                observed_ratio: Callable[[str], float | None],
                terms_for: Callable[[str, date, str], dict | None] = lambda *a: None,
                parse_ratio: Callable[[str], tuple] = lambda d: (None, None),
                parse_strike: Callable[[str], tuple] = lambda d: (None, None),
                main_gone: bool = False) -> dict:
    """Valoriza n0 acciones de `nemo` (precio inicial p0) al cierre del mes, con los `events` del mes ordenados
    por fecha límite. `price_cum(nemo, d)`: último precio hasta d (con derecho). `main_gone`: la acción ya no está en
    ninguna cartera al cierre (si además las carteras muestran lo recibido, la acción se entregó: canje/disolución).
    Devuelve la fila principal (`main`) y las filas de eventos (`subs`)."""
    n = n0
    cash = div_ps = rights = 0.0
    subs: list[dict] = []
    notes: list[str] = []
    gives_up = False

    def sub(tipo, descrip, qty=None, px=None, valor=None, nota=None, rel=None, fec_lim=None, recibe=False):
        # recibe: acciones de otra sociedad que suman al valor final (división, canje…)
        subs.append({"tipo": tipo, "descrip": descrip, "nemo": rel or nemo, "nominales": qty, "px_fin": px,
                     "valor": valor, "nota": nota, "fec_lim": fec_lim, "recibe": recibe})

    for ev in events:
        fl = ev["fec_lim"]
        if ev["kind"] == "dividend":
            pa_ = ev.get("paid_amount")
            if ev.get("tipo") in CASH and pa_ and pa_ > 0:
                cash += n * pa_
                div_ps += pa_ * n / n0 if n0 else 0.0
            elif ev.get("tipo") in CASH:
                notes.append(f"dividendo sin monto pagado ({fl})")
            continue
        a, rn, ro = ev.get("action_type"), ev.get("ratio_new"), ev.get("ratio_old")
        cp = ev.get("counterparty")
        cpn = service_normalize(cp) if cp else None
        same = not cpn or cpn == nemo
        ok = bool(rn and ro and rn > 0 and ro > 0)
        if a in SPLITS and same:
            if not ok:
                sub(a, ev["descrip"], nota="ratio incompleto: no calculado", fec_lim=fl)
                continue
            m = rn / ro
            sub(a, ev["descrip"], qty=n * m, nota=f"nominales × {m:.6g}", fec_lim=fl)
            n *= m
        elif a == "bonus_issue" and same:
            if not ok:
                sub(a, ev["descrip"], nota="ratio incompleto: no calculado", fec_lim=fl)
                continue
            m = 1 + rn / ro
            sub(a, ev["descrip"], qty=n * m, nota=f"nominales × {m:.6g}", fec_lim=fl)
            n *= m
        elif a in RECEIVE or a == "bonus_issue":
            if not (ok and cpn and cpn != nemo):
                sub(a, ev["descrip"], nota="sin ratio o contraparte: no calculado", fec_lim=fl)
                continue
            seen = False
            for leg, r in _legs(ev["descrip"], cpn, rn / ro, nemo):
                nota = None
                obs = observed_ratio(leg)
                if obs is not None:
                    seen = True
                    if not _close(obs, r):
                        if _close(obs, 1 / r):
                            nota = f"ratio guardado al revés ({r:.6g}); se usa el de las carteras: {obs:.6g}"
                            r = 1 / r
                        else:
                            nota = f"ojo: las carteras muestran {obs:.6g} {leg} por acción, el ratio da {r:.6g}"
                qty = n * r
                px = price_end(leg)
                if px is None:
                    nota = "; ".join(x for x in (nota, f"sin precio final de {leg}: no calculado") if x)
                sub(a, ev["descrip"], qty=qty, px=px, valor=qty * px if px is not None else None, nota=nota,
                    rel=leg, fec_lim=fl, recibe=True)
            if a == "exchange_other" or (main_gone and seen):
                gives_up = True
        elif a == "rights_issue":
            t = terms_for(nemo, fl, ev["descrip"]) or {}
            rr = (t.get("ratio_new") / t["ratio_old"]) if t.get("ratio_new") is not None and t.get("ratio_old") \
                else (rn / ro if ok else None)
            if rr is None:
                prn, pro = parse_ratio(ev["descrip"])
                rr = prn / pro if prn is not None and pro else None
            strike, cur = (t.get("strike_price"), t.get("strike_currency")) if t.get("strike_price") is not None \
                else parse_strike(ev["descrip"])
            if rr is None or strike is None:
                sub(a, ev["descrip"], nota="sin ratio o precio de suscripción: no valorado", fec_lim=fl)
                continue
            if cur != "CLP":
                sub(a, ev["descrip"], qty=n * rr, nota=f"suscripción en {cur}: no valorado (no hay tipo de cambio)",
                    fec_lim=fl)
                continue
            # precio teórico ex derecho: (P con derecho + ratio × suscripción) / (1 + ratio). No depende de que el
            # precio publicado después de la fecha límite ya esté ex (en acciones poco transadas suele no estarlo)
            pc = price_cum(nemo, fl) or p0
            terp = (pc + rr * strike) / (1 + rr)
            v = rr * max(terp - strike, 0.0)
            rights += n * v
            sub(a, ev["descrip"], qty=n * rr, px=max(terp - strike, 0.0), valor=n * v,
                nota=f"derecho = precio ex teórico {terp:,.2f} − suscripción {strike:,.2f} "
                     f"(precio con derecho {pc:,.2f})", fec_lim=fl)
        else:
            sub(a or "otro", ev["descrip"], nota="sin cálculo", fec_lim=fl)

    if gives_up:
        n = 0.0
    p1 = price_end(nemo) if n else None
    missing = (n > 0 and p1 is None) or any(s["recibe"] and s["valor"] is None for s in subs)
    if n > 0 and p1 is None:
        notes.append("sin precio final")
    v0 = n0 * p0
    v1 = (n * p1 if p1 is not None else 0.0) + cash + rights + sum(s["valor"] or 0.0 for s in subs if s["recibe"])
    return {"main": {"nemo": nemo, "n0": n0, "p0": p0, "n1": n, "p1": p1, "div_ps": div_ps, "dividendos": cash,
                     "derechos": rights, "v0": v0, "v1": None if missing else v1,
                     "retorno": None if missing or not v0 else v1 / v0 - 1, "nota": "; ".join(notes) or None,
                     "sin_precio": bool(missing)},
            "subs": subs}


LEG_RE = re.compile(r"(\d[\d.,]*)\s+([A-Z][A-Z0-9]*(?:[-_][A-Z0-9]+)*)\b")


def _legs(descrip: str, cpn: str, r: float, own: str = "") -> list[tuple[str, float]]:
    """Acciones recibidas por acción: la contraparte guardada con su ratio y, si el texto nombra varias series
    ("0,01235 POTASIOS-A 0.00082 POTASIOS-B X1"), también las demás, con el ratio del texto."""
    from app.extract.dividendos import _parse_chilean_number

    head = re.split(r"\sX\s?\d", (descrip or "").upper())[0]
    pairs = []
    for num, nm in LEG_RE.findall(head):
        try:
            v = _parse_chilean_number(num.rstrip(".,"))
        except ValueError:
            v = None
        if v:
            pairs.append((service_normalize(nm), v))
    names = [p for p, _ in pairs]
    if len(pairs) < 2 or cpn not in names:
        return [(cpn, r)]
    return [(cpn, r)] + [(nm, v) for nm, v in pairs if nm not in (cpn, own)]


def service_normalize(nemo: str) -> str:
    from app.extract.dividendos import normalize_nemo
    return normalize_nemo(nemo)


# ------------------------------------------------------------------ datos
def _holdings() -> dict[tuple[str, str], list[tuple[date, dict[str, tuple[float, float, str | None]]]]]:
    """(afp, fondo) → [(fecha, {nemo normalizado: (nominales, precio, emisor)})] ordenado por fecha."""
    _, output = service.paths()
    t = service._dataset_for(output, [service.ACC]).to_table(
        columns=["afp", "tipo_de_fondo", "fecha", "nemotecnico_del_instrumento", "nombre_del_emisor", "unidades",
                 "precio", "inversion"],
        filter=ds.field("tipo_de_instrumento") == service.ACC)
    g = t.group_by(["afp", "tipo_de_fondo", "fecha", "nemotecnico_del_instrumento"]).aggregate(
        [("unidades", "sum"), ("inversion", "sum"), ("precio", "max"), ("nombre_del_emisor", "max")]).to_pylist()
    tmp: dict[tuple[str, str], dict[date, dict]] = {}
    for r in g:
        if r["fecha"] is None or not r["nemotecnico_del_instrumento"]:
            continue
        # precio publicado (en los archivos antiguos `inversion` viene redondeada); si falta, inversión / nominales
        u = r["unidades_sum"] or 0.0
        inv = u * r["precio_max"] if r["precio_max"] else (r["inversion_sum"] or 0.0)
        nemo = service_normalize(r["nemotecnico_del_instrumento"])
        d = tmp.setdefault((r["afp"], r["tipo_de_fondo"]), {}).setdefault(r["fecha"], {})
        pu, pinv, em = d.get(nemo, (0.0, 0.0, None))
        d[nemo] = (pu + u, pinv + inv, em or r["nombre_del_emisor_max"])
    out = {}
    for k, by_date in tmp.items():
        out[k] = [(f, {n: (u, (inv / u if u else 0.0), em) for n, (u, inv, em) in by_date[f].items()})
                  for f in sorted(by_date)]
    return out


def events_version(db) -> str:
    """Huella de los datos de eventos y precios corregidos: si cambia, hay que recalcular."""
    from sqlalchemy import text
    q = """select (select count(*)||':'||coalesce(max(captured_at)::text,'')||':'||coalesce(max(reviewed_at)::text,'')
                   from dividends),
                  (select count(*)||':'||coalesce(max(captured_at)::text,'')||':'||coalesce(max(reviewed_at)::text,'')
                   from corporate_actions_review),
                  (select count(*)||':'||coalesce(max(created_at)::text,'') from row_classification_override),
                  (select count(*)||':'||coalesce(max(created_at)::text,'') from rights_issue_terms_override),
                  (select count(*)||':'||coalesce(max(created_at)::text,'')||':'||coalesce(max(revoked_at)::text,'')
                   from nemo_alias),
                  (select count(*)||':'||coalesce(max(created_at)::text,'')||':'||coalesce(max(revoked_at)::text,'')
                   from price_override)"""
    return "|".join(str(x) for x in db.execute(text(q)).one())


DETALLE_SCHEMA = pa.schema([
    ("mes", pa.string()), ("fondo", pa.string()), ("afp", pa.string()), ("fecha_ini", pa.date32()),
    ("fecha_fin", pa.date32()), ("orden", pa.int32()), ("nivel", pa.int8()), ("nemo", pa.string()),
    ("padre", pa.string()), ("emisor", pa.string()), ("tipo", pa.string()), ("descrip", pa.string()),
    ("fec_lim", pa.date32()), ("nominales_ini", pa.float64()), ("px_ini", pa.float64()),
    ("nominales_fin", pa.float64()), ("px_fin", pa.float64()), ("dividendo_por_accion", pa.float64()),
    ("dividendos", pa.float64()), ("derechos", pa.float64()), ("valor_ini", pa.float64()),
    ("valor_fin", pa.float64()), ("retorno", pa.float64()), ("nota", pa.string()), ("sin_precio", pa.bool_()),
    ("fuente_ini", pa.string()), ("fuente_fin", pa.string()),
])
RESUMEN_SCHEMA = pa.schema([
    ("mes", pa.string()), ("fondo", pa.string()), ("afp", pa.string()), ("fecha_ini", pa.date32()),
    ("fecha_fin", pa.date32()), ("n_acciones", pa.int32()), ("valor_ini", pa.float64()),
    ("valor_ini_valorado", pa.float64()), ("valor_fin", pa.float64()), ("dividendos", pa.float64()),
    ("eventos", pa.float64()), ("retorno", pa.float64()), ("cobertura", pa.float64()), ("n_sin_precio", pa.int32()),
    # fracción del valor final (acciones, sin dividendos) según de dónde salió el precio final; solo en "cierre"
    ("f_boletin", pa.float64()), ("f_eodhd", pa.float64()), ("f_pegado", pa.float64()), ("f_safp", pa.float64()),
])
FUENTE_COL = {"boletin": "f_boletin", "eodhd": "f_eodhd", "boletin_pegado": "f_pegado", "safp": "f_safp"}


class _Ctx:
    """Precios y eventos compartidos por la rentabilidad mensual y la diaria."""

    def __init__(self, holdings, safp: dict[str, list[dict]], events_for, aliases: list[dict]):
        # precios de cierre de las carteras: (fecha, nemo) → precio (mediana entre AFP y fondos)
        cart: dict[tuple[date, str], list[float]] = {}
        for rows in holdings.values():
            for f, h in rows:
                for nemo, (u, p, _) in h.items():
                    if u and p:
                        cart.setdefault((f, nemo), []).append(p)
        self.holdings = holdings
        self.cart_px = {k: statistics.median(v) for k, v in cart.items()}
        self.present = {(f, nemo) for rows in holdings.values() for f, h in rows for nemo, (u, _, _) in h.items() if u}
        self.safp_dates = {n: [r["fecha"] for r in rows if r.get("precio")] for n, rows in safp.items()}
        self.safp_px = {n: [r["precio"] for r in rows if r.get("precio")] for n, rows in safp.items()}
        self.alias_by_old: dict[str, list[dict]] = {}
        for a in aliases:
            self.alias_by_old.setdefault(service_normalize(a["pred"]), []).append(a)
        self._events_for = events_for
        self._ev: dict[str, list[dict]] = {}
        self._obs: dict[tuple, float | None] = {}

    def evs(self, nemo: str, d0: date, d1: date) -> list[dict]:
        if nemo not in self._ev:
            self._ev[nemo] = sorted(self._events_for(nemo, date(1990, 1, 1), None), key=lambda e: e["fec_lim"])
        # fec_lim = último día con derecho: el precio de ese día aún lo incluye, así que el evento es del mes en que
        # la acción queda ex. Cartera en d0 → cuenta desde d0; cartera en d1 (aún con derecho) → es del mes siguiente
        return [e for e in self._ev[nemo] if d0 <= e["fec_lim"] < d1]

    def safp_on_or_before(self, nemo: str, d: date) -> float | None:
        ds_ = self.safp_dates.get(nemo)
        if not ds_:
            return None
        i = bisect.bisect_right(ds_, d) - 1
        return self.safp_px[nemo][i] if i >= 0 and (d - ds_[i]).days <= PRICE_MAX_AGE else None

    def price_at(self, nemo: str, d: date, cartera: bool = True) -> float | None:
        """Precio de cierre en d: el de las carteras (si `cartera`), si no el último SAFP hasta 7 días antes; si
        la acción cambió de nombre hasta d, el del nombre nuevo."""
        p = self.cart_px.get((d, nemo)) if cartera else None
        if p is None:
            p = self.safp_on_or_before(nemo, d)
        if p is None:
            for a in self.alias_by_old.get(nemo, []):
                if a["fec_lim"] <= d:
                    succ = service_normalize(a["succ"])
                    p = (self.cart_px.get((d, succ)) if cartera else None) or self.safp_on_or_before(succ, d)
                    if p is not None:
                        break
        return p

    def observed(self, nemo: str, cp: str, d0: date, d1: date) -> float | None:
        key = (nemo, cp, d0, d1)
        if key not in self._obs:
            vals = []
            for rows in self.holdings.values():
                dates = [f for f, _ in rows]
                i = bisect.bisect_left(dates, d0)
                if i >= len(rows) - 1 or rows[i][0] != d0 or rows[i + 1][0] > d1 + timedelta(days=5):
                    continue
                h0, h1 = rows[i][1], rows[i + 1][1]
                n0 = h0.get(nemo, (0,))[0]
                if n0 > 0 and h0.get(cp, (0,))[0] == 0 and h1.get(cp, (0,))[0] > 0:
                    vals.append(h1[cp][0] / n0)
            self._obs[key] = statistics.median(vals) if vals else None
        return self._obs[key]


Serie = dict[str, tuple[list[date], list[float]]]   # nemo → (fechas ordenadas, precios)


class Cierre:
    """Precio de cierre de una acción en la fecha de mercado d, en este orden:
    1. cierre del boletín bursátil de d (también con condición N);
    2. cierre (sin ajustar) de EODHD de d;
    3. último cierre del boletín antes de d, sin límite de antigüedad (acciones ilíquidas);
    4. precio SAFP del día hábil siguiente (hasta 7 días después): el archivo SAFP de un día trae los precios del
       mercado del día hábil anterior.
    Si la acción cambió de nombre (alias con fecha hasta d), primero se busca el nombre nuevo. Un cierre exacto del día
    (1 o 2) de cualquiera de los dos nombres gana a los respaldos (3 y 4): el día del cambio el nombre viejo aún
    cierra y el nuevo a lo más tiene el SAFP del día siguiente."""

    def __init__(self, cx: "_Ctx", boletin: Serie, eod: Serie):
        self.cx, self.bol, self.eod = cx, boletin, eod

    def dias(self, min_eod: int = 5) -> list[date]:
        """Calendario de mercado: días con boletín, más los días con al menos `min_eod` acciones en EODHD."""
        n: dict[date, int] = {}
        for ds_, _ in self.eod.values():
            for d in ds_:
                n[d] = n.get(d, 0) + 1
        out = {d for ds_, _ in self.bol.values() for d in ds_}
        out.update(d for d, k in n.items() if k >= min_eod)
        return sorted(out)

    def _raw(self, nemo: str, d: date, exacto: bool = False) -> tuple[float, str] | None:
        b = self.bol.get(nemo)
        i = bisect.bisect_right(b[0], d) - 1 if b else -1
        if i >= 0 and b[0][i] == d:
            return b[1][i], "boletin"
        e = self.eod.get(nemo)
        if e:
            j = bisect.bisect_right(e[0], d) - 1
            if j >= 0 and e[0][j] == d:
                return e[1][j], "eodhd"
        if exacto:
            return None
        if i >= 0:
            return b[1][i], "boletin_pegado"
        ds_ = self.cx.safp_dates.get(nemo)
        if ds_:
            j = bisect.bisect_right(ds_, d)
            if j < len(ds_) and (ds_[j] - d).days <= PRICE_MAX_AGE:
                return self.cx.safp_px[nemo][j], "safp"
        return None

    def at(self, nemo: str, d: date) -> tuple[float, str, str] | None:
        """(precio, fuente, nemo usado) o None."""
        nombres = [service_normalize(a["succ"]) for a in self.cx.alias_by_old.get(nemo, []) if a["fec_lim"] <= d]
        nombres.append(nemo)
        for exacto in (True, False):
            for n in nombres:
                r = self._raw(n, d, exacto)
                if r:
                    return r[0], r[1], n
        return None

    def price(self, nemo: str, d: date) -> float | None:
        r = self.at(nemo, d)
        return r[0] if r else None


def compute(holdings, safp: dict[str, list[dict]], events_for, terms_for, aliases: list[dict],
            parse_ratio, parse_strike, cierre: tuple[Serie, Serie] | None = None) -> tuple[dict, dict]:
    """Calcula todo. Devuelve (detalle, resumen) como columnas (dict de listas) con los esquemas de arriba.
    `cierre` = (boletín, EODHD close) → fuente "cierre"; si no, precios SAFP (los de las carteras)."""
    cx = _Ctx(holdings, safp, events_for, aliases)
    pr = Cierre(cx, *cierre) if cierre is not None else None
    cart_px, present, alias_by_old = cx.cart_px, cx.present, cx.alias_by_old
    evs, safp_on_or_before, observed = cx.evs, cx.safp_on_or_before, cx.observed

    det = {f.name: [] for f in DETALLE_SCHEMA}
    res = {f.name: [] for f in RESUMEN_SCHEMA}

    for (afp, fondo), rows in sorted(holdings.items()):
        for (d0, h0), (d1, _h1) in zip(rows, rows[1:]):
            if (d1.year * 12 + d1.month) - (d0.year * 12 + d0.month) != 1:
                continue  # hueco en los datos: no hay "mes anterior"
            mes = f"{d1:%Y-%m}"
            tot = {"v0": 0.0, "v0ok": 0.0, "v1": 0.0, "div": 0.0, "ev": 0.0, "n": 0, "miss": 0, "fv": 0.0}

            if pr is None:
                def price_end(nemo: str, _d1=d1) -> float | None:
                    return cx.price_at(nemo, _d1)
                price_cum = safp_on_or_before
            else:
                def price_end(nemo: str, _d1=d1) -> float | None:
                    return pr.price(nemo, _d1)
                price_cum = pr.price

            ordered = sorted(h0.items(), key=lambda kv: -kv[1][0] * kv[1][1])
            for k, (nemo, (u, p, em)) in enumerate(ordered):
                if u <= 0 or p <= 0:
                    continue
                if pr is None:
                    p_ini, f_ini = p, "cartera"
                else:
                    r0 = pr.at(nemo, d0)
                    p_ini, f_ini = (r0[0], r0[1]) if r0 else (p, "cartera")
                r = stock_month(nemo, u, p_ini, evs(nemo, d0, d1), price_end, price_cum,
                                lambda cp, _n=nemo, _d0=d0, _d1=d1: observed(_n, cp, _d0, _d1),
                                terms_for, parse_ratio, parse_strike, main_gone=(d1, nemo) not in present)
                m = r["main"]
                renamed = f_fin = None
                if pr is None:
                    if m["n1"] and cart_px.get((d1, nemo)) is None and safp_on_or_before(nemo, d1) is None \
                            and m["p1"] is not None:
                        renamed = next((service_normalize(a["succ"]) for a in alias_by_old.get(nemo, [])), None)
                    if m["p1"] is not None:
                        f_fin = "cartera" if cart_px.get((d1, renamed or nemo)) is not None else "safp"
                elif m["n1"] and m["p1"] is not None:
                    r1 = pr.at(nemo, d1)
                    f_fin = r1[1]
                    if r1[2] != nemo:
                        renamed = r1[2]
                    tot["fv"] += m["n1"] * m["p1"]
                    tot[f_fin] = tot.get(f_fin, 0.0) + m["n1"] * m["p1"]
                tot["n"] += 1
                tot["v0"] += m["v0"]
                if m["sin_precio"]:
                    tot["miss"] += 1
                else:
                    tot["v0ok"] += m["v0"]
                    tot["v1"] += m["v1"]
                    tot["div"] += m["dividendos"]
                    tot["ev"] += m["v1"] - m["dividendos"] - (m["n1"] * (m["p1"] or 0.0))
                base = {"mes": mes, "fondo": fondo, "afp": afp, "fecha_ini": d0, "fecha_fin": d1, "orden": k}
                for c, v in {**base, "nivel": 0, "nemo": nemo, "padre": None, "emisor": em, "tipo": "accion",
                             "descrip": None, "fec_lim": None, "nominales_ini": m["n0"], "px_ini": m["p0"],
                             "nominales_fin": m["n1"], "px_fin": m["p1"], "dividendo_por_accion": m["div_ps"],
                             "dividendos": m["dividendos"], "derechos": m["derechos"], "valor_ini": m["v0"],
                             "valor_fin": m["v1"], "retorno": m["retorno"], "nota": m["nota"],
                             "sin_precio": m["sin_precio"], "fuente_ini": f_ini, "fuente_fin": f_fin}.items():
                    det[c].append(v)
                extra = list(r["subs"])
                if renamed:
                    extra.append({"tipo": "alias", "descrip": f"cambio de nombre {nemo} → {renamed}", "nemo": renamed,
                                  "nominales": m["n1"], "px_fin": m["p1"], "valor": None,
                                  "nota": "precio final del nombre nuevo", "fec_lim": None})
                for s in extra:
                    for c, v in {**base, "nivel": 1, "nemo": s["nemo"], "padre": nemo, "emisor": None,
                                 "tipo": s["tipo"], "descrip": s["descrip"], "fec_lim": s["fec_lim"],
                                 "nominales_ini": None, "px_ini": None, "nominales_fin": s["nominales"],
                                 "px_fin": s["px_fin"], "dividendo_por_accion": None, "dividendos": None,
                                 "derechos": None, "valor_ini": None, "valor_fin": s["valor"], "retorno": None,
                                 "nota": s["nota"], "sin_precio": False, "fuente_ini": None,
                                 "fuente_fin": None}.items():
                        det[c].append(v)
            if not tot["n"]:
                continue
            for c, v in {"mes": mes, "fondo": fondo, "afp": afp, "fecha_ini": d0, "fecha_fin": d1,
                         "n_acciones": tot["n"], "valor_ini": tot["v0"], "valor_ini_valorado": tot["v0ok"],
                         "valor_fin": tot["v1"], "dividendos": tot["div"], "eventos": tot["ev"],
                         "retorno": tot["v1"] / tot["v0ok"] - 1 if tot["v0ok"] else None,
                         "cobertura": tot["v0ok"] / tot["v0"] if tot["v0"] else None,
                         "n_sin_precio": tot["miss"],
                         **{col: (tot.get(f, 0.0) / tot["fv"] if pr is not None and tot["fv"] else None)
                            for f, col in FUENTE_COL.items()}}.items():
                res[c].append(v)
    return det, res


# ------------------------------------------------------------------ precios de cierre (fuente "cierre")
def _serie_sql(db, q: str) -> Serie:
    from sqlalchemy import text

    tmp: dict[str, dict[date, float]] = {}
    for nemo, d, px in db.execute(text(q)):
        tmp.setdefault(service_normalize(nemo), {})[d] = float(px)
    return {n: (sorted(v), [v[d] for d in sorted(v)]) for n, v in tmp.items()}


def boletin_closes(db) -> Serie:
    """Cierres de los boletines bursátiles (tabla prices), todas las condiciones."""
    return _serie_sql(db, "select s.nemo, p.business_date, p.cierre from prices p join stocks s on s.id = p.stock_id "
                          "where p.cierre > 0")


def eod_series(db, col: str = "close") -> Serie:
    """Precios EODHD de la bolsa de Santiago (SN): `close` (sin ajustar) o `adjusted_close`."""
    assert col in ("close", "adjusted_close")
    return _serie_sql(db, f"select code, date, {col} from eodhd.eod_price where exchange_code = 'SN' and {col} > 0")


def precios_version(db) -> str:
    """Huella de los precios de cierre: boletines y EODHD SN."""
    from sqlalchemy import text

    q = """select (select count(*)||':'||coalesce(max(business_date)::text,'')||':'||coalesce(max(id),0) from prices),
                  (select count(*)||':'||coalesce(max(date)::text,'')||':'||coalesce(max(fetched_at)::text,'')
                   from eodhd.eod_price where exchange_code = 'SN')"""
    return "|".join(str(x) for x in db.execute(text(q)).one())


def version(db, fuente: str = "safp") -> str:
    v = f"v{VERSION}|{events_version(db)}"
    return v + f"|{precios_version(db)}" if fuente == "cierre" else v


def _check(fuente: str) -> str:
    if fuente not in FUENTES:
        raise service.FilterError(f"fuente no válida: {fuente} (use {' o '.join(FUENTES)})")
    return fuente


# ------------------------------------------------------------------ archivos guardados
def paths(output: Path, fuente: str = "safp") -> tuple[Path, Path]:
    suf = "" if fuente == "safp" else f"_{fuente}"
    return (output.with_name(output.stem + f"_rentabilidad{suf}.parquet"),
            output.with_name(output.stem + f"_rentabilidad{suf}_detalle.parquet"))


def _stamp(output: Path, version: str) -> str:
    return json.dumps({"source_mtime_ns": output.stat().st_mtime_ns, "events": version})


def up_to_date(output: Path, version: str, fuente: str = "safp") -> bool:
    files = paths(output, fuente)
    if not output.exists() or not all(p.exists() for p in files):
        return False
    try:
        meta = pq.read_schema(files[0]).metadata or {}
    except Exception:
        return False
    return meta.get(b"mdhub_stamp", b"").decode() == _stamp(output, version)


def build(db, fuente: str = "safp") -> tuple[int, int]:
    """Recalcula todo y reescribe los dos archivos (temporal + reemplazo). Devuelve (filas resumen, filas detalle)."""
    from app.extract.dividendos import _parse_ratio, normalize_descrip
    from app.store import safp_prices
    from app.store.investment_evolution import db_providers, parse_strike
    from app.store.price_links import db_alias_links

    _check(fuente)
    _, output = service.paths()
    ver = version(db, fuente)
    holdings = _holdings()
    events_for, terms_for = db_providers(db)
    cierre = (boletin_closes(db), eod_series(db, "close")) if fuente == "cierre" and holdings else None
    # sin acciones en las carteras no hace falta cargar los precios SAFP (~9 s)
    det, res = compute(holdings, safp_prices.all_prices(db) if holdings else {}, events_for, terms_for,
                       db_alias_links(db), lambda d: _parse_ratio(normalize_descrip(d)), parse_strike, cierre=cierre)
    stamp = {b"mdhub_stamp": _stamp(output, ver).encode()}
    resumen, detalle = paths(output, fuente)
    for cols, schema, path in ((det, DETALLE_SCHEMA, detalle), (res, RESUMEN_SCHEMA, resumen)):
        # ordenado por fondo y mes, en grupos chicos: leer un mes salta casi todo el archivo
        table = pa.table(cols, schema=schema.with_metadata(stamp)).sort_by([("fondo", "ascending"), ("mes", "ascending")])
        tmp = path.with_suffix(".parquet.tmp")
        pq.write_table(table, tmp, compression="zstd", row_group_size=10_000)
        tmp.replace(path)
    return len(res["mes"]), len(det["mes"])


_lock = threading.Lock()


def ensure(db, fuente: str = "safp") -> Path:
    """Asegura que los archivos estén al día (los rearma si no) y devuelve la ruta del parquet consolidado."""
    _check(fuente)
    _, output = service.paths()
    if not output.exists():
        raise FileNotFoundError("no existe el parquet consolidado: primero hay que consolidar CarterasAFP")
    with _lock:
        if not up_to_date(output, version(db, fuente), fuente):
            build(db, fuente)
    return output


# ------------------------------------------------------------------ consultas para la pantalla
def _f(x):
    """NaN → None (JSON)."""
    return None if x is None or (isinstance(x, float) and x != x) else x


IPSA_KEY = "INDX:SPIPSA"
IPSA_MAX_GAP = 7  # días: si el IPSA no tiene cierre hasta 7 días antes de la fecha, no se compara


def _ipsa(db) -> tuple[list[date], list[float]]:
    """Cierres diarios del IPSA (índice de precio, sin dividendos) bajados de EODHD (Monedas e índices)."""
    from app.ingest import eodhd_mercado as mk

    pts = mk.series_data(db, [IPSA_KEY])[IPSA_KEY]
    return [d for d, _ in pts], [v for _, v in pts]


def _ipsa_at(ipsa: tuple[list[date], list[float]], d: date) -> tuple[date, float] | None:
    dates, vals = ipsa
    i = bisect.bisect_right(dates, d)
    if not i or (d - dates[i - 1]).days > IPSA_MAX_GAP:
        return None
    return dates[i - 1], vals[i - 1]


def ipsa_periodo(ipsa: tuple[list[date], list[float]], d0: date, d1: date) -> dict | None:
    """Retorno del IPSA entre los cierres de d0 y d1 (las mismas fechas de la cartera y del precio final)."""
    a, b = _ipsa_at(ipsa, d0), _ipsa_at(ipsa, d1)
    if not a or not b:
        return None
    return {"fecha_ini": a[0].isoformat(), "valor_ini": a[1], "fecha_fin": b[0].isoformat(), "valor_fin": b[1],
            "retorno": b[1] / a[1] - 1}


def mes_detalle(db, fondo: str, mes: str | None = None, fuente: str = "safp") -> dict:
    """Paneles de un mes: por AFP (y total) la rentabilidad y el detalle por acción con sus eventos debajo."""
    output = ensure(db, fuente)
    resumen_p, detalle_p = paths(output, fuente)
    res = ds.dataset(str(resumen_p)).to_table(filter=ds.field("fondo") == fondo).to_pylist()
    if not res:
        fondos = sorted(set(ds.dataset(str(resumen_p)).to_table(columns=["fondo"])["fondo"].to_pylist()))
        raise service.FilterError(f"fondo no válido: {fondo} (hay {', '.join(fondos)})")
    meses = sorted({r["mes"] for r in res})
    if mes is None:
        mes = meses[-1]
    if mes not in meses:
        raise service.FilterError(f"mes sin datos para el fondo {fondo}: {mes}")
    fondos = sorted(set(ds.dataset(str(resumen_p)).to_table(columns=["fondo"])["fondo"].to_pylist()))
    det = ds.dataset(str(detalle_p)).to_table(
        filter=(ds.field("fondo") == fondo) & (ds.field("mes") == mes)).to_pylist()

    def build_rows(main_rows, subs_by_parent, v0_total):
        out = []
        for m in main_rows:
            ret = _f(m["retorno"])
            peso = m["valor_ini"] / v0_total if v0_total else None
            out.append({
                "nemo": m["nemo"], "emisor": m["emisor"], "n0": m["nominales_ini"], "p0": m["px_ini"],
                "n1": m["nominales_fin"], "p1": _f(m["px_fin"]), "div_ps": m["dividendo_por_accion"],
                "dividendos": m["dividendos"], "derechos": m["derechos"], "v0": m["valor_ini"],
                "v1": _f(m["valor_fin"]), "retorno": ret, "peso": peso,
                "aporte": peso * ret if peso is not None and ret is not None else None,
                "nota": m["nota"], "sin_precio": m["sin_precio"],
                "fuente_ini": m.get("fuente_ini"), "fuente_fin": m.get("fuente_fin"),
                "subs": [{"tipo": s["tipo"], "tipo_label": TIPO_LABEL.get(s["tipo"], s["tipo"]), "nemo": s["nemo"],
                          "descrip": s["descrip"], "fec_lim": s["fec_lim"].isoformat() if s["fec_lim"] else None,
                          "nominales": _f(s["nominales_fin"]), "px_fin": _f(s["px_fin"]),
                          "valor": _f(s["valor_fin"]), "nota": s["nota"]}
                         for s in subs_by_parent.get(m["nemo"], [])],
            })
        return out

    panels = []
    by_afp: dict[str, list[dict]] = {}
    for r in det:
        by_afp.setdefault(r["afp"], []).append(r)
    for s in (r for r in res if r["mes"] == mes):
        rows = sorted(by_afp.get(s["afp"], []), key=lambda r: (r["orden"], r["nivel"]))
        mains = [r for r in rows if r["nivel"] == 0]
        subs: dict[str, list[dict]] = {}
        for r in rows:
            if r["nivel"] == 1:
                subs.setdefault(r["padre"], []).append(r)
        panels.append({"afp": s["afp"], "fecha_ini": s["fecha_ini"].isoformat(), "fecha_fin": s["fecha_fin"].isoformat(),
                       "valor_ini": s["valor_ini"], "valor_fin": s["valor_fin"], "dividendos": s["dividendos"],
                       "eventos": s["eventos"], "retorno": _f(s["retorno"]), "cobertura": _f(s["cobertura"]),
                       "n_sin_precio": s["n_sin_precio"], "rows": build_rows(mains, subs, s["valor_ini"]),
                       "fuentes": _fuentes(s)})
    panels.sort(key=lambda p: -p["valor_ini"])

    # total de las AFP: suma por acción (mismos precios), eventos sumados por (tipo, acción recibida, texto)
    agg: dict[str, dict] = {}
    agg_subs: dict[str, dict[tuple, dict]] = {}
    for r in det:
        if r["nivel"] == 0:
            a = agg.setdefault(r["nemo"], {**r, "nominales_ini": 0.0, "nominales_fin": 0.0, "dividendos": 0.0,
                                           "derechos": 0.0, "valor_ini": 0.0, "valor_fin": 0.0, "sin_precio": False,
                                           "nota": r["nota"]})
            for c in ("nominales_ini", "nominales_fin", "dividendos", "derechos", "valor_ini"):
                a[c] += r[c] or 0.0
            if r["sin_precio"] or _f(r["valor_fin"]) is None:
                a["sin_precio"] = True
            else:
                a["valor_fin"] += r["valor_fin"]
        else:
            k = (r["tipo"], r["nemo"], r["descrip"])
            s_ = agg_subs.setdefault(r["padre"], {}).setdefault(k, {**r, "nominales_fin": 0.0, "valor_fin": 0.0})
            s_["nominales_fin"] += _f(r["nominales_fin"]) or 0.0
            s_["valor_fin"] = None if _f(r["valor_fin"]) is None else (s_["valor_fin"] or 0.0) + r["valor_fin"]
    for a in agg.values():
        a["dividendo_por_accion"] = a["dividendos"] / a["nominales_ini"] if a["nominales_ini"] else 0.0
        a["px_ini"] = a["valor_ini"] / a["nominales_ini"] if a["nominales_ini"] else a["px_ini"]
        a["valor_fin"] = None if a["sin_precio"] else a["valor_fin"]
        a["retorno"] = None if a["sin_precio"] or not a["valor_ini"] else a["valor_fin"] / a["valor_ini"] - 1
    mains = sorted(agg.values(), key=lambda a: -a["valor_ini"])
    v0 = sum(p["valor_ini"] for p in panels)
    v0ok = sum(p["valor_ini"] * (p["cobertura"] or 0) for p in panels)
    v1 = sum(p["valor_fin"] for p in panels)
    total = {"afp": "total", "fecha_ini": panels[0]["fecha_ini"], "fecha_fin": panels[0]["fecha_fin"],
             "valor_ini": v0, "valor_fin": v1, "dividendos": sum(p["dividendos"] for p in panels),
             "eventos": sum(p["eventos"] for p in panels), "retorno": v1 / v0ok - 1 if v0ok else None,
             "cobertura": v0ok / v0 if v0 else None, "n_sin_precio": sum(1 for a in mains if a["sin_precio"]),
             "rows": build_rows(mains, {k: list(v.values()) for k, v in agg_subs.items()}, v0),
             "fuentes": _fuentes_total(panels)}
    ipsa = ipsa_periodo(_ipsa(db), date.fromisoformat(total["fecha_ini"]), date.fromisoformat(total["fecha_fin"]))
    return {"fondo": fondo, "fuente": fuente, "mes": mes, "meses": meses, "fondos": fondos, "afps": panels,
            "total": total, "ipsa": ipsa}


def _fuentes(s: dict) -> dict | None:
    """Fracción del valor final por fuente del precio (solo en la fuente "cierre")."""
    if s.get("f_boletin") is None:
        return None
    return {f: _f(s[col]) for f, col in FUENTE_COL.items()}


def _fuentes_total(panels: list[dict]) -> dict | None:
    if not panels or any(p["fuentes"] is None for p in panels):
        return None
    w = sum(p["valor_fin"] for p in panels)
    return {f: _f(sum(p["fuentes"][f] * p["valor_fin"] for p in panels) / w) if w else None for f in FUENTE_COL}


def serie(db, fondo: str, fuente: str = "safp") -> dict:
    """Rentabilidad mensual de cada AFP (y del total de las AFP, ponderado por monto) para un fondo."""
    output = ensure(db, fuente)
    res = ds.dataset(str(paths(output, fuente)[0])).to_table(filter=ds.field("fondo") == fondo).to_pylist()
    if not res:
        raise service.FilterError(f"fondo no válido: {fondo}")
    meses = sorted({r["mes"] for r in res})
    idx = {m: i for i, m in enumerate(meses)}
    afps: dict[str, list] = {}
    tot: dict[str, list[float]] = {}
    for r in res:
        afps.setdefault(r["afp"], [None] * len(meses))[idx[r["mes"]]] = _f(r["retorno"])
        t = tot.setdefault(r["mes"], [0.0, 0.0])
        t[0] += r["valor_fin"]
        t[1] += r["valor_ini_valorado"]
    afps["total"] = [tot[m][0] / tot[m][1] - 1 if tot[m][1] else None for m in meses]
    # IPSA en las mismas fechas de cada mes (cartera al cierre del mes anterior, precios al cierre del mes)
    fechas: dict[str, tuple[date, date]] = {}
    for r in res:
        fechas.setdefault(r["mes"], (r["fecha_ini"], r["fecha_fin"]))
    ix = _ipsa(db)
    ipsa = []
    for m in meses:
        p = ipsa_periodo(ix, *fechas[m])
        ipsa.append(p["retorno"] if p else None)
    return {"fondo": fondo, "fuente": fuente, "meses": meses, "afps": afps, "ipsa": ipsa}


def csv_export(db, tabla: str, fondo: str | None = None, sep: str = ";", fuente: str = "safp"):
    import io

    import pyarrow.csv as pacsv

    if tabla not in ("resumen", "detalle"):
        raise service.FilterError("tabla no válida: resumen o detalle")
    output = ensure(db, fuente)
    path = paths(output, fuente)[0 if tabla == "resumen" else 1]
    dataset = ds.dataset(str(path), format="parquet")
    expr = ds.field("fondo") == fondo if fondo else None

    def gen():
        yield b"\xef\xbb\xbf"
        first = True
        for batch in dataset.scanner(filter=expr).to_batches():
            if not batch.num_rows and not first:
                continue
            buf = io.BytesIO()
            pacsv.write_csv(batch, buf, write_options=pacsv.WriteOptions(include_header=first, delimiter=sep))
            first = False
            yield buf.getvalue()
    return gen()
