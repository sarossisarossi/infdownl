"""Series de precios por fuente para los retornos mensuales (además de los precios SAFP/AFP).

- `boletin`: cierres de los boletines bursátiles. Los días sin transacciones repiten el último cierre.
- `eodhd`: `adjusted_close` de EODHD (bolsa SN). Ya viene ajustado y con dividendos: no se le aplican nuestros eventos.
- `consolidada`: por cada día de mercado, en este orden: cierre del boletín; si no, `close` de EODHD solo si
  difiere hasta `MAX_DIFF` del precio AFP (en varias acciones EODHD lo trae ajustado hacia atrás); si no, precio AFP.
  Si el precio AFP difiere más de `MAX_DIFF` del último precio de boletín o EODHD, se mantiene ese último precio,
  salvo que entre ambas fechas haya una acción corporativa que cambie el precio. Si en la mayoría de los días con
  boletín el precio AFP difiere más de `MAX_DIFF`, el AFP de esa acción no se usa.

Las tres parten en `START`. El archivo AFP de un día trae los precios del día de mercado anterior, así que en la
consolidada el precio AFP de un día es el de la primera fila posterior.
"""
from __future__ import annotations

import bisect
from datetime import date

START = date(2016, 1, 1)
MAX_DIFF = 0.20
AFP_MAX_LAG = 7  # días corridos hasta la fila AFP que trae el precio de un día de mercado
MIN_EOD = 5      # un día es de mercado si hay boletín o al menos esta cantidad de acciones en EODHD

Serie = dict[str, tuple[list[date], list[float]]]  # nemo → (fechas ordenadas, precios)


def market_days(boletin: Serie, eod: Serie) -> list[date]:
    n: dict[date, int] = {}
    for ds, _ in eod.values():
        for d in ds:
            n[d] = n.get(d, 0) + 1
    days = {d for ds, _ in boletin.values() for d in ds}
    days.update(d for d, k in n.items() if k >= MIN_EOD)
    return sorted(d for d in days if d >= START)


def filled(serie: tuple[list[date], list[float]], days: list[date]) -> list[dict]:
    """Cierres del boletín sobre el calendario, repitiendo el último hasta el último día transado."""
    px = dict(zip(*serie))
    out, last = [], None
    for d in days:
        if d > serie[0][-1]:
            break
        last = px.get(d, last)
        if last is not None:
            out.append({"fecha": d, "precio": last})
    return out


def adjusted(serie: tuple[list[date], list[float]]) -> list[dict]:
    """Serie ya ajustada (EODHD): el precio es también el precio con dividendos."""
    return [{"fecha": d, "precio": p, "precio_ajustado_div": p} for d, p in zip(*serie) if d >= START]


def consolidated(days: list[date], boletin: tuple[list[date], list[float]] | None,
                 eod: tuple[list[date], list[float]] | None, afp_rows: list[dict],
                 event_dates: list[date]) -> list[dict]:
    """Serie consolidada de un nemo. `event_dates`: fec_lim de sus acciones corporativas, ordenadas."""
    bol = dict(zip(*boletin)) if boletin else {}
    eo = dict(zip(*eod)) if eod else {}
    afp = [(r["fecha"], r["precio"]) for r in afp_rows if r.get("precio")]
    afp_dates = [d for d, _ in afp]

    def differs(a: float, b: float) -> bool:
        return abs(a / b - 1) > MAX_DIFF

    # AFP en otra escala que el boletín en la mayoría de los días (p. ej. congelado en un valor antiguo): no sirve
    ratios = []
    for d, p in bol.items():
        i = bisect.bisect_right(afp_dates, d)
        if i < len(afp) and (afp_dates[i] - d).days <= AFP_MAX_LAG:
            ratios.append(differs(afp[i][1], p))
    if ratios and sum(ratios) > len(ratios) / 2:
        afp, afp_dates = [], []

    out, anchor = [], None  # anchor: (fecha, precio) del último boletín o EODHD
    for d in days:
        i = bisect.bisect_right(afp_dates, d)
        a = afp[i][1] if i < len(afp) and (afp_dates[i] - d).days <= AFP_MAX_LAG else None
        ref = a if a is not None else (anchor[1] if anchor else None)
        if d in bol:
            price, src = bol[d], "boletin"
            anchor = (d, price)
        elif d in eo and ref is not None and not differs(eo[d], ref):
            price, src = eo[d], "eodhd"
            anchor = (d, price)
        elif a is not None:
            price, src = a, "afp"
            if anchor and differs(a, anchor[1]):
                j = bisect.bisect_left(event_dates, anchor[0])
                if not (j < len(event_dates) and event_dates[j] < d):
                    price, src = anchor[1], "pegado"
        else:
            continue
        out.append({"fecha": d, "precio": price, "fuente": src})
    return out
