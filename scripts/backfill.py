"""One-time historical backfill: register every bulletin PDF already on disk
(datappl's pre-existing archive) as a `documents` row, then extract+load all
of them. Safe to re-run -- both registration and loading are idempotent.

Usage: python scripts/backfill.py
"""

import time

from app.db import SessionLocal
from app.ingest.bolsa import backfill_existing_bulletins
from app.jobs.pipelines import process_document
from app.models import Document, DocumentStatus


def main() -> None:
    db = SessionLocal()
    try:
        registered = backfill_existing_bulletins(db)
        print(f"registered {len(registered)} document(s) from filesbb", flush=True)

        pending = db.query(Document).filter(Document.status == DocumentStatus.downloaded).all()
        total = len(pending)
        print(f"processing {total} pending document(s)...", flush=True)

        loaded = errored = 0
        start = time.time()
        for i, doc in enumerate(pending, start=1):
            process_document(db, doc)
            if doc.status == DocumentStatus.loaded:
                loaded += 1
            else:
                errored += 1
            if i % 50 == 0 or i == total:
                elapsed = time.time() - start
                print(f"[{i}/{total}] loaded={loaded} errored={errored} elapsed={elapsed:.0f}s", flush=True)

        print(f"done: {loaded} loaded, {errored} flagged for manual review", flush=True)
    finally:
        db.close()


if __name__ == "__main__":
    main()
