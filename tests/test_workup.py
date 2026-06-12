import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.compute.refresh import compute_refresh
from app.extraction.llm import LlmClient
from app.models import Workup
from app.workup.assemble import build_fact_sheet
from app.workup.publish import (
    INTEGRITY_NOTE,
    generate_workup,
    is_material_change,
    latest_published_workup,
    should_regen,
)
from tests.fake_anthropic import FakeAnthropic, json_response
from tests.test_compute_refresh import make_full_company, setup_market

TODAY = date(2026, 6, 12)

GOLDEN_SECTIONS = {
    "2": "EV per AuEq ounce on M&I+inferred is derived from an EV of $86,500,000 "
         "over 1,000,000 equivalent ounces.",
    "3": "Cost data not disclosed.",
    "4": "Reported cash of $10,000,000 with quarterly burn averaging $3,000,000; "
         "runway sits near 13.5 months.",
    "5": "ITM warrants represent 10% of basic shares; exercise would bring "
         "$5,000,000 in proceeds.",
    "8": "The classifier assigned LOTTERY under rule 2: an explorer with a "
         "defined resource but a market cap of $100,000,000.",
}

HALLUCINATED_SECTIONS = {
    **GOLDEN_SECTIONS,
    "2": "We value the project at $987,654,321 and recommend it as a buy.",
}


def make_company_with_metrics(db_session, ticker="DRY"):
    setup_market(db_session)
    c = make_full_company(db_session, ticker=ticker)
    compute_refresh(db_session, today=TODAY)
    return c


def test_golden_workup_published(db_session):
    c = make_company_with_metrics(db_session)
    llm = LlmClient(FakeAnthropic([json_response(GOLDEN_SECTIONS)]))
    workup = generate_workup(db_session, c, llm, today=TODAY)

    assert workup.status == "published"
    assert workup.version == 1
    assert workup.risk_shape == "lottery"
    assert set(workup.sections) == {str(i) for i in range(1, 11)}
    # explorer section 3 is the fixed pre-production string, not the LLM prose
    assert workup.sections["3"]["prose"] == "Not applicable — pre-production."
    # section 6 verbatim fallback; section 10 carries the integrity note
    assert workup.sections["6"]["prose"] == "Coverage note pending."
    assert workup.sections["10"]["prose"] == INTEGRITY_NOTE
    # fact sheet stored — reproducible from its input (§12.2)
    assert workup.fact_sheet["company"]["ticker"] == "DRY"


def test_data_sections_byte_stable(db_session):
    """Golden test (§20): sections 1, 7, 9, 10 byte-stable across regens."""
    c = make_company_with_metrics(db_session)
    llm1 = LlmClient(FakeAnthropic([json_response(GOLDEN_SECTIONS)]))
    llm2 = LlmClient(FakeAnthropic([json_response(GOLDEN_SECTIONS)]))
    w1 = generate_workup(db_session, c, llm1, today=TODAY)
    w2 = generate_workup(db_session, c, llm2, today=TODAY)
    for key in ("1", "7", "9", "10"):
        assert json.dumps(w1.sections[key], sort_keys=True) == json.dumps(
            w2.sections[key], sort_keys=True
        )


def test_synthesized_sections_structurally_valid(db_session):
    c = make_company_with_metrics(db_session)
    llm = LlmClient(FakeAnthropic([json_response(GOLDEN_SECTIONS)]))
    workup = generate_workup(db_session, c, llm, today=TODAY)
    for key in ("2", "4", "5", "8"):
        prose = workup.sections[key]["prose"]
        assert isinstance(prose, str) and prose
        assert len(prose.split()) <= 120


def test_provenance_retry_then_publish(db_session):
    c = make_company_with_metrics(db_session)
    fake = FakeAnthropic([
        json_response(HALLUCINATED_SECTIONS),  # first attempt fails the gate
        json_response(GOLDEN_SECTIONS),        # retry passes
    ])
    workup = generate_workup(db_session, c, LlmClient(fake), today=TODAY)
    assert workup.status == "published"
    assert len(fake.calls) == 2
    # retry prompt carries the violations list
    assert "Violations" in fake.calls[1]["messages"][0]["content"]


def test_provenance_double_failure_keeps_prior_live_and_notifies(db_session):
    c = make_company_with_metrics(db_session)
    good = LlmClient(FakeAnthropic([json_response(GOLDEN_SECTIONS)]))
    v1 = generate_workup(db_session, c, good, today=TODAY)
    assert v1.status == "published"

    notifications = []
    bad = LlmClient(FakeAnthropic([
        json_response(HALLUCINATED_SECTIONS),
        json_response(HALLUCINATED_SECTIONS),
    ]))
    v2 = generate_workup(
        db_session, c, bad, today=TODAY,
        notify=lambda subject, body: notifications.append(subject),
    )
    assert v2.status == "failed_provenance"
    assert v2.sections is None
    assert v2.version == 2
    # prior published version stays live
    live = latest_published_workup(db_session, c.id)
    assert live.id == v1.id
    assert notifications and "provenance" in notifications[0]


def test_versions_increment_and_all_retained(db_session):
    c = make_company_with_metrics(db_session)
    for _ in range(3):
        llm = LlmClient(FakeAnthropic([json_response(GOLDEN_SECTIONS)]))
        generate_workup(db_session, c, llm, today=TODAY)
    versions = [w.version for w in db_session.scalars(
        select(Workup).where(Workup.company_id == c.id).order_by(Workup.version))]
    assert versions == [1, 2, 3]
    assert latest_published_workup(db_session, c.id).version == 3


def test_regen_debounce(db_session):
    c = make_company_with_metrics(db_session)
    assert should_regen(db_session, c.id) is True  # no workup yet
    llm = LlmClient(FakeAnthropic([json_response(GOLDEN_SECTIONS)]))
    generate_workup(db_session, c, llm, today=TODAY)
    now = datetime.now(timezone.utc)
    assert should_regen(db_session, c.id, now) is False  # within 6h
    assert should_regen(db_session, c.id, now + timedelta(hours=6, minutes=1)) is True


def test_material_change_detection():
    assert is_material_change({"facts_written": ["cash_and_equivalents"]}) is True
    assert is_material_change({"facts_written": ["revenue_quarter"]}) is False
    assert is_material_change({"facts_written": [], "inventory": True}) is True
    assert is_material_change({"facts_written": [], "dilutive": True}) is True
    assert is_material_change({"facts_written": []}) is False


def test_fact_sheet_contains_required_blocks(db_session):
    c = make_company_with_metrics(db_session)
    sheet = build_fact_sheet(db_session, c, TODAY)
    for key in ("company", "facts", "metrics", "inventory", "dilutive",
                "risk_shape", "score", "news", "price", "position"):
        assert key in sheet
    assert sheet["risk_shape"] == {"shape": "lottery", "rule": 2}
    assert sheet["price"]["last_close"] == 1.0
    # position seeded only for NICU/DRY in seeding; factory company has none
    assert sheet["position"] is None
