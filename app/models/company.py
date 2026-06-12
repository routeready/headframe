from decimal import Decimal

from sqlalchemy import Boolean, Numeric, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import TimestampedBase

EXCHANGES = ("TSX", "TSXV", "CSE")
STAGES = ("explorer", "developer", "producer")
COMMODITIES = ("gold", "silver", "copper", "nickel", "lithium", "uranium", "other")
COMMODITY_BASES = ("precious", "base")


def derive_commodity_basis(primary_commodity: str) -> str:
    """gold/silver → precious; else base (§7.1)."""
    return "precious" if primary_commodity in ("gold", "silver") else "base"


class Company(TimestampedBase):
    __tablename__ = "companies"
    __table_args__ = (UniqueConstraint("ticker", "exchange", name="uq_company_ticker_exchange"),)

    ticker: Mapped[str] = mapped_column(Text, nullable=False)
    exchange: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    stage: Mapped[str] = mapped_column(Text, nullable=False)
    primary_commodity: Mapped[str] = mapped_column(Text, nullable=False)
    commodity_basis: Mapped[str] = mapped_column(Text, nullable=False)
    jurisdiction: Mapped[str | None] = mapped_column(Text)
    eodhd_symbol: Mapped[str | None] = mapped_column(Text)
    yf_symbol: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    mgmt_notes: Mapped[str | None] = mapped_column(Text)
    recovery_override: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))  # D-07
    website_rss: Mapped[str | None] = mapped_column(Text)
    newswire_query: Mapped[str] = mapped_column(Text, nullable=False)
