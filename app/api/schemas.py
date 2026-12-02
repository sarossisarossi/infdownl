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


class TypeCount(BaseModel):
    code: str
    count: int


class DividendsSummary(BaseModel):
    dividends: int
    corporate_actions: int
    manual_review_pending: int
    fx_pending: int
    unresolved_counterparties: int
    dividend_overrides: int
    corporate_action_overrides: int
    by_dividend_type: list[TypeCount]
    by_action_type: list[TypeCount]


class DividendOut(BaseModel):
    id: int
    nemo: str
    tipo: str
    descrip_vc: str
    fec_lim: date
    fec_pago: date | None
    declared_currency: str | None
    declared_amount: float | None
    paid_amount: float | None
    fx_pending: bool
    num_acc_ant: int
    num_acc_der: int
    num_acc_nue: int
    pre_ant_vc: float
    pre_ex_vc: float
    dedup_seq: int
    source_file: str
    classification_source: str
    excluded: bool = False


class DividendListOut(BaseModel):
    total: int
    rows: list[DividendOut]


class DividendCreate(BaseModel):
    nemo: str
    tipo: str
    descrip_vc: str
    fec_lim: date
    fec_pago: date | None = None
    declared_currency: str | None = None
    declared_amount: float | None = None
    paid_amount: float | None = None
    fx_pending: bool = False
    num_acc_ant: int = 0
    num_acc_der: int = 0
    num_acc_nue: int = 0
    pre_ant_vc: float = 0.0
    pre_ex_vc: float = 0.0
    # Un reingreso idéntico se rechaza (409); true = es otro pago idéntico de verdad.
    allow_duplicate: bool = False


class CorporateActionOut(BaseModel):
    id: int
    nemo: str
    action_type: str
    descrip_vc: str
    fec_lim: date
    fec_pago: date | None
    ratio_new: float | None
    ratio_old: float | None
    counterparty_nemo: str | None
    counterparty_resolved: bool
    classification_source: str
    reviewed_at: datetime | None
    source_file: str
    num_acc_ant: int = 0
    num_acc_der: int = 0
    num_acc_nue: int = 0
    dedup_seq: int = 0
    captured_at: datetime | None = None
    excluded: bool = False


class CorporateActionListOut(BaseModel):
    total: int
    rows: list[CorporateActionOut]


class CorporateActionReviewRequest(BaseModel):
    action_type: str | None = None
    ratio_new: float | None = None
    ratio_old: float | None = None
    counterparty_nemo: str | None = None


class DividendOverrideIn(BaseModel):
    descrip: str
    tipo_code: str
    declared_currency: str | None = None
    declared_amount: float | None = None
    note: str | None = None


class DividendOverrideOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    descrip_norm: str
    tipo_code: str
    declared_currency: str | None
    declared_amount: float | None
    note: str | None
    created_at: datetime


class CorporateActionOverrideIn(BaseModel):
    descrip: str
    action_type_code: str
    ratio_new: float | None = None
    ratio_old: float | None = None
    counterparty_nemo: str | None = None
    note: str | None = None


class CorporateActionOverrideOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    descrip_norm: str
    action_type_code: str
    ratio_new: float | None
    ratio_old: float | None
    counterparty_nemo: str | None
    note: str | None
    created_at: datetime
