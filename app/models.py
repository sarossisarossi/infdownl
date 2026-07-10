import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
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
    load_dividendos = "load_dividendos"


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
    origin: Mapped[str] = mapped_column(String(20), default="manual")
    """'manual' for curated rows; 'auto_dividend' for rows auto-created by the
    dividendos loader when a JSON file's nemo wasn't already present."""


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


class DividendType(Base):
    """Lookup table (not a Python enum) so a new abbreviation found in the
    source feed can be added with an INSERT, not a migration."""

    __tablename__ = "dividend_type"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)


class CorporateActionType(Base):
    __tablename__ = "corporate_action_type"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)


class Dividend(Base):
    """Cash dividends parsed from dividendosbolsa JSON. `declared_currency`/
    `declared_amount` come from the free-text description; `paid_amount` is
    `val_acc` verbatim (always CLP) -- the two differ for foreign-currency
    declarations (see app.extract.dividendos)."""

    __tablename__ = "dividends"
    __table_args__ = (
        UniqueConstraint("stock_id", "fec_lim", "descrip_vc", "dedup_seq", name="uq_dividend_natural_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stock_id: Mapped[int] = mapped_column(ForeignKey("stocks.id"))
    tipo_id: Mapped[int] = mapped_column(ForeignKey("dividend_type.id"))
    descrip_vc: Mapped[str] = mapped_column(Text)
    fec_lim: Mapped[date] = mapped_column(Date)
    fec_pago: Mapped[date | None] = mapped_column(Date, nullable=True)
    declared_currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    declared_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    paid_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    fx_pending: Mapped[bool] = mapped_column(Boolean, default=False)
    num_acc_ant: Mapped[int] = mapped_column(BigInteger)
    num_acc_der: Mapped[int] = mapped_column(BigInteger)
    num_acc_nue: Mapped[int] = mapped_column(BigInteger)
    pre_ant_vc: Mapped[float] = mapped_column(Float)
    pre_ex_vc: Mapped[float] = mapped_column(Float)
    dedup_seq: Mapped[int] = mapped_column(Integer, default=0)
    """Disambiguates the rare (25 in the real archive) case of two distinct
    payments sharing an identical (stock_id, fec_lim, descrip_vc) -- verified
    these are real distinct val_acc amounts, not duplicates to drop."""
    source_file: Mapped[str] = mapped_column(String(255))
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    classification_source: Mapped[str] = mapped_column(String(10), default="auto")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CorporateActionReview(Base):
    """Non-dividend corporate actions (spin-offs, mergers, splits, share
    issues) parsed from the same source -- kept permanently separate from
    `dividends` since their numeric fields mean something different
    (ratios/subscription prices, not a per-share cash payment)."""

    __tablename__ = "corporate_actions_review"
    __table_args__ = (
        UniqueConstraint("stock_id", "fec_lim", "descrip_vc", name="uq_corp_action_natural_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stock_id: Mapped[int] = mapped_column(ForeignKey("stocks.id"))
    action_type_id: Mapped[int] = mapped_column(ForeignKey("corporate_action_type.id"))
    descrip_vc: Mapped[str] = mapped_column(Text)
    fec_lim: Mapped[date] = mapped_column(Date)
    fec_pago: Mapped[date | None] = mapped_column(Date, nullable=True)
    ratio_new: Mapped[float | None] = mapped_column(Float, nullable=True)
    ratio_old: Mapped[float | None] = mapped_column(Float, nullable=True)
    counterparty_nemo: Mapped[str | None] = mapped_column(String(255), nullable=True)
    num_acc_ant: Mapped[int] = mapped_column(BigInteger)
    num_acc_der: Mapped[int] = mapped_column(BigInteger)
    num_acc_nue: Mapped[int] = mapped_column(BigInteger)
    source_file: Mapped[str] = mapped_column(String(255))
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    classification_source: Mapped[str] = mapped_column(String(10), default="auto")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DividendOverride(Base):
    """Manual reclassification keyed by normalized description text. The
    loader checks this table before auto-classifying; a match sets
    classification_source='manual' on the resulting row, which the upsert
    then never overwrites on a later re-run."""

    __tablename__ = "dividend_override"

    descrip_norm: Mapped[str] = mapped_column(Text, primary_key=True)
    tipo_code: Mapped[str] = mapped_column(ForeignKey("dividend_type.code"))
    declared_currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    declared_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class CorporateActionOverride(Base):
    __tablename__ = "corporate_action_override"

    descrip_norm: Mapped[str] = mapped_column(Text, primary_key=True)
    action_type_code: Mapped[str] = mapped_column(ForeignKey("corporate_action_type.code"))
    ratio_new: Mapped[float | None] = mapped_column(Float, nullable=True)
    ratio_old: Mapped[float | None] = mapped_column(Float, nullable=True)
    counterparty_nemo: Mapped[str | None] = mapped_column(String(255), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
