"""Shared test object factories."""
import hashlib
import uuid
from datetime import date
from decimal import Decimal

from app.models import Company, Document
from app.models.company import derive_commodity_basis


def make_company(session, ticker="TEST", exchange="TSXV", stage="explorer",
                 primary_commodity="gold", **kw) -> Company:
    company = Company(
        ticker=ticker,
        exchange=exchange,
        name=kw.pop("name", f"{ticker} Mining Corp."),
        stage=stage,
        primary_commodity=primary_commodity,
        commodity_basis=kw.pop("commodity_basis", derive_commodity_basis(primary_commodity)),
        jurisdiction=kw.pop("jurisdiction", "Ontario, Canada"),
        yf_symbol=kw.pop("yf_symbol", f"{ticker}.V"),
        newswire_query=kw.pop("newswire_query", f"{ticker} Mining"),
        **kw,
    )
    session.add(company)
    session.flush()
    return company


def make_document(session, company, doc_type="mdna", title="Q1 MD&A", **kw) -> Document:
    doc = Document(
        company_id=company.id,
        doc_type=doc_type,
        title=title,
        local_path=kw.pop("local_path", f"data/docs/{company.ticker}/{uuid.uuid4()}.pdf"),
        sha256=kw.pop("sha256", hashlib.sha256(uuid.uuid4().bytes).hexdigest()),
        ingest_source=kw.pop("ingest_source", "manual"),
        **kw,
    )
    session.add(doc)
    session.flush()
    return doc


def fact_kwargs(company, doc, **overrides) -> dict:
    base = dict(
        company_id=company.id,
        fact_type="cash_and_equivalents",
        value_numeric=Decimal("10000000"),
        unit="CAD",
        currency="CAD",
        as_of=date(2026, 3, 31),
        source_document_id=doc.id,
        extraction_confidence=Decimal("0.95"),
    )
    base.update(overrides)
    return base
