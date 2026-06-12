import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import Date, ForeignKey, Numeric, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import TimestampedBase


class Position(TimestampedBase):
    """Current-state snapshot only — no transaction history (§7.13)."""

    __tablename__ = "positions"

    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id"), unique=True, nullable=False
    )
    shares: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))  # NULL at seed (D-06)
    avg_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    cost_currency: Mapped[str] = mapped_column(Text, default="CAD", nullable=False)
    opened_at: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text)


class PortfolioTarget(TimestampedBase):
    """Barbell target allocation (D-08) — unset until the operator sets it.

    Single row keyed by `key='default'`; percentages sum to 100.
    """

    __tablename__ = "portfolio_targets"

    key: Mapped[str] = mapped_column(Text, unique=True, default="default", nullable=False)
    compounder: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    torque: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    lottery: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
