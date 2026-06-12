import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JsonB, TimestampedBase

# §13.1 — complete tripwire type enum
TW_TYPES = (
    "guidance_breach",      # TW-1
    "financing_announced",  # TW-2
    "assay_release",        # TW-3
    "resource_update",      # TW-4
    "price_move",           # TW-5
    "volume_spike",         # TW-6
    "runway_low",           # TW-7
    "warrant_cliff",        # TW-8
    "custom_keyword",       # TW-9
)
TW_STATUSES = ("armed", "fired", "disabled")
ALERT_SEVERITIES = ("info", "material")


class Tripwire(TimestampedBase):
    __tablename__ = "tripwires"

    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    tw_type: Mapped[str] = mapped_column(Text, nullable=False)
    params: Mapped[dict] = mapped_column(JsonB, default=dict, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, default="armed", nullable=False)
    fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    evidence: Mapped[dict | None] = mapped_column(JsonB)
    created_by: Mapped[str] = mapped_column(Text, default="system", nullable=False)


class Alert(TimestampedBase):
    __tablename__ = "alerts"

    tripwire_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tripwires.id"), nullable=False
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    headline: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)  # info | material
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
