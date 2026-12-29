"""Calendario económico de EODHD (EE. UU.): dato publicado, consenso de analistas (estimate) y valor anterior.

- Los eventos anteriores a oct-2025 no traen `id`: se les arma una clave estable (hash de tipo, fecha, período y comparación mensual/anual; si aun así se repitiera, un ordinal por orden de llegada: hoy no hay repetidos). Si EODHD mueve la fecha
  de un evento sin id, aparece como uno nuevo y el anterior queda con removed_at.
- El historial en EODHD parte en 2019; antes no hay nada (se probó 2000–2018). El consenso viene solo en una parte de los
  eventos: donde falta se deja vacío, jamás se completa.
- Cada evento se guarda tal como llega (macro.economic_event); si cambia el dato, el consenso, el anterior o la fecha se agrega
  una fila a macro.economic_event_version. Un evento que EODHD deja de entregar dentro de la ventana consultada se marca removed_at.
- Las series ISM manufacturero y de servicios se derivan de aquí (macro.calculation, cálculo LEVEL).
- Cada mes consultado es una llamada (más páginas si el mes trae 1000 o más eventos).
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

import requests
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ingest.eodhd import _token

URL = "https://eodhd.com/api/economic-events"
HISTORY_START = date(2019, 1, 1)
PAGE = 1000
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
ISM_SERIES = {"ISM_MFG_PMI": ("ISM Manufacturing PMI",), "ISM_SERVICES_PMI": ("ISM Non-Manufacturing PMI", "ISM Services PMI")}  # ISM renombró la serie de servicios en 2023


def _get(frm: date, to: date, offset: int = 0) -> list[dict]:
    tok = _token()
    try:
        r = requests.get(URL, params={"from": frm.isoformat(), "to": to.isoformat(), "country": "US", "limit": PAGE, "offset": offset,
                                      "api_token": tok, "fmt": "json"}, timeout=60)
    except requests.RequestException as e:
        raise RuntimeError(str(e).replace(tok, "***")[:300]) from None
    if r.status_code != 200:
        raise RuntimeError(f"EODHD economic-events {r.status_code}: {r.text.replace(tok, '***')[:200]}")
    d = r.json()
    return d if isinstance(d, list) else []


def fetch_range(frm: date, to: date) -> tuple[list[dict], int]:
    """Todos los eventos entre dos fechas (pagina si hace falta). Devuelve (eventos, llamadas)."""
    out, calls, off = [], 0, 0
    while True:
        page = _get(frm, to, off)
        calls += 1
        out += page
        if len(page) < PAGE:
            return out, calls
        off += PAGE


def _num(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _ts(ms) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc) if ms else None
    except (TypeError, ValueError, OverflowError):
        return None


def _key(e: dict) -> str:
    """id de EODHD; los eventos anteriores a oct-2025 vienen sin id: se usa un hash estable de tipo + fecha + período (prefijo h:)."""
    if e.get("id"):
        return str(e["id"])[:32]
    raw = f"{e.get('type')}|{e.get('date')}|{e.get('period')}|{e.get('comparison')}|{e.get('country')}"
    return "h:" + hashlib.sha1(raw.encode()).hexdigest()[:29]


def _row(e: dict) -> dict | None:
    if not e.get("date") or not e.get("type"):
        return None
    try:
        at = datetime.strptime(e["date"][:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return {"id": _key(e), "type": str(e["type"])[:160], "comparison": e.get("comparison"), "period": (e.get("period") or None),
            "country": (e.get("country") or "US")[:8], "event_at": at, "actual": _num(e.get("actual")), "previous": _num(e.get("previous")),
            "estimate": _num(e.get("estimate")), "previous_revised_from": _num(e.get("previous_revised_from")), "importance": e.get("importance"),
            "unit": e.get("unit"), "scale": e.get("scale"), "status": e.get("status"), "category": e.get("category"),
            "source_updated_at": _ts(e.get("updated_at"))}


COLS = ["type", "comparison", "period", "country", "event_at", "actual", "previous", "estimate", "previous_revised_from", "importance", "unit",
        "scale", "status", "category", "source_updated_at"]
TRACKED = ["event_at", "actual", "previous", "estimate"]


def upsert(db: Session, events: list[dict], frm: date, to: date, now: datetime | None = None) -> dict:
    """Guarda los eventos; devuelve nuevos / cambiados / marcados como desaparecidos."""
    now = now or datetime.now(timezone.utc)
    rows: dict[str, dict] = {}
    seen: dict[str, int] = {}
    for e in events:
        r = _row(e)
        if not r:
            continue
        n = seen.get(r["id"], 0)  # sin id y con mismo tipo/fecha/período (p. ej. variación mensual y anual sin `comparison`): ordinal por orden de llegada
        seen[r["id"]] = n + 1
        if n:
            r["id"] = f"{r['id'][:28]}#{n}"
        rows[r["id"]] = r
    cur = {r["id"]: r for r in db.execute(text("SELECT id, " + ", ".join(COLS) + ", removed_at FROM macro.economic_event "
                                               "WHERE event_at >= :a AND event_at < :b"),
                                          {"a": datetime.combine(frm, datetime.min.time(), timezone.utc),
                                           "b": datetime.combine(to + timedelta(days=1), datetime.min.time(), timezone.utc)}).mappings()}
    out = {"new": 0, "changed": 0, "removed": 0, "seen": len(rows)}
    for i, r in rows.items():
        old = cur.get(i)
        if old is None:
            other = db.execute(text("SELECT 1 FROM macro.economic_event WHERE id = :i"), {"i": i}).first()  # el evento cambió de fecha fuera de la ventana
            if other is None:
                db.execute(text("INSERT INTO macro.economic_event (id, " + ", ".join(COLS) + ", first_seen_at, fetched_at) VALUES (:id, "
                                + ", ".join(":" + c for c in COLS) + ", :now, :now)"), {**r, "now": now})
                db.execute(text("INSERT INTO macro.economic_event_version (event_id, fetched_at, event_at, actual, previous, estimate) "
                                "VALUES (:id, :now, :event_at, :actual, :previous, :estimate)"), {**r, "now": now})
                out["new"] += 1
                continue
            old = db.execute(text("SELECT id, " + ", ".join(COLS) + ", removed_at FROM macro.economic_event WHERE id = :i"), {"i": i}).mappings().one()
        changed = any(old[c] != r[c] for c in TRACKED)
        if changed or old["removed_at"] is not None or any(old[c] != r[c] for c in COLS):
            sets = ", ".join(f"{c} = :{c}" for c in COLS)
            db.execute(text(f"UPDATE macro.economic_event SET {sets}, fetched_at = :now, removed_at = NULL WHERE id = :id"), {**r, "now": now})
            if changed:
                db.execute(text("INSERT INTO macro.economic_event_version (event_id, fetched_at, event_at, actual, previous, estimate) "
                                "VALUES (:id, :now, :event_at, :actual, :previous, :estimate) ON CONFLICT DO NOTHING"), {**r, "now": now})
                out["changed"] += 1
        else:
            db.execute(text("UPDATE macro.economic_event SET fetched_at = :now WHERE id = :id"), {"id": i, "now": now})
    for i, old in cur.items():
        if i not in rows and old["removed_at"] is None:
            db.execute(text("UPDATE macro.economic_event SET removed_at = :now WHERE id = :i"), {"i": i, "now": now})
            out["removed"] += 1
    db.commit()
    return out


def months(frm: date, to: date) -> list[tuple[date, date]]:
    out, d = [], date(frm.year, frm.month, 1)
    while d <= to:
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        out.append((max(d, frm), min(nxt - timedelta(days=1), to)))
        d = nxt
    return out


def run(db: Session, frm: date, to: date, log: Callable[[str], None] = print, cancelled: Callable[[], bool] = lambda: False,
        skip_loaded_before: date | None = None) -> dict:
    """Baja el rango mes a mes. Con `skip_loaded_before`, los meses anteriores a esa fecha que ya tienen eventos no se piden otra vez."""
    tot = {"calls": 0, "new": 0, "changed": 0, "removed": 0, "months": 0, "skipped": 0, "errors": 0}
    for a, b in months(frm, to):
        if cancelled():
            log("cancelado")
            break
        if skip_loaded_before and b < skip_loaded_before and db.execute(
                text("SELECT 1 FROM macro.economic_event WHERE event_at >= :a AND event_at < :b LIMIT 1"),
                {"a": datetime.combine(a, datetime.min.time(), timezone.utc), "b": datetime.combine(b + timedelta(days=1), datetime.min.time(), timezone.utc)}).first():
            tot["skipped"] += 1
            continue
        try:
            ev, calls = fetch_range(a, b)
            r = upsert(db, ev, a, b)
        except Exception as e:  # noqa: BLE001 -- un mes que falla no detiene a los demás
            db.rollback()
            tot["errors"] += 1
            log(f"{a:%Y-%m}: error {str(e)[:160]}")
            continue
        tot["calls"] += calls
        tot["months"] += 1
        for k in ("new", "changed", "removed"):
            tot[k] += r[k]
        log(f"{a:%Y-%m}: {r['seen']} eventos · nuevos {r['new']} · cambiados {r['changed']} · desaparecidos {r['removed']}")
    return tot


def refresh(db: Session, log: Callable[[str], None] = print) -> dict:
    """Actualización diaria: de 35 días atrás a 60 adelante (dato nuevo, consenso que cambia y fechas futuras)."""
    t = date.today()
    r = run(db, t - timedelta(days=35), t + timedelta(days=60), log)
    derive_series(db, log)
    return r


def parse_period(period: str | None, event_at: datetime) -> date | None:
    """Primer día del mes al que se refiere el evento. «Oct. 2026», «Oct» (sin año: el mes más reciente anterior o igual a la fecha), «Q3 2026»."""
    if not period:
        return None
    p = period.strip()
    m = re.match(r"^Q([1-4])\s+(\d{4})$", p)
    if m:
        return date(int(m.group(2)), (int(m.group(1)) - 1) * 3 + 1, 1)
    m = re.match(r"^([A-Za-z]{3})[a-z]*\.?(?:\s+\d{1,2},)?(?:\s+(\d{4}))?$", p)
    if not m or m.group(1).lower() not in MONTHS:
        return None
    mon = MONTHS[m.group(1).lower()]
    if m.group(2):
        return date(int(m.group(2)), mon, 1)
    y = event_at.year - (1 if mon > event_at.month else 0)
    return date(y, mon, 1)


def derive_series(db: Session, log: Callable[[str], None] = print) -> int:
    """ISM manufacturero y de servicios (valor publicado por mes) → macro.calculation (cálculo LEVEL)."""
    from app.analysis.macro_calc import VERSION, _write
    import pandas as pd
    now = datetime.now(timezone.utc)
    n = 0
    for code, typ in ISM_SERIES.items():
        iid = db.execute(text("SELECT id FROM macro.indicator WHERE code = :c"), {"c": code}).scalar()
        if iid is None:
            continue
        rows = db.execute(text("SELECT period, event_at, actual FROM macro.economic_event WHERE type = ANY(:t) AND actual IS NOT NULL AND removed_at IS NULL "
                               "ORDER BY event_at"), {"t": list(typ)}).all()
        s = {}
        for period, at, v in rows:
            d = parse_period(period, at)
            if d:
                s[pd.Timestamp(d)] = v
        if s:
            n += _write(db, iid, "LEVEL", pd.Series(s, dtype=float).sort_index(), now)
            db.commit()
    log(f"series ISM: {n} valores")
    return n
