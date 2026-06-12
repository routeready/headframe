"""Document storage: raw bytes on disk under data/docs/, rows in `documents`,
deduped by sha256 (§7.5, §9.3, §9.4)."""
import hashlib
import logging
import re
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Company, Document

logger = logging.getLogger(__name__)

EXTENSIONS = {"pdf": ".pdf", "html": ".html", "txt": ".txt"}


def normalize_text(text: str) -> str:
    """Whitespace-collapsed text for content-hash dedupe (§9.3)."""
    return re.sub(r"\s+", " ", text).strip()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def store_document(
    session: Session,
    company: Company,
    *,
    doc_type: str,
    content: bytes,
    title: str,
    ingest_source: str,
    source_url: str | None = None,
    restricted: bool = False,
    published_at: datetime | None = None,
    file_ext: str = ".txt",
    docs_root: str | Path | None = None,
) -> Document | None:
    """Persist a document; returns None when an identical document already exists."""
    digest = sha256_hex(content)
    existing = session.scalars(select(Document).where(Document.sha256 == digest)).first()
    if existing is not None:
        return None

    root = Path(docs_root or Path(get_settings().DATA_DIR) / "docs")
    target_dir = root / company.ticker
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{digest[:16]}{file_ext}"
    path.write_bytes(content)

    doc = Document(
        company_id=company.id,
        doc_type=doc_type,
        title=title,
        source_url=source_url,
        local_path=str(path),
        sha256=digest,
        published_at=published_at,
        ingest_source=ingest_source,
        restricted=restricted,
        extraction_status="pending",
    )
    session.add(doc)
    session.flush()
    return doc
