"""Deterministic sanity gates before any fact write (§10.5).

A failed gate drops that field (not the document) and logs
extraction.range_reject. Never bypassed, even "temporarily".
"""
import logging
from datetime import date, timedelta
from decimal import Decimal

logger = logging.getLogger(__name__)

REVIEW_CONFIDENCE_THRESHOLD = Decimal("0.6")


def _reject(fact_type: str, value, reason: str) -> bool:
    logger.warning("extraction.range_reject fact_type=%s value=%s reason=%s", fact_type, value, reason)
    return False


def validate_shares_basic(value: Decimal) -> bool:
    if not (Decimal("1e6") <= value <= Decimal("5e10")):
        return _reject("shares_basic", value, "out of [1e6, 5e10]")
    return True


def validate_shares_fd(value: Decimal, shares_basic: Decimal | None) -> bool:
    if not (Decimal("1e6") <= value <= Decimal("5e10")):
        return _reject("shares_fd", value, "out of [1e6, 5e10]")
    if shares_basic is not None and value < shares_basic:
        return _reject("shares_fd", value, "fd < basic")
    return True


def validate_cash_or_debt(fact_type: str, value: Decimal) -> bool:
    if not (Decimal("0") <= value <= Decimal("1e10")):
        return _reject(fact_type, value, "out of [0, 1e10]")
    return True


def validate_cost_per_unit(fact_type: str, value: Decimal, commodity_basis: str) -> bool:
    """aisc/cash_cost ∈ [100, 10000] per oz (precious) or [0.5, 20] per lb (base)."""
    if commodity_basis == "precious":
        if not (Decimal("100") <= value <= Decimal("10000")):
            return _reject(fact_type, value, "out of [100, 10000] per oz")
    else:
        if not (Decimal("0.5") <= value <= Decimal("20")):
            return _reject(fact_type, value, "out of [0.5, 20] per lb")
    return True


def validate_grade(metal: str, grade: Decimal, grade_unit: str | None) -> bool:
    if metal in ("gold", "silver"):
        if not (Decimal("0") < grade <= Decimal("100")):
            return _reject("grade", grade, f"{metal} g/t out of (0, 100]")
    elif metal in ("copper", "nickel"):
        if not (Decimal("0") < grade <= Decimal("30")):
            return _reject("grade", grade, f"{metal} % out of (0, 30]")
    return True


def validate_resource_quantity(quantity: Decimal, unit: str) -> bool:
    if unit == "oz":
        if not (Decimal("0") < quantity <= Decimal("1e9")):
            return _reject("resource_quantity", quantity, "out of (0, 1e9] oz")
    elif unit == "lb":
        if not (Decimal("0") < quantity <= Decimal("1e11")):
            return _reject("resource_quantity", quantity, "out of (0, 1e11] lb")
    return True


def validate_expiry(expiry: date, today: date | None = None) -> bool:
    today = today or date.today()
    if not (today - timedelta(days=365) <= expiry <= today + timedelta(days=3653)):
        return _reject("expiry", expiry, "outside [today-1y, today+10y]")
    return True


def validate_effective_date(effective: date, today: date | None = None) -> bool:
    today = today or date.today()
    if effective > today:
        return _reject("effective_date", effective, "in the future")
    return True


def needs_review(confidence: Decimal | float) -> bool:
    """confidence < 0.6 → parked in review queue, not current (§10.5)."""
    return Decimal(str(confidence)) < REVIEW_CONFIDENCE_THRESHOLD
