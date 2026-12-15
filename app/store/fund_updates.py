"""Estados financieros nuevos: quién reportó, si su ficha ya trae el trimestre y a quién hay que volver a pedírselo.

Fuente de «quién reportó»: el calendario de resultados de EODHD (1 llamada por cada 7 días, todas las bolsas).
Ese calendario no trae a todas (en Chile cubre ~60 %), así que para Chile también se revisa el último trimestre
esperado según el plazo de presentación (`SN_LAG_DAYS` después del cierre del trimestre).

«Al día» significa que **el resultado y el balance de la ficha ya traen el trimestre**, no que la ficha se bajó
después del reporte (EODHD a veces tarda días o semanas en cargarlo).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ingest import eodhd_fund as F

MARKETS = ("US", "SN")
TOLERANCE_DAYS = 10  # el período bajado puede cerrar hasta 10 días antes que el del calendario (52/53 semanas)
RETRY_DAYS = 3  # espera entre intentos por el mismo trimestre
MAX_ATTEMPTS = 4  # después se da por «sin respuesta» (p. ej. reporta cada seis meses)
SN_LAG_DAYS = 60  # plazo de presentación de un trimestre en Chile (aprox.) para «esperado»
STATEMENTS = ("income_statement", "balance_sheet")
SELECTABLE = ("por_bajar", "falta")
LABEL = {"por_bajar": "por bajar", "falta": "falta el trimestre", "espera": "espera", "sin_respuesta": "sin respuesta",
         "al_dia": "al día", "sin_ficha": "sin ficha", "sin_datos": "ficha sin estados"}


def expected_quarter(today: date, lag: int = SN_LAG_DAYS) -> date:
    """Último cierre de trimestre (31-03, 30-06, 30-09, 31-12) cuyo plazo (`lag` días) ya pasó."""
    cands = []
    for y in (today.year - 1, today.year):
        cands += [date(y, 3, 31), date(y, 6, 30), date(y, 9, 30), date(y, 12, 31)]
    return max(q for q in cands if q + timedelta(days=lag) <= today)


def has_period(inc: date | None, bal: date | None, target: date) -> bool:
    return all(p is not None and (p - target).days >= -TOLERANCE_DAYS for p in (inc, bal))


def classify(*, ok_at: datetime | None, report_date: date | None, target: date, inc: date | None, bal: date | None,
             attempts: int, last_attempt: datetime | None, now: datetime) -> tuple[str, datetime | None]:
    """(situación, próximo intento). por_bajar: la ficha es de un día anterior al reporte; falta: ya se bajó y aún no trae el
    trimestre (toca reintentar); espera: falta, pero el último intento fue hace menos de RETRY_DAYS;
    sin_respuesta: MAX_ATTEMPTS intentos sin éxito; sin_datos: la ficha no tiene estados; sin_ficha: nunca se bajó (lo ve la descarga normal)."""
    if ok_at is None:
        return "sin_ficha", None
    if has_period(inc, bal, target):
        return "al_dia", None
    if report_date is not None and ok_at.date() < report_date:  # bajada el mismo día del reporte ya cuenta como intento
        return "por_bajar", None
    if inc is None and bal is None:  # la ficha nunca trajo estados: reintentar no sirve
        return "sin_datos", None
    if attempts >= MAX_ATTEMPTS:
        return "sin_respuesta", None
    last = max(t for t in (ok_at, last_attempt) if t is not None)
    nxt = last + timedelta(days=RETRY_DAYS)
    return ("falta", None) if nxt <= now else ("espera", nxt)


def _types() -> list[str]:
    return list(F.DEFAULT_TYPES)


def build(db: Session, days: int, exchange: str | None = None, today: date | None = None,
          now: datetime | None = None, calendar: list[dict] | None = None) -> dict:
    """Filas de la pestaña: reportes de los últimos `days` días (calendario) + Chile sin calendario."""
    now = now or datetime.now(timezone.utc)
    today = today or now.date()
    start = today - timedelta(days=days - 1)
    cal = calendar if calendar is not None else F.earnings_calendar(start, today)
    cal = {(r["exchange_code"], r["code"]): r for r in cal
           if r["exchange_code"] in MARKETS and r["report_date"] and r["report_date"] <= today}
    exp = expected_quarter(today)
    # Chile: todas las vigentes con ficha, aparezcan o no en el calendario
    sn_keys = [(ex, c) for ex, c in db.execute(text(
        "SELECT s.exchange_code, s.code FROM eodhd.symbol s JOIN eodhd.fund_download f USING (exchange_code, code) "
        "WHERE s.exchange_code = 'SN' AND s.removed_at IS NULL AND NOT coalesce(s.delisted, false) "
        "AND s.type = ANY(:t) AND f.status = 'done'"), {"t": _types()})]
    keys = sorted(set(cal) | set(sn_keys))
    if exchange:
        keys = [k for k in keys if k[0] == exchange]
    if not keys:
        return {"start": start, "end": today, "expected_sn": exp, "calendar_calls": F.calendar_calls(start, today),
                "reported": len(cal), "counts": {}, "rows": []}
    exs, cds = [k[0] for k in keys], [k[1] for k in keys]
    sel = "(exchange_code, code) IN (SELECT * FROM unnest(CAST(:ex AS text[]), CAST(:cd AS text[])))"
    info = {(r[0], r[1]): r for r in db.execute(text(
        "SELECT s.exchange_code, s.code, s.name, f.ok_at FROM eodhd.symbol s "
        "LEFT JOIN eodhd.fund_download f USING (exchange_code, code) "
        "WHERE s.removed_at IS NULL AND NOT coalesce(s.delisted, false) AND s.type = ANY(:t) AND "
        + sel.replace("(exchange_code, code)", "(s.exchange_code, s.code)")), {"t": _types(), "ex": exs, "cd": cds})}
    periods: dict[tuple[str, str], dict[str, date]] = {}
    for ex, c, st, p in db.execute(text(
            "SELECT exchange_code, code, statement, max(period_end) FROM eodhd.fund_statement "
            f"WHERE removed_at IS NULL AND statement = ANY(:st) AND {sel} GROUP BY 1, 2, 3"),
            {"st": list(STATEMENTS), "ex": exs, "cd": cds}):
        periods.setdefault((ex, c), {})[st] = p
    att: dict[tuple[str, str, date], tuple[int, datetime]] = {}
    for ex, c, tp, n, last in db.execute(text(
            "SELECT exchange_code, code, target_period, count(*) FILTER (WHERE NOT got), max(attempted_at) "
            f"FROM eodhd.fund_update_attempt WHERE {sel} GROUP BY 1, 2, 3"), {"ex": exs, "cd": cds}):
        att[(ex, c, tp)] = (n, last)
    rows = []
    for k in keys:
        i = info.get(k)
        if i is None:  # fondos, preferentes, deslistadas…: fuera del universo
            continue
        r = cal.get(k)
        target = r["period_end"] if r and r["period_end"] else exp
        if k[0] != "SN" and r is None:
            continue
        pe = periods.get(k, {})
        n, last = att.get((k[0], k[1], target), (0, None))
        sit, nxt = classify(ok_at=i[3], report_date=r["report_date"] if r else None, target=target,
                            inc=pe.get("income_statement"), bal=pe.get("balance_sheet"), attempts=n,
                            last_attempt=last, now=now)
        if r is None and sit in ("al_dia", "sin_ficha", "sin_datos"):  # Chile sin calendario: solo si hay algo que contar
            continue
        rows.append({"exchange_code": k[0], "code": k[1], "name": i[2],
                     "report_date": r["report_date"] if r else None, "before_after_market": r and r["before_after_market"],
                     "target_period": target, "source": "calendario" if r else "Chile (por plazo)",
                     "ok_at": i[3], "last_income": pe.get("income_statement"), "last_balance": pe.get("balance_sheet"),
                     "attempts": n, "last_attempt": last, "situation": sit, "next_try": nxt})
    order = {"por_bajar": 0, "falta": 1, "espera": 2, "sin_respuesta": 3, "sin_datos": 4, "sin_ficha": 5, "al_dia": 6}
    rows.sort(key=lambda x: (order[x["situation"]], x["exchange_code"] != "SN", x["report_date"] or date.min, x["code"]))
    counts: dict[str, int] = {}
    for x in rows:
        counts[x["situation"]] = counts.get(x["situation"], 0) + 1
    return {"start": start, "end": today, "expected_sn": exp, "calendar_calls": F.calendar_calls(start, today),
            "reported": len(cal), "counts": counts, "rows": rows}


def record_attempts(db: Session, targets: dict[tuple[str, str], date], since: datetime, job_id: str | None,
                    now: datetime | None = None) -> dict[str, int]:
    """Después de un refresco: anota un intento por cada empresa bajada desde `since` y si ya trae el trimestre."""
    now = now or datetime.now(timezone.utc)
    got = tried = 0
    if not targets:
        return {"tried": 0, "got": 0}
    keys = list(targets)
    ok = {(ex, c) for ex, c in db.execute(text(
        "SELECT exchange_code, code FROM eodhd.fund_download WHERE ok_at >= :since AND "
        "(exchange_code, code) IN (SELECT * FROM unnest(CAST(:ex AS text[]), CAST(:cd AS text[])))"),
        {"since": since, "ex": [k[0] for k in keys], "cd": [k[1] for k in keys]})}
    periods: dict[tuple[str, str], dict[str, date]] = {}
    for ex, c, st, p in db.execute(text(
            "SELECT exchange_code, code, statement, max(period_end) FROM eodhd.fund_statement WHERE removed_at IS NULL "
            "AND statement = ANY(:st) AND (exchange_code, code) IN (SELECT * FROM unnest(CAST(:ex AS text[]), "
            "CAST(:cd AS text[]))) GROUP BY 1, 2, 3"),
            {"st": list(STATEMENTS), "ex": [k[0] for k in keys], "cd": [k[1] for k in keys]}):
        periods.setdefault((ex, c), {})[st] = p
    for k, target in targets.items():
        if k not in ok:
            continue
        pe = periods.get(k, {})
        g = has_period(pe.get("income_statement"), pe.get("balance_sheet"), target)
        db.execute(text("INSERT INTO eodhd.fund_update_attempt (exchange_code, code, target_period, attempted_at, got, "
                        "job_id) VALUES (:ex, :c, :t, :now, :g, :j)"),
                   {"ex": k[0], "c": k[1], "t": target, "now": now, "g": g, "j": job_id})
        tried += 1
        got += g
    db.commit()
    return {"tried": tried, "got": got}


def news(db: Session, days: int, limit: int = 300, today: date | None = None) -> list[dict]:
    """Empresas que recibieron períodos nuevos en los últimos `days` días: filas de estados vistas por primera vez
    en ese lapso, sin contar la carga inicial de la empresa."""
    since = datetime.combine((today or date.today()) - timedelta(days=days), datetime.min.time(), tzinfo=timezone.utc)
    # solo fichas bajadas de nuevo (calls > COST: más de un pedido): la carga inicial no es una novedad
    rows = db.execute(text("""
        WITH f AS (
            SELECT exchange_code, code FROM eodhd.fund_download
            WHERE ok_at >= :since AND calls > :cost AND exchange_code = ANY(:mk)),
        t AS (
            SELECT t.exchange_code, t.code, t.period_end, t.statement, t.first_seen_at,
                   min(t.first_seen_at) OVER (PARTITION BY t.exchange_code, t.code) AS fl
            FROM eodhd.fund_statement t JOIN f USING (exchange_code, code) WHERE t.removed_at IS NULL)
        SELECT t.exchange_code, t.code, s.name, count(DISTINCT t.period_end), max(t.period_end), max(t.first_seen_at),
               array_agg(DISTINCT t.statement)
        FROM t LEFT JOIN eodhd.symbol s ON s.exchange_code = t.exchange_code AND s.code = t.code
        WHERE t.first_seen_at >= :since AND t.first_seen_at > t.fl + interval '1 day'
        GROUP BY 1, 2, 3 ORDER BY 6 DESC LIMIT :lim"""),
        {"since": since, "mk": list(MARKETS), "lim": limit, "cost": F.COST}).all()
    return [{"exchange_code": r[0], "code": r[1], "name": r[2], "n_periods": r[3], "last_period": r[4],
             "seen_at": r[5], "statements": r[6]} for r in rows]
