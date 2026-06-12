from decimal import Decimal

from app.compute import score as sc
from app.compute.metrics import MetricResult, insufficient

D = Decimal


def ok(value) -> MetricResult:
    return MetricResult(value=D(str(value)), status="ok")


# --- sub-scores ---

def test_valuation_cheapest_gets_100():
    cohort = [D("50"), D("100"), D("150"), D("200"), D("250")]
    r = sc.subscore_valuation(D("50"), cohort, 5)
    assert r.value == D("100")


def test_valuation_most_expensive_gets_0():
    cohort = [D("50"), D("100"), D("150"), D("200"), D("250")]
    r = sc.subscore_valuation(D("250"), cohort, 5)
    assert r.value == D("0")


def test_valuation_cohort_below_5_insufficient():
    r = sc.subscore_valuation(D("50"), [D("50"), D("60")], 2)
    assert r.status == "insufficient_data"


def test_treasury_mapping():
    assert sc.subscore_treasury(D("6"), False).value == D("0")
    assert sc.subscore_treasury(D("24"), False).value == D("100")
    assert sc.subscore_treasury(D("15"), False).value == D("50")
    assert sc.subscore_treasury(None, True).value == D("100")  # self-funding
    assert sc.subscore_treasury(None, False).status == "insufficient_data"


def test_structure_formula_and_floor():
    # 100 − 2×10 − 1×(23−10) = 67
    assert sc.subscore_structure(D("10"), D("23")).value == D("67")
    assert sc.subscore_structure(D("60"), D("80")).value == D("0")  # floor
    assert sc.subscore_structure(None, None).status == "insufficient_data"


def test_operations_bands_and_margin_bonus():
    assert sc.subscore_operations("below", None, None).value == D("90")
    assert sc.subscore_operations("within", None, None).value == D("70")
    assert sc.subscore_operations("above", None, None).value == D("25")
    # margin ≥ 40% of avg20 → +10
    r = sc.subscore_operations("within", D("1400"), D("3300"))
    assert r.value == D("80")
    r = sc.subscore_operations("below", D("1400"), D("3300"))
    assert r.value == D("100")  # clamped at 100
    assert sc.subscore_operations(None, None, None).status == "insufficient_data"


# --- composite ---

def test_composite_producer_weights():
    r = sc.composite_score("producer", ok(80), ok(60), ok(70), ok(90))
    # 30×80 + 20×60 + 20×70 + 30×90 = 2400+1200+1400+2700 = 7700 → 77.0
    assert r.value == D("77.0")


def test_composite_developer_weights():
    r = sc.composite_score("developer", ok(80), ok(60), ok(70), ok(90))
    # 30×80 + 25×60 + 25×70 + 20×90 = 2400+1500+1750+1800 = 7450 → 74.5
    assert r.value == D("74.5")


def test_composite_explorer_ignores_operations():
    r = sc.composite_score("explorer", ok(80), ok(60), ok(70), insufficient(["aisc"]))
    # 30×80 + 35×60 + 35×70 + 0 = 2400+2100+2450 = 6950 → 69.5
    assert r.value == D("69.5")


def test_composite_insufficient_subscore_blocks_composite():
    r = sc.composite_score("producer", ok(80), insufficient(["runway"]), ok(70), ok(90))
    assert r.status == "insufficient_data"
    assert "treasury" in r.inputs["missing"]


def test_weights_sum_to_100():
    for weights in sc.STAGE_WEIGHTS.values():
        assert sum(weights) == 100
