"""Fecha de término de una acción (`stocks.end_date`): desde ese día la acción deja de transarse.

SAFP sigue publicando el último precio de una acción que dejó de transarse (precio congelado hasta hoy). Sin
fecha de término esos días se verían como retornos 0. Aquí se sugiere la fecha (último día en que cambió el
precio, si lleva congelado al menos `MIN_FROZEN_DAYS`) y se registra a mano, con su fila en el registro de
cambios. Nunca se modifican los precios originales.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.extract.dividendos import normalize_nemo
from app.models import DividendChangeLog, Stock
from app.store.stock_lookup import stocks_by_norm

MIN_FROZEN_DAYS = 90  # congelado al menos esto (días corridos) hasta el último día del archivo
END_DATE_STOCK_ORIGIN = "safp_end_date"  # filas de stocks creadas para registrar una fecha de término


def never_moved(rows: list[dict]) -> bool:
    """True si la serie no tiene ningún cambio de precio (no hay ni un retorno real)."""
    precios = [r["precio"] for r in rows if r.get("precio")]
    return bool(precios) and all(p == precios[0] for p in precios)


def frozen_tail(rows: list[dict]) -> tuple[date, float] | None:
    """(último día en que cambió el precio, precio) o None si la serie nunca cambió. `rows` ordenadas."""
    rows = [r for r in rows if r.get("precio")]
    if not rows or never_moved(rows):
        return None
    last = rows[-1]["precio"]
    i = len(rows) - 1
    while i > 0 and rows[i - 1]["precio"] == last:
        i -= 1
    return rows[i]["fecha"], last


def suggestions(series: dict[str, list[dict]], skip: set[str] = frozenset(),
                min_days: int = MIN_FROZEN_DAYS) -> list[dict]:
    """Acciones congeladas hasta el último día del archivo. `skip`: nemos normalizados a omitir (ya tienen
    fecha de término, o su serie sigue en un sucesor)."""
    last_day = max((r[-1]["fecha"] for r in series.values() if r), default=None)
    out = []
    for nemo, rows in series.items():
        if normalize_nemo(nemo) in skip or not rows or rows[-1]["fecha"] < last_day:
            continue
        ft = frozen_tail(rows)
        if ft is None:
            continue
        end, precio = ft
        dias = (last_day - end).days
        if dias >= min_days:
            out.append({"nemo": nemo, "end_date": end, "precio": precio, "dias_congelado": dias,
                        "primer_dia": rows[0]["fecha"]})
    return sorted(out, key=lambda s: s["end_date"])


def set_end_date(db: Session, nemo: str, end: date, first_day: date | None, note: str | None) -> Stock:
    """Registra la fecha de término (crea la fila de stocks si la acción solo existe en SAFP)."""
    norm = normalize_nemo(nemo)
    stock = stocks_by_norm(db).get(norm)
    old = stock.end_date if stock else None
    if stock is None:
        stock = Stock(nemo=norm, start_date=first_day or date(1900, 1, 1), sector=None, origin=END_DATE_STOCK_ORIGIN)
        db.add(stock)
    stock.end_date = end
    db.add(DividendChangeLog(
        target_table="stocks", target_nemo=norm, target_descrip=f"fecha de término {norm}", effective_date=end,
        change_type="end_date_set", old_value=old.isoformat() if old else None, new_value=end.isoformat(), note=note))
    db.commit()
    db.refresh(stock)
    return stock


def clear_end_date(db: Session, nemo: str, note: str | None = None) -> Stock | None:
    norm = normalize_nemo(nemo)
    stock = stocks_by_norm(db).get(norm)
    if stock is None or stock.end_date is None:
        return None
    old = stock.end_date
    stock.end_date = None
    db.add(DividendChangeLog(
        target_table="stocks", target_nemo=norm, target_descrip=f"fecha de término {norm}", effective_date=old,
        change_type="end_date_clear", old_value=old.isoformat(), new_value=None, note=note))
    db.commit()
    db.refresh(stock)
    return stock
