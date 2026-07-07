from datetime import date
from pathlib import Path

from app.db import SessionLocal
from app.ingest.bolsa import (
    backfill_existing_bulletins,
    business_date_from_filename,
    business_dates,
    filename_for_date,
    load_holidays,
    register_document,
    sha256_file,
    url_for_date,
)
from app.models import Document, DocumentSource

HOLIDAYS_CSV = Path("/mnt/data/projects/datappl/data/auxfiles/cl_holidays.csv")


def test_filename_and_url_roundtrip():
    d = date(2018, 2, 1)
    assert filename_for_date(d) == "ibd010218.pdf"
    assert url_for_date(d).endswith("ibd010218.pdf")
    assert business_date_from_filename("ibd010218.pdf") == d


def test_load_holidays_parses_known_holiday():
    holidays = load_holidays(HOLIDAYS_CSV)
    assert date(1991, 1, 1) in holidays


def test_business_dates_excludes_weekends_and_holidays():
    holidays = {date(2024, 1, 1)}  # Monday, New Year's Day
    dates = business_dates(date(2023, 12, 29), date(2024, 1, 2), holidays)
    assert date(2023, 12, 30) not in dates  # Saturday
    assert date(2023, 12, 31) not in dates  # Sunday
    assert date(2024, 1, 1) not in dates  # holiday
    assert date(2024, 1, 2) in dates


def test_register_document_dedupes_by_sha256(tmp_path):
    sample = tmp_path / "sample.pdf"
    sample.write_bytes(b"%PDF-1.4 test content")

    db = SessionLocal()
    try:
        doc1 = register_document(
            db, source=DocumentSource.manual_upload, source_url=None, file_path=sample, business_date=date(2024, 1, 2)
        )
        doc2 = register_document(
            db, source=DocumentSource.manual_upload, source_url=None, file_path=sample, business_date=date(2024, 1, 2)
        )
        assert doc1.id == doc2.id
        assert doc1.sha256 == sha256_file(sample)
    finally:
        db.query(Document).filter(Document.id == doc1.id).delete()
        db.commit()
        db.close()


def test_backfill_existing_bulletins_registers_files_on_disk(tmp_path):
    (tmp_path / "ibd010218.pdf").write_bytes(b"%PDF-1.4 fake bulletin one")
    (tmp_path / "ibd020218.pdf").write_bytes(b"%PDF-1.4 fake bulletin two")
    (tmp_path / "notes.txt").write_text("not a bulletin, must be ignored")

    db = SessionLocal()
    try:
        registered = backfill_existing_bulletins(db, directory=tmp_path)
        assert len(registered) == 2
        assert {d.business_date for d in registered} == {date(2018, 2, 1), date(2018, 2, 2)}
        assert all(d.source == DocumentSource.bolsa_bulletin for d in registered)

        # idempotent: re-running against the same directory registers nothing new
        registered_again = backfill_existing_bulletins(db, directory=tmp_path)
        assert {d.id for d in registered_again} == {d.id for d in registered}
    finally:
        db.query(Document).filter(Document.id.in_([d.id for d in registered])).delete(synchronize_session=False)
        db.commit()
        db.close()
