"""Bolsa de Santiago daily bulletin: URL generation, holiday-aware business-day
ranges, polite downloading, and `documents` ledger registration.

Ports dcmf.py and datappl/src/descargadorboletines.py (near-duplicates of each
other) into one module that writes to the `documents` table instead of relying
on filename diffing across folders.
"""

import hashlib
import random
import time
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import requests
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Document, DocumentSource, DocumentStatus

BULLETIN_URL_TEMPLATE = (
    "https://cibe.bolsadesantiago.com/Documentos/EstadisticasyPublicaciones/"
    "Boletines%20Burstiles/ibd{ddmmyy}.pdf"
)


def filename_for_date(d: date) -> str:
    return f"ibd{d.strftime('%d%m%y')}.pdf"


def url_for_date(d: date) -> str:
    return BULLETIN_URL_TEMPLATE.format(ddmmyy=d.strftime("%d%m%y"))


def business_date_from_filename(filename: str) -> date:
    """Parse 'ibdDDMMYY.pdf' -> date. Assumes 20YY (all bulletins are 2016+)."""
    stem = Path(filename).stem
    ddmmyy = stem[3:9]
    return datetime.strptime(ddmmyy, "%d%m%y").date()


def load_holidays(csv_path: Path) -> set[date]:
    """Load Chilean market holidays from a headerless DD-MM-YYYY CSV."""
    if not csv_path.exists():
        return set()
    df = pd.read_csv(csv_path, header=None, names=["date"])
    return set(pd.to_datetime(df["date"], format="%d-%m-%Y").dt.date)


def business_dates(start_date: date, end_date: date, holidays: set[date] | None = None) -> list[date]:
    holidays = holidays or set()
    date_range = pd.date_range(start=start_date, end=end_date, freq="B")
    return [d.date() for d in date_range if d.date() not in holidays]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_file(url: str, destination: Path, timeout: int = 10) -> bool:
    try:
        response = requests.get(url, timeout=timeout)
    except requests.RequestException:
        return False
    if response.status_code != 200:
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(response.content)
    return True


def register_document(
    db: Session,
    *,
    source: DocumentSource,
    source_url: str | None,
    file_path: Path,
    business_date: date | None,
) -> Document:
    """Get-or-create a Document row for a file already on disk, keyed by sha256."""
    digest = sha256_file(file_path)
    existing = db.query(Document).filter(Document.sha256 == digest).one_or_none()
    if existing is not None:
        return existing

    doc = Document(
        source=source,
        source_url=source_url,
        file_path=str(file_path),
        business_date=business_date,
        sha256=digest,
        status=DocumentStatus.downloaded,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def backfill_existing_bulletins(db: Session, directory: Path | None = None) -> list[Document]:
    """Register every ibd*.pdf already on disk (e.g. datappl's pre-existing
    archive) as a `documents` row, without downloading anything. Idempotent:
    files already registered (matched by sha256) are returned as-is.
    """
    settings = get_settings()
    directory = directory or settings.data_dir / "filesbb"

    registered = []
    for path in sorted(directory.glob("ibd*.pdf")):
        try:
            business_date = business_date_from_filename(path.name)
        except ValueError:
            continue
        registered.append(
            register_document(
                db,
                source=DocumentSource.bolsa_bulletin,
                source_url=url_for_date(business_date),
                file_path=path,
                business_date=business_date,
            )
        )
    return registered


def download_bulletin_range(
    db: Session,
    start_date: date,
    end_date: date,
    holidays_path: Path | None = None,
) -> list[Document]:
    """Download bulletins for business days in [start_date, end_date] not
    already registered, and register each as a `documents` row.

    Skips dates whose target file already exists in DATA_DIR/filesbb, but
    still registers it if it isn't already in the documents table.
    """
    settings = get_settings()
    holidays_path = holidays_path or settings.data_dir / "auxfiles" / "cl_holidays.csv"
    holidays = load_holidays(holidays_path)
    download_dir = settings.data_dir / "filesbb"

    registered = []
    for d in business_dates(start_date, end_date, holidays):
        dest = download_dir / filename_for_date(d)
        url = url_for_date(d)

        if not dest.exists():
            ok = download_file(url, dest)
            delay = random.uniform(settings.download_delay_min_seconds, settings.download_delay_max_seconds)
            time.sleep(delay)
            if not ok:
                continue

        registered.append(
            register_document(db, source=DocumentSource.bolsa_bulletin, source_url=url, file_path=dest, business_date=d)
        )

    return registered
