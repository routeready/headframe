from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.compute.refresh import compute_company_metrics, compute_refresh, compute_risk_shape
from app.ingestion.metals import upsert_metal_price
from app.ingestion.prices import upsert_fx
from app.models import ComputedMetric, PriceEOD
from app.models.queries import write_dilutive_rows, write_fact, write_inventory_rows
from tests.factories import fact_kwargs, make_company, make_document

D = Decimal
TODAY = date(2026, 6, 12)


def setup_market(db_session):
    # Friday 2026-06-05 FX close; weekend gap then 2026-06-11
    upsert_fx(db_session, "USDCAD", date(2026, 6, 5), D("1.35"))
    upsert_fx(db_session, "USDCAD", date(2026, 6, 11), D("1.36"))
    d = date(2026, 6, 11)
    from datetime import timedelta
    written = 0
    while written < 20:
        if d.weekday() < 5:
            upsert_metal_price(db_session, "gold", d, D("3300"))
            written += 1
        d -= timedelta(days=1)


def make_full_company(db_session, ticker="DRY", stage="explorer", close="1.00"):
    c = make_company(db_session, ticker=ticker, stage=stage)
    db_session.add(PriceEOD(company_id=c.id, date=date(2026, 6, 11), close=D(close),
                            currency="CAD"))
    doc = make_document(db_session, c)
    write_fact(db_session, **fact_kwargs(c, doc, fact_type="shares_basic",
               value_numeric=D("100000000"), unit="shares", currency=None))
    # USD cash with a weekend as_of → FX falls back to Friday 2026-06-05 close
    write_fact(db_session, **fact_kwargs(c, doc, fact_type="cash_and_equivalents",
               value_numeric=D("10000000"), unit="USD", currency="USD",
               as_of=date(2026, 6, 7)))
    write_fact(db_session, **fact_kwargs(c, doc, fact_type="total_debt",
               value_numeric=D("0"), unit="CAD", currency="CAD"))
    for q, (cfo, cfi) in enumerate([("-1500000", "-1500000"), ("-1000000", "-2000000")]):
        pe = date(2026, 3, 31) if q == 0 else date(2025, 12, 31)
        write_fact(db_session, **fact_kwargs(c, doc, fact_type="cfo_quarter",
                   value_numeric=D(cfo), unit="CAD", currency="CAD",
                   period_end=pe, as_of=pe))
        write_fact(db_session, **fact_kwargs(c, doc, fact_type="cfi_quarter",
                   value_numeric=D(cfi), unit="CAD", currency="CAD",
                   period_end=pe, as_of=pe))
    write_inventory_rows(db_session, company_id=c.id, project_name="Main",
                         effective_date=date(2026, 2, 1), source_document_id=doc.id,
                         rows=[{"category": "mi", "metal": "gold",
                                "quantity": D("1000000"), "unit": "oz"}])
    write_dilutive_rows(db_session, company_id=c.id, as_of=date(2026, 3, 31),
                        source_document_id=doc.id,
                        rows=[{"kind": "warrant", "count": 10_000_000,
                               "strike": D("0.50"), "strike_currency": "CAD",
                               "expiry": date(2026, 9, 1)}])
    return c


def test_compute_company_metrics_usd_conversion_weekend_fallback(db_session):
    setup_market(db_session)
    c = make_full_company(db_session)
    results = compute_company_metrics(db_session, c, TODAY)

    assert results["market_cap_basic"].value == D("100000000.00")
    # cash 10M USD × 1.35 (Friday fallback) = 13.5M CAD; EV = 100M + 0 − 13.5M
    assert results["ev"].value == D("86500000.00")
    assert results["aueq_oz_mii"].value == D("1000000")
    assert results["ev_per_aueq_oz_mii"].value == D("86.50")
    assert results["runway_months"].ok
    assert results["itm_warrant_pct"].value == D("10")

    rows = db_session.scalars(select(ComputedMetric).where(
        ComputedMetric.company_id == c.id)).all()
    assert {r.metric for r in rows} >= {"market_cap_basic", "ev", "runway_months",
                                        "aueq_oz_mii", "ev_per_aueq_oz_mii"}
    ev_row = next(r for r in rows if r.metric == "ev")
    assert ev_row.status == "ok"
    assert "cash_cad" in ev_row.inputs  # audit trail (§7.9)


def test_risk_shape_from_results(db_session):
    setup_market(db_session)
    c = make_full_company(db_session)  # explorer, mc 100M < 150M, has inventory
    results = compute_company_metrics(db_session, c, TODAY)
    shape, rule = compute_risk_shape(db_session, c, results)
    assert (shape, rule) == ("lottery", 2)


def test_compute_refresh_cohort_widening_and_scores(db_session):
    setup_market(db_session)
    # 5 explorers + 1 producer, all gold (precious basis): producer cohort
    # (producer+precious) has 1 member < 5 → widens to all 6 precious names
    companies = [
        make_full_company(db_session, ticker=f"EX{i}", close=str(1.0 + i * 0.5))
        for i in range(5)
    ]
    producer = make_full_company(db_session, ticker="PRD", stage="producer", close="2.0")
    all_results = compute_refresh(db_session, today=TODAY)

    val = all_results[producer.id]["subscore_valuation"]
    assert val.ok  # widened cohort ≥ 5
    assert val.inputs["cohort_size"] == 6

    # explorer composite: valuation+treasury+structure, no operations needed
    ex_results = all_results[companies[0].id]
    assert ex_results["composite_score"].ok

    # producer lacks AISC facts → operations insufficient → composite withheld
    assert all_results[producer.id]["subscore_operations"].status == "insufficient_data"
    assert all_results[producer.id]["composite_score"].status == "insufficient_data"
