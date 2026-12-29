"""Miembros históricos del S&P 500 desde EODHD (fundamentals de GSPC.INDX → HistoricalTickerComponents y Components).

Una consulta de fundamentales (EODHD la cobra como 10 llamadas). Se guarda en macro.index_member tal como llega (más el JSON
crudo); lo que deja de venir se marca con removed_at. Límites: antes de ~2012 la lista está incompleta (304 miembros en 2001,
404 en 2008) y 109 entradas no traen fecha de entrada (se tratan como «miembro desde antes del registro»). Una empresa
que sale y vuelve a entrar tiene un período por cada paso (columna period).
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timezone

import requests
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ingest.eodhd import _token

INDEX = "GSPC"


def fetch() -> dict:
    tok = _token()
    try:
        r = requests.get(f"https://eodhd.com/api/fundamentals/{INDEX}.INDX", params={"api_token": tok, "fmt": "json"}, timeout=90)
    except requests.RequestException as e:
        raise RuntimeError(str(e).replace(tok, "***")[:300]) from None
    if r.status_code != 200:
        raise RuntimeError(f"EODHD fundamentals {INDEX}.INDX {r.status_code}: {r.text.replace(tok, '***')[:200]}")
    return r.json()


def _d(v) -> date | None:
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        return None


def store(db: Session, payload: dict, now: datetime | None = None) -> dict:
    import json
    now = now or datetime.now(timezone.utc)
    hist = payload.get("HistoricalTickerComponents") or {}
    comp = payload.get("Components") or {}
    hist = list(hist.values()) if isinstance(hist, dict) else list(hist)
    comp = {c.get("Code"): c for c in (comp.values() if isinstance(comp, dict) else comp)}
    if len(hist) < 400:  # respuesta incompleta: no se marca nada como desaparecido
        raise RuntimeError(f"{INDEX}: solo {len(hist)} miembros históricos; no se guarda")
    seen, out = set(), {"new": 0, "updated": 0, "removed": 0}
    hist = sorted((h for h in hist if h.get("Code")), key=lambda h: (h["Code"], h.get("StartDate") or "0000"))
    per: dict[str, int] = {}
    for h in hist:
        code = h["Code"]
        per[code] = per.get(code, 0) + 1
        seen.add((code[:32], per[code]))
        c = comp.get(code) or {}
        row = {"i": INDEX, "c": code[:32], "p": per[code], "n": (h.get("Name") or c.get("Name")), "s": _d(h.get("StartDate")), "e": _d(h.get("EndDate")),
               "a": h.get("IsActiveNow"), "dl": h.get("IsDelisted"), "sec": c.get("Sector"), "w": c.get("Weight"),
               "raw": json.dumps({"historical": h, "component": c or None}), "now": now}
        r = db.execute(text(
            "INSERT INTO macro.index_member (index_code, code, period, name, start_date, end_date, is_active_now, is_delisted, sector, weight, raw, first_seen_at, fetched_at) "
            "VALUES (:i, :c, :p, :n, :s, :e, :a, :dl, :sec, :w, CAST(:raw AS json), :now, :now) ON CONFLICT (index_code, code, period) DO UPDATE SET "
            "name = EXCLUDED.name, start_date = EXCLUDED.start_date, end_date = EXCLUDED.end_date, is_active_now = EXCLUDED.is_active_now, "
            "is_delisted = EXCLUDED.is_delisted, sector = EXCLUDED.sector, weight = EXCLUDED.weight, raw = EXCLUDED.raw, fetched_at = EXCLUDED.fetched_at, "
            "removed_at = NULL RETURNING (xmax = 0)"), row).scalar()
        out["new" if r else "updated"] += 1
    for code, p in db.execute(text("SELECT code, period FROM macro.index_member WHERE index_code = :i AND removed_at IS NULL"), {"i": INDEX}).all():
        if (code, p) not in seen:
            db.execute(text("UPDATE macro.index_member SET removed_at = :now WHERE index_code = :i AND code = :c AND period = :p"),
                       {"i": INDEX, "c": code, "p": p, "now": now})
            out["removed"] += 1
    db.commit()
    return out


def refresh(db: Session, log: Callable[[str], None] = print) -> dict:
    r = store(db, fetch())
    log(f"miembros del S&P 500: {r['new']} nuevos, {r['updated']} actualizados, {r['removed']} ya no vienen")
    return r
