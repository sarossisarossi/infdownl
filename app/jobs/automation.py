"""Descargas automáticas de EODHD, configurables desde la web (enlace «Configuración», arriba a la derecha).

Tareas (tabla `automation_task`), todas en hora de Chile (America/Santiago):

- bulk:         descarga bulk por día de US y SN (precios, dividendos y splits) de las últimas sesiones ya cerradas;
                salta lo ya descargado y usa el calendario de feriados de cada bolsa. Así recupera de paso un día
                perdido (app apagada, error de EODHD) sin repetir nada.
- mercado:      Monedas e índices (las series fijas más todo FOREX/INDX que ya se haya bajado).
- macro:        indicadores macro de FRED (módulo Macro); macro_calendar: fechas de publicación y FOMC (semanal).
- fund_updates: Estados nuevos (fundamentales): vuelve a bajar las fichas de empresas que reportaron y aún no traen el
                trimestre (jueves por omisión).

Cada ejecución, programada o manual, es un job `automation` con su fila en Jobs.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select
from sqlalchemy.orm import Session

TZ = ZoneInfo("America/Santiago")
DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_LABEL = dict(zip(DAY_NAMES, ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")))
EXCHANGES = ("US", "SN")
CLOSE_BUFFER = timedelta(hours=4)  # EODHD publica el bulk de un día unas horas después del cierre

TASKS = {
    "bulk": {"name": "Descarga bulk diaria (US y SN)", "days": "*", "hour": 5, "minute": 45,
             "params": {"exchanges": ["US", "SN"], "kinds": ["eod", "dividends", "splits"], "sessions": 5},
             "help": "Precios, dividendos y splits de cada día con sesión. Salta lo ya descargado, usa el calendario "
                     "de feriados de cada bolsa y recupera hasta las últimas N sesiones si alguna quedó pendiente."},
    "mercado": {"name": "Monedas e índices", "days": "*", "hour": 5, "minute": 45, "params": {},
                "help": "Vuelve a bajar las series fijas de Monedas e índices y todo FOREX/INDX que ya esté en la base."},
    "macro": {"name": "Macro (FRED)", "days": "*", "hour": 6, "minute": 30, "params": {},
              "help": "Actualiza los indicadores del módulo Macro: baja de FRED solo lo que cambió desde la última descarga buena "
                      "(valores nuevos y revisiones). No gasta cuota de EODHD."},
    "macro_calendar": {"name": "Macro: calendario de publicaciones", "days": "mon", "hour": 6, "minute": 50, "params": {},
                       "help": "Trae las fechas de publicación (FRED), las reuniones del FOMC (Fed) y los miembros del S&P 500 (EODHD, para la amplitud)."},
    "fund_updates": {"name": "Estados nuevos (fundamentales)", "days": "thu", "hour": 5, "minute": 45,
                     "params": {"days": 7, "situations": ["por_bajar", "falta"]},
                     "help": "Busca las empresas de US y SN que reportaron en los últimos días y actualiza las fichas "
                             "que aún no traen el trimestre (10 llamadas por empresa)."},
}


def valid_days(days: str) -> bool:
    return days == "*" or (bool(days) and all(d in DAY_NAMES for d in days.split(",")))


def trigger(cfg) -> CronTrigger:
    return CronTrigger(hour=cfg.hour, minute=cfg.minute, day_of_week=cfg.days, timezone=TZ)


def closed_sessions(exchange: str, now: datetime, n: int) -> list:
    """Las últimas `n` sesiones de la bolsa cuyo cierre ocurrió hace más de CLOSE_BUFFER (con su calendario de feriados)."""
    from app.ingest.eodhd_bulk import CALENDARS, _calendar

    today = now.date()
    if exchange in CALENDARS:
        c = _calendar(CALENDARS[exchange][0])
        ss = c.sessions_in_range(pd.Timestamp(today - timedelta(days=30)), pd.Timestamp(today))
        done = [s.date() for s in ss if c.session_close(s) + CLOSE_BUFFER <= pd.Timestamp(now)]
    else:  # bolsa sin calendario: lunes a viernes anteriores a hoy
        done = [today - timedelta(days=i) for i in range(1, 31) if (today - timedelta(days=i)).weekday() < 5][::-1]
    return done[-n:]


def bulk_plan(db: Session, params: dict, now: datetime | None = None) -> list[dict]:
    from app.ingest.eodhd_bulk import plan

    now = now or datetime.now(timezone.utc)
    out = []
    for ex in params.get("exchanges") or EXCHANGES:
        days = closed_sessions(ex, now, int(params.get("sessions") or 5))
        if not days:
            out.append({"exchange": ex, "start": None, "end": None, "n_requests": 0, "n_calls": 0, "n_skipped": 0})
            continue
        p = plan(db, ex, days[0], days[-1], params.get("kinds") or ["eod", "dividends", "splits"], True, True)
        out.append({"exchange": ex, "start": days[0], "end": days[-1], "n_requests": p["n_requests"],
                    "n_calls": p["n_calls"], "n_skipped": p["n_skipped"]})
    return out


def mercado_pairs(db: Session) -> list[tuple[str, str]]:
    from app.ingest import eodhd_mercado as mk
    from app.models import EodhdEodDownload

    pairs = mk.downloadable([k for k, _, _ in mk.SERIES])
    for ex, code in db.execute(select(EodhdEodDownload.exchange_code, EodhdEodDownload.code)
                               .where(EodhdEodDownload.exchange_code.in_(mk.ALLOWED_EXCHANGES))):
        if (ex, code) not in pairs:
            pairs.append((ex, code))
    return pairs


def run_task(ctx, task: str) -> None:
    from app.db import SessionLocal
    from app.jobs import pipelines as P
    from app.models import AutomationTask

    db = SessionLocal()
    try:
        cfg = db.get(AutomationTask, task)
        if cfg is None:
            raise ValueError(f"tarea desconocida: {task}")
        params = dict(cfg.params or {})
        ctx.log(f"{TASKS[task]['name']} — {datetime.now(TZ):%Y-%m-%d %H:%M} (hora de Chile)")
        failed: list[str] = []
        if task == "bulk":
            for p in bulk_plan(db, params):
                if ctx.is_cancelled():
                    break
                if not p["start"]:
                    ctx.log(f"{p['exchange']}: no hay sesiones cerradas que pedir")
                    continue
                try:
                    P.eodhd_bulk(ctx, exchange_code=p["exchange"], start=p["start"].isoformat(),
                                 end=p["end"].isoformat(), kinds=params.get("kinds") or ["eod", "dividends", "splits"],
                                 skip_downloaded=True, use_calendar=True)
                except Exception as e:  # una bolsa que falla no corta a la otra
                    failed.append(p["exchange"])
                    ctx.log(f"{p['exchange']}: ERROR {type(e).__name__}: {e}")
        elif task == "mercado":
            pairs = mercado_pairs(db)
            ctx.log(f"{len(pairs)} series de Monedas e índices")
            P.eodhd_eod(ctx, items=[list(x) for x in pairs])
        elif task == "macro":
            P.macro_update(ctx)
        elif task == "macro_calendar":
            from app.ingest import macro_calendar as C

            r = C.refresh(db, log=ctx.log)
            if r.get("fomc_error"):
                failed.append("FOMC")
            try:  # miembros del S&P 500 (1 consulta de fundamentales a EODHD por semana)
                from app.ingest import macro_index as MI
                MI.refresh(db, log=ctx.log)
            except Exception as e:  # noqa: BLE001
                ctx.log(f"miembros del S&P 500: error {str(e)[:200]}")
                failed.append("miembros S&P 500")
        elif task == "fund_updates":
            from app.ingest import eodhd_fund as F
            from app.store import fund_updates as U

            out = U.build(db, int(params.get("days") or 7), None)
            todo = [r for r in out["rows"] if r["situation"] in (params.get("situations") or U.SELECTABLE)]
            ctx.log(f"reportaron {len(out['rows'])} empresas en los últimos {params.get('days') or 7} días; "
                    f"{len(todo)} por actualizar (~{len(todo) * F.COST} llamadas)")
            if todo:
                P.eodhd_fund(ctx, exchange_code="US+SN", items=[[r["exchange_code"], r["code"]] for r in todo],
                             history=True,
                             targets={f"{r['code']}.{r['exchange_code']}": r["target_period"].isoformat() for r in todo})
        if failed:
            raise RuntimeError(f"fallaron: {', '.join(failed)}")
    finally:
        db.close()
