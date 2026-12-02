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
        # Si la app estuvo apagada a las 06:00, se recupera poco después de arrancar.
        if safp_has_pending():
            _scheduler.add_job(_fire_safp, "date", id=SAFP_CATCHUP_ID, replace_existing=True,
                               run_date=datetime.now() + timedelta(seconds=CATCHUP_DELAY_SECONDS))
    finally:
        db.close()


def stop_scheduler() -> None:
    if _scheduler.running:
        _scheduler.shutdown(wait=False)
