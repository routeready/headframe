from datetime import date
from decimal import Decimal

from app.compute import metrics as m


D = Decimal


# --- §11.1 market cap & EV ---

def test_market_cap_basic():
    r = m.market_cap(D("1.80"), D("100000000"))
    assert r.ok and r.value == D("180000000.00")


def test_market_cap_missing_inputs():
    assert m.market_cap(None, D("1")).status == "insufficient_data"
    assert m.market_cap(D("1"), None).status == "insufficient_data"


def test_ev_missing_debt_is_insufficient_not_zero():
    r = m.enterprise_value(D("180000000"), None, D("10000000"), debt_fact_exists=False)
    assert r.status == "insufficient_data"
    assert "total_debt" in r.inputs["missing"]


def test_ev_with_extracted_zero_debt():
    r = m.enterprise_value(D("180000000"), D("0"), D("10000000"), debt_fact_exists=True)
    assert r.ok and r.value == D("170000000")


# --- §11.2 staleness ---

def test_staleness_boundary_200_days():
    today = date(2026, 6, 12)
    exactly_200 = date(2025, 11, 24)  # 200 days before
    assert (today - exactly_200).days == 200
    assert m.stale_flag(exactly_200, today) is False  # older than 200 → not at 200
    over = date(2025, 11, 23)
    assert m.stale_flag(over, today) is True


def test_market_cap_carries_stale_flag_but_computes():
    today = date(2026, 6, 12)
    r = m.market_cap(D("1.80"), D("1e8"), date(2025, 1, 1), today)
    assert r.ok
    assert r.flags.get("stale_inputs") is True


# --- §11.3 equivalence ---

AVG20 = {"gold": D("3300"), "silver": D("36"), "copper": D("4.8"), "nickel": D("7.2")}


def test_aueq_precious_with_byproduct_metals():
    rows = [
        m.InventoryRow("mi", "gold", D("1000000"), "oz"),
        m.InventoryRow("mi", "silver", D("10000000"), "oz"),
        m.InventoryRow("mi", "copper", D("50000000"), "lb"),
    ]
    r = m.equivalent_units(rows, ("mi",), "precious", AVG20)
    expected = (
        D("1000000")
        + D("10000000") * (D("36") / D("3300"))
        + D("50000000") * (D("4.8") / D("3300"))
    )
    assert r.ok
    assert r.value == expected


def test_cueq_base_symmetric():
    rows = [
        m.InventoryRow("mi", "copper", D("100000000"), "lb"),
        m.InventoryRow("mi", "nickel", D("20000000"), "lb"),
        m.InventoryRow("mi", "gold", D("50000"), "oz"),
    ]
    r = m.equivalent_units(rows, ("mi",), "base", AVG20)
    expected = (
        D("100000000")
        + D("20000000") * (D("7.2") / D("4.8"))
        + D("50000") * (D("3300") / D("4.8"))
    )
    assert r.ok and r.value == expected


def test_recovery_factor_applies_to_non_numeraire_only():
    rows = [
        m.InventoryRow("mi", "gold", D("100"), "oz"),
        m.InventoryRow("mi", "silver", D("3300"), "oz"),
    ]
    r = m.equivalent_units(rows, ("mi",), "precious", AVG20, recovery=D("0.5"))
    # silver: 3300 × (36/3300) × 0.5 = 18; gold untouched
    assert r.value == D("100") + D("18")


def test_partial_inventory_excludes_unmappable_rows():
    rows = [
        m.InventoryRow("mi", "gold", D("100"), "oz"),
        m.InventoryRow("mi", "other", D("500000"), "t"),  # tonnes — unmappable
    ]
    r = m.equivalent_units(rows, ("mi",), "precious", AVG20)
    assert r.ok and r.value == D("100")
    assert r.flags.get("partial_inventory") is True


def test_mii_includes_mi_plus_inferred():
    rows = [
        m.InventoryRow("mi", "gold", D("100"), "oz"),
        m.InventoryRow("inferred", "gold", D("50"), "oz"),
        m.InventoryRow("pp", "gold", D("25"), "oz"),
    ]
    r = m.equivalent_units(rows, ("mi", "inferred"), "precious", AVG20)
    assert r.value == D("150")


def test_no_category_rows_insufficient():
    rows = [m.InventoryRow("mi", "gold", D("100"), "oz")]
    r = m.equivalent_units(rows, ("pp",), "precious", AVG20)
    assert r.status == "insufficient_data"


def test_ev_per_unit():
    assert m.ev_per_equivalent_unit(D("170000000"), D("1000000")).value == D("170")
    assert m.ev_per_equivalent_unit(None, D("1")).status == "insufficient_data"
    assert m.ev_per_equivalent_unit(D("1"), D("0")).status == "insufficient_data"


# --- §11.5 runway ---

def test_runway_normal():
    flows = [(D("-1500000"), D("-1500000")), (D("-1000000"), D("-2000000"))]
    r = m.cash_runway(D("12000000"), flows)
    # burn each quarter = 3M; avg 3M; monthly 1M → 12 months
    assert r.ok and r.value == D("12")


def test_runway_self_funding():
    flows = [(D("2000000"), D("-500000")), (D("1800000"), D("-400000"))]
    r = m.cash_runway(D("5000000"), flows)
    assert r.ok
    assert r.value is None
    assert r.flags["self_funding"] is True


def test_runway_one_quarter_insufficient():
    r = m.cash_runway(D("5000000"), [(D("-1"), D("-1"))])
    assert r.status == "insufficient_data"


def test_runway_display_cap_60_plus():
    flows = [(D("-10000"), D("0")), (D("-10000"), D("0"))]
    r = m.cash_runway(D("10000000"), flows)
    assert r.ok
    assert r.value > 60
    assert r.flags["display_cap"] == "60+"


def test_runway_uses_trailing_4_of_5():
    flows = [(D("-300"), D("0"))] * 4 + [(D("-999999"), D("0"))]
    r = m.cash_runway(D("1200"), flows)
    # only first 4 used: burn 300/q → 100/mo → 12 months
    assert r.value == D("12")


# --- §11.6 share structure ---

TODAY = date(2026, 6, 12)


def make_dilutive():
    return [
        m.DilutiveRow("warrant", 10_000_000, D("0.50"), date(2026, 9, 1)),   # ITM
        m.DilutiveRow("warrant", 5_000_000, D("2.00"), date(2027, 1, 1)),    # OTM
        m.DilutiveRow("warrant", 3_000_000, D("0.10"), date(2026, 1, 1)),    # expired
        m.DilutiveRow("option", 8_000_000, D("0.40"), date(2029, 1, 1)),     # option
    ]


def test_share_structure_metrics():
    res = m.share_structure(make_dilutive(), D("100000000"), D("1.00"), TODAY)
    assert res["itm_warrant_pct"].value == D("10")
    # unexpired: 10M + 5M + 8M = 23M → 23%
    assert res["total_dilution_pct"].value == D("23")
    assert res["exercise_proceeds_itm"].value == D("5000000.00")
    assert res["warrant_cliff_days"].value == D((date(2026, 9, 1) - TODAY).days)


def test_share_structure_no_itm_warrants_null_cliff():
    rows = [m.DilutiveRow("warrant", 1_000_000, D("5.00"), date(2027, 1, 1))]
    res = m.share_structure(rows, D("1e8"), D("1.00"), TODAY)
    assert res["warrant_cliff_days"].value is None
    assert res["warrant_cliff_days"].flags["no_itm_warrants"] is True


def test_share_structure_no_data_insufficient():
    res = m.share_structure(None, D("1e8"), D("1.00"), TODAY)
    assert res["itm_warrant_pct"].status == "insufficient_data"


# --- §11.7 cost & margin ---

def test_aisc_vs_guidance_bands():
    assert m.aisc_vs_guidance(D("1250"), D("1300"), D("1400")).value_text == "below"
    assert m.aisc_vs_guidance(D("1300"), D("1300"), D("1400")).value_text == "within"
    assert m.aisc_vs_guidance(D("1400"), D("1300"), D("1400")).value_text == "within"
    assert m.aisc_vs_guidance(D("1450"), D("1300"), D("1400")).value_text == "above"
    assert m.aisc_vs_guidance(None, D("1"), D("2")).status == "insufficient_data"


def test_margin_at_spot():
    r = m.margin_at_spot(D("3300"), D("1450"))
    assert r.value == D("1850")
    assert m.margin_at_spot(None, D("1")).status == "insufficient_data"
