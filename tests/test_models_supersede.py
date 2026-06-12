from datetime import date
from decimal import Decimal

from app.models.queries import (
    approve_fact,
    current_dilutive,
    current_facts,
    current_inventory,
    latest_fact,
    write_dilutive_rows,
    write_fact,
    write_inventory_rows,
)
from tests.factories import fact_kwargs, make_company, make_document


def test_write_fact_supersedes_current(db_session):
    c = make_company(db_session)
    doc = make_document(db_session, c)
    f1 = write_fact(db_session, **fact_kwargs(c, doc, value_numeric=Decimal("5000000")))
    f2 = write_fact(db_session, **fact_kwargs(c, doc, value_numeric=Decimal("7000000")))
    db_session.flush()

    assert f1.superseded_by == f2.id
    current = current_facts(db_session, c.id, "cash_and_equivalents")
    assert [f.id for f in current] == [f2.id]
    assert latest_fact(db_session, c.id, "cash_and_equivalents").value_numeric == Decimal(
        "7000000"
    )


def test_needs_review_fact_is_parked_not_current(db_session):
    c = make_company(db_session)
    doc = make_document(db_session, c)
    f1 = write_fact(db_session, **fact_kwargs(c, doc))
    parked = write_fact(
        db_session,
        **fact_kwargs(c, doc, value_numeric=Decimal("9999999")),
        needs_review=True,
    )
    # parked fact supersedes nothing and is not current
    assert f1.superseded_by is None
    assert latest_fact(db_session, c.id, "cash_and_equivalents").id == f1.id

    # approval flips it current and supersedes the prior
    approve_fact(db_session, parked)
    assert f1.superseded_by == parked.id
    assert latest_fact(db_session, c.id, "cash_and_equivalents").id == parked.id


def test_different_period_end_does_not_supersede(db_session):
    c = make_company(db_session)
    doc = make_document(db_session, c)
    q1 = write_fact(
        db_session,
        **fact_kwargs(
            c, doc, fact_type="cfo_quarter", period_end=date(2026, 3, 31),
            value_numeric=Decimal("-1000000"),
        ),
    )
    q2 = write_fact(
        db_session,
        **fact_kwargs(
            c, doc, fact_type="cfo_quarter", period_end=date(2025, 12, 31),
            value_numeric=Decimal("-1200000"),
        ),
    )
    assert q1.superseded_by is None
    assert q2.superseded_by is None
    assert len(current_facts(db_session, c.id, "cfo_quarter")) == 2


def test_inventory_supersedes_all_prior_rows_same_project(db_session):
    c = make_company(db_session)
    doc1 = make_document(db_session, c, doc_type="ni43101")
    doc2 = make_document(db_session, c, doc_type="ni43101")
    rows1 = write_inventory_rows(
        db_session,
        company_id=c.id,
        project_name="Levack",
        effective_date=date(2025, 6, 1),
        source_document_id=doc1.id,
        rows=[
            {"category": "mi", "metal": "gold", "quantity": Decimal("1000000"), "unit": "oz"},
            {"category": "inferred", "metal": "gold", "quantity": Decimal("400000"), "unit": "oz"},
        ],
    )
    rows2 = write_inventory_rows(
        db_session,
        company_id=c.id,
        project_name="Levack",
        effective_date=date(2026, 5, 1),
        source_document_id=doc2.id,
        rows=[{"category": "mi", "metal": "gold", "quantity": Decimal("1500000"), "unit": "oz"}],
    )
    assert all(r.superseded_by is not None for r in rows1)
    current = current_inventory(db_session, c.id)
    assert [r.id for r in current] == [rows2[0].id]


def test_inventory_other_project_untouched(db_session):
    c = make_company(db_session)
    doc = make_document(db_session, c, doc_type="ni43101")
    other = write_inventory_rows(
        db_session,
        company_id=c.id,
        project_name="Other",
        effective_date=date(2025, 6, 1),
        source_document_id=doc.id,
        rows=[{"category": "pp", "metal": "gold", "quantity": Decimal("2"), "unit": "oz"}],
    )
    write_inventory_rows(
        db_session,
        company_id=c.id,
        project_name="Levack",
        effective_date=date(2026, 5, 1),
        source_document_id=doc.id,
        rows=[{"category": "mi", "metal": "gold", "quantity": Decimal("3"), "unit": "oz"}],
    )
    assert other[0].superseded_by is None
    assert len(current_inventory(db_session, c.id)) == 2


def test_dilutive_snapshot_supersedes(db_session):
    c = make_company(db_session)
    doc = make_document(db_session, c)
    old = write_dilutive_rows(
        db_session,
        company_id=c.id,
        as_of=date(2025, 12, 31),
        source_document_id=doc.id,
        rows=[
            {"kind": "warrant", "count": 1_000_000, "strike": Decimal("0.50"),
             "strike_currency": "CAD", "expiry": date(2026, 12, 31)},
        ],
    )
    new = write_dilutive_rows(
        db_session,
        company_id=c.id,
        as_of=date(2026, 3, 31),
        source_document_id=doc.id,
        rows=[
            {"kind": "warrant", "count": 2_000_000, "strike": Decimal("0.60"),
             "strike_currency": "CAD", "expiry": date(2027, 6, 30)},
            {"kind": "option", "count": 500_000, "strike": Decimal("0.40"),
             "strike_currency": "CAD", "expiry": date(2028, 1, 1)},
        ],
    )
    assert old[0].superseded_by is not None
    assert {r.id for r in current_dilutive(db_session, c.id)} == {r.id for r in new}
