"""Background job execution: a bounded thread pool backed by the `jobs` table.

Manual API triggers and the daily cron (Day 5) both go through submit_job, so
they share one code path and one place to look up status/progress/log. Each
job function receives a JobContext to report progress and opens its own DB
session per unit of work -- a background thread can't reuse a request-scoped
session.
"""

import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, update

from app.db import SessionLocal
from app.jobs.registry import get_handler
from app.models import Job, JobStatus, JobType

_executor = ThreadPoolExecutor(max_workers=2)


class JobContext:
    def __init__(self, job_id: UUID):
        self.job_id = job_id

    def log(self, message: str) -> None:
        # Concatenación atómica en SQL: varios hilos de un mismo job pueden escribir a la vez sin pisarse.
        db = SessionLocal()
        try:
            db.execute(update(Job).where(Job.id == self.job_id)
                       .values(log=func.coalesce(Job.log, "") + f"{message}\n"))
            db.commit()
        finally:
            db.close()

    def is_cancelled(self) -> bool:
        """True si alguien marcó el job como `cancelled` (los handlers largos lo revisan entre pasos)."""
        db = SessionLocal()
        try:
            job = db.get(Job, self.job_id)
            return job is not None and job.status == JobStatus.cancelled
        finally:
            db.close()

    def set_progress(self, current: int, total: int) -> None:
        db = SessionLocal()
        try:
            job = db.get(Job, self.job_id)
            job.progress_current = current
            job.progress_total = total
            db.commit()
        finally:
            db.close()


def _run(job_id: UUID, job_type: JobType, params: dict[str, Any]) -> None:
    db = SessionLocal()
    try:
        job = db.get(Job, job_id)
        if job.status == JobStatus.cancelled:  # cancelado antes de empezar
            job.finished_at = datetime.utcnow()
            db.commit()
            return
        job.status = JobStatus.running
        job.started_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()

    ctx = JobContext(job_id)
    try:
        get_handler(job_type)(ctx=ctx, **params)
        status = JobStatus.succeeded
    except Exception:
        ctx.log(traceback.format_exc())
        status = JobStatus.failed

    db = SessionLocal()
    try:
        job = db.get(Job, job_id)
        if job.status != JobStatus.cancelled:  # si se canceló, queda cancelado
            job.status = status
        job.finished_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()


def submit_job(job_type: JobType, params: dict[str, Any] | None = None) -> UUID:
    """Create a `jobs` row and submit its work to the thread pool. Returns
    the job id immediately; callers poll GET /api/jobs/{id} for status."""
    params = params or {}
    db = SessionLocal()
    try:
        job = Job(type=job_type, params=params, status=JobStatus.pending)
        db.add(job)
        db.commit()
        job_id = job.id
    finally:
        db.close()

    _executor.submit(_run, job_id, job_type, params)
    return job_id
