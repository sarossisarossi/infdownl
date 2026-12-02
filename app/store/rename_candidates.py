"""Detección de candidatos a cambio de nombre en los precios SAFP.

Patrón: el nombre antiguo deja de moverse (precio congelado hasta hoy) justo cuando aparece el nombre
nuevo, que no tenía precios antes y parte con un precio parecido al último precio real del antiguo.
Solo propone; el usuario confirma (se crea un alias manual, nunca se modifican los datos originales).
"""
from __future__ import annotations

from bisect import bisect_left
from datetime import date, timedelta

MIN_FROZEN_DAYS = 5      # filas finales con precio constante para considerar congelado al antiguo
START_SLACK_DAYS = 7     # el congelamiento del antiguo debe empezar cerca de la primera fecha del nuevo
MAX_PRICE_DIFF = 0.5     # |precio nuevo / último precio real del antiguo − 1| máximo para proponer
HIGH_PRICE_DIFF = 0.03
MID_PRICE_DIFF = 0.15


def _frozen_start(rows: list[dict]) -> tuple[int, int] | None:
    """(índice donde empieza el tramo final de precio constante, largo) o None si el último precio cambia."""
    if len(rows) < 2:
        return None
    last = rows[-1]["precio"]
    i = len(rows) - 1
    while i > 0 and rows[i - 1]["precio"] == last:
        i -= 1
    return i, len(rows) - i


def candidates(series: dict[str, list[dict]], key=lambda n: n, taken: set[tuple[str, str]] = frozenset()) -> list[dict]:
    """`series`: {nemo: filas ordenadas por fecha con fecha/precio}. `taken`: pares (antiguo, nuevo) ya resueltos
    (alias vigentes o canjes registrados), comparados con `key`. Devuelve candidatos ordenados por confianza."""
    global_start = min((r[0]["fecha"] for r in series.values() if r), default=None)
    info = {}
    for n, rows in series.items():
        rows = [r for r in rows if r.get("precio") is not None and r["precio"] > 0]  # 0 = sin precio (relleno)
        if rows:
            # precalculado una vez por nemo (no por par): fechas para búsqueda binaria y tramo final congelado
            info[n] = (rows, [r["fecha"] for r in rows], _frozen_start(rows))
    out: list[dict] = []
    for new, (nrows, _, _) in info.items():
        first = nrows[0]["fecha"]
        if global_start is not None and first <= global_start + timedelta(days=10):
            continue  # existe desde el inicio del archivo: no apareció con un renombre
        best = None
        for old, (orows, ofechas, ofz) in info.items():
            if old == new or (key(old), key(new)) in taken:
                continue
            if ofechas[-1] < first:
                # el antiguo termina (sin filas posteriores) justo antes de que parta el nuevo
                if (first - ofechas[-1]).days > START_SLACK_DAYS + 3:
                    continue
                fz = (len(orows) - 1, 0)
            else:
                fz = ofz
                if fz is None or fz[1] < MIN_FROZEN_DAYS:
                    continue
                if abs((ofechas[fz[0]] - first).days) > START_SLACK_DAYS:
                    continue
            i = bisect_left(ofechas, first)  # filas del antiguo estrictamente antes de que parta el nuevo
            if i == 0 or not orows[i - 1]["precio"]:
                continue
            last_real = orows[i - 1]
            diff = nrows[0]["precio"] / last_real["precio"] - 1
            if abs(diff) > MAX_PRICE_DIFF:
                continue
            cand = {"old_nemo": old, "new_nemo": new, "last_date": last_real["fecha"], "first_new": first,
                    "price_old": last_real["precio"], "price_new": nrows[0]["precio"], "diff": diff,
                    "confidence": "alta" if abs(diff) <= HIGH_PRICE_DIFF else "media" if abs(diff) <= MID_PRICE_DIFF else "baja",
                    "frozen_rows": fz[1]}
            if best is None or abs(diff) < abs(best["diff"]):
                best = cand
        if best:
            out.append(best)
    # un antiguo no puede ser reemplazado por dos nuevos: se queda el de menor diferencia
    out.sort(key=lambda c: abs(c["diff"]))
    used, final = set(), []
    for c in out:
        if c["old_nemo"] in used:
            continue
        used.add(c["old_nemo"])
        final.append(c)
    order = {"alta": 0, "media": 1, "baja": 2}
    return sorted(final, key=lambda c: (order[c["confidence"]], c["last_date"]))
