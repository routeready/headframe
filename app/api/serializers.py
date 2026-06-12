"""Shared response shaping."""
from decimal import Decimal

from sqlalchemy.orm import Session

from app.compute.refresh import latest_metrics
from app.ingestion.prices import latest_close
from app.models import Company, PriceEOD
from sqlalchemy import select


def num(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def metric_payload(row) -> dict | None:
    if row is None:
        return None
    return {
        "value": num(row.value),
        "value_text": row.value_text,
        "unit": row.unit,
        "status": row.status,
        "flags": (row.inputs or {}).get("flags", {}),
        "missing": (row.inputs or {}).get("missing"),
        "computed_at": row.computed_at.isoformat(),
    }


def one_day_move(session: Session, company_id) -> float | None:
    bars = session.scalars(
        select(PriceEOD)
        .where(PriceEOD.company_id == company_id)
        .order_by(PriceEOD.date.desc())
        .limit(2)
    ).all()
    if len(bars) < 2 or bars[1].close == 0:
        return None
    return float((bars[0].close - bars[1].close) / bars[1].close * 100)


def company_summary(session: Session, company: Company) -> dict:
    """Coverage-table row (§15 GET /api/companies, §16.2 dashboard)."""
    metrics = latest_metrics(session, company.id)
    basis_metric = (
        "ev_per_aueq_oz_mii" if company.commodity_basis == "precious" else "ev_per_cueq_lb_mii"
    )
    close = latest_close(session, company.id)
    stale = any(
        (row.inputs or {}).get("flags", {}).get("stale_inputs")
        for row in metrics.values()
    )
    from app.workup.publish import latest_published_workup

    workup = latest_published_workup(session, company.id)
    return {
        "id": str(company.id),
        "ticker": company.ticker,
        "exchange": company.exchange,
        "name": company.name,
        "stage": company.stage,
        "primary_commodity": company.primary_commodity,
        "commodity_basis": company.commodity_basis,
        "is_active": company.is_active,
        "last_close": num(close.close) if close else None,
        "last_close_date": close.date.isoformat() if close else None,
        "one_day_move_pct": one_day_move(session, company.id),
        "composite_score": metric_payload(metrics.get("composite_score")),
        "risk_shape": workup.risk_shape if workup else "unclassified",
        "runway_months": metric_payload(metrics.get("runway_months")),
        "ev_per_mii": metric_payload(metrics.get(basis_metric)),
        "stale_inputs": stale,
    }
