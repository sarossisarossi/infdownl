from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models import DocumentSource, DocumentStatus, JobStatus, JobType


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source: DocumentSource
    source_url: str | None
    file_path: str
    business_date: date | None
    status: DocumentStatus
    error_detail: str | None
    created_at: datetime
    updated_at: datetime


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type: JobType
    params: dict
    status: JobStatus
    progress_current: int
    progress_total: int
    log: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class JobCreated(BaseModel):
    job_id: UUID


class DownloadRangeRequest(BaseModel):
    start_date: date
    end_date: date
