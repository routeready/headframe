"""Manual upload — a first-class path, not a fallback of shame (§9.4).

Console upload (company, doc_type, file) → same documents row
(ingest_source=manual) → same extraction pipeline.
"""
from pathlib import Path

from sqlalchemy.orm import Session

from app.ingestion.documents import store_document
from app.models import Company, Document

MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # §15: file ≤ 50MB
ALLOWED_EXTENSIONS = {".pdf", ".html", ".txt"}


class UploadError(ValueError):
    pass


def handle_upload(
    session: Session,
    company: Company,
    *,
    filename: str,
    content: bytes,
    doc_type: str,
    restricted: bool = False,
    docs_root=None,
) -> Document:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadError(f"unsupported file type {ext!r} — allowed: pdf, html, txt")
    if len(content) > MAX_UPLOAD_BYTES:
        raise UploadError("file exceeds 50MB limit")
    if not content:
        raise UploadError("empty file")

    doc = store_document(
        session,
        company,
        doc_type=doc_type,
        content=content,
        title=filename,
        ingest_source="manual",
        restricted=restricted,
        file_ext=ext,
        docs_root=docs_root,
    )
    if doc is None:
        raise UploadError("identical document already ingested (sha256 match)")
    return doc
