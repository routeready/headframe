import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_company
from app.db import get_db
from app.models import Company, Tripwire

router = APIRouter(prefix="/api", tags=["tripwires"])


def _tw_payload(t: Tripwire) -> dict:
    return {
        "id": str(t.id), "company_id": str(t.company_id), "tw_type": t.tw_type,
        "label": t.label, "status": t.status, "params": t.params,
        "fired_at": t.fired_at.isoformat() if t.fired_at else None,
        "evidence": t.evidence, "created_by": t.created_by,
    }


@router.get("/companies/{company_id}/tripwires")
def list_tripwires(company: Company = Depends(get_company), db: Session = Depends(get_db)):
    rows = db.scalars(select(Tripwire).where(Tripwire.company_id == company.id)).all()
    return [_tw_payload(t) for t in rows]


class TripwireCreate(BaseModel):
    keyword: str
    label: str | None = None


@router.post("/companies/{company_id}/tripwires", status_code=201)
def create_custom_tripwire(
    payload: TripwireCreate,
    company: Company = Depends(get_company),
    db: Session = Depends(get_db),
):
    """TW-9 custom_keyword — operator-created only (§13.1)."""
    tw = Tripwire(
        company_id=company.id,
        tw_type="custom_keyword",
        params={"keyword": payload.keyword},
        label=payload.label or f"Keyword: {payload.keyword}",
        status="armed",
        created_by="operator",
    )
    db.add(tw)
    db.flush()
    return _tw_payload(tw)


class TripwirePatch(BaseModel):
    status: str | None = None  # armed (re-arm) | disabled
    params: dict | None = None


@router.patch("/tripwires/{tripwire_id}")
def patch_tripwire(
    tripwire_id: uuid.UUID, payload: TripwirePatch, db: Session = Depends(get_db)
):
    tw = db.get(Tripwire, tripwire_id)
    if tw is None:
        raise HTTPException(status_code=404, detail="tripwire not found")
    if payload.status is not None:
        if payload.status not in ("armed", "disabled"):
            raise HTTPException(status_code=422, detail="status must be armed or disabled")
        tw.status = payload.status
        if payload.status == "armed":
            tw.fired_at = None
            tw.evidence = None
    if payload.params is not None:
        tw.params = payload.params
    db.flush()
    return _tw_payload(tw)
