"""Calendario del módulo Macro.

- Publicaciones de FRED: las fechas de cada release que usa algún indicador (macro.release_date), incluidas las
  futuras que FRED ya anunció. FRED anuncia pocas semanas hacia adelante: si no hay fecha futura, la página dice
  «aún no publicada» en vez de estimarla.
- FOMC: de la página oficial de la Fed (federalreserve.gov/monetarypolicy/fomccalendars.htm). El día de la decisión es
  el último día de cada reunión. «*» marca las reuniones con proyecciones económicas.
No hay consenso de analistas (no existe una fuente gratuita fiable): no se muestra ni se inventa.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

import requests
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.ingest import fred as F
from app.models import MacroCalendarEvent, MacroIndicator, MacroRelease

FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August", "September",
                                      "October", "November", "December"], 1)}
# Publicaciones que la página destaca (id de release en FRED -> nombre corto en español).
KEY_RELEASES = {10: "IPC", 50: "Empleo (nóminas y desempleo)", 54: "Ingresos y gasto personal (PCE)", 53: "PIB", 9: "Ventas minoristas",
                180: "Solicitudes de subsidio de desempleo", 192: "JOLTS (vacantes)", 13: "Producción industrial",
                27: "Inicio de viviendas", 46: "IPP", 91: "Sentimiento del consumidor (U. de Michigan)", 194: "Empleo ADP",
                97: "Ventas de casas nuevas", 95: "Pedidos de bienes durables", 386: "GDPNow"}


def parse_fomc(html: str) -> tuple[list[dict], list[str]]:
    """Reuniones por año -> [{start, date, note}]. Devuelve también los años que no se pudieron leer."""
    txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "|", html))
    out, bad = [], []
    for m in re.finditer(r"(\d{4}) FOMC Meetings", txt):
        year = int(m.group(1))
        nxt = re.search(r"\d{4} FOMC Meetings", txt[m.end():])
        seg = txt[m.end(): m.end() + (nxt.start() if nxt else 6000)]
        found = 0
        for mm in re.finditer(r"\|(January|February|March|April|May|June|July|August|September|October|November|December)\|[ |]*"
                              r"(\d{1,2})(?:-(\d{1,2}))?(\*?)", seg):
            mon, d1, d2, star = MONTHS[mm.group(1)], int(mm.group(2)), mm.group(3), mm.group(4)
            try:
                start = date(year, mon, d1)
                end = date(year, mon, int(d2)) if d2 else start
            except ValueError:
                bad.append(f"{year} {mm.group(0)[:30]}")
                continue
            out.append({"start": start, "date": end, "note": "con proyecciones económicas" if star else None})
            found += 1
        if not found:
            bad.append(str(year))
    return out, bad


def refresh_fomc(db: Session, log: Callable[[str], None] = print, fetch=None) -> int:
    html = fetch() if fetch else requests.get(FOMC_URL, timeout=40, headers={"User-Agent": "Mozilla/5.0"}).text
    rows, bad = parse_fomc(html)
    if bad:
        log(f"FOMC: no se pudo leer: {', '.join(bad)}")
    have = {(e.date, e.kind) for e in db.scalars(select(MacroCalendarEvent))}
    now = datetime.now(timezone.utc)
    n = 0
    for r in rows:
        if (r["date"], "fomc") not in have:
            db.add(MacroCalendarEvent(date=r["date"], kind="fomc", name="Reunión del FOMC (decisión de tasas)", start_date=r["start"],
                                      note=r["note"], source_url=FOMC_URL, first_seen_at=now))
            n += 1
    db.commit()
    log(f"FOMC: {len(rows)} reuniones leídas, {n} nuevas")
    return n


def refresh_releases(db: Session, client: F.FredClient, log: Callable[[str], None] = print, years_back: int = 2) -> int:
    ids = {i for i in db.scalars(select(MacroIndicator.release_id).where(MacroIndicator.active.is_(True))) if i} | set(KEY_RELEASES)
    start = (date.today() - timedelta(days=365 * years_back)).isoformat()
    now = datetime.now(timezone.utc)
    new = 0
    for rid in sorted(ids):
        try:
            if db.get(MacroRelease, rid) is None:
                r = client.get("release", release_id=rid)["releases"][0]
                db.add(MacroRelease(id=rid, name=r.get("name") or "", link=r.get("link"), updated_at=now))
                db.flush()
            dates = client.release_dates(rid, start)
        except F.FredError as e:
            db.rollback()
            log(f"release {rid}: ERROR {F._mask(str(e))[:150]}")
            continue
        have = {d for (d,) in db.execute(text("SELECT date FROM macro.release_date WHERE release_id = :r"), {"r": rid})}
        add = [d for d in dict.fromkeys(dates) if d not in have]
        if add:
            db.execute(text("INSERT INTO macro.release_date (release_id, date, first_seen_at) VALUES (:r, :d, :n) ON CONFLICT DO NOTHING"),
                       [{"r": rid, "d": d, "n": now} for d in add])
            new += len(add)
        db.commit()
    log(f"calendario FRED: {len(ids)} publicaciones, {new} fechas nuevas")
    return new


def refresh(db: Session, client: F.FredClient | None = None, log: Callable[[str], None] = print) -> dict:
    out = {"releases": refresh_releases(db, client or F.FredClient(), log)}
    try:
        out["fomc"] = refresh_fomc(db, log)
    except Exception as e:  # noqa: BLE001 -- la página de la Fed puede cambiar; lo demás sigue
        log(f"FOMC: ERROR {type(e).__name__}: {str(e)[:150]}")
        out["fomc_error"] = str(e)[:150]
    return out
