"""Comparación día a día de un papel entre EODHD y el boletín, para validar los datos a la vista.

Factor de un día = precio ajustado del día / precio ajustado del día anterior (común a las dos fuentes). Se listan
los días en que los dos factores difieren más que el umbral, con la explicación probable.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.extract.dividendos import normalize_nemo
from app.store import price_sources as ps

CLOSE_TOL = 0.01  # cierres de las dos fuentes que se consideran iguales


def explain(events: list[dict], traded: bool, closes: list[tuple[float | None, float | None]]) -> str:
    """`events`: los que se hacen efectivos entre el día anterior y este; `closes`: (boletín, EODHD) de ambos días."""
    if events:
        names = ", ".join(sorted({e["action_type"] + ("" if e["applied"] else f" (no aplicado: {e['reason']})")
                                  for e in events}))
        return f"evento en nuestra base: {names}; cada fuente lo ajusta a su manera"
    if not traded:
        return "el boletín no registra transacción ese día (repite el último cierre) y EODHD sí se mueve"
    if any(b and e and abs(e / b - 1) > CLOSE_TOL for b, e in closes):
        return "el cierre de EODHD no es el del boletín"
    return "mismos cierres; EODHD los ajusta distinto (adjusted_close)"


RIGHTS_WINDOW = 60  # días desde la fecha límite en que se buscan las transacciones de la opción (OSA)


def rights_market(db: Session, nemo: str, lim: date, ratio: float) -> dict | None:
    """Lo que se transó la opción `<nemo>-OSA` en el boletín y cuánto vale por cada acción antigua."""
    rows = db.execute(text(
        "select p.business_date, p.cierre, p.volumen, p.monto from prices p join stocks s on s.id = p.stock_id "
        "where s.nemo = :n and p.business_date > :a and p.business_date <= :b and p.cierre > 0 order by 1"),
        {"n": f"{nemo}-OSA", "a": lim, "b": lim + timedelta(days=RIGHTS_WINDOW)}).all()
    if not rows:
        return None
    volumen = sum(float(r.volumen or 0) for r in rows)
    medio = sum(float(r.monto or 0) for r in rows) / volumen if volumen else None
    return {
        "nemo": f"{nemo}-OSA", "ratio": ratio, "desde": rows[0].business_date, "hasta": rows[-1].business_date,
        "primero": float(rows[0].cierre), "ultimo": float(rows[-1].cierre), "medio": medio,
    }


def compare_nemo(db: Session, nemo: str, umbral: float) -> dict | None:
    from app.afp.rentabilidad import boletin_closes, eod_series
    from app.store.investment_evolution import db_providers
    from app.store.price_adjust import with_corporate_actions
    from app.store.price_links import db_all_links

    boletin, eod_close = boletin_closes(db), eod_series(db, "close")
    eod_adj = eod_series(db, "adjusted_close")

    def by_norm(serie):
        return {normalize_nemo(k): v for k, v in serie.items()}

    bol, raw, adj = by_norm(boletin), by_norm(eod_close), by_norm(eod_adj)
    key = normalize_nemo(nemo)
    if key not in bol or key not in adj:
        return None
    days = ps.market_days(boletin, eod_close)
    events_for, _ = db_providers(db)
    rows_bol = {n: ps.filled(v, days) for n, v in bol.items()}
    decorated = with_corporate_actions(
        lambda n: rows_bol.get(normalize_nemo(n), []), lambda n: events_for(n, date.min, None),
        enlaces=lambda: db_all_links(db), norm=normalize_nemo, nombre=lambda n: n if n in rows_bol else None)
    rows, events, _ = decorated(key)
    b = {r["fecha"]: r for r in rows if r.get("precio_ajustado_div")}
    e = dict(zip(*adj[key]))
    e_raw = dict(zip(*raw.get(key, ([], []))))
    common = sorted(d for d in b if d in e and e[d] > 0)
    if len(common) < 2:
        return None
    traded = {n: set(v[0]) for n, v in bol.items()}

    dias = []
    for prev, d in zip(common, common[1:]):
        fe, fb = e[d] / e[prev], b[d]["precio_ajustado_div"] / b[prev]["precio_ajustado_div"]
        if abs(fe / fb - 1) <= umbral:
            continue
        evs = [x for x in events if prev < (x.get("effective_from") or x["fec_lim"]) <= d]
        derechos = None
        for x in evs:
            n = x.get("n") if x["action_type"] == "rights_issue" else None
            if n:
                derechos = rights_market(db, x.get("nemo") or key, x["fec_lim"], n)
        dias.append({
            # precio anterior que cada fuente está usando: factor = cierre / referencia
            "ref_bol": b[d]["precio"] / fb, "ref_eod": None if e_raw.get(d) is None else e_raw[d] / fe,
            "eventos": [{"tipo": x["action_type"], "descrip": x["descrip"], "aplicado": x["applied"],
                         "motivo": x.get("reason")} for x in evs],
            "derechos": derechos,
            "fecha": d, "fecha_ant": prev,
            "bol_ant": b[prev]["precio"], "bol": b[d]["precio"], "eod_ant": e_raw.get(prev), "eod": e_raw.get(d),
            "factor_bol": fb, "factor_eod": fe, "diferencia": fe / fb - 1,
            "explicacion": explain(evs, d in traded.get(normalize_nemo(b[d].get("origen") or key), set()),
                                   [(b[prev]["precio"], e_raw.get(prev)), (b[d]["precio"], e_raw.get(d))]),
        })
    first = common[0]
    return {
        "nemo": nemo, "fechas": common,
        "boletin": [100 * b[d]["precio_ajustado_div"] / b[first]["precio_ajustado_div"] for d in common],
        "eodhd": [100 * e[d] / e[first] for d in common],
        "dias": dias,
    }
