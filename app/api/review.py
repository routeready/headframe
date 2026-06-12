"""Review queue (§15, §17.2): low-confidence facts + failed-provenance workups.
Nothing with confidence < 0.6 becomes current without operator action."""
import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.serializers import num
from app.db import get_db
from app.models import Company, Document, ExtractedFact, Workup
from app.models.facts import FACT_TYPES
from app.models.queries import approve_fact, write_fact

router = APIRouter(prefix="/api", tags=["review"])


@router.get("/review")
def review_queue(db: Session = Depends(get_db)):
    facts = db.scalars(
        select(ExtractedFact).where(
            ExtractedFact.needs_review.is_(True),
            ExtractedFact.superseded_by.is_(None),
        )
    ).all()
    fact_rows = []
    for f in facts:
        company = db.get(Company, f.company_id)
        doc = db.get(Document, f.source_document_id)
        fact_rows.append(
            {
                "id": str(f.id), "company_id": str(f.company_id),
                "ticker": company.ticker if company else None,
                "fact_type": f.fact_type, "value": num(f.value_numeric),
                "unit": f.unit, "currency": f.currency,
                "as_of": f.as_of.isoformat(),
                "confidence": num(f.extraction_confidence),
                "source_document": {
                    "id": str(doc.id), "title": doc.title, "doc_type": doc.doc_type,
                } if doc else None,
            }
        )
    failed = db.scalars(
        select(Workup).where(Workup.status == "failed_provenance")
        .order_by(Workup.generated_at.desc())
    ).all()
    workup_rows = []
    for w in failed:
        company = db.get(Company, w.company_id)
        workup_rows.append(
            {
                "id": str(w.id), "company_id": str(w.company_id),
                "ticker": company.ticker if company else None,
                "version": w.version,
                "generated_at": w.generated_at.isoformat(),
            }
        )
    return {"facts": fact_rows, "failed_workups": workup_rows}


class ReviewAction(BaseModel):
    action: str  # approve | edit | reject
    value: float | None = None
    unit: str | None = None


@router.post("/review/facts/{fact_id}")
def review_fact(fact_id: uuid.UUID, payload: ReviewAction, db: Session = Depends(get_db)):
    fact = db.get(ExtractedFact, fact_id)
    if fact is None:
        raise HTTPException(status_code=404, detail="fact not found")
    if not fact.needs_review:
        raise HTTPException(status_code=409, detail="fact is not in the review queue")

    if payload.action == "approve":
        approve_fact(db, fact)  # method stays llm (§15)
        return {"id": str(fact.id), "action": "approved"}
    if payload.action == "edit":
        if payload.value is None:
            raise HTTPException(status_code=422, detail="edit requires a value")
        new = write_fact(
            db, company_id=fact.company_id, fact_type=fact.fact_type,
            value_numeric=Decimal(str(payload.value)),
            unit=payload.unit or fact.unit, currency=fact.currency,
            period_start=fact.period_start, period_end=fact.period_end,
            as_of=fact.as_of, source_document_id=fact.source_document_id,
            extraction_confidence=Decimal("1.0"), method="manual",
        )
        db.delete(fact)  # the parked LLM fact is replaced by the manual one
        db.flush()
        return {"id": str(new.id), "action": "edited"}
    if payload.action == "reject":
        db.delete(fact)  # discarded; document stays extracted (§17.2)
        db.flush()
        return {"id": str(fact_id), "action": "rejected"}
    raise HTTPException(status_code=422, detail="action must be approve, edit, or reject")


class ManualFact(BaseModel):
    company_id: uuid.UUID
    fact_type: str
    value: float
    unit: str
    currency: str | None = None
    as_of: date
    period_end: date | None = None


@router.post("/facts", status_code=201)
def manual_fact(payload: ManualFact, db: Session = Depends(get_db)):
    """Manual fact override (§17.1) — always supersedes, never edits in place."""
    if payload.fact_type not in FACT_TYPES:
        raise HTTPException(status_code=422, detail=f"unknown fact_type {payload.fact_type!r}")
    company = db.get(Company, payload.company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="company not found")
    from app.ingestion.documents import store_document

    doc = store_document(
        db, company, doc_type="other",
        content=f"manual fact {payload.fact_type} {payload.as_of} {uuid.uuid4()}".encode(),
        title="Manual fact entry", ingest_source="manual",
    )
    fact = write_fact(
        db, company_id=payload.company_id, fact_type=payload.fact_type,
        value_numeric=Decimal(str(payload.value)), unit=payload.unit,
        currency=payload.currency, as_of=payload.as_of, period_end=payload.period_end,
        source_document_id=doc.id, extraction_confidence=Decimal("1.0"),
        method="manual",
    )
    return {"id": str(fact.id), "fact_type": fact.fact_type, "method": fact.method}
