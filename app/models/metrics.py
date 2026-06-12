import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JsonB, TimestampedBase, utcnow

# §11.10 — complete metric enum
METRICS = (
    "market_cap_basic",
    "market_cap_fd",
    "ev",
    "aueq_oz_pp",
    "aueq_oz_mi",
    "aueq_oz_mii",
    "cueq_lb_pp",
    "cueq_lb_mi",
    "cueq_lb_mii",
    "ev_per_aueq_oz_pp",
    "ev_per_aueq_oz_mi",
    "ev_per_aueq_oz_mii",
    "ev_per_cueq_lb_pp",
    "ev_per_cueq_lb_mi",
    "ev_per_cueq_lb_mii",
    "burn_q_avg",
    "runway_months",
    "itm_warrant_pct",
    "total_dilution_pct",
    "exercise_proceeds_itm",
    "warrant_cliff_days",
    "margin_at_spot",
    "aisc_vs_guidance",
    "peer_percentile_valuation",
    "subscore_valuation",
    "subscore_treasury",
    "subscore_structure",
    "subscore_operations",
    "composite_score",
)


class ComputedMetric(TimestampedBase):
    __tablename__ = "computed_metrics"

    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )
    metric: Mapped[str] = mapped_column(Text, nullable=False)
    # exactly one of value / value_text is set (value_text for categoricals, §7.9 / F-6)
    value: Mapped[Decimal | None] = mapped_column(Numeric(24, 6))
    value_text: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(Text)
    inputs: Mapped[dict | None] = mapped_column(JsonB)  # fact ids + values used — audit trail
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)  # ok | insufficient_data
