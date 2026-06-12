"""Structured extraction (§10.1, §10.3, §10.4).

Flow: pending document → (a) classify (news) → (b) select text → (c) extract
structured JSON → (d) validate → write facts → mark extracted. Any step
failing twice → failed + review-queue surfacing. Budget exhaustion holds the
queue without consuming an attempt.
"""
import logging
from datetime import date
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.extraction import prompts
from app.extraction.classify import classify_news
from app.extraction.llm import BudgetExceededError, ExtractionCache, LlmClient
from app.extraction.schemas import (
    BalanceSheetExtract,
    CashFlowExtract,
    CostGuidanceExtract,
    DilutiveExtract,
    ResourceExtract,
)
from app.extraction.validate import (
    needs_review,
    validate_cash_or_debt,
    validate_cost_per_unit,
    validate_effective_date,
    validate_expiry,
    validate_grade,
    validate_resource_quantity,
    validate_shares_basic,
    validate_shares_fd,
)
from app.models import Company, Document
from app.models.queries import write_dilutive_rows, write_fact, write_inventory_rows
from app.tripwires.arming import ensure_default_tripwires

logger = logging.getLogger(__name__)

NI43101_SECTION_KEYWORDS = (
    "mineral resource",
    "mineral reserve",
    "summary",
    "economic analysis",
    "capital",
    "operating cost",
)
NI43101_PAGE_NEEDLES = ("Measured", "Indicated", "Inferred")
MDNA_PAGE_NEEDLES = ("outstanding share", "warrants", "cash flow")
NI43101_CAP = 60_000
MDNA_CAP = 40_000

SCHEMA_PROMPTS = {
    "BalanceSheetExtract": prompts.BALANCE_SHEET_USER,
    "CashFlowExtract": prompts.CASH_FLOW_USER,
    "ResourceExtract": prompts.RESOURCE_USER,
    "DilutiveExtract": prompts.DILUTIVE_USER,
    "CostGuidanceExtract": prompts.COST_GUIDANCE_USER,
}

# minimum confidence for tabular (inventory/dilutive) writes — below this the
# rows are dropped and logged; the operator enters them via the console editors
TABULAR_MIN_CONFIDENCE = 0.6


def select_text(doc: Document) -> str:
    """Section selection for large documents (§10.3) — never send whole PDFs."""
    path = Path(doc.local_path)
    if path.suffix.lower() != ".pdf":
        cap = NI43101_CAP if doc.doc_type == "ni43101" else MDNA_CAP
        return path.read_text(errors="replace")[:cap]

    import fitz

    with fitz.open(path) as pdf:
        if doc.doc_type == "ni43101":
            toc = pdf.get_toc()
            if toc:
                selected_pages: set[int] = set()
                spans = []  # (start_page, title) sorted
                for _level, title, page in toc:
                    spans.append((page - 1, title))
                spans.sort()
                for i, (start, title) in enumerate(spans):
                    if not any(k in title.lower() for k in NI43101_SECTION_KEYWORDS):
                        continue
                    end = spans[i + 1][0] if i + 1 < len(spans) else pdf.page_count
                    selected_pages.update(range(start, min(end, pdf.page_count)))
                text = "".join(
                    pdf[p].get_text() for p in sorted(selected_pages)
                )
                return text[:NI43101_CAP]
            # no TOC: pages 1–15 + any page containing Measured/Indicated/Inferred
            pages = set(range(min(15, pdf.page_count)))
            for p in range(pdf.page_count):
                page_text = pdf[p].get_text()
                if any(needle in page_text for needle in NI43101_PAGE_NEEDLES):
                    pages.add(p)
            return "".join(pdf[p].get_text() for p in sorted(pages))[:NI43101_CAP]

        # MD&A / financials: cap 40K from the start (front-loaded balance sheet)
        # plus pages containing share-data needles (tables sit at the back)
        full = [pdf[p].get_text() for p in range(pdf.page_count)]
        head = "".join(full)[:MDNA_CAP]
        extra_pages = [
            t for t in full if any(n in t.lower() for n in MDNA_PAGE_NEEDLES)
        ]
        return (head + "\n" + "\n".join(extra_pages))[: MDNA_CAP * 2]


def run_schema_extraction(
    session: Session,
    doc: Document,
    llm: LlmClient,
    schema_cls: type[BaseModel],
    cache: ExtractionCache,
    text: str,
) -> BaseModel:
    """One call per document per target schema, cached on
    (sha256, schema_name, model, prompt_version) (§10.4, §10.6)."""
    settings = get_settings()
    key = (doc.sha256, schema_cls.__name__, settings.MODEL_EXTRACT, prompts.PROMPT_VERSION)
    cached = cache.get(*key)
    if cached is not None:
        return schema_cls.model_validate(cached)
    raw = llm.call_json(
        session,
        purpose="extract",
        system=prompts.EXTRACT_SYSTEM,
        user=SCHEMA_PROMPTS[schema_cls.__name__].format(
            text=text, null_rule=prompts.NULL_RULE
        ),
        model=settings.MODEL_EXTRACT,
        max_tokens=4096,
        temperature=0.0,
        document_id=doc.id,
        company_id=doc.company_id,
    )
    try:
        result = schema_cls.model_validate(raw)
    except ValidationError as e:
        raise ValueError(f"{schema_cls.__name__} failed schema validation: {e}") from e
    cache.put(*key, value=result.model_dump(mode="json"))
    return result


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def _write_balance_sheet(session, company, doc, bs: BalanceSheetExtract) -> list[str]:
    if bs.as_of is None:
        logger.warning("extraction.skipped_fact doc=%s reason=no_as_of schema=BalanceSheet", doc.id)
        return []
    written = []
    currency = bs.currency or "CAD"
    shares_basic_val = _dec(bs.shares_basic.value) if bs.shares_basic else None

    if bs.shares_basic and validate_shares_basic(shares_basic_val):
        write_fact(
            session, company_id=company.id, fact_type="shares_basic",
            value_numeric=shares_basic_val, unit="shares", as_of=bs.as_of,
            source_document_id=doc.id,
            extraction_confidence=_dec(bs.shares_basic.confidence),
            needs_review=needs_review(bs.shares_basic.confidence),
        )
        written.append("shares_basic")
    if bs.shares_fd and validate_shares_fd(_dec(bs.shares_fd.value), shares_basic_val):
        write_fact(
            session, company_id=company.id, fact_type="shares_fd",
            value_numeric=_dec(bs.shares_fd.value), unit="shares", as_of=bs.as_of,
            source_document_id=doc.id,
            extraction_confidence=_dec(bs.shares_fd.confidence),
            needs_review=needs_review(bs.shares_fd.confidence),
        )
        written.append("shares_fd")
    for fact_type, field in (
        ("cash_and_equivalents", bs.cash_and_equivalents),
        ("total_debt", bs.total_debt),
    ):
        if field is None:
            continue  # absence ≠ 0 (§8)
        value = _dec(field.value)
        if not validate_cash_or_debt(fact_type, value):
            continue
        write_fact(
            session, company_id=company.id, fact_type=fact_type,
            value_numeric=value, unit=currency, currency=currency, as_of=bs.as_of,
            source_document_id=doc.id, extraction_confidence=_dec(field.confidence),
            needs_review=needs_review(field.confidence),
        )
        written.append(fact_type)
    return written


def _write_cash_flow(session, company, doc, cf: CashFlowExtract) -> list[str]:
    if cf.period_end is None:
        logger.warning("extraction.skipped_fact doc=%s reason=no_period_end schema=CashFlow", doc.id)
        return []
    written = []
    currency = cf.currency or "CAD"
    for fact_type, field in (
        ("cfo_quarter", cf.cfo_quarter),
        ("cfi_quarter", cf.cfi_quarter),
        ("revenue_quarter", cf.revenue_quarter),
    ):
        if field is None:
            continue
        write_fact(
            session, company_id=company.id, fact_type=fact_type,
            value_numeric=_dec(field.value), unit=currency, currency=currency,
            period_start=cf.period_start, period_end=cf.period_end,
            as_of=cf.period_end, source_document_id=doc.id,
            extraction_confidence=_dec(field.confidence),
            needs_review=needs_review(field.confidence),
        )
        written.append(fact_type)
    return written


def _write_resources(session, company, doc, res: ResourceExtract) -> bool:
    if not res.rows or res.effective_date is None:
        return False
    if res.confidence < TABULAR_MIN_CONFIDENCE:
        logger.warning(
            "extraction.low_confidence_tabular doc=%s schema=Resource conf=%s — dropped; "
            "use the inventory editor", doc.id, res.confidence,
        )
        return False
    if not validate_effective_date(res.effective_date):
        return False
    by_project: dict[str, list[dict]] = {}
    for row in res.rows:
        if row.category not in ("pp", "mi", "inferred"):
            logger.warning("extraction.range_reject field=category value=%s", row.category)
            continue
        if not validate_resource_quantity(_dec(row.quantity), row.unit):
            continue
        if row.grade is not None and not validate_grade(row.metal, _dec(row.grade), row.grade_unit):
            continue
        by_project.setdefault(row.project, []).append(
            {
                "category": row.category,
                "metal": row.metal,
                "quantity": _dec(row.quantity),
                "unit": row.unit,
                "grade": _dec(row.grade) if row.grade is not None else None,
                "grade_unit": row.grade_unit,
            }
        )
    wrote = False
    for project, rows in by_project.items():
        if rows:
            write_inventory_rows(
                session, company_id=company.id, project_name=project, rows=rows,
                effective_date=res.effective_date, source_document_id=doc.id,
            )
            wrote = True
    return wrote


def _write_dilutive(session, company, doc, dil: DilutiveExtract) -> bool:
    if not dil.rows or dil.as_of is None:
        return False
    if dil.confidence < TABULAR_MIN_CONFIDENCE:
        logger.warning(
            "extraction.low_confidence_tabular doc=%s schema=Dilutive conf=%s — dropped; "
            "use the dilutive editor", doc.id, dil.confidence,
        )
        return False
    rows = []
    for row in dil.rows:
        if row.kind not in ("warrant", "option"):
            logger.warning("extraction.range_reject field=kind value=%s", row.kind)
            continue
        if not validate_expiry(row.expiry):
            continue
        rows.append(
            {
                "kind": row.kind,
                "count": row.count,
                "strike": _dec(row.strike),
                "strike_currency": row.strike_currency,
                "expiry": row.expiry,
            }
        )
    if not rows:
        return False
    write_dilutive_rows(
        session, company_id=company.id, rows=rows, as_of=dil.as_of,
        source_document_id=doc.id,
    )
    return True


def _write_cost_guidance(session, company, doc, cg: CostGuidanceExtract) -> list[str]:
    written = []
    currency = cg.currency or "USD"
    basis_unit = "oz" if company.commodity_basis == "precious" else "lb"
    cost_unit = f"{currency}/{basis_unit}"

    for fact_type, field in (
        ("aisc_reported", cg.aisc_reported),
        ("cash_cost_reported", cg.cash_cost_reported),
    ):
        if field is None or cg.period_end is None:
            continue
        value = _dec(field.value)
        if not validate_cost_per_unit(fact_type, value, company.commodity_basis):
            continue
        write_fact(
            session, company_id=company.id, fact_type=fact_type,
            value_numeric=value, unit=cost_unit, currency=currency,
            period_start=cg.period_start, period_end=cg.period_end,
            as_of=cg.period_end, source_document_id=doc.id,
            extraction_confidence=_dec(field.confidence),
            needs_review=needs_review(field.confidence),
        )
        written.append(fact_type)

    if cg.production_reported is not None and cg.period_end is not None:
        write_fact(
            session, company_id=company.id, fact_type="production_reported",
            value_numeric=_dec(cg.production_reported.value), unit=basis_unit,
            period_start=cg.period_start, period_end=cg.period_end,
            as_of=cg.period_end, source_document_id=doc.id,
            extraction_confidence=_dec(cg.production_reported.confidence),
            needs_review=needs_review(cg.production_reported.confidence),
        )
        written.append("production_reported")

    if cg.guidance_fiscal_year is not None:
        fy_start = date(cg.guidance_fiscal_year, 1, 1)
        fy_end = date(cg.guidance_fiscal_year, 12, 31)
        for fact_type, field, unit in (
            ("aisc_guidance_low", cg.aisc_guidance_low, cost_unit),
            ("aisc_guidance_high", cg.aisc_guidance_high, cost_unit),
            ("production_guidance_low", cg.production_guidance_low, basis_unit),
            ("production_guidance_high", cg.production_guidance_high, basis_unit),
        ):
            if field is None:
                continue
            value = _dec(field.value)
            if fact_type.startswith("aisc") and not validate_cost_per_unit(
                fact_type, value, company.commodity_basis
            ):
                continue
            write_fact(
                session, company_id=company.id, fact_type=fact_type,
                value_numeric=value, unit=unit,
                currency=currency if fact_type.startswith("aisc") else None,
                period_start=fy_start, period_end=fy_end, as_of=fy_end,
                source_document_id=doc.id,
                extraction_confidence=_dec(field.confidence),
                needs_review=needs_review(field.confidence),
            )
            written.append(fact_type)
    return written


SCHEMAS_BY_DOC_TYPE = {
    "ni43101": ("ResourceExtract",),
    "mdna": ("BalanceSheetExtract", "CashFlowExtract", "DilutiveExtract", "CostGuidanceExtract"),
    "financials": ("BalanceSheetExtract", "CashFlowExtract"),
}


def process_document(
    session: Session,
    doc: Document,
    llm: LlmClient,
    cache: ExtractionCache | None = None,
) -> dict:
    """Process one pending document end to end. Returns a summary the worker
    uses to enqueue tripwire evaluations and workup regens."""
    cache = cache or ExtractionCache()
    company = session.get(Company, doc.company_id)
    summary: dict = {"facts_written": [], "inventory": False, "dilutive": False,
                     "classification": None}
    try:
        if doc.doc_type == "news_release":
            result = classify_news(session, doc, llm)
            summary["classification"] = result.model_dump(mode="json")
            doc.extraction_status = "extracted"
            session.flush()
            return summary

        schema_names = SCHEMAS_BY_DOC_TYPE.get(doc.doc_type)
        if schema_names is None:
            doc.extraction_status = "skipped"
            session.flush()
            return summary

        text = select_text(doc)
        for name in schema_names:
            if name == "CostGuidanceExtract" and company.stage == "explorer":
                continue  # cost/guidance only makes sense for producers/developers
            schema_cls = {
                "BalanceSheetExtract": BalanceSheetExtract,
                "CashFlowExtract": CashFlowExtract,
                "ResourceExtract": ResourceExtract,
                "DilutiveExtract": DilutiveExtract,
                "CostGuidanceExtract": CostGuidanceExtract,
            }[name]
            result = run_schema_extraction(session, doc, llm, schema_cls, cache, text)
            if isinstance(result, BalanceSheetExtract):
                summary["facts_written"] += _write_balance_sheet(session, company, doc, result)
            elif isinstance(result, CashFlowExtract):
                summary["facts_written"] += _write_cash_flow(session, company, doc, result)
            elif isinstance(result, ResourceExtract):
                summary["inventory"] = _write_resources(session, company, doc, result)
            elif isinstance(result, DilutiveExtract):
                summary["dilutive"] = _write_dilutive(session, company, doc, result)
            elif isinstance(result, CostGuidanceExtract):
                summary["facts_written"] += _write_cost_guidance(session, company, doc, result)

        doc.extraction_status = "extracted"
        # new guidance facts / dilutive data can arm TW-1 / TW-8 (§13.1)
        ensure_default_tripwires(session, company)
        session.flush()
        return summary
    except BudgetExceededError:
        raise  # queue holds; no attempt consumed (§10.6)
    except Exception:
        doc.extraction_attempts += 1
        doc.extraction_status = "failed" if doc.extraction_attempts >= 2 else "pending"
        session.flush()
        logger.exception(
            "extraction.failed doc=%s attempts=%d status=%s",
            doc.id, doc.extraction_attempts, doc.extraction_status,
        )
        return summary
