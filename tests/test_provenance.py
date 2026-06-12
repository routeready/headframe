from decimal import Decimal

from app.workup.provenance import (
    build_allowed_set,
    check_prose,
    check_sections,
    normalize_token,
    sig_figs,
)

FACT_SHEET = {
    "facts": [
        {"fact_type": "cash_and_equivalents", "value": 12500000},
        {"fact_type": "shares_basic", "value": 185000000},
    ],
    "metrics": {
        "ev": {"value": 86500000},
        "runway_months": {"value": 14.2},
        "itm_warrant_pct": {"value": 10.0},
    },
    "inventory": [{"quantity": 1200000, "grade": 2.1}],
    "dilutive": [{"count": 12000000, "strike": 0.60}],
    "news": [{"numbers": [{"value": 14.6}]}],
    "price": {"last_close": 1.84, "week52_high": 2.10, "week52_low": 0.95},
    "score": {"composite_score": 71.5},
    "position": {"shares": 12000, "avg_cost": 1.84},
}


def allowed():
    return build_allowed_set(FACT_SHEET)


def test_sig_figs():
    assert sig_figs(Decimal("12500000"), 2) == Decimal("13000000")
    assert sig_figs(Decimal("12500000"), 3) == Decimal("12500000")
    assert sig_figs(Decimal("14.237"), 3) == Decimal("14.2")
    assert sig_figs(Decimal("0"), 2) == Decimal("0")


def test_normalize_token():
    assert normalize_token("$12,500,000") == Decimal("12500000")
    assert normalize_token("10.5%") == Decimal("10.5")
    assert normalize_token("$") is None
    assert normalize_token("1.2.3") is None  # unparseable → ignored


def test_allowed_set_skips_unparseable_values():
    sheet = {"facts": [{"value": "n/a"}, {"value": 5}], "metrics": {}}
    allowed_set = build_allowed_set(sheet)
    assert Decimal("5") in allowed_set


def test_golden_prose_passes():
    prose = (
        "Cash of $12,500,000 against an EV of $86,500,000 leaves a runway of "
        "14.2 months. ITM warrants represent 10% of the 185,000,000 basic shares; "
        "the grade of 2.1 g/t over 1,200,000 oz anchors the resource."
    )
    assert check_prose(prose, allowed()) == []


def test_scaled_millions_variant_passes():
    prose = "Cash of $12.5 million against an EV of $86.5 million."
    assert check_prose(prose, allowed()) == []


def test_hallucinated_number_fails():
    prose = "The project is worth $123,456,789 on our numbers."
    violations = check_prose(prose, allowed())
    assert len(violations) == 1
    assert "123,456,789" in violations[0]


def test_years_and_small_ints_allowed():
    prose = "Three projects since 2019, with 2 drills turning and guidance into 2026."
    assert check_prose(prose, allowed()) == []


def test_year_out_of_range_rejected():
    prose = "By 2150 the mine will be done."
    violations = check_prose(prose, allowed())
    assert violations and "2150" in violations[0]


def test_forbidden_imperatives_linter():
    for bad in (
        "This is a clear buy at these levels.",
        "We recommend accumulating.",
        "You should size accordingly.",
        "Sell into strength.",
        "We assign a hold rating.",
    ):
        violations = check_prose(bad, allowed())
        assert any("forbidden imperative" in v for v in violations), bad


def test_imperative_substrings_not_flagged():
    # 'buyers' and 'selling pressure' contain buy/sell but not as whole words
    prose = "Buyers absorbed selling pressure near the lows."
    assert check_prose(prose, allowed()) == []


def test_check_sections_prefixes_section_key():
    sections = {"2": "Worth $999,999,123.", "4": "Runway of 14.2 months."}
    violations = check_sections(sections, allowed())
    assert len(violations) == 1
    assert violations[0].startswith("section 2:")
