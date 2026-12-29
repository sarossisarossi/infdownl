import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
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
    safp_download = "safp_download"
    monthly_returns = "monthly_returns"
    eodhd_eod = "eodhd_eod"
    eodhd_div = "eodhd_div"
    eodhd_bulk = "eodhd_bulk"
    eodhd_fund = "eodhd_fund"
    intraday = "intraday"
    intraday_quality = "intraday_quality"
    options_snapshot = "options_snapshot"
    automation = "automation"
    afp_consolidate = "afp_consolidate"
    afp_agregada = "afp_agregada"
    analisis_monto = "analisis_monto"
    macro_update = "macro_update"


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
    """'manual' is the default (bulletin loader); 'auto_dividend' for rows auto-created by
    the dividendos loader when a JSON file's nemo wasn't already present; 'manual_added'
    for tickers added by hand through POST /api/dividends/stocks."""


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
        UniqueConstraint("stock_id", "fec_lim", "descrip_vc", "dedup_seq", name="uq_corp_action_natural_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stock_id: Mapped[int] = mapped_column(ForeignKey("stocks.id"))
    action_type_id: Mapped[int] = mapped_column(ForeignKey("corporate_action_type.id"))
    descrip_vc: Mapped[str] = mapped_column(Text)
    fec_lim: Mapped[date] = mapped_column(Date)
    dedup_seq: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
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


class DividendSourceEmpty(Base):
    """Tickers whose dividend page came back with an empty payload (e.g.
    delisted or no response). Recorded by the dividendos loader so the
    capture step can skip them instead of downloading them again."""

    __tablename__ = "dividend_source_empty"

    nemo: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_file: Mapped[str] = mapped_column(String(255))
    page_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str] = mapped_column(String(64), default="empty_payload")
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class DividendChangeLog(Base):
    """Record of every manual change made to dividend or corporate-action data:
    what changed, the old and new values, the event date the change belongs to
    (effective_date, e.g. fec_lim), and when it was recorded. Rows are never
    deleted; a change that is undone is recorded as its own row."""

    __tablename__ = "dividend_change_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_table: Mapped[str] = mapped_column(String(40))
    target_nemo: Mapped[str] = mapped_column(String(64))
    target_descrip: Mapped[str] = mapped_column(Text)
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    change_type: Mapped[str] = mapped_column(String(40))
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class RowClassificationOverride(Base):
    """Manual decision about one captured row, keyed by its identity
    (nemo, normalized description, event date) and the table it currently
    belongs to. 'exclude' hides the row from the loader and the exports
    without deleting it. Future actions can move a row between tables."""

    __tablename__ = "row_classification_override"
    __table_args__ = (
        UniqueConstraint("target_table", "nemo", "descrip_norm", "fec_lim", name="uq_row_override"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_table: Mapped[str] = mapped_column(String(40))
    nemo: Mapped[str] = mapped_column(String(64))
    descrip_norm: Mapped[str] = mapped_column(Text)
    fec_lim: Mapped[date] = mapped_column(Date)
    action: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class RightsIssueTermsOverride(Base):
    """Términos de una emisión de pago (OSA) corregidos a mano: precio de ejercicio y su moneda, y
    opcionalmente el ratio. Se identifica por (ticker normalizado, fec_lim, descripción normalizada).
    La calculadora de evolución de inversión usa estos valores antes que los del texto."""

    __tablename__ = "rights_issue_terms_override"
    __table_args__ = (UniqueConstraint("nemo", "fec_lim", "descrip_norm", name="uq_rights_terms"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nemo: Mapped[str] = mapped_column(String(64))
    fec_lim: Mapped[date] = mapped_column(Date)
    descrip_norm: Mapped[str] = mapped_column(Text)
    strike_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    strike_currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    ratio_new: Mapped[float | None] = mapped_column(Float, nullable=True)
    ratio_old: Mapped[float | None] = mapped_column(Float, nullable=True)
    valor_derecho: Mapped[float | None] = mapped_column(Float, nullable=True)  # CLP por acción antigua, a mano
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class NemoAlias(Base):
    """Cambio de nombre de un mismo papel, registrado a mano. La bolsa lista dividendos y acciones
    corporativas bajo el nombre nuevo; SAFP publica los precios con el nombre de cada época. El alias dice que
    `old_nemo` y `new_nemo` son el mismo papel y que el cambio ocurrió después de `last_date` (último día con
    precio del nombre antiguo). No modifica ningún dato original. Una fila anulada no se borra: queda con
    `revoked_at`."""

    __tablename__ = "nemo_alias"
    __table_args__ = (UniqueConstraint("old_nemo", "new_nemo", name="uq_nemo_alias"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    old_nemo: Mapped[str] = mapped_column(String(64))
    new_nemo: Mapped[str] = mapped_column(String(64))
    last_date: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SafpMonthlyReturn(Base):
    """Retorno total mensual de cada acción SAFP (Price + CA con dividendos reinvertidos). Tabla derivada:
    se reconstruye completa con `app.store.monthly_returns.rebuild`; no es dato original."""

    __tablename__ = "safp_monthly_return"

    fuente: Mapped[str] = mapped_column(String(16), primary_key=True, default="afp", server_default="afp")
    nemo: Mapped[str] = mapped_column(String(64), primary_key=True)
    mes: Mapped[date] = mapped_column(Date, primary_key=True)  # primer día del mes
    retorno_total: Mapped[float] = mapped_column(Float)  # precio_fin / precio_ini − 1
    fecha_ini: Mapped[date] = mapped_column(Date)  # último cierre del mes anterior con datos
    fecha_fin: Mapped[date] = mapped_column(Date)  # último cierre del mes
    precio_ini: Mapped[float] = mapped_column(Float)  # precio_ajustado_div
    precio_fin: Mapped[float] = mapped_column(Float)
    n_dias: Mapped[int] = mapped_column(Integer)  # días con precio en el mes
    n_cambios: Mapped[int] = mapped_column(Integer)  # días en que el precio publicado cambió (0 = congelado)
    origen: Mapped[str | None] = mapped_column(String(64), nullable=True)  # nemo SAFP del cierre (≠ nemo si empalmado)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PriceOverride(Base):
    """Corrección manual de un precio SAFP mal publicado. No modifica el parquet: se aplica al leer los
    precios (app.store.safp_prices). `action`: 'replace' (usa `precio`) o 'exclude' (quita el día). Una fila
    anulada no se borra: queda con `revoked_at`; volver a corregir el mismo día la reactiva."""

    __tablename__ = "price_override"
    __table_args__ = (UniqueConstraint("tipo", "nemo", "fecha", name="uq_price_override"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tipo: Mapped[str] = mapped_column(String(10), default="ACC")
    nemo: Mapped[str] = mapped_column(String(64))  # normalizado
    fecha: Mapped[date] = mapped_column(Date)
    action: Mapped[str] = mapped_column(String(10))  # replace | exclude
    precio: Mapped[float | None] = mapped_column(Float, nullable=True)
    precio_original: Mapped[float | None] = mapped_column(Float, nullable=True)  # lo publicado por SAFP al corregir
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ── EODHD (esquema `eodhd`): copia de las listas de EODHD, bajadas solo cuando el usuario aprieta un botón ──
# Nada se borra: si un registro deja de venir en una descarga se marca `removed_at`; si vuelve, se limpia.
# `first_seen_at` = primera descarga en que apareció; `last_seen_at` = última descarga (botón) en que vino.


class EodhdExchange(Base):
    """Bolsa listada por EODHD (`/api/exchanges-list/`)."""

    __tablename__ = "exchange"
    __table_args__ = {"schema": "eodhd"}

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str | None] = mapped_column(Text, nullable=True)
    operating_mic: Mapped[str | None] = mapped_column(Text, nullable=True)
    country: Mapped[str | None] = mapped_column(String(128), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    country_iso2: Mapped[str | None] = mapped_column(String(8), nullable=True)
    country_iso3: Mapped[str | None] = mapped_column(String(8), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EodhdSymbol(Base):
    """Ticker de una bolsa EODHD (`/api/exchange-symbol-list/{exchange_code}`). `exchange_code` es la bolsa
    consultada; `exchange` es el campo que devuelve EODHD (en US puede ser NYSE, NASDAQ, …)."""

    __tablename__ = "symbol"
    __table_args__ = (UniqueConstraint("exchange_code", "code", name="uq_eodhd_symbol"), {"schema": "eodhd"})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exchange_code: Mapped[str] = mapped_column(String(32), index=True)
    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(Text, nullable=True)
    country: Mapped[str | None] = mapped_column(String(128), nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(64), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    isin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # True = vino en la lista de deslistados (delisted=1); None = bajado antes de existir el flag
    delisted: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EodhdFetchLog(Base):
    """Una fila por cada descarga (botón apretado), con lo que cambió."""

    __tablename__ = "fetch_log"
    __table_args__ = {"schema": "eodhd"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(16))  # exchanges | symbols
    exchange_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    n_total: Mapped[int] = mapped_column(Integer)
    n_new: Mapped[int] = mapped_column(Integer)
    n_updated: Mapped[int] = mapped_column(Integer)
    n_removed: Mapped[int] = mapped_column(Integer)
    n_reappeared: Mapped[int] = mapped_column(Integer)
    n_delisted: Mapped[int | None] = mapped_column(Integer, nullable=True)  # de n_total, cuántos deslistados


class EodhdEodPrice(Base):
    """Precio diario EODHD (`/api/eod/{code}.{exchange_code}`, historia completa). Una descarga nueva
    actualiza las filas que vuelven a venir (EODHD recalcula `adjusted_close` con cada dividendo/split);
    nunca se borran filas."""

    __tablename__ = "eod_price"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    open: Mapped[float | None] = mapped_column(Float, nullable=True)
    high: Mapped[float | None] = mapped_column(Float, nullable=True)
    low: Mapped[float | None] = mapped_column(Float, nullable=True)
    close: Mapped[float | None] = mapped_column(Float, nullable=True)
    adjusted_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class EodhdEodDownload(Base):
    """Estado de la última descarga de precios de cada ticker."""

    __tablename__ = "eod_download"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # último intento
    ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # último éxito
    n_rows: Mapped[int] = mapped_column(Integer, default=0)  # filas recibidas en la última descarga exitosa
    first_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)  # error del último intento (None = ok)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class EodhdDividend(Base):
    """Dividendo EODHD (`/api/div/{code}.{exchange_code}`, historia completa). `seq` distingue dos dividendos
    con la misma fecha ex (0 = el primero que viene). Una descarga nueva actualiza lo que vuelve a venir; lo
    que deja de venir se marca `removed_at` (no se borra) y se limpia si reaparece. Respuesta vacía: no se
    marca nada."""

    __tablename__ = "dividend"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)  # fecha ex-dividendo
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, default=0)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)  # ajustado por splits posteriores
    unadjusted_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    declaration_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    record_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    period: Mapped[str | None] = mapped_column(String(32), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EodhdDivDownload(Base):
    """Estado de la última descarga de dividendos de cada ticker (mismas columnas que eod_download;
    n_rows = dividendos recibidos)."""

    __tablename__ = "div_download"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    n_rows: Mapped[int] = mapped_column(Integer, default=0)
    first_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class EodhdSplit(Base):
    """Split EODHD (por ahora solo del bulk `type=splits`). `split` es el texto recibido ("2.000000/1.000000"
    = 2 acciones nuevas por 1 antigua); ratio_new/ratio_old son sus dos números. Nada se borra."""

    __tablename__ = "split"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    split: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ratio_new: Mapped[float | None] = mapped_column(Float, nullable=True)
    ratio_old: Mapped[float | None] = mapped_column(Float, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EodhdBulkDownload(Base):
    """Estado de cada consulta bulk (`eod-bulk-last-day`): una fila por bolsa, tipo (eod | dividends | splits)
    y día pedido."""

    __tablename__ = "bulk_download"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    n_rows: Mapped[int] = mapped_column(Integer, default=0)
    n_new: Mapped[int] = mapped_column(Integer, default=0)  # filas que no estaban en la base
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


# ---------------------------------------------------------------------------------------------------------
# Fundamentales EODHD (rama `fundamental`, plan en fundamental_plan.md). Fuente de verdad: los archivos raw
# data/raw/eodhd_fund/{EXCH}/{CODE}.json.gz; estas tablas se rellenan desde ellos (`load`) y nunca se borran.

_TS = DateTime(timezone=True)


class EodhdFundDownload(Base):
    """Estado de la descarga de fundamentales por empresa. status: pending | done | no_data | error.
    Una empresa `done` no se vuelve a pedir salvo refresh o --force-tickers."""

    __tablename__ = "fund_download"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    http_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)  # intentos desde el último éxito
    calls: Mapped[int] = mapped_column(Integer, default=0)  # llamadas EODHD gastadas en total en esta empresa
    bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)  # JSON sin comprimir
    gz_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fetched_at: Mapped[datetime | None] = mapped_column(_TS, nullable=True)  # último intento
    ok_at: Mapped[datetime | None] = mapped_column(_TS, nullable=True)  # último archivo raw completo
    loaded_at: Mapped[datetime | None] = mapped_column(_TS, nullable=True)  # última carga a las tablas
    n_periods: Mapped[int | None] = mapped_column(Integer, nullable=True)  # períodos de estados financieros
    first_period: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_period: Mapped[date | None] = mapped_column(Date, nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(_TS, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class EodhdFundUpdateAttempt(Base):
    """Cada vez que se pidió una ficha para conseguir un trimestre nuevo (pestaña Estados nuevos). `got`: el
    resultado y el balance del trimestre `target_period` ya venían. Sirve para espaciar y limitar los reintentos."""

    __tablename__ = "fund_update_attempt"
    __table_args__ = {"schema": "eodhd"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exchange_code: Mapped[str] = mapped_column(String(32), index=True)
    code: Mapped[str] = mapped_column(String(64), index=True)
    target_period: Mapped[date] = mapped_column(Date)
    attempted_at: Mapped[datetime] = mapped_column(_TS)
    got: Mapped[bool] = mapped_column(Boolean)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class EodhdIntradayWindow(Base):
    """Ventana de velas intradía ya pedida a EODHD (una consulta = 5 llamadas, traiga datos o no). `from_date` es el
    inicio de la ventana fija (grilla de 120/600/7200 días); `req_to` hasta qué día se pidió (la última ventana
    queda abierta y se vuelve a pedir cuando hay días nuevos). status: done | empty | error. Nada se borra."""

    __tablename__ = "intraday_window"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    interval: Mapped[str] = mapped_column(String(4), primary_key=True)  # 1m | 5m | 1h
    from_date: Mapped[date] = mapped_column(Date, primary_key=True)
    to_date: Mapped[date] = mapped_column(Date)  # fin de la ventana de la grilla
    req_to: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(8), index=True)
    n_rows: Mapped[int] = mapped_column(Integer, default=0)
    calls: Mapped[int] = mapped_column(Integer, default=0)  # llamadas gastadas en esta ventana (acumulado)
    fetched_at: Mapped[datetime] = mapped_column(_TS)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class EodhdIntradayAnomaly(Base):
    """Salto sospechoso en las velas intradía guardadas (ver app/ingest/intraday_quality.py). Se registra, no se corrige:
    las velas quedan como llegaron. `status`: nuevo | reportado | descartado; `note`: lo que anota el usuario."""

    __tablename__ = "intraday_anomaly"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    interval: Mapped[str] = mapped_column(String(4), primary_key=True)
    ts: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # segundos UTC de la vela
    day: Mapped[date] = mapped_column(Date, index=True)  # día en Nueva York
    kind: Mapped[str] = mapped_column(String(16), index=True)  # fuera_de_escala | pico | salto_nivel
    session: Mapped[str] = mapped_column(String(8))  # pre | regular | post
    ret: Mapped[float] = mapped_column(Float)  # log-retorno respecto de la vela anterior
    price_prev: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)
    eod_close: Mapped[float | None] = mapped_column(Float, nullable=True)  # cierre diario de ese día (sin ajustar)
    volume: Mapped[int] = mapped_column(BigInteger, default=0)
    detected_at: Mapped[datetime] = mapped_column(_TS)
    status: Mapped[str] = mapped_column(String(12), default="nuevo", index=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class EodhdFundGeneral(Base):
    """Sección General de la ficha (lo que no está en eodhd.symbol). El resto de General va en `data`."""

    __tablename__ = "fund_general"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str | None] = mapped_column(Text, nullable=True)
    type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(64), nullable=True)  # bolsa real (NASDAQ, NYSE…)
    country_iso: Mapped[str | None] = mapped_column(String(8), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    isin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cusip: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cik: Mapped[str | None] = mapped_column(String(32), nullable=True)
    lei: Mapped[str | None] = mapped_column(String(32), nullable=True)
    primary_ticker: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sector: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    industry: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gic_sector: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gic_group: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gic_industry: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gic_sub_industry: Mapped[str | None] = mapped_column(String(128), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    web_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    employees: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ipo_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    fiscal_year_end: Mapped[str | None] = mapped_column(String(16), nullable=True)
    is_delisted: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    delisted_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    eodhd_updated_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(_TS)
    last_seen_at: Mapped[datetime] = mapped_column(_TS)


class EodhdFundStatement(Base):
    """Una fila por (empresa, estado, yearly|quarterly, fin de período). statement: balance_sheet |
    income_statement | cash_flow. Las líneas clave son columnas (NULL si no aplican a ese estado); el resto de
    los campos con dato va en `data`. Un período que deja de venir se marca removed_at; nada se borra."""

    __tablename__ = "fund_statement"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    statement: Mapped[str] = mapped_column(String(20), primary_key=True)
    period_type: Mapped[str] = mapped_column(String(10), primary_key=True)
    period_end: Mapped[date] = mapped_column(Date, primary_key=True)
    filing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)  # moneda del período
    # resultados
    total_revenue: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_of_revenue: Mapped[float | None] = mapped_column(Float, nullable=True)
    gross_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    operating_income: Mapped[float | None] = mapped_column(Float, nullable=True)
    ebit: Mapped[float | None] = mapped_column(Float, nullable=True)
    ebitda: Mapped[float | None] = mapped_column(Float, nullable=True)
    interest_expense: Mapped[float | None] = mapped_column(Float, nullable=True)
    income_before_tax: Mapped[float | None] = mapped_column(Float, nullable=True)
    income_tax_expense: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_income: Mapped[float | None] = mapped_column(Float, nullable=True)
    # balance
    total_assets: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_current_assets: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_liab: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_current_liabilities: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_equity: Mapped[float | None] = mapped_column(Float, nullable=True)
    cash_and_equivalents: Mapped[float | None] = mapped_column(Float, nullable=True)
    cash_and_short_term_investments: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_debt: Mapped[float | None] = mapped_column(Float, nullable=True)
    long_term_debt: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_debt: Mapped[float | None] = mapped_column(Float, nullable=True)
    shares_outstanding: Mapped[float | None] = mapped_column(Float, nullable=True)
    # flujo de caja
    operating_cash_flow: Mapped[float | None] = mapped_column(Float, nullable=True)
    capex: Mapped[float | None] = mapped_column(Float, nullable=True)
    free_cash_flow: Mapped[float | None] = mapped_column(Float, nullable=True)
    dividends_paid: Mapped[float | None] = mapped_column(Float, nullable=True)
    investing_cash_flow: Mapped[float | None] = mapped_column(Float, nullable=True)
    financing_cash_flow: Mapped[float | None] = mapped_column(Float, nullable=True)
    stock_repurchase: Mapped[float | None] = mapped_column(Float, nullable=True)
    data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    source: Mapped[str] = mapped_column(String(8), default="full")
    first_seen_at: Mapped[datetime] = mapped_column(_TS)
    last_seen_at: Mapped[datetime] = mapped_column(_TS)
    removed_at: Mapped[datetime | None] = mapped_column(_TS, nullable=True)
    loaded_at: Mapped[datetime] = mapped_column(_TS)


class EodhdFundShares(Base):
    """Historia de acciones en circulación (sección outstandingShares). period_type: annual | quarterly."""

    __tablename__ = "fund_shares"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    period_type: Mapped[str] = mapped_column(String(10), primary_key=True)
    period_end: Mapped[date] = mapped_column(Date, primary_key=True)
    label: Mapped[str | None] = mapped_column(String(16), nullable=True)  # "2026-Q3", "2026"
    shares: Mapped[float | None] = mapped_column(Float, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(_TS)
    last_seen_at: Mapped[datetime] = mapped_column(_TS)
    removed_at: Mapped[datetime | None] = mapped_column(_TS, nullable=True)


class EodhdFundEarnings(Base):
    """Earnings por período. kind: history (trimestral, con fecha de reporte y estimado) | annual."""

    __tablename__ = "fund_earnings"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), primary_key=True)
    period_end: Mapped[date] = mapped_column(Date, primary_key=True)
    report_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    before_after_market: Mapped[str | None] = mapped_column(String(16), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    eps_actual: Mapped[float | None] = mapped_column(Float, nullable=True)
    eps_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    eps_difference: Mapped[float | None] = mapped_column(Float, nullable=True)
    surprise_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(_TS)
    last_seen_at: Mapped[datetime] = mapped_column(_TS)
    removed_at: Mapped[datetime | None] = mapped_column(_TS, nullable=True)


class EodhdFundSnapshot(Base):
    """Lo vigente de la ficha al descargarla (se sobrescribe en cada descarga)."""

    __tablename__ = "fund_snapshot"
    __table_args__ = {"schema": "eodhd"}

    exchange_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    highlights: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    valuation: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    shares_stats: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    technicals: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    splits_dividends: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    earnings_trend: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(_TS)  # = fund_download.ok_at del archivo cargado
    loaded_at: Mapped[datetime] = mapped_column(_TS)


class OptionSnapshot(Base):
    """Foto de la cadena de opciones de un símbolo en un día (ver app/ingest/options_yahoo.py). No se pisa ni se borra.
    source: yahoo (cadena completa) | yahoo_hist (reconstruida: solo contratos transados y aún listados)."""

    __tablename__ = "option_snapshot"
    __table_args__ = (UniqueConstraint("trade_date", "symbol", "source", name="uq_option_snapshot"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date)
    symbol: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(16))
    underlying_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    n_contracts: Mapped[int] = mapped_column(Integer)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OptionQuote(Base):
    __tablename__ = "option_quote"

    snapshot_id: Mapped[int] = mapped_column(ForeignKey("option_snapshot.id"), primary_key=True)
    contract: Mapped[str] = mapped_column(String(32), primary_key=True)
    expiration: Mapped[date] = mapped_column(Date)
    type: Mapped[str] = mapped_column(String(1))  # C | P
    strike: Mapped[float] = mapped_column(Float)
    open: Mapped[float | None] = mapped_column(Float, nullable=True)
    high: Mapped[float | None] = mapped_column(Float, nullable=True)
    low: Mapped[float | None] = mapped_column(Float, nullable=True)
    last: Mapped[float | None] = mapped_column(Float, nullable=True)
    bid: Mapped[float | None] = mapped_column(Float, nullable=True)
    ask: Mapped[float | None] = mapped_column(Float, nullable=True)
    iv: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    open_interest: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_trade_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OptionProbe(Base):
    """Sondeo intradía (cada 15 min) de Yahoo: totales por símbolo y vencimiento y huella del OI; ver
    app/ingest/options_probe.py. No son cadenas completas."""

    __tablename__ = "option_probe"

    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    expiration: Mapped[date] = mapped_column(Date, primary_key=True)
    underlying_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    n_contracts: Mapped[int] = mapped_column(Integer)
    oi_calls: Mapped[int] = mapped_column(BigInteger)
    oi_puts: Mapped[int] = mapped_column(BigInteger)
    vol_calls: Mapped[int] = mapped_column(BigInteger)
    vol_puts: Mapped[int] = mapped_column(BigInteger)
    oi_hash: Mapped[str] = mapped_column(String(16))


class OptionIntradaySnapshot(Base):
    """Cadena completa de un símbolo en una pasada intradía (cada 15 min en horario de mercado). Se conservan 30
    días y se borra lo anterior (app/ingest/options_probe.py: purge_intraday). Las fotos diarias permanentes son
    option_snapshot."""

    __tablename__ = "option_intraday_snapshot"
    __table_args__ = (UniqueConstraint("symbol", "captured_at", name="uq_option_intraday_snapshot"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    symbol: Mapped[str] = mapped_column(String(16))
    underlying_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    n_contracts: Mapped[int] = mapped_column(Integer)


class OptionIntradayQuote(Base):
    __tablename__ = "option_intraday_quote"

    snapshot_id: Mapped[int] = mapped_column(ForeignKey("option_intraday_snapshot.id", ondelete="CASCADE"), primary_key=True)
    expiration: Mapped[date] = mapped_column(Date, primary_key=True)
    type: Mapped[str] = mapped_column(String(1), primary_key=True)  # C | P
    strike: Mapped[float] = mapped_column(Float, primary_key=True)
    bid: Mapped[float | None] = mapped_column(Float, nullable=True)
    ask: Mapped[float | None] = mapped_column(Float, nullable=True)
    last: Mapped[float | None] = mapped_column(Float, nullable=True)
    iv: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    open_interest: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_trade_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AutomationTask(Base):
    """Configuración de una descarga automática (ver app/jobs/automation.py). `days`: «*» o días en inglés separados
    por coma (mon,tue,...). La hora es de Chile (America/Santiago)."""

    __tablename__ = "automation_task"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    hour: Mapped[int] = mapped_column(Integer)
    minute: Mapped[int] = mapped_column(Integer)
    days: Mapped[str] = mapped_column(String(32))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


# ---- Módulo Macro (esquema macro; ver app/ingest/macro.py y docs en USER_README.md) ---------------------------------
class MacroSource(Base):
    __tablename__ = "source"
    __table_args__ = {"schema": "macro"}

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    url: Mapped[str | None] = mapped_column(String(256), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class MacroRelease(Base):
    """Publicación de FRED (p. ej. «Employment Situation»), con su calendario en macro.release_date."""

    __tablename__ = "release"
    __table_args__ = {"schema": "macro"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # release_id de FRED
    name: Mapped[str] = mapped_column(String(256))
    link: Mapped[str | None] = mapped_column(String(512), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MacroReleaseDate(Base):
    __tablename__ = "release_date"
    __table_args__ = {"schema": "macro"}

    release_id: Mapped[int] = mapped_column(ForeignKey("macro.release.id"), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MacroCalendarEvent(Base):
    """Eventos del calendario que no vienen de FRED (reuniones del FOMC, de la página oficial de la Fed)."""

    __tablename__ = "calendar_event"
    __table_args__ = {"schema": "macro"}

    date: Mapped[date] = mapped_column(Date, primary_key=True)  # día de la decisión
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str | None] = mapped_column(String(256), nullable=True)  # p. ej. «con proyecciones»
    source_url: Mapped[str | None] = mapped_column(String(256), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MacroEconomicEvent(Base):
    """Evento del calendario económico de EODHD (EE. UU.), tal como llegó: dato, consenso (estimate) y anterior. Lo que desaparece se marca con removed_at."""

    __tablename__ = "economic_event"
    __table_args__ = {"schema": "macro"}

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # id de EODHD
    type: Mapped[str] = mapped_column(String(160))
    comparison: Mapped[str | None] = mapped_column(String(16), nullable=True)
    period: Mapped[str | None] = mapped_column(String(32), nullable=True)
    country: Mapped[str] = mapped_column(String(8))
    event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # UTC
    actual: Mapped[float | None] = mapped_column(Float, nullable=True)
    previous: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    previous_revised_from: Mapped[float | None] = mapped_column(Float, nullable=True)
    importance: Mapped[str | None] = mapped_column(String(12), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    scale: Mapped[str | None] = mapped_column(String(8), nullable=True)
    status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    category: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MacroEconomicEventVersion(Base):
    """Cada vez que cambia el dato, el consenso, el anterior o la fecha de un evento se agrega una fila (nada se pisa)."""

    __tablename__ = "economic_event_version"
    __table_args__ = {"schema": "macro"}

    event_id: Mapped[str] = mapped_column(ForeignKey("macro.economic_event.id"), primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actual: Mapped[float | None] = mapped_column(Float, nullable=True)
    previous: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimate: Mapped[float | None] = mapped_column(Float, nullable=True)


class MacroIndexMember(Base):
    """Miembros históricos de un índice (EODHD: HistoricalTickerComponents de GSPC.INDX), tal como llegan. Sin fecha de entrada = antes del registro."""

    __tablename__ = "index_member"
    __table_args__ = {"schema": "macro"}

    index_code: Mapped[str] = mapped_column(String(16), primary_key=True)
    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    period: Mapped[int] = mapped_column(Integer, primary_key=True)  # una empresa puede salir y volver a entrar
    name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active_now: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_delisted: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sector: Mapped[str | None] = mapped_column(String(64), nullable=True)
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    raw: Mapped[dict] = mapped_column(JSON)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MacroAnalysisResult(Base):
    """Resultados del análisis que no son series (p. ej. validación del puntaje de recesión contra NBER)."""

    __tablename__ = "analysis_result"
    __table_args__ = {"schema": "macro"}

    code: Mapped[str] = mapped_column(String(48), primary_key=True)
    version: Mapped[int] = mapped_column(Integer)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(JSON)


class MacroIndicator(Base):
    """Metadatos de un indicador. Las fuentes eodhd no se copian: sus valores se leen de eodhd.eod_price."""

    __tablename__ = "indicator"
    __table_args__ = {"schema": "macro"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(48), unique=True)
    name: Mapped[str] = mapped_column(String(256))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(24))
    country: Mapped[str] = mapped_column(String(8), default="US")
    source: Mapped[str] = mapped_column(ForeignKey("macro.source.code"))
    source_series_id: Mapped[str] = mapped_column(String(64))
    unit: Mapped[str | None] = mapped_column(String(256), nullable=True)
    unit_short: Mapped[str | None] = mapped_column(String(64), nullable=True)
    frequency: Mapped[str | None] = mapped_column(String(64), nullable=True)
    frequency_short: Mapped[str | None] = mapped_column(String(8), nullable=True)
    seasonal_adjustment: Mapped[str | None] = mapped_column(String(64), nullable=True)
    vintage_mode: Mapped[str] = mapped_column(String(8))  # full | current | none
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    release_id: Mapped[int | None] = mapped_column(ForeignKey("macro.release.id"), nullable=True)
    observation_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    observation_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_last_updated: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MacroObservation(Base):
    """Un valor con el período en que estuvo vigente (modelo ALFRED). Una revisión agrega una fila; la anterior solo
    cierra su realtime_end. El valor vigente tiene realtime_end = 9999-12-31; el primer realtime_start de una fecha
    es su publicación."""

    __tablename__ = "observation"
    __table_args__ = {"schema": "macro"}

    indicator_id: Mapped[int] = mapped_column(ForeignKey("macro.indicator.id"), primary_key=True)
    observation_date: Mapped[date] = mapped_column(Date, primary_key=True)
    realtime_start: Mapped[date] = mapped_column(Date, primary_key=True)
    realtime_end: Mapped[date] = mapped_column(Date)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MacroCalculation(Base):
    """Indicadores calculados (fase 3), separados de las observaciones crudas y versionados."""

    __tablename__ = "calculation"
    __table_args__ = {"schema": "macro"}

    indicator_id: Mapped[int] = mapped_column(ForeignKey("macro.indicator.id"), primary_key=True)
    calculation_code: Mapped[str] = mapped_column(String(48), primary_key=True)
    calculation_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    observation_date: Mapped[date] = mapped_column(Date, primary_key=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MacroUpdateLog(Base):
    __tablename__ = "update_log"
    __table_args__ = {"schema": "macro"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    indicator_code: Mapped[str] = mapped_column(String(48))
    source: Mapped[str] = mapped_column(String(16))
    mode: Mapped[str] = mapped_column(String(16))  # initial | incremental | metadata
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    obs_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    obs_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    rows_received: Mapped[int] = mapped_column(Integer, default=0)
    rows_new: Mapped[int] = mapped_column(Integer, default=0)
    rows_revised: Mapped[int] = mapped_column(Integer, default=0)
    rows_closed: Mapped[int] = mapped_column(Integer, default=0)
    rows_conflict: Mapped[int] = mapped_column(Integer, default=0)
    rows_failed: Mapped[int] = mapped_column(Integer, default=0)
    api_calls: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16))  # ok | skipped | error
    message: Mapped[str | None] = mapped_column(Text, nullable=True)

