from fastapi import APIRouter, status

from app.api.schemas import DownloadRangeRequest, JobCreated
from app.jobs.runner import submit_job
from app.models import JobType

router = APIRouter()


@router.post("/pipelines/download", response_model=JobCreated, status_code=status.HTTP_202_ACCEPTED)
def trigger_download(body: DownloadRangeRequest):
    job_id = submit_job(
        JobType.download_range,
        {"start_date": body.start_date.isoformat(), "end_date": body.end_date.isoformat()},
    )
    return JobCreated(job_id=job_id)


@router.post("/pipelines/process", response_model=JobCreated, status_code=status.HTTP_202_ACCEPTED)
def trigger_process():
    job_id = submit_job(JobType.process_pending)
    return JobCreated(job_id=job_id)


@router.post("/pipelines/daily", response_model=JobCreated, status_code=status.HTTP_202_ACCEPTED)
def trigger_daily():
    job_id = submit_job(JobType.daily_pipeline)
    return JobCreated(job_id=job_id)


@router.post("/pipelines/backfill", response_model=JobCreated, status_code=status.HTTP_202_ACCEPTED)
def trigger_backfill():
    job_id = submit_job(JobType.backfill_filesbb)
    return JobCreated(job_id=job_id)


@router.post("/pipelines/load_dividendos", response_model=JobCreated, status_code=status.HTTP_202_ACCEPTED)
def trigger_load_dividendos():
    job_id = submit_job(JobType.load_dividendos)
    return JobCreated(job_id=job_id)
