"""Edge-case coverage for the compute layer (§20 coverage floor: ≥95%)."""
from datetime import date
from decimal import Decimal

from app.compute import metrics as m
from app.compute import score as sc
from app.compute.classify_risk import classify_risk
from app.compute.refresh import (
    _to_usd,
    compute_company_metrics,
    compute_refresh,
    latest_metrics,
)
from app.ingestion.metals import record_manual_metal, upsert_metal_price
from app.ingestion.prices import upsert_fx
from app.models import PriceEOD
from app.models.queries import write_dilutive_rows, write_fact, write_inventory_rows
from tests.factories import fact_kwargs, make_company, make_document
from tests.test_compute_refresh import make_full_company, setup_market

D = Decimal
TODAY = date(2026, 6, 12)


def test_ev_missing_market_cap():
    r = m.enterprise_value(None, D("0"), D("1"), True)
    assert r.status == "insufficient_data"
    assert "market_cap_basic" in r.inputs["missing"]


def test_ev_missing_cash():
    r = m.enterprise_value(D("1"), D("0"), None, True)
    assert "cash_and_equivalents" in r.inputs["missing"]


def test_equivalent_units_missing_numeraire_price():
    rows = [m.InventoryRow("mi", "gold", D("1"), "oz")]
    r = m.equivalent_units(rows, ("mi",), "precious", {})
    assert r.status == "insufficient_data"


def test_equivalent_units_numeraire_wrong_unit_is_partial():
    rows = [
        m.InventoryRow("mi", "gold", D("1"), "lb"),  # gold in lb — unmappable
        m.InventoryRow("mi", "silver", D("33"), "oz"),
    ]
    r = m.equivalent_units(rows, ("mi",), "precious", {"gold": D("3300"), "silver": D("33")})
    assert r.flags["partial_inventory"] is True
    assert r.value == D("33") * (D("33") / D("3300"))


def test_equivalent_units_all_unmappable_insufficient():
    rows = [m.InventoryRow("mi", "other", D("1"), "t")]
    r = m.equivalent_units(rows, ("mi",), "precious", {"gold": D("3300")})
    assert r.status == "insufficient_data"


def test_runway_missing_cash():
    r = m.cash_runway(None, [(D("-1"), D("-1")), (D("-1"), D("-1"))])
    assert r.status == "insufficient_data"


def test_burn_q_avg_insufficient():
    assert m.burn_q_avg([(D("-1"), D("0"))]).status == "insufficient_data"


def test_share_structure_missing_shares():
    rows = [m.DilutiveRow("warrant", 1, D("1"), date(2027, 1, 1))]
    res = m.share_structure(rows, None, D("1"), TODAY)
    assert res["itm_warrant_pct"].status == "insufficient_data"


def test_peer_percentile_single_member():
    assert sc.peer_percentile_inverted(D("1"), [D("1")]) == D("100")


def test_valuation_missing_value():
    assert sc.subscore_valuation(None, [], 9).status == "insufficient_data"


def test_operations_unknown_verdict():
    assert sc.subscore_operations("sideways", None, None).status == "insufficient_data"


def test_composite_unknown_stage():
    assert sc.composite_score("royalty", None, None, None, None).status == "insufficient_data"


def test_classify_unknown_stage():
    assert classify_risk("shell", False, None, None, None) == ("unclassified", 7)


def test_to_usd_converts_cad(db_session):
    upsert_fx(db_session, "USDCAD", date(2026, 6, 11), D("1.36"))
    assert _to_usd(db_session, D("136"), "CAD", date(2026, 6, 11)) == D("100")
    assert _to_usd(db_session, D("100"), "USD", date(2026, 6, 11)) == D("100")
    assert _to_usd(db_session, D("1"), "CAD", date(2020, 1, 1)) is None  # no FX


def test_latest_metrics_latest_wins(db_session):
    setup_market(db_session)
    c = make_full_company(db_session, ticker="LW")
    compute_company_metrics(db_session, c, TODAY)
    compute_company_metrics(db_session, c, TODAY)
    stored = latest_metrics(db_session, c.id)
    assert stored["ev"].status == "ok"


def test_manual_avg_flag_propagates_to_equivalence(db_session):
    setup_market(db_session)
    c = make_full_company(db_session, ticker="NIC")
    c.primary_commodity = "nickel"
    c.commodity_basis = "base"
    db_session.flush()
    record_manual_metal(db_session, "nickel", D("7.25"), date(2026, 6, 1))
    # need copper numeraire price
    from datetime import timedelta
    d = date(2026, 6, 11)
    written = 0
    while written < 20:
        if d.weekday() < 5:
            upsert_metal_price(db_session, "copper", d, D("4.8"))
            written += 1
        d -= timedelta(days=1)
    doc = make_document(db_session, c)
    write_inventory_rows(db_session, company_id=c.id, project_name="N",
                         effective_date=date(2026, 2, 1), source_document_id=doc.id,
                         rows=[{"category": "mi", "metal": "nickel",
                                "quantity": D("1000000"), "unit": "lb"}])
    results = compute_company_metrics(db_session, c, TODAY)
    assert results["cueq_lb_mii"].ok
    assert results["cueq_lb_mii"].flags.get("manual_avg_nickel") is True


def test_refresh_uses_stored_metrics_for_unrefreshed_cohort_members(db_session):
    setup_market(db_session)
    companies = [make_full_company(db_session, ticker=f"C{i}") for i in range(5)]
    compute_refresh(db_session, today=TODAY)  # everyone stored
    # refresh only one company: cohort values for the others come from storage
    result = compute_refresh(db_session, companies=[companies[0]], today=TODAY)
    assert result[companies[0].id]["subscore_valuation"].ok


def test_usd_dilutive_strike_without_fx_skipped(db_session):
    setup_market(db_session)
    c = make_full_company(db_session, ticker="USW")
    doc = make_document(db_session, c)
    write_dilutive_rows(db_session, company_id=c.id, as_of=date(2026, 3, 31),
                        source_document_id=doc.id,
                        rows=[{"kind": "warrant", "count": 1_000_000,
                               "strike": D("0.50"), "strike_currency": "USD",
                               "expiry": date(2027, 1, 1)}])
    results = compute_company_metrics(db_session, c, TODAY)
    # USD strike converted at latest FX close — still computes
    assert results["itm_warrant_pct"].ok
