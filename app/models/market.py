import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, Date, ForeignKey, Index, Numeric, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JsonB, TimestampedBase

METALS = ("gold", "silver", "copper", "nickel")


class PriceEOD(TimestampedBase):
    __tablename__ = "prices_eod"
    __table_args__ = (
        UniqueConstraint("company_id", "date", name="uq_price_company_date"),
        Index("ix_prices_company_date_desc", "company_id", "date"),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    open: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    high: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    low: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    close: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    volume: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(Text, nullable=False, default="CAD")


class MetalPrice(TimestampedBase):
    __tablename__ = "metals_prices"
    __table_args__ = (UniqueConstraint("metal", "date", name="uq_metal_date"),)

    metal: Mapped[str] = mapped_column(Text, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    price_usd: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)  # oz for Au/Ag, lb for Cu/Ni
    detail: Mapped[dict | None] = mapped_column(JsonB)  # {"manual": true} for D-04 entries


class FxRate(TimestampedBase):
    __tablename__ = "fx_rates"
    __table_args__ = (UniqueConstraint("pair", "date", name="uq_fx_pair_date"),)

    pair: Mapped[str] = mapped_column(Text, nullable=False)  # v1: USDCAD
    date: Mapped[date] = mapped_column(Date, nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
