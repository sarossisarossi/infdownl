"""Precios SAFP corregidos: los del parquet más los overrides manuales (`price_override`).

Toda lectura de precios SAFP para análisis pasa por aquí, para que una corrección se vea igual en Price + CA,
calidad, retornos, renombres y fechas de término. El parquet nunca se modifica. Cada fila corregida lleva
`corregido=True` y `precio_safp` (lo publicado); los días excluidos desaparecen de la serie.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.extract.dividendos import normalize_nemo
from app.ingest import safp_consolidar
from app.models import DividendChangeLog, PriceOverride

ACTIONS = ("replace", "exclude")


def load_overrides(db: Session, tipo: str = "ACC") -> dict[str, dict[date, PriceOverride]]:
    """{nemo normalizado: {fecha: override vigente}}."""
    out: dict[str, dict[date, PriceOverride]] = {}
    for o in db.query(PriceOverride).filter(PriceOverride.tipo == tipo, PriceOverride.revoked_at.is_(None)):
        out.setdefault(o.nemo, {})[o.fecha] = o
    return out


def overrides_version(db: Session) -> tuple:
    """Cambia cada vez que se crea, modifica o anula un override (para invalidar cachés)."""
    return tuple(db.query(func.count(PriceOverride.id), func.max(PriceOverride.created_at),
                          func.max(PriceOverride.revoked_at)).one())


def apply_overrides(nemo: str, rows: list[dict], ovs: dict[str, dict[date, PriceOverride]]) -> list[dict]:
    mine = ovs.get(normalize_nemo(nemo))
    if not mine:
        return rows
    out = []
    for r in rows:
        o = mine.get(r["fecha"])
        if o is None:
            out.append(r)
        elif o.action == "replace":
            out.append({**r, "precio": o.precio, "precio_safp": r.get("precio"), "corregido": True})
        # exclude: el día no entra
    return out


def prices(db: Session, nemo: str, tipo: str = "ACC") -> list[dict]:
    return apply_overrides(nemo, safp_consolidar.prices(nemo, tipo), load_overrides(db, tipo))


def all_prices(db: Session, tipo: str = "ACC") -> dict[str, list[dict]]:
    ovs = load_overrides(db, tipo)
    return {n: apply_overrides(n, rows, ovs) for n, rows in safp_consolidar.all_prices(tipo).items()}


def price_series(db: Session, tipo: str = "ACC") -> dict[str, list[dict]]:
    ovs = load_overrides(db, tipo)
    return {n: apply_overrides(n, rows, ovs) for n, rows in safp_consolidar.price_series(tipo).items()}


def _fmt(o: PriceOverride | None) -> str | None:
    if o is None:
        return None
    return "excluido" if o.action == "exclude" else f"{o.precio:g}"


def set_override(db: Session, nemo: str, fecha: date, action: str, precio: float | None, note: str | None,
                 tipo: str = "ACC") -> PriceOverride:
    """Crea o reemplaza la corrección de un día. Valida que el día exista en SAFP y deja registro."""
    if action not in ACTIONS:
        raise ValueError(f"acción inválida: {action} (use replace o exclude)")
    if action == "replace" and (precio is None or not precio > 0):
        raise ValueError("el precio corregido debe ser mayor que 0")
    if action == "exclude":
        precio = None
    norm = normalize_nemo(nemo)
    by_norm = {normalize_nemo(n): n for n in safp_consolidar.list_nemos(tipo)}
    if norm not in by_norm:
        raise ValueError(f"{norm} no tiene precios {tipo} en el parquet")
    raw = {r["fecha"]: r["precio"] for r in safp_consolidar.prices(by_norm[norm], tipo)}
    if fecha not in raw:
        raise ValueError(f"{norm} no tiene precio SAFP el {fecha.isoformat()}")
    o = db.query(PriceOverride).filter_by(tipo=tipo, nemo=norm, fecha=fecha).one_or_none()
    old = _fmt(o) if o is not None and o.revoked_at is None else None
    if o is None:
        o = PriceOverride(tipo=tipo, nemo=norm, fecha=fecha)
        db.add(o)
    o.action, o.precio, o.precio_original, o.note = action, precio, raw[fecha], note
    o.created_at, o.revoked_at = datetime.utcnow(), None
    db.add(DividendChangeLog(
        target_table="price_override", target_nemo=norm, target_descrip=f"precio SAFP {norm} {fecha.isoformat()}",
        effective_date=fecha, change_type="price_override_set",
        old_value=old if old is not None else f"SAFP {raw[fecha]:g}", new_value=_fmt(o), note=note))
    db.commit()
    db.refresh(o)
    return o


def revoke_override(db: Session, override_id: int) -> PriceOverride | None:
    o = db.get(PriceOverride, override_id)
    if o is None or o.revoked_at is not None:
        return None
    o.revoked_at = datetime.utcnow()
    db.add(DividendChangeLog(
        target_table="price_override", target_nemo=o.nemo, target_descrip=f"precio SAFP {o.nemo} {o.fecha.isoformat()}",
        effective_date=o.fecha, change_type="price_override_revoke", old_value=_fmt(o),
        new_value=f"SAFP {o.precio_original:g}" if o.precio_original is not None else None))
    db.commit()
    db.refresh(o)
    return o
