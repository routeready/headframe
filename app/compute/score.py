"""Composite score (§11.9) — four sub-scores, 0–100, weighted by stage profile.

Any sub-score with insufficient_data → composite is not shown; partial scores
invite false precision. Management/backers is deliberately excluded (it is
qualitative, operator-curated prose; scoring it numerically would be theater).
"""
from decimal import Decimal

from app.compute.metrics import MetricResult, insufficient

# stage → (valuation, treasury, structure, operations) weights, each row sums to 100
STAGE_WEIGHTS = {
    "producer": (30, 20, 20, 30),
    "developer": (30, 25, 25, 20),
    "explorer": (30, 35, 35, 0),
}


def _clamp(value: Decimal) -> Decimal:
    return max(Decimal("0"), min(Decimal("100"), value))


def peer_percentile_inverted(mine: Decimal, cohort_values: list[Decimal]) -> Decimal:
    """Percentile of ev_per_*_mii within cohort, inverted: cheapest → 100."""
    others = [v for v in cohort_values]
    n = len(others)
    if n < 2:
        return Decimal("100")
    greater = sum(1 for v in others if v > mine)
    return _clamp(Decimal(greater) / Decimal(n - 1) * 100)


def subscore_valuation(
    ev_per_mii: Decimal | None, cohort_values: list[Decimal], cohort_size: int
) -> MetricResult:
    """Cohort: same stage AND commodity_basis; <5 → widen to basis only;
    still <5 → insufficient (resolved by the caller, which passes the final
    cohort here)."""
    if ev_per_mii is None:
        return insufficient(["ev_per_*_mii"])
    if cohort_size < 5:
        return insufficient([f"cohort of at least 5 (have {cohort_size})"])
    pct = peer_percentile_inverted(ev_per_mii, cohort_values)
    return MetricResult(value=pct, status="ok",
                        inputs={"cohort_size": cohort_size, "ev_per_mii": str(ev_per_mii)})


def subscore_treasury(runway_months: Decimal | None, self_funding: bool) -> MetricResult:
    """≤6 → 0; 24+ or self_funding → 100; linear between."""
    if self_funding:
        return MetricResult(value=Decimal("100"), status="ok",
                            inputs={"self_funding": True})
    if runway_months is None:
        return insufficient(["runway_months"])
    if runway_months <= 6:
        value = Decimal("0")
    elif runway_months >= 24:
        value = Decimal("100")
    else:
        value = (runway_months - 6) / Decimal(18) * 100
    return MetricResult(value=_clamp(value), status="ok",
                        inputs={"runway_months": str(runway_months)})


def subscore_structure(
    itm_warrant_pct: Decimal | None, total_dilution_pct: Decimal | None
) -> MetricResult:
    """100 − 2×itm − 1×(total − itm), floor 0. Every ITM point costs 2; every
    further potential point costs 1."""
    if itm_warrant_pct is None or total_dilution_pct is None:
        return insufficient(["itm_warrant_pct", "total_dilution_pct"])
    value = Decimal("100") - 2 * itm_warrant_pct - (total_dilution_pct - itm_warrant_pct)
    return MetricResult(
        value=max(Decimal("0"), value), status="ok",
        inputs={"itm_warrant_pct": str(itm_warrant_pct),
                "total_dilution_pct": str(total_dilution_pct)},
    )


def subscore_operations(
    aisc_vs_guidance: str | None,
    margin_at_spot: Decimal | None,
    metal_avg20: Decimal | None,
) -> MetricResult:
    """below → 90; within → 70; above → 25; +10 if margin ≥ 40% of avg20."""
    if aisc_vs_guidance is None:
        return insufficient(["aisc_vs_guidance"])
    base = {"below": 90, "within": 70, "above": 25}.get(aisc_vs_guidance)
    if base is None:
        return insufficient([f"unknown aisc_vs_guidance {aisc_vs_guidance!r}"])
    value = Decimal(base)
    if (
        margin_at_spot is not None
        and metal_avg20 not in (None, Decimal("0"))
        and margin_at_spot / metal_avg20 >= Decimal("0.4")
    ):
        value += 10
    return MetricResult(value=_clamp(value), status="ok",
                        inputs={"aisc_vs_guidance": aisc_vs_guidance})


def composite_score(
    stage: str,
    valuation: MetricResult,
    treasury: MetricResult,
    structure: MetricResult,
    operations: MetricResult | None,
) -> MetricResult:
    """Σ weight_i × subscore_i / 100. Zero-weight sub-scores (explorer
    operations) are exempt from the insufficiency rule."""
    weights = STAGE_WEIGHTS.get(stage)
    if weights is None:
        return insufficient([f"unknown stage {stage!r}"])
    named_parts = (
        ("valuation", valuation),
        ("treasury", treasury),
        ("structure", structure),
        ("operations", operations),
    )
    missing = []
    total = Decimal("0")
    for weight, (name, part) in zip(weights, named_parts):
        if weight == 0:
            continue
        if part is None or not part.ok or part.value is None:
            missing.append(name)
            continue
        total += Decimal(weight) * part.value / 100
    if missing:
        return insufficient(missing)
    return MetricResult(
        value=total.quantize(Decimal("0.1")), status="ok",
        inputs={"weights": list(weights)},
    )
