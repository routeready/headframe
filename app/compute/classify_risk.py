"""Risk-shape classifier (§11.8) — deterministic decision table, evaluated
top-down, first match wins. The LLM never decides the shape; it writes the
rationale prose for a shape it is given (§12.3)."""
from decimal import Decimal

from app.compute.metrics import EXPLORER_MC_THRESHOLD_CAD


def classify_risk(
    stage: str,
    has_inventory: bool,
    market_cap_basic: Decimal | None,
    cfo_2q_sum: Decimal | None,
    aisc_vs_guidance: str | None,  # below | within | above | None
) -> tuple[str, int]:
    """Returns (shape, matched_rule_number). Rule 7: required inputs missing
    for the matched rule → unclassified."""
    if stage == "explorer":
        if not has_inventory:
            return "lottery", 1
        if market_cap_basic is None:
            return "unclassified", 7
        if market_cap_basic < EXPLORER_MC_THRESHOLD_CAD:
            return "lottery", 2
        return "torque", 3
    if stage == "developer":
        return "torque", 4
    if stage == "producer":
        if cfo_2q_sum is None or aisc_vs_guidance is None:
            return "unclassified", 7
        if cfo_2q_sum > 0 and aisc_vs_guidance in ("below", "within"):
            return "compounder", 5
        return "torque", 6
    return "unclassified", 7
