"""Lista los retornos mensuales extremos con contexto para investigarlos (skill /revisar-extremos).

Para cada mes con |retorno total| >= umbral (solo meses con cambios de precio) entrega:
  - el salto diario más grande del mes en el precio publicado (fecha, antes, después, razón),
  - si en los 1-3 meses siguientes el precio vuelve al nivel previo (revierte: típico de dato malo),
  - acciones corporativas y dividendos ya registrados en la base para el nemo (y su grupo de alias)
    entre 2 meses antes y 1 mes después.

Uso:  PYTHONPATH=. .venv/bin/python scripts/extremos_contexto.py [--umbral 0.5] [--json salida.json]
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import date, timedelta

from sqlalchemy import text

from app.db import SessionLocal
from app.store import safp_prices
from app.store.monthly_returns import rebuild  # noqa: F401  (documenta de dónde salen los retornos)


def _month_bounds(mes: date) -> tuple[date, date]:
    nxt = (mes.replace(day=28) + timedelta(days=4)).replace(day=1)
    return mes, nxt - timedelta(days=1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--umbral", type=float, default=0.5)
    ap.add_argument("--json", dest="out")
    a = ap.parse_args()

    db = SessionLocal()
    rows = db.execute(text(
        "select nemo, mes, retorno_total, origen, n_cambios from safp_monthly_return "
        "where fuente = 'afp' and abs(retorno_total) >= :u and n_cambios > 0 order by nemo, mes"), {"u": a.umbral}).mappings().all()
    series = safp_prices.all_prices(db, "ACC")
    aliases = db.execute(text("select old_nemo, new_nemo from nemo_alias where revoked_at is null")).all()

    def group(n: str) -> set[str]:
        g = {n}
        changed = True
        while changed:
            changed = False
            for o, nw in aliases:
                if (o in g) != (nw in g):
                    g |= {o, nw}
                    changed = True
        return g

    out = []
    for r in rows:
        nemo, mes, origen = r["nemo"], r["mes"], r["origen"]
        ini, fin = _month_bounds(mes)
        pts = [p for p in series.get(origen, []) if p["precio"]]
        # salto diario más grande del mes (precio publicado, sin ajustar)
        best = None
        for p0, p1 in zip(pts, pts[1:]):
            if ini <= p1["fecha"] <= fin and p0["precio"] > 0:
                ln = math.log(p1["precio"] / p0["precio"])
                if best is None or abs(ln) > abs(best[0]):
                    best = (ln, p0, p1)
        revierte = None
        if best:
            ln, p0, p1 = best
            later = [p for p in pts if fin < p["fecha"] <= fin + timedelta(days=95)]
            if later:
                revierte = any(abs(math.log(p["precio"] / p0["precio"])) < 0.15 for p in later)
        names = sorted(group(nemo) | group(origen))
        lo, hi = ini - timedelta(days=62), fin + timedelta(days=31)
        evs = db.execute(text(
            "select s.nemo, c.fec_lim, t.code as tipo, c.descrip_vc, c.ratio_new, c.ratio_old "
            "from corporate_actions_review c join stocks s on s.id=c.stock_id "
            "join corporate_action_type t on t.id=c.action_type_id "
            "where s.nemo = any(:n) and c.fec_lim between :lo and :hi order by c.fec_lim"),
            {"n": names, "lo": lo, "hi": hi}).mappings().all()
        divs = db.execute(text(
            "select s.nemo, d.fec_lim, d.descrip_vc, d.paid_amount from dividends d join stocks s on s.id=d.stock_id "
            "where s.nemo = any(:n) and d.fec_lim between :lo and :hi order by d.fec_lim"),
            {"n": names, "lo": lo, "hi": hi}).mappings().all()
        out.append({
            "nemo": nemo, "mes": mes.isoformat()[:7], "retorno": round(r["retorno_total"], 4), "origen": origen,
            "salto": None if not best else {
                "fecha": best[2]["fecha"].isoformat(), "antes": best[1]["precio"], "despues": best[2]["precio"],
                "razon": round(best[2]["precio"] / best[1]["precio"], 4)},
            "revierte": revierte,
            "eventos_registrados": [f"{e['nemo']} {e['fec_lim']} {e['tipo']} {e['descrip_vc']} ({e['ratio_new']:g}:{e['ratio_old']:g})"
                                    if e["ratio_new"] is not None else f"{e['nemo']} {e['fec_lim']} {e['tipo']} {e['descrip_vc']}"
                                    for e in evs],
            "dividendos_registrados": [f"{d['nemo']} {d['fec_lim']} {d['descrip_vc']}" for d in divs],
        })
    if a.out:
        with open(a.out, "w") as f:
            json.dump(out, f, ensure_ascii=False, indent=1, default=str)
    for o in out:
        s = o["salto"]
        sj = f"{s['fecha']} {s['antes']:.4g}->{s['despues']:.4g} x{s['razon']:.4g}" if s else "-"
        print(f"{o['nemo']:<12} {o['mes']} {o['retorno']:+8.2%} {sj:<36} rev={o['revierte']!s:<5} "
              f"ev={len(o['eventos_registrados'])} div={len(o['dividendos_registrados'])}")
    print(f"{len(out)} meses, {len({o['nemo'] for o in out})} acciones")


if __name__ == "__main__":
    main()
