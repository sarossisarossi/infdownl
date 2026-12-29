"""APScheduler wiring for the daily pipeline. The scheduled trigger and the
manual POST /api/pipelines/daily trigger both go through submit_job, so a
cron firing looks identical to a user clicking the button -- same jobs-table
row, same JobContext, same code path.
"""

from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import get_settings
from app.db import SessionLocal
from app.jobs.runner import submit_job
from app.models import JobType, ScheduleConfig

_scheduler = BackgroundScheduler()
_JOB_ID = "daily_pipeline"
SAFP_JOB_ID = "safp_daily"
SAFP_CATCHUP_ID = "safp_catchup"
MONTHLY_RETURNS_JOB_ID = "monthly_returns"
CATCHUP_DELAY_SECONDS = 30


def _fire_daily_pipeline() -> None:
    submit_job(JobType.daily_pipeline)


def _fire_safp() -> None:
    submit_job(JobType.safp_download)


def _fire_monthly_returns() -> None:
    submit_job(JobType.monthly_returns)


def _fire_options() -> None:
    submit_job(JobType.options_snapshot)


def _fire_options_early() -> None:
    """Días de cierre anticipado (p. ej. 24-dic): la foto se toma 15 minutos antes del cierre real, no a las 15:45."""
    from app.ingest import options_yahoo as O

    if O.early_close_today():
        submit_job(JobType.options_snapshot)


def _fire_options_probe() -> None:
    """Sondeo intradía de Yahoo (totales y huella del OI, no cadenas). Corre en el hilo del planificador."""
    from app.ingest.options_probe import run_probe

    db = SessionLocal()
    try:
        run_probe(db)
    finally:
        db.close()


def _fire_options_purge() -> None:
    """Borra las cadenas intradía de más de 30 días (retención rodante)."""
    from app.ingest.options_probe import purge_intraday

    db = SessionLocal()
    try:
        purge_intraday(db)
    finally:
        db.close()


def options_has_pending(db) -> bool:
    """¿Falta algún símbolo en la foto del último día hábil que ya se puede fotografiar?"""
    from sqlalchemy import func, select

    from app.ingest import options_yahoo as O
    from app.models import OptionSnapshot

    day = O.target_session()
    if day is None:
        return False
    n = db.scalar(select(func.count()).select_from(OptionSnapshot).where(
        OptionSnapshot.trade_date == day, OptionSnapshot.source == "yahoo"))
    return n < len(O.SYMBOLS)


def apply_automation(cfg) -> None:
    """(Re)programa o quita una descarga automática de EODHD según su configuración."""
    from app.jobs import automation as A

    job_id = f"auto_{cfg.id}"
    if _scheduler.get_job(job_id):
        _scheduler.remove_job(job_id)
    if cfg.enabled:
        _scheduler.add_job(_fire_automation, A.trigger(cfg), args=[cfg.id], id=job_id, replace_existing=True,
                           misfire_grace_time=6 * 3600, coalesce=True)


def next_run(task: str):
    job = _scheduler.get_job(f"auto_{task}")
    return job.next_run_time if job is not None else None


def _fire_automation(task: str) -> None:
    from app.models import Job, JobStatus

    db = SessionLocal()
    try:
        busy = db.query(Job).filter(Job.type == JobType.automation, Job.params["task"].as_string() == task,
                                    Job.status.in_([JobStatus.pending, JobStatus.running])).first()
    finally:
        db.close()
    if busy is None:
        submit_job(JobType.automation, {"task": task})


def automation_catchup(db) -> list[str]:
    """Tareas cuya última hora programada pasó con la app apagada (solo cuenta lo posterior a su última configuración)."""
    from datetime import timezone

    from sqlalchemy import select

    from app.jobs import automation as A
    from app.models import AutomationTask, Job

    now, late = datetime.now(timezone.utc), []
    for cfg in db.scalars(select(AutomationTask).where(AutomationTask.enabled.is_(True))):
        trig, due, t = A.trigger(cfg), None, now - timedelta(days=8)
        while (t := trig.get_next_fire_time(None, t)) is not None and t <= now:
            due = t
            t = t + timedelta(seconds=1)
        if due is None or due <= cfg.updated_at or now - due > timedelta(days=3):
            continue
        ran = db.query(Job).filter(Job.type == JobType.automation, Job.params["task"].as_string() == cfg.id,
                                   Job.created_at >= due).first()
        if ran is None:
            late.append(cfg.id)
    return late


def safp_has_pending() -> bool:
    """¿Hay un día hábil reciente sin intentar? (comprobación local, sin red)."""
    from app.ingest.safp import recent_days_state

    return any(d["state"] == "pendiente" for d in recent_days_state(get_settings().safp_dir, datetime.now().date()))


def parse_cron(cron: str) -> CronTrigger:
    """Raises ValueError on a malformed cron string -- callers that accept
    cron strings from user input (the schedules API) should validate with
    this before persisting, not just when the scheduler next applies it."""
    try:
        minute, hour, day, month, day_of_week = cron.split()
    except ValueError:
        raise ValueError(f"cron {cron!r} must have exactly 5 space-separated fields (minute hour day month dow)") from None
    return CronTrigger(minute=minute, hour=hour, day=day, month=month, day_of_week=day_of_week)


def get_or_create_config(db) -> ScheduleConfig:
    config = db.get(ScheduleConfig, 1)
    if config is None:
        config = ScheduleConfig(id=1, enabled=True, cron=get_settings().daily_pipeline_cron)
        db.add(config)
        db.commit()
        db.refresh(config)
    return config


def apply_config(config: ScheduleConfig) -> None:
    """(Re)schedule or remove the daily job to match the given config."""
    if _scheduler.get_job(_JOB_ID):
        _scheduler.remove_job(_JOB_ID)
    if config.enabled:
        _scheduler.add_job(_fire_daily_pipeline, parse_cron(config.cron), id=_JOB_ID, replace_existing=True)


def start_scheduler() -> None:
    db = SessionLocal()
    try:
        config = get_or_create_config(db)
        _scheduler.start()
        apply_config(config)
        _scheduler.add_job(_fire_safp, parse_cron(get_settings().safp_cron), id=SAFP_JOB_ID,
                           replace_existing=True, misfire_grace_time=6 * 3600, coalesce=True)
        _scheduler.add_job(_fire_monthly_returns, parse_cron(get_settings().monthly_returns_cron),
                           id=MONTHLY_RETURNS_JOB_ID, replace_existing=True, misfire_grace_time=12 * 3600,
                           coalesce=True)
        if get_settings().options_auto:
            from app.ingest.options_yahoo import NY

            minute, hour, day, month, dow = get_settings().options_cron.split()
            _scheduler.add_job(_fire_options,
                               CronTrigger(minute=minute, hour=hour, day=day, month=month, day_of_week=dow, timezone=NY),
                               id="options_daily", replace_existing=True, misfire_grace_time=4 * 3600, coalesce=True)
            _scheduler.add_job(_fire_options_early, CronTrigger(minute="45", hour="12", day_of_week="mon-fri", timezone=NY),
                               id="options_early", replace_existing=True, misfire_grace_time=1800, coalesce=True)
            _scheduler.add_job(_fire_options_probe, CronTrigger(minute="*/15", hour="7-19", day_of_week="mon-fri", timezone=NY),
                               id="options_probe", replace_existing=True, misfire_grace_time=300, coalesce=True, max_instances=1)
            _scheduler.add_job(_fire_options_purge, CronTrigger(minute="30", hour="3", timezone=NY),
                               id="options_purge", replace_existing=True, misfire_grace_time=6 * 3600, coalesce=True)
            if options_has_pending(db):  # la app estuvo apagada a la hora de la foto
                _scheduler.add_job(_fire_options, "date", id="options_catchup", replace_existing=True,
                                   run_date=datetime.now() + timedelta(seconds=CATCHUP_DELAY_SECONDS))
        from app.models import AutomationTask

        for cfg in db.query(AutomationTask):
            apply_automation(cfg)
        for i, task in enumerate(automation_catchup(db)):  # la app estuvo apagada a la hora programada
            _scheduler.add_job(_fire_automation, "date", args=[task], id=f"auto_catchup_{task}", replace_existing=True,
                               run_date=datetime.now() + timedelta(seconds=CATCHUP_DELAY_SECONDS + 20 * i))
        # Si la app estuvo apagada a las 06:00, se recupera poco después de arrancar.
        if safp_has_pending():
            _scheduler.add_job(_fire_safp, "date", id=SAFP_CATCHUP_ID, replace_existing=True,
                               run_date=datetime.now() + timedelta(seconds=CATCHUP_DELAY_SECONDS))
    finally:
        db.close()


def stop_scheduler() -> None:
    if _scheduler.running:
        _scheduler.shutdown(wait=False)
