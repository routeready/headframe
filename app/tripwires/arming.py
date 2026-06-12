"""Default tripwire arming per §13.1. Idempotent — safe to call after seed,
after fact writes, and after dilutive writes."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, Tripwire
from app.models.queries import current_dilutive, latest_fact

DEFAULT_PARAMS = {
    "price_move": {"pct": 15},
    "volume_spike": {"mult": 4},
    "runway_low": {"months": 6},
    "warrant_cliff": {"days": 60},
}

LABELS = {
    "guidance_breach": "AISC above guidance",
    "financing_announced": "Financing announced",
    "assay_release": "Assay results released",
    "resource_update": "Resource estimate update",
    "price_move": "1-day price move",
    "volume_spike": "Volume spike",
    "runway_low": "Cash runway low",
    "warrant_cliff": "ITM warrant expiry approaching",
}


def _has(session: Session, company_id, tw_type: str) -> bool:
    return (
        session.scalars(
            select(Tripwire).where(
                Tripwire.company_id == company_id, Tripwire.tw_type == tw_type
            )
        ).first()
        is not None
    )


def _arm(session: Session, company: Company, tw_type: str) -> None:
    if _has(session, company.id, tw_type):
        return
    session.add(
        Tripwire(
            company_id=company.id,
            tw_type=tw_type,
            params=DEFAULT_PARAMS.get(tw_type, {}),
            label=LABELS[tw_type],
            status="armed",
            created_by="system",
        )
    )
    session.flush()


def ensure_default_tripwires(session: Session, company: Company) -> None:
    _arm(session, company, "financing_announced")  # TW-2: all
    _arm(session, company, "resource_update")  # TW-4: all
    _arm(session, company, "price_move")  # TW-5: all
    _arm(session, company, "volume_spike")  # TW-6: all
    if company.stage in ("explorer", "developer"):
        _arm(session, company, "assay_release")  # TW-3
        _arm(session, company, "runway_low")  # TW-7
    # TW-1: every producer with guidance facts
    if company.stage == "producer" and latest_fact(session, company.id, "aisc_guidance_high"):
        _arm(session, company, "guidance_breach")
    # TW-8: where dilutive data exists
    if current_dilutive(session, company.id):
        _arm(session, company, "warrant_cliff")
