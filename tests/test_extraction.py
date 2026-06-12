import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.extraction import validate
from app.extraction.extract import process_document, run_schema_extraction
from app.extraction.llm import (
    BudgetExceededError,
    ExtractionCache,
    LlmClient,
    estimate_cost_usd,
    llm_spend_24h,
    parse_json_response,
)
from app.extraction.schemas import BalanceSheetExtract
from app.models import ExtractedFact, LlmCall, Tripwire
from app.models.queries import current_dilutive, current_inventory, latest_fact
from tests.fake_anthropic import FakeAnthropic, fenced_json_response, json_response
from tests.factories import make_company, make_document

FIXTURES = Path("tests/fixtures/llm")


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def make_doc_with_text(db_session, company, tmp_path, doc_type, text="fixture body", **kw):
    path = tmp_path / f"{doc_type}-{kw.get('title', 'doc')}.txt"
    path.write_text(text)
    return make_document(db_session, company, doc_type=doc_type, local_path=str(path), **kw)


# --- validation gates (§10.5): in-range pass + out-of-range reject ---

@pytest.mark.parametrize("value,ok", [
    (Decimal("1e6"), True), (Decimal("5e10"), True),
    (Decimal("999999"), False), (Decimal("6e10"), False),
])
def test_gate_shares_basic(value, ok):
    assert validate.validate_shares_basic(value) is ok


def test_gate_shares_fd():
    assert validate.validate_shares_fd(Decimal("2e8"), Decimal("1e8")) is True
    assert validate.validate_shares_fd(Decimal("9e7"), Decimal("1e8")) is False  # fd < basic


@pytest.mark.parametrize("value,ok", [
    (Decimal("0"), True), (Decimal("1e10"), True), (Decimal("-1"), False), (Decimal("2e10"), False),
])
def test_gate_cash_debt(value, ok):
    assert validate.validate_cash_or_debt("cash_and_equivalents", value) is ok


@pytest.mark.parametrize("value,basis,ok", [
    (Decimal("100"), "precious", True), (Decimal("10000"), "precious", True),
    (Decimal("99"), "precious", False), (Decimal("10001"), "precious", False),
    (Decimal("0.5"), "base", True), (Decimal("20"), "base", True),
    (Decimal("0.4"), "base", False), (Decimal("21"), "base", False),
])
def test_gate_cost_per_unit(value, basis, ok):
    assert validate.validate_cost_per_unit("aisc_reported", value, basis) is ok


@pytest.mark.parametrize("metal,grade,ok", [
    ("gold", Decimal("2.5"), True), ("gold", Decimal("101"), False), ("gold", Decimal("0"), False),
    ("nickel", Decimal("1.2"), True), ("nickel", Decimal("31"), False),
])
def test_gate_grade(metal, grade, ok):
    assert validate.validate_grade(metal, grade, None) is ok


@pytest.mark.parametrize("qty,unit,ok", [
    (Decimal("1e9"), "oz", True), (Decimal("1.1e9"), "oz", False), (Decimal("0"), "oz", False),
    (Decimal("1e11"), "lb", True), (Decimal("1.1e11"), "lb", False),
])
def test_gate_resource_quantity(qty, unit, ok):
    assert validate.validate_resource_quantity(qty, unit) is ok


def test_gate_expiry_and_effective_date():
    today = date(2026, 6, 12)
    assert validate.validate_expiry(today + timedelta(days=30), today) is True
    assert validate.validate_expiry(today - timedelta(days=400), today) is False
    assert validate.validate_expiry(today + timedelta(days=4000), today) is False
    assert validate.validate_effective_date(today, today) is True
    assert validate.validate_effective_date(today + timedelta(days=1), today) is False


# --- JSON parsing / cost ---

def test_parse_json_strips_code_fences():
    assert parse_json_response('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_response('{"a": 1}') == {"a": 1}


def test_estimate_cost_uses_model_rates():
    # haiku 4.5: $1/MTok in, $5/MTok out (D-05)
    cost = estimate_cost_usd("claude-haiku-4-5-20251001", 1_000_000, 1_000_000)
    assert cost == Decimal("6.0000")


# --- schema round-trips through process_document ---

def test_news_classification_round_trip(db_session, tmp_path):
    c = make_company(db_session, ticker="DRY", name="Dryden Gold Corp.")
    doc = make_doc_with_text(db_session, c, tmp_path, "news_release",
                             text="Dryden Gold intersects 14.6 g/t Au")
    llm = LlmClient(FakeAnthropic([json_response(fixture("classification_assay.json"))]))
    summary = process_document(db_session, doc, llm, ExtractionCache(tmp_path / "cache"))
    assert doc.extraction_status == "extracted"
    assert doc.classification["event_type"] == "assay"
    assert summary["classification"]["event_type"] == "assay"
    # ledger row written
    call = db_session.scalars(select(LlmCall)).one()
    assert call.purpose == "classify"
    assert call.est_cost_usd > 0


def test_financials_round_trip_writes_facts(db_session, tmp_path):
    c = make_company(db_session, ticker="DRY")
    doc = make_doc_with_text(db_session, c, tmp_path, "financials")
    llm = LlmClient(FakeAnthropic([
        json_response(fixture("balance_sheet.json")),
        json_response(fixture("cash_flow.json")),
    ]))
    summary = process_document(db_session, doc, llm, ExtractionCache(tmp_path / "cache"))
    assert doc.extraction_status == "extracted"
    assert set(summary["facts_written"]) == {
        "shares_basic", "shares_fd", "cash_and_equivalents", "total_debt",
        "cfo_quarter", "cfi_quarter",
    }
    cash = latest_fact(db_session, c.id, "cash_and_equivalents")
    assert cash.value_numeric == Decimal("12500000")
    assert cash.currency == "CAD"
    # extracted total_debt = 0 is a valid value (absence ≠ 0, §8)
    debt = latest_fact(db_session, c.id, "total_debt")
    assert debt.value_numeric == Decimal("0")


def test_mdna_round_trip_with_dilutive_and_guidance(db_session, tmp_path):
    c = make_company(db_session, ticker="WRLG", stage="producer", primary_commodity="gold")
    doc = make_doc_with_text(db_session, c, tmp_path, "mdna")
    llm = LlmClient(FakeAnthropic([
        json_response(fixture("balance_sheet.json")),
        json_response(fixture("cash_flow.json")),
        json_response(fixture("dilutive.json")),
        json_response(fixture("cost_guidance.json")),
    ]))
    summary = process_document(db_session, doc, llm, ExtractionCache(tmp_path / "cache"))
    assert summary["dilutive"] is True
    assert "aisc_reported" in summary["facts_written"]
    assert "aisc_guidance_high" in summary["facts_written"]
    assert "production_guidance_low" in summary["facts_written"]
    dil = current_dilutive(db_session, c.id)
    assert len(dil) == 2
    aisc = latest_fact(db_session, c.id, "aisc_reported")
    assert aisc.unit == "USD/oz"
    # guidance facts + dilutive data now arm TW-1 and TW-8 (§13.1)
    tw_types = {t.tw_type for t in db_session.scalars(
        select(Tripwire).where(Tripwire.company_id == c.id))}
    assert "guidance_breach" in tw_types
    assert "warrant_cliff" in tw_types


def test_ni43101_round_trip_writes_inventory(db_session, tmp_path):
    c = make_company(db_session, ticker="DRY")
    doc = make_doc_with_text(db_session, c, tmp_path, "ni43101")
    llm = LlmClient(FakeAnthropic([json_response(fixture("resource.json"))]))
    summary = process_document(db_session, doc, llm, ExtractionCache(tmp_path / "cache"))
    assert summary["inventory"] is True
    inv = current_inventory(db_session, c.id)
    assert len(inv) == 2
    assert {r.category for r in inv} == {"mi", "inferred"}


def test_low_confidence_routes_to_review(db_session, tmp_path):
    c = make_company(db_session, ticker="DRY")
    doc = make_doc_with_text(db_session, c, tmp_path, "financials")
    llm = LlmClient(FakeAnthropic([
        json_response(fixture("balance_sheet_low_conf.json")),
        json_response(fixture("cash_flow.json")),
    ]))
    process_document(db_session, doc, llm, ExtractionCache(tmp_path / "cache"))
    cash_rows = db_session.scalars(select(ExtractedFact).where(
        ExtractedFact.fact_type == "cash_and_equivalents")).all()
    assert len(cash_rows) == 1
    assert cash_rows[0].needs_review is True  # conf 0.45 < 0.6 → parked (§10.5)
    assert latest_fact(db_session, c.id, "cash_and_equivalents") is None  # not current
    assert latest_fact(db_session, c.id, "shares_basic") is not None  # conf 0.97 current


def test_cache_hit_makes_zero_client_calls(db_session, tmp_path):
    c = make_company(db_session, ticker="DRY")
    doc = make_doc_with_text(db_session, c, tmp_path, "financials")
    cache = ExtractionCache(tmp_path / "cache")
    fake = FakeAnthropic([
        json_response(fixture("balance_sheet.json")),
        json_response(fixture("cash_flow.json")),
    ])
    process_document(db_session, doc, LlmClient(fake), cache)
    assert len(fake.calls) == 2

    # re-queue the same document content: identical (sha256, schema, model,
    # prompt_version) → served from cache, zero client calls
    fake2 = FakeAnthropic([])
    doc.extraction_status = "pending"
    process_document(db_session, doc, LlmClient(fake2), cache)
    assert len(fake2.calls) == 0
    assert doc.extraction_status == "extracted"


def test_budget_pause_holds_queue(db_session, tmp_path):
    c = make_company(db_session, ticker="DRY")
    doc = make_doc_with_text(db_session, c, tmp_path, "financials")
    # ledger already over the $10 default budget
    db_session.add(LlmCall(purpose="extract", model="claude-haiku-4-5-20251001",
                           input_tokens=1, output_tokens=1,
                           est_cost_usd=Decimal("11.00")))
    db_session.flush()
    assert llm_spend_24h(db_session) > Decimal("10")

    llm = LlmClient(FakeAnthropic([json_response(fixture("balance_sheet.json"))]))
    with pytest.raises(BudgetExceededError):
        process_document(db_session, doc, llm, ExtractionCache(tmp_path / "cache"))
    # queue holds: document still pending, no attempt consumed
    assert doc.extraction_status == "pending"
    assert doc.extraction_attempts == 0


def test_failure_twice_marks_failed(db_session, tmp_path):
    c = make_company(db_session, ticker="DRY")
    doc = make_doc_with_text(db_session, c, tmp_path, "financials")
    cache = ExtractionCache(tmp_path / "cache")

    bad = lambda kwargs: "this is not JSON"  # noqa: E731
    process_document(db_session, doc, LlmClient(FakeAnthropic(bad)), cache)
    assert doc.extraction_status == "pending"
    assert doc.extraction_attempts == 1

    process_document(db_session, doc, LlmClient(FakeAnthropic(bad)), cache)
    assert doc.extraction_status == "failed"
    assert doc.extraction_attempts == 2


def test_fenced_json_response_parses(db_session, tmp_path):
    c = make_company(db_session, ticker="DRY", name="Dryden Gold Corp.")
    doc = make_doc_with_text(db_session, c, tmp_path, "news_release")
    llm = LlmClient(FakeAnthropic([fenced_json_response(fixture("classification_assay.json"))]))
    process_document(db_session, doc, llm, ExtractionCache(tmp_path / "cache"))
    assert doc.classification["event_type"] == "assay"
