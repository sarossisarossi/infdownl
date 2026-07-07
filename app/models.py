import enum
import uuid
from datetime import date, datetime

from sqlalchemy import JSON, BigInteger, Date, DateTime, Enum, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class DocumentSource(str, enum.Enum):
    bolsa_bulletin = "bolsa_bulletin"
    safp_agg = "safp_agg"
    safp_desag = "safp_desag"
    manual_upload = "manual_upload"


class DocumentStatus(str, enum.Enum):
    downloaded = "downloaded"
    extracted = "extracted"
    loaded = "loaded"
    error = "error"


class JobType(str, enum.Enum):
    download_range = "download_range"
    process_pending = "process_pending"
    daily_pipeline = "daily_pipeline"
    backfill_filesbb = "backfill_filesbb"


class JobStatus(str, enum.Enum):
    pending = "pending"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source: Mapped[DocumentSource] = mapped_column(Enum(DocumentSource, name="document_source"))
    source_url: Mapped[str | None] = mapped_column(String, nullable=True)
    file_path: Mapped[str] = mapped_column(String, unique=True)
    business_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    status: Mapped[DocumentStatus] = mapped_column(
        Enum(DocumentStatus, name="document_status"), default=DocumentStatus.downloaded
    )
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    type: Mapped[JobType] = mapped_column(Enum(JobType, name="job_type"))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[JobStatus] = mapped_column(Enum(JobStatus, name="job_status"), default=JobStatus.pending)
    progress_current: Mapped[int] = mapped_column(Integer, default=0)
    progress_total: Mapped[int] = mapped_column(Integer, default=0)
    log: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ScheduleConfig(Base):
    """Single-row table (id is always 1) holding the daily-pipeline cron
    schedule. A real table rather than an in-memory setting so a toggle
    made through the API survives an app restart."""

    __tablename__ = "schedule_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(default=True)
    cron: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )


class Stock(Base):
    """Port of datappl's `stockcar` table: one row per ticker."""

    __tablename__ = "stocks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nemo: Mapped[str] = mapped_column(String(255), unique=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    sector: Mapped[str | None] = mapped_column(String(255), nullable=True)


class Price(Base):
    """Port of datappl's `price` table: one row per (business_date, stock)."""

    __tablename__ = "prices"
    __table_args__ = (UniqueConstraint("business_date", "stock_id", name="uq_price_date_stock"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_date: Mapped[date] = mapped_column(Date)
    stock_id: Mapped[int] = mapped_column(ForeignKey("stocks.id"))
    special: Mapped[str | None] = mapped_column(String(8), nullable=True)
    volumen: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    monto: Mapped[float | None] = mapped_column(Float, nullable=True)
    mayor: Mapped[float | None] = mapped_column(Float, nullable=True)
    menor: Mapped[float | None] = mapped_column(Float, nullable=True)
    medio: Mapped[float | None] = mapped_column(Float, nullable=True)
    cierre: Mapped[float | None] = mapped_column(Float, nullable=True)
    cond: Mapped[str | None] = mapped_column(String(1), nullable=True)
    var: Mapped[float | None] = mapped_column(Float, nullable=True)
