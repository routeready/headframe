import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JsonB, TimestampedBase, utcnow

DOC_TYPES = ("ni43101", "mdna", "financials", "news_release", "presentation", "other")
INGEST_SOURCES = ("sedar", "rss", "manual")
EXTRACTION_STATUSES = ("pending", "extracted", "failed", "skipped")


class Document(TimestampedBase):
    __tablename__ = "documents"

    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    doc_type: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    local_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    ingest_source: Mapped[str] = mapped_column(Text, nullable=False)
    restricted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    extraction_status: Mapped[str] = mapped_column(Text, default="pending", nullable=False)
    # spec gap-fills (not in §7.5): attempt counter backs the "fails twice →
    # failed" rule (§10.1); classification stores the §10.2 output consumed by
    # news tripwires (§13) and the workup fact sheet (§12.2).
    extraction_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    classification: Mapped[dict | None] = mapped_column(JsonB)
