"""System health, manual metals entry, email kill switch, job history (§15)."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.serializers import num
from app.config import get_settings
from app.db import get_db
from app.emailer.send import email_killed, set_email_kill_switch
from app.extraction.llm import budget_exceeded, llm_spend_24h
from app.ingestion.metals import (
    MANUAL_STALE_DAYS,
    METAL_UNITS,
    metal_staleness_days,
    record_manual_metal,
)
from app.models import JobRun

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/system")
def system_health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:  # noqa: BLE001
        db_ok = False

    last_runs: dict[str, dict] = {}
    for run in db.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(200)):
        if run.job_name not in last_runs:
            last_runs[run.job_name] = {
                "status": run.status,
                "started_at": run.started_at.isoformat(),
                "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            }

    metals = {}
    for metal in METAL_UNITS:
        staleness = metal_staleness_days(db, metal)
        metals[metal] = {
            "staleness_days": staleness,
            "stale": staleness is None or staleness > MANUAL_STALE_DAYS,
        }

    settings = get_settings()
    return {
        "db_ok": db_ok,
        "jobs": last_runs,
        "llm": {
            "spend_24h_usd": num(llm_spend_24h(db)),
            "budget_usd": settings.LLM_DAILY_BUDGET_USD,
            "budget_exceeded": budget_exceeded(db),
        },
        "email_kill_switch": email_killed(),
        "metals": metals,
    }


@router.post("/system/email-kill-switch")
def toggle_kill_switch():
    new_state = not email_killed()
    set_email_kill_switch(new_state)
    return {"email_kill_switch": new_state}


class ManualMetal(BaseModel):
    metal: str
    price_usd: float
    as_of: date


@router.post("/metals", status_code=201)
def manual_metal(payload: ManualMetal, db: Session = Depends(get_db)):
    """Manual metals entry (§9.2 nickel path, D-04)."""
    if payload.metal not in METAL_UNITS:
        raise HTTPException(status_code=422, detail=f"unknown metal {payload.metal!r}")
    row = record_manual_metal(
        db, payload.metal, Decimal(str(payload.price_usd)), payload.as_of
    )
    return {
        "metal": row.metal, "date": row.date.isoformat(),
        "price_usd": num(row.price_usd), "unit": row.unit, "manual": True,
    }


@router.get("/jobs")
def job_history(limit: int = 50, db: Session = Depends(get_db)):
    runs = db.scalars(
        select(JobRun).order_by(JobRun.started_at.desc()).limit(min(limit, 200))
    ).all()
    return [
        {
            "job_name": r.job_name, "status": r.status,
            "started_at": r.started_at.isoformat(),
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "detail": r.detail,
        }
        for r in runs
    ]
