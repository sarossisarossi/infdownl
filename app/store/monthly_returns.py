"""Retornos mensuales totales de las acciones SAFP (tabla `safp_monthly_return`).

Retorno total = el de la serie Price + CA `precio_ajustado_div`: precio ajustado por splits y liberadas y
con los dividendos en efectivo reinvertidos, con los cambios de nombre y canjes registrados empalmados.

Mes m: último cierre ajustado de m / último cierre ajustado del mes anterior con datos − 1. El primer mes de
cada serie no tiene retorno (no hay cierre previo). Los datos de origen no se modifican: la tabla se
reconstruye completa con `rebuild`.

Hay una serie por fuente de precio (columna `fuente`): `afp` es la descrita arriba (historia completa, con los
precios promedio de SAFP); `boletin`, `eodhd` y `consolidada` parten en 2016 (ver `app.store.price_sources`).
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime

from sqlalchemy.orm import Session


def monthly_returns(rows: Iterable[dict]) -> list[dict]:
    """`rows`: filas Price + CA ordenadas por fecha (fecha, precio, precio_ajustado_div, origen).
    Devuelve una fila por mes con retorno (desde el segundo mes con datos)."""
    months: dict[date, dict] = {}
    prev_raw = None
    for r in rows:
        adj = r.get("precio_ajustado_div")
        if adj is None or adj <= 0:
            continue
        m = r["fecha"].replace(day=1)
        cur = months.get(m)
        if cur is None:
            cur = months[m] = {"n_dias": 0, "n_cambios": 0}
        cur["n_dias"] += 1
        # días en que el precio publicado se movió: un mes con 0 suele ser precio congelado (sin transacciones)
        if prev_raw is not None and r["precio"] != prev_raw:
            cur["n_cambios"] += 1
        prev_raw = r["precio"]
        cur.update(fecha_fin=r["fecha"], precio_fin=adj, origen=r.get("origen"))
    out, prev = [], None
    for m in sorted(months):
        cur = months[m]
        if prev is not None:
            out.append({
                "mes": m,
                "retorno_total": cur["precio_fin"] / prev["precio_fin"] - 1,
                "fecha_ini": prev["fecha_fin"], "fecha_fin": cur["fecha_fin"],
                "precio_ini": prev["precio_fin"], "precio_fin": cur["precio_fin"],
                "n_dias": cur["n_dias"], "n_cambios": cur["n_cambios"], "origen": cur["origen"],
            })
        prev = cur
    return out


FUENTES = ("afp", "boletin", "eodhd", "consolidada")


def _compute(series: dict[str, list[dict]], decorated, end_dates: dict, month_start: date) -> tuple[list, dict]:
    """Retornos de una fuente. `decorated(nemo)` entrega (filas, eventos, empalmes). Devuelve (filas
    (nemo, retorno), resumen)."""
    from app.extract.dividendos import normalize_nemo
    from app.store.end_dates import never_moved

    # Pasada 1: serie de cada nemo. Se guarda solo lo necesario para decidir (no las filas diarias).
    info, errors, no_move = {}, {}, []
    for nemo in sorted(series):
        if never_moved(series[nemo]):  # precio idéntico en toda su historia: no hay ni un retorno real
            no_move.append(nemo)
            continue
        try:
            rows, _, _ = decorated(nemo)
        except Exception as e:  # un nemo con datos raros no debe tumbar el resto
            errors[nemo] = str(e)
            continue
        if not rows:
            continue
        end = end_dates.get(normalize_nemo(nemo))
        if end is not None:  # fecha de término registrada: lo posterior es precio congelado, no retorno
            rows = [r for r in rows if r["fecha"] <= end]
        rows = [r for r in rows if r["fecha"] < month_start]  # solo meses cerrados
        last_own = max((i for i, r in enumerate(rows) if r.get("origen", nemo) == nemo), default=-1)
        info[nemo] = {"final": rows[-1].get("origen", nemo) if rows else nemo,
                      "origenes": {r.get("origen", nemo) for r in rows},
                      "full": monthly_returns(rows),
                      "own": monthly_returns(rows[:last_own + 1])}  # hasta su último precio propio

    def vigente(n: str) -> str:
        seen = set()
        while n in info and info[n]["final"] != n and n not in seen:
            seen.add(n)
            n = info[n]["final"]
        return n

    # Pasada 2: una serie por papel. Si un nemo continúa en un sucesor, se guarda bajo el nombre vigente; el
    # antiguo solo se omite si la serie vigente ya incluye su historia (cambio de nombre). Si no (fusión con
    # un sucesor que ya cotizaba), se guarda su tramo propio, hasta el canje.
    objs, superseded, own_only = [], {}, {}
    for nemo, i in info.items():
        rets = i["full"]
        if i["final"] != nemo:
            v = vigente(nemo)
            if v in info and nemo in info[v]["origenes"]:
                superseded[nemo] = v
                continue
            own_only[nemo] = v
            rets = i["own"]
        objs += [(nemo, r) for r in rets]
    return objs, {"reemplazados": superseded, "solo_propio": own_only, "sin_movimiento": no_move, "errores": errors}


def rebuild(db: Session, today: date | None = None) -> dict:
    """Recalcula la tabla completa, todas las fuentes, para los nemos ACC del parquet SAFP. Solo guarda meses
    cerrados (anteriores al mes de `today`): el mes en curso aparece cuando termina. Devuelve el resumen de la
    fuente `afp`, con las filas por fuente."""
    from app.afp.rentabilidad import boletin_closes, eod_series
    from app.extract.dividendos import normalize_nemo
    from app.models import SafpMonthlyReturn, Stock
    from app.store import price_sources as ps
    from app.store import safp_prices
    from app.store.investment_evolution import db_providers
    from app.store.price_adjust import with_corporate_actions
    from app.store.price_links import db_all_links

    series = safp_prices.all_prices(db, "ACC")  # una sola lectura del parquet (con correcciones manuales)
    events_for, _ = db_providers(db)
    links = db_all_links(db)
    by_norm = {normalize_nemo(n): n for n in series}
    month_start = (today or date.today()).replace(day=1)
    end_dates = {normalize_nemo(s.nemo): s.end_date for s in db.query(Stock).filter(Stock.end_date.isnot(None))}

    def with_events(rows_by_nemo):
        return with_corporate_actions(
            lambda n: rows_by_nemo.get(n, []), lambda n: events_for(n, date.min, None),
            enlaces=lambda: links, norm=normalize_nemo, nombre=by_norm.get)

    def by_safp_name(serie):  # las fuentes de cierre, con el nombre del nemo SAFP
        out = {}
        for code, v in serie.items():
            name = by_norm.get(normalize_nemo(code))
            if name:
                out[name] = v
        return out

    boletin = by_safp_name(boletin_closes(db))
    eod_close = by_safp_name(eod_series(db, "close"))
    eod_adj = by_safp_name(eod_series(db, "adjusted_close"))
    days = ps.market_days(boletin, eod_close)

    def event_dates(n):
        return sorted(e["fec_lim"] for e in events_for(n, date.min, None) if e.get("kind") == "action")

    bol_rows = {n: ps.filled(v, days) for n, v in boletin.items()}
    eod_rows = {n: ps.adjusted(v) for n, v in eod_adj.items()}
    mix_rows = {n: ps.consolidated(days, boletin.get(n), eod_close.get(n), series[n], event_dates(n))
                for n in series}
    sources = {
        "afp": (series, with_events(series)),
        "boletin": (bol_rows, with_events(bol_rows)),
        "eodhd": (eod_rows, lambda n: (eod_rows[n], [], [])),
        "consolidada": (mix_rows, with_events(mix_rows)),
    }

    now = datetime.utcnow()
    objs, filas, summaries = [], {}, {}
    for fuente in FUENTES:
        rows_by_nemo, decorated = sources[fuente]
        rets, summaries[fuente] = _compute({n: v for n, v in rows_by_nemo.items() if v}, decorated,
                                           end_dates, month_start)
        filas[fuente] = len(rets)
        objs += [SafpMonthlyReturn(fuente=fuente, nemo=nemo, computed_at=now, **r) for nemo, r in rets]
    db.query(SafpMonthlyReturn).delete()
    db.bulk_save_objects(objs)
    db.commit()
    afp = [o for o in objs if o.fuente == "afp"]
    return {"nemos": len({o.nemo for o in afp}), "filas": len(afp), **summaries["afp"],
            "con_termino": len(end_dates), "ultimo_mes": max((o.mes for o in afp), default=None),
            "filas_por_fuente": filas,
            "errores_otras": {f: s["errores"] for f, s in summaries.items() if f != "afp" and s["errores"]}}
