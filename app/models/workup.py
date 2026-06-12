import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JsonB, TimestampedBase, utcnow

WORKUP_STATUSES = ("draft", "published", "failed_provenance")
RISK_SHAPES = ("compounder", "torque", "lottery", "unclassified")


class Workup(TimestampedBase):
    __tablename__ = "workups"

    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)  # monotonic per company
    status: Mapped[str] = mapped_column(Text, nullable=False)
    sections: Mapped[dict | None] = mapped_column(JsonB)  # keyed 1-10: {title, prose, data}
    fact_sheet: Mapped[dict | None] = mapped_column(JsonB)  # exact synthesis input
    composite_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    risk_shape: Mapped[str] = mapped_column(Text, default="unclassified", nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    model_used: Mapped[str | None] = mapped_column(Text)
