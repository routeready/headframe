import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Alert, Company

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


@router.get("")
def list_alerts(unread: bool = False, limit: int = 100, db: Session = Depends(get_db)):
    stmt = select(Alert).order_by(Alert.created_at.desc()).limit(limit)
    if unread:
        stmt = stmt.where(Alert.read_at.is_(None))
    rows = db.scalars(stmt).all()
    out = []
    for a in rows:
        company = db.get(Company, a.company_id)
        out.append(
            {
                "id": str(a.id), "company_id": str(a.company_id),
                "ticker": company.ticker if company else None,
                "headline": a.headline, "body": a.body, "severity": a.severity,
                "created_at": a.created_at.isoformat(),
                "emailed_at": a.emailed_at.isoformat() if a.emailed_at else None,
                "read_at": a.read_at.isoformat() if a.read_at else None,
            }
        )
    return out


@router.post("/{alert_id}/read")
def mark_read(alert_id: uuid.UUID, db: Session = Depends(get_db)):
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="alert not found")
    alert.read_at = datetime.now(timezone.utc)
    db.flush()
    return {"id": str(alert.id), "read_at": alert.read_at.isoformat()}


@router.post("/read-all")
def mark_all_read(db: Session = Depends(get_db)):
    result = db.execute(
        update(Alert).where(Alert.read_at.is_(None)).values(read_at=datetime.now(timezone.utc))
    )
    db.flush()
    return {"marked": result.rowcount or 0}
