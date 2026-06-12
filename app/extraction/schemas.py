"""Pydantic schemas for every extraction type (§10.4)."""
from datetime import date

from pydantic import BaseModel, Field

EVENT_TYPES = (
    "assay",
    "financing",
    "resource_update",
    "guidance",
    "production",
    "operational",
    "corporate",
    "other",
)


class NumberMention(BaseModel):
    label: str
    value: float
    unit: str = ""


class ClassificationResult(BaseModel):
    event_type: str
    summary: str
    tickers_mentioned: list[str] = Field(default_factory=list)
    numbers: list[NumberMention] = Field(default_factory=list)


class ValueConf(BaseModel):
    value: float
    confidence: float = 0.0


class BalanceSheetExtract(BaseModel):
    cash_and_equivalents: ValueConf | None = None
    total_debt: ValueConf | None = None
    shares_basic: ValueConf | None = None
    shares_fd: ValueConf | None = None
    as_of: date | None = None
    currency: str | None = None


class CashFlowExtract(BaseModel):
    cfo_quarter: ValueConf | None = None
    cfi_quarter: ValueConf | None = None
    revenue_quarter: ValueConf | None = None
    period_start: date | None = None
    period_end: date | None = None
    currency: str | None = None


class ResourceRow(BaseModel):
    project: str
    category: str  # pp | mi | inferred
    metal: str
    quantity: float
    unit: str  # oz | lb | t
    grade: float | None = None
    grade_unit: str | None = None


class ResourceExtract(BaseModel):
    rows: list[ResourceRow] = Field(default_factory=list)
    effective_date: date | None = None
    confidence: float = 0.0


class DilutiveRow(BaseModel):
    kind: str  # warrant | option
    count: int
    strike: float
    strike_currency: str
    expiry: date


class DilutiveExtract(BaseModel):
    rows: list[DilutiveRow] = Field(default_factory=list)
    as_of: date | None = None
    confidence: float = 0.0


class CostGuidanceExtract(BaseModel):
    aisc_reported: ValueConf | None = None
    cash_cost_reported: ValueConf | None = None
    production_reported: ValueConf | None = None
    period_start: date | None = None
    period_end: date | None = None
    aisc_guidance_low: ValueConf | None = None
    aisc_guidance_high: ValueConf | None = None
    production_guidance_low: ValueConf | None = None
    production_guidance_high: ValueConf | None = None
    guidance_fiscal_year: int | None = None
    currency: str | None = None
    unit: str | None = None  # oz | lb
