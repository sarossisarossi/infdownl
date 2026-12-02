"""Búsqueda de tickers por nombre normalizado.

Hay tickers antiguos con espacio (`SM-CHILE B`) y los nuevos se guardan normalizados (`SM-CHILE_B`).
Ambos son el mismo ticker: la búsqueda compara siempre por `normalize_nemo` y, si por error existen
los dos, gana el más antiguo (menor id), que es el que tiene los datos cargados.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.extract.dividendos import normalize_nemo
from app.models import Stock


def stocks_by_norm(db: Session) -> dict[str, Stock]:
    out: dict[str, Stock] = {}
    for s in db.query(Stock).order_by(Stock.id.desc()):  # el id menor se escribe al final y gana
        out[normalize_nemo(s.nemo)] = s
    return out


def find_stock(db: Session, nemo: str) -> Stock | None:
    return stocks_by_norm(db).get(normalize_nemo(nemo))
