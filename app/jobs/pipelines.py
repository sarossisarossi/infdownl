"""Job-runner target functions: download, extract+load, and the daily
combination of both. Each opens its own DB session and reports through the
JobContext passed by app.jobs.runner.

process_document is also called directly (synchronously, no job) by the
POST /api/documents/{id}/reprocess endpoint -- a single-PDF extract+load
takes well under a second, so it doesn't need the async job machinery.
"""

from collections.abc import Callable
from datetime import date, datetime

from app.config import get_settings
from app.db import SessionLocal
from app.extract.bulletin import BulletinFormatError, extract_bulletin_table
from app.extract.dividendos import extract_dividendos
from app.ingest.bolsa import backfill_existing_bulletins, download_bulletin_range
from app.jobs.registry import register
from app.jobs.runner import JobContext
from app.models import Document, DocumentStatus, JobType
from app.store.bulletin_loader import load_bulletin_dataframe
from app.store.dividendos_loader import load_corporate_actions_dataframe, load_dividends_dataframe


@register(JobType.backfill_filesbb)
def backfill_filesbb(ctx: JobContext) -> None:
    db = SessionLocal()
    try:
        docs = backfill_existing_bulletins(db)
        ctx.log(f"registered {len(docs)} document(s) from the existing filesbb archive")
    finally:
        db.close()


@register(JobType.download_range)
def download_range(ctx: JobContext, start_date: str, end_date: str) -> None:
    start = datetime.strptime(start_date, "%Y-%m-%d").date()
    end = datetime.strptime(end_date, "%Y-%m-%d").date()

    db = SessionLocal()
    try:
        docs = download_bulletin_range(db, start, end)
        ctx.log(f"downloaded/registered {len(docs)} document(s) for {start}..{end}")
    finally:
        db.close()


def process_document(db, doc: Document, log: Callable[[str], None] = lambda msg: None) -> None:
    try:
        df = extract_bulletin_table(doc.file_path, business_date=doc.business_date)
        doc.status = DocumentStatus.extracted
        db.commit()
    except BulletinFormatError as e:
        doc.status = DocumentStatus.error
        doc.error_detail = str(e)
        db.commit()
        log(f"extract failed for {doc.file_path}: {e}")
        return
    except Exception as e:
        # Anything else is an extraction bug we didn't anticipate -- still
        # flag the document rather than let it crash a whole batch job or
        # backfill run partway through and lose progress on everything after it.
        db.rollback()
        doc.status = DocumentStatus.error
        doc.error_detail = f"unexpected extract error: {e}"
        db.commit()
        log(f"unexpected extract error for {doc.file_path}: {e}")
        return

    try:
        result = load_bulletin_dataframe(db, df)
        doc.status = DocumentStatus.loaded
        doc.error_detail = None
        db.commit()
        log(f"loaded {doc.file_path}: {result['rows_upserted']} rows, {result['stocks_created']} new stocks")
    except Exception as e:
        db.rollback()
        doc.status = DocumentStatus.error
        doc.error_detail = f"load failed: {e}"
        db.commit()
        log(f"load failed for {doc.file_path}: {e}")


def _process_pending_documents(db, ctx: JobContext) -> None:
    pending = db.query(Document).filter(Document.status == DocumentStatus.downloaded).all()
    ctx.set_progress(0, len(pending))
    for i, doc in enumerate(pending, start=1):
        process_document(db, doc, log=ctx.log)
        ctx.set_progress(i, len(pending))


@register(JobType.process_pending)
def process_pending(ctx: JobContext) -> None:
    db = SessionLocal()
    try:
        _process_pending_documents(db, ctx)
    finally:
        db.close()


@register(JobType.daily_pipeline)
def daily_pipeline(ctx: JobContext) -> None:
    today = date.today()
    db = SessionLocal()
    try:
        docs = download_bulletin_range(db, today, today)
        ctx.log(f"daily download for {today}: {len(docs)} document(s)")
        _process_pending_documents(db, ctx)
    finally:
        db.close()


@register(JobType.load_dividendos)
def load_dividendos(ctx: JobContext) -> None:
    db = SessionLocal()
    try:
        data_dir = get_settings().data_dir / "dividendosbolsa"
        dividends_df, corp_actions_df = extract_dividendos(data_dir)
        div_result = load_dividends_dataframe(db, dividends_df)
        corp_result = load_corporate_actions_dataframe(db, corp_actions_df)
        ctx.log(
            f"dividends: {div_result['rows_upserted']} rows ({div_result['manual_review']} manual), "
            f"corporate actions: {corp_result['rows_upserted']} rows "
            f"({corp_result['manual_review']} manual_review), "
            f"{div_result['stocks_created'] + corp_result['stocks_created']} new stock(s) auto-created"
        )
    finally:
        db.close()
