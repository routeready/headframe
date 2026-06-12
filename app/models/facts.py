import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Date, ForeignKey, Numeric, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import TimestampedBase

# §8 — the complete fact_type enum. Extended only by a human editing the design bible.
FACT_TYPES = (
    "shares_basic",
    "shares_fd",
    "cash_and_equivalents",
    "total_debt",
    "cfo_quarter",
    "cfi_quarter",
    "revenue_quarter",
    "aisc_reported",
    "cash_cost_reported",
    "aisc_guidance_low",
    "aisc_guidance_high",
    "production_reported",
    "production_guidance_low",
    "production_guidance_high",
)

INVENTORY_CATEGORIES = ("pp", "mi", "inferred")
DILUTIVE_KINDS = ("warrant", "option")
FACT_METHODS = ("llm", "manual")


class ExtractedFact(TimestampedBase):
    __tablename__ = "extracted_facts"

    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    fact_type: Mapped[str] = mapped_column(Text, nullable=False)
    value_numeric: Mapped[Decimal] = mapped_column(Numeric(24, 6), nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    currency: Mapped[str | None] = mapped_column(Text)  # required when unit is a currency unit
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date | None] = mapped_column(Date)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("documents.id"), nullable=False
    )
    extraction_confidence: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False)
    method: Mapped[str] = mapped_column(Text, default="llm", nullable=False)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("extracted_facts.id")
    )


class MineralInventory(TimestampedBase):
    __tablename__ = "mineral_inventory"

    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    project_name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)  # pp | mi | inferred
    metal: Mapped[str] = mapped_column(Text, nullable=False)  # gold silver copper nickel other
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)  # oz | lb | t
    grade: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    grade_unit: Mapped[str | None] = mapped_column(Text)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("documents.id"), nullable=False
    )
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("mineral_inventory.id")
    )


class DilutiveSecurity(TimestampedBase):
    __tablename__ = "dilutive_securities"

    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)  # warrant | option
    count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    strike: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    strike_currency: Mapped[str] = mapped_column(Text, nullable=False)
    expiry: Mapped[date] = mapped_column(Date, nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("documents.id"), nullable=False
    )
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("dilutive_securities.id")
    )
