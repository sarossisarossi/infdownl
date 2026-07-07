import time
from datetime import date

import fitz

from app.db import SessionLocal
from app.jobs.runner import submit_job
from app.models import Document  # noqa: F401 -- ensures table metadata is registered
from app.models import Job, JobStatus, JobType, Price

# Far-future date: never collides with a real (business_date, stock_id) row
# from the historical archive backfilled into this same dev database, even
# though this test reuses real tickers like AESGENER.
FUTURE_DATE = date(2099, 1, 1)


def _wait_for(job_id, timeout=30):
    # Generous timeout: process_pending processes *every* pending document,
    # not just this test's, so it's only fast once the real backlog (from a
    # bulk backfill, say) has actually drained. Normal steady-state operation
    # keeps the backlog near zero.
    deadline = time.time() + timeout
    db = SessionLocal()
    try:
        while time.time() < deadline:
            db.expire_all()
            job = db.get(Job, job_id)
            if job.status in (JobStatus.succeeded, JobStatus.failed):
                return job
            time.sleep(0.1)
        raise TimeoutError(f"job {job_id} did not finish in {timeout}s")
    finally:
        db.close()


def test_process_pending_job_runs_end_to_end(tmp_path):
    """Registers a bulletin PDF as a `downloaded` document and confirms a
    process_pending job extracts+loads it through to `prices`.

    The PDF is re-saved to a fresh temp file (different sha256 from the same
    file already registered by the real historical archive) and tagged with
    a synthetic far-future business_date, so this test's document and price
    rows are entirely separate from -- and safe to delete without touching --
    real archived data.
    """
    from app.ingest.bolsa import register_document
    from app.models import DocumentSource, DocumentStatus

    src_path = "/mnt/data/projects/datappl/data/filesbb/ibd010218.pdf"
    copy_path = tmp_path / "test_copy.pdf"
    src_doc = fitz.open(src_path)
    src_doc.save(str(copy_path))
    src_doc.close()

    db = SessionLocal()
    try:
        doc = register_document(
            db, source=DocumentSource.manual_upload, source_url=None, file_path=copy_path, business_date=FUTURE_DATE
        )
        doc.status = DocumentStatus.downloaded
        db.commit()
        doc_id = doc.id
    finally:
        db.close()

    job_id = submit_job(JobType.process_pending)
    job = _wait_for(job_id)
    assert job.status == JobStatus.succeeded

    db = SessionLocal()
    try:
        doc = db.get(Document, doc_id)
        assert doc.status == DocumentStatus.loaded

        price_count = db.query(Price).filter(Price.business_date == FUTURE_DATE).count()
        assert price_count > 90
    finally:
        # Only this test's rows: FUTURE_DATE never appears in the real
        # archive, and stock rows (real tickers, legitimately shared with
        # archived data) are intentionally left alone.
        db.query(Price).filter(Price.business_date == FUTURE_DATE).delete(synchronize_session=False)
        db.query(Document).filter(Document.id == doc_id).delete(synchronize_session=False)
        db.commit()
        db.close()
