"""Fact sheet builder (§12.2) — the exact synthesis input, stored on the
workup row for reproducibility."""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.compute.classify_risk import classify_risk
from app.ingestion.prices import latest_close
from app.models import Company, Document, Position, PriceEOD
from app.compute.refresh import latest_metrics
from app.models.queries import current_dilutive, current_facts, current_inventory

NUMERIC_METRIC_KEYS = (
    "market_cap_basic", "market_cap_fd", "ev",
    "aueq_oz_pp", "aueq_oz_mi", "aueq_oz_mii",
    "cueq_lb_pp", "cueq_lb_mi", "cueq_lb_mii",
    "ev_per_aueq_oz_pp", "ev_per_aueq_oz_mi", "ev_per_aueq_oz_mii",
    "ev_per_cueq_lb_pp", "ev_per_cueq_lb_mi", "ev_per_cueq_lb_mii",
    "burn_q_avg", "runway_months", "itm_warrant_pct", "total_dilution_pct",
    "exercise_proceeds_itm", "warrant_cliff_days", "margin_at_spot",
    "aisc_vs_guidance", "peer_percentile_valuation",
)
SCORE_KEYS = (
    "subscore_valuation", "subscore_treasury", "subscore_structure",
    "subscore_operations", "composite_score",
)


def _num(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _doc_title(session: Session, doc_id) -> str | None:
    doc = session.get(Document, doc_id)
    return doc.title if doc else None


def compute_risk_shape_from_stored(session: Session, company: Company, metrics: dict):
    has_inventory = bool(current_inventory(session, company.id))
    mc_row = metrics.get("market_cap_basic")
    mc = mc_row.value if mc_row is not None and mc_row.status == "ok" else None
    cfo = sorted(
        current_facts(session, company.id, "cfo_quarter"),
        key=lambda f: f.period_end or f.as_of, reverse=True,
    )
    cfo_2q = sum(f.value_numeric for f in cfo[:2]) if len(cfo) >= 2 else None
    avg_row = metrics.get("aisc_vs_guidance")
    verdict = avg_row.value_text if avg_row is not None and avg_row.status == "ok" else None
    return classify_risk(company.stage, has_inventory, mc, cfo_2q, verdict)


def build_fact_sheet(session: Session, company: Company, today: date | None = None) -> dict:
    today = today or date.today()
    metrics = latest_metrics(session, company.id)

    facts = []
    for fact in current_facts(session, company.id):
        facts.append(
            {
                "fact_type": fact.fact_type,
                "value": _num(fact.value_numeric),
                "unit": fact.unit,
                "currency": fact.currency,
                "as_of": fact.as_of.isoformat(),
                "period_end": fact.period_end.isoformat() if fact.period_end else None,
                "source": _doc_title(session, fact.source_document_id),
                "method": fact.method,
                "confidence": _num(fact.extraction_confidence),
            }
        )

    metric_payload = {}
    for key in NUMERIC_METRIC_KEYS:
        row = metrics.get(key)
        if row is None:
            continue
        metric_payload[key] = {
            "value": _num(row.value),
            "value_text": row.value_text,
            "unit": row.unit,
            "status": row.status,
            "flags": (row.inputs or {}).get("flags", {}),
            "missing": (row.inputs or {}).get("missing"),
        }

    inventory = [
        {
            "project": r.project_name, "category": r.category, "metal": r.metal,
            "quantity": _num(r.quantity), "unit": r.unit,
            "grade": _num(r.grade), "grade_unit": r.grade_unit,
            "effective_date": r.effective_date.isoformat(),
            "source": _doc_title(session, r.source_document_id),
        }
        for r in current_inventory(session, company.id)
    ]
    dilutive = [
        {
            "kind": r.kind, "count": r.count, "strike": _num(r.strike),
            "strike_currency": r.strike_currency, "expiry": r.expiry.isoformat(),
            "as_of": r.as_of.isoformat(),
        }
        for r in current_dilutive(session, company.id)
    ]

    shape, rule = compute_risk_shape_from_stored(session, company, metrics)

    score = {}
    for key in SCORE_KEYS:
        row = metrics.get(key)
        score[key] = _num(row.value) if row is not None and row.status == "ok" else None

    # last 5 classified news events (§12.2)
    news_docs = session.scalars(
        select(Document)
        .where(
            Document.company_id == company.id,
            Document.doc_type == "news_release",
            Document.classification.is_not(None),
        )
        .order_by(Document.published_at.desc())
        .limit(5)
    ).all()
    news = [
        {
            "title": d.title,
            "published_at": d.published_at.isoformat() if d.published_at else None,
            **(d.classification or {}),
        }
        for d in news_docs
    ]

    close_row = latest_close(session, company.id)
    week52 = session.execute(
        select(PriceEOD.close)
        .where(PriceEOD.company_id == company.id, PriceEOD.date >= today - timedelta(days=365))
    ).scalars().all()
    price = {
        "last_close": _num(close_row.close) if close_row else None,
        "date": close_row.date.isoformat() if close_row else None,
        "week52_high": _num(max(week52)) if week52 else None,
        "week52_low": _num(min(week52)) if week52 else None,
        "currency": "CAD",
    }

    position_row = session.scalars(
        select(Position).where(Position.company_id == company.id)
    ).first()
    position = None
    if position_row is not None:
        market_value = pnl_abs = pnl_pct = None
        if (
            position_row.shares is not None
            and position_row.avg_cost is not None
            and close_row is not None
        ):
            market_value = position_row.shares * close_row.close
            cost = position_row.shares * position_row.avg_cost
            pnl_abs = market_value - cost
            pnl_pct = (pnl_abs / cost * 100) if cost else None
        position = {
            "shares": _num(position_row.shares),
            "avg_cost": _num(position_row.avg_cost),
            "cost_currency": position_row.cost_currency,
            "market_value": _num(market_value),
            "pnl_abs": _num(pnl_abs),
            "pnl_pct": _num(pnl_pct),
            "note": position_row.note,
        }

    return {
        "company": {
            "ticker": company.ticker, "exchange": company.exchange, "name": company.name,
            "stage": company.stage, "primary_commodity": company.primary_commodity,
            "commodity_basis": company.commodity_basis,
            "jurisdiction": company.jurisdiction,
        },
        "facts": facts,
        "metrics": metric_payload,
        "inventory": inventory,
        "dilutive": dilutive,
        "risk_shape": {"shape": shape, "rule": rule},
        "score": score,
        "news": news,
        "price": price,
        "position": position,
        "as_of": today.isoformat(),
    }
