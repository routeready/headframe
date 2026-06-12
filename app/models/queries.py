"""Supersede-chain helpers (§7.6–7.8, §17.1).

A "current" row is one with superseded_by IS NULL. Facts additionally require
needs_review = false to be current (§10.5). Manual overrides always supersede,
never edit in place.
"""
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, DilutiveSecurity, ExtractedFact, MineralInventory


def current_facts(
    session: Session, company_id: uuid.UUID, fact_type: str | None = None
) -> list[ExtractedFact]:
    stmt = select(ExtractedFact).where(
        ExtractedFact.company_id == company_id,
        ExtractedFact.superseded_by.is_(None),
        ExtractedFact.needs_review.is_(False),
    )
    if fact_type is not None:
        stmt = stmt.where(ExtractedFact.fact_type == fact_type)
    return list(session.scalars(stmt.order_by(ExtractedFact.as_of)))


def latest_fact(
    session: Session, company_id: uuid.UUID, fact_type: str
) -> ExtractedFact | None:
    facts = current_facts(session, company_id, fact_type)
    return facts[-1] if facts else None


def write_fact(
    session: Session,
    *,
    company_id: uuid.UUID,
    fact_type: str,
    value_numeric: Decimal,
    unit: str,
    as_of: date,
    source_document_id: uuid.UUID,
    extraction_confidence: Decimal,
    currency: str | None = None,
    period_start: date | None = None,
    period_end: date | None = None,
    method: str = "llm",
    needs_review: bool = False,
) -> ExtractedFact:
    """Write a fact, superseding the current fact for (company, fact_type, period_end).

    One *current* fact per (company_id, fact_type, period_end) — enforced here
    via the supersede chain, not a DB constraint (§7.6). Facts parked in review
    (needs_review=true) do not supersede anything until approved.
    """
    new = ExtractedFact(
        company_id=company_id,
        fact_type=fact_type,
        value_numeric=value_numeric,
        unit=unit,
        currency=currency,
        period_start=period_start,
        period_end=period_end,
        as_of=as_of,
        source_document_id=source_document_id,
        extraction_confidence=extraction_confidence,
        method=method,
        needs_review=needs_review,
    )
    session.add(new)
    session.flush()
    if not needs_review:
        prior = session.scalars(
            select(ExtractedFact).where(
                ExtractedFact.company_id == company_id,
                ExtractedFact.fact_type == fact_type,
                ExtractedFact.period_end == period_end,
                ExtractedFact.superseded_by.is_(None),
                ExtractedFact.id != new.id,
            )
        ).all()
        for row in prior:
            row.superseded_by = new.id
    return new


def approve_fact(session: Session, fact: ExtractedFact) -> ExtractedFact:
    """Review-queue approve (§17.2): flips a parked fact current, superseding priors."""
    fact.needs_review = False
    prior = session.scalars(
        select(ExtractedFact).where(
            ExtractedFact.company_id == fact.company_id,
            ExtractedFact.fact_type == fact.fact_type,
            ExtractedFact.period_end == fact.period_end,
            ExtractedFact.superseded_by.is_(None),
            ExtractedFact.needs_review.is_(False),
            ExtractedFact.id != fact.id,
        )
    ).all()
    for row in prior:
        row.superseded_by = fact.id
    session.flush()
    return fact


def current_inventory(session: Session, company_id: uuid.UUID) -> list[MineralInventory]:
    return list(
        session.scalars(
            select(MineralInventory).where(
                MineralInventory.company_id == company_id,
                MineralInventory.superseded_by.is_(None),
            )
        )
    )


def write_inventory_rows(
    session: Session,
    *,
    company_id: uuid.UUID,
    project_name: str,
    rows: list[dict],
    effective_date: date,
    source_document_id: uuid.UUID,
) -> list[MineralInventory]:
    """A new resource estimate supersedes ALL prior rows for (company, project) (§7.7)."""
    new_rows = [
        MineralInventory(
            company_id=company_id,
            project_name=project_name,
            effective_date=effective_date,
            source_document_id=source_document_id,
            **row,
        )
        for row in rows
    ]
    session.add_all(new_rows)
    session.flush()
    marker = new_rows[0].id if new_rows else None
    prior = session.scalars(
        select(MineralInventory).where(
            MineralInventory.company_id == company_id,
            MineralInventory.project_name == project_name,
            MineralInventory.superseded_by.is_(None),
            MineralInventory.id.notin_([r.id for r in new_rows]),
        )
    ).all()
    for row in prior:
        row.superseded_by = marker
    return new_rows


def current_dilutive(session: Session, company_id: uuid.UUID) -> list[DilutiveSecurity]:
    return list(
        session.scalars(
            select(DilutiveSecurity).where(
                DilutiveSecurity.company_id == company_id,
                DilutiveSecurity.superseded_by.is_(None),
            )
        )
    )


def write_dilutive_rows(
    session: Session,
    *,
    company_id: uuid.UUID,
    rows: list[dict],
    as_of: date,
    source_document_id: uuid.UUID,
) -> list[DilutiveSecurity]:
    """A new dilutive-securities snapshot supersedes all prior rows for the company."""
    new_rows = [
        DilutiveSecurity(
            company_id=company_id,
            as_of=as_of,
            source_document_id=source_document_id,
            **row,
        )
        for row in rows
    ]
    session.add_all(new_rows)
    session.flush()
    marker = new_rows[0].id if new_rows else None
    prior = session.scalars(
        select(DilutiveSecurity).where(
            DilutiveSecurity.company_id == company_id,
            DilutiveSecurity.superseded_by.is_(None),
            DilutiveSecurity.id.notin_([r.id for r in new_rows]),
        )
    ).all()
    for row in prior:
        row.superseded_by = marker
    return new_rows
