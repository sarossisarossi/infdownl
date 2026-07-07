import shutil
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.schemas import DocumentOut
from app.config import get_settings
from app.db import get_db
from app.ingest.bolsa import register_document
from app.jobs.pipelines import process_document
from app.models import Document, DocumentSource, DocumentStatus

router = APIRouter()


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(
    source: DocumentSource | None = None,
    status: DocumentStatus | None = None,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    query = db.query(Document)
    if source is not None:
        query = query.filter(Document.source == source)
    if status is not None:
        query = query.filter(Document.status == status)
    return query.order_by(Document.business_date.desc().nullslast()).offset(offset).limit(limit).all()


@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: UUID, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="document not found")
    return doc


@router.post("/documents/upload", response_model=DocumentOut)
def upload_document(file: UploadFile, business_date: date | None = Form(None), db: Session = Depends(get_db)):
    settings = get_settings()
    upload_dir = settings.data_dir / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    dest = upload_dir / file.filename
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    return register_document(
        db, source=DocumentSource.manual_upload, source_url=None, file_path=dest, business_date=business_date
    )


@router.post("/documents/{document_id}/reprocess", response_model=DocumentOut)
def reprocess_document(document_id: UUID, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="document not found")

    process_document(db, doc)
    db.refresh(doc)
    return doc
