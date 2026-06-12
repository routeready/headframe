"""Alert creation + dispatch (§13.3–13.4).

Event-driven, not polled: each pipeline stage calls the evaluate_* entry point
for the tripwires its outputs can affect — price job → TW-5/6; fact writes →
TW-1/7/8; news classification → TW-2/3/4/9; document ingest (ni43101) → TW-4.

After firing, a tripwire stays `fired` until the operator re-arms or disables
it (no auto-rearm in v1, §7.11). Material alerts (TW-1/2/4/7) email
immediately; info alerts batch into the daily digest.
"""
import logging
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.emailer.send import alert_subject, send_operator_email
from app.models import Alert, Company, Document, PriceEOD, Tripwire
from app.models.queries import latest_fact
from app.tripwires import rules

logger = logging.getLogger(__name__)

MATERIAL_TYPES = {"guidance_breach", "financing_announced", "resource_update", "runway_low"}


def _armed(session: Session, company_id, tw_type: str) -> list[Tripwire]:
    return list(
        session.scalars(
            select(Tripwire).where(
                Tripwire.company_id == company_id,
                Tripwire.tw_type == tw_type,
                Tripwire.status == "armed",
            )
        )
    )


def fire_tripwire(
    session: Session,
    tripwire: Tripwire,
    company: Company,
    evidence: dict,
    headline: str,
    body: str,
    send_email=send_operator_email,
) -> Alert:
    tripwire.status = "fired"
    tripwire.fired_at = datetime.now(timezone.utc)
    tripwire.evidence = evidence
    severity = "material" if tripwire.tw_type in MATERIAL_TYPES else "info"
    alert = Alert(
        tripwire_id=tripwire.id,
        company_id=company.id,
        headline=headline,
        body=body,
        severity=severity,
    )
    session.add(alert)
    session.flush()
    if severity == "material":
        sent = send_email(alert_subject(company.ticker, tripwire.label), body)
        if sent:
            alert.emailed_at = datetime.now(timezone.utc)
            session.flush()
    return alert


def evaluate_price_tripwires(
    session: Session, company: Company, send_email=send_operator_email
) -> list[Alert]:
    """TW-5 price_move, TW-6 volume_spike — after the daily price job."""
    bars = session.scalars(
        select(PriceEOD)
        .where(PriceEOD.company_id == company.id)
        .order_by(PriceEOD.date.desc())
        .limit(31)
    ).all()
    alerts: list[Alert] = []
    if len(bars) < 2:
        return alerts
    last, prev = bars[0], bars[1]

    for tw in _armed(session, company.id, "price_move"):
        fired, evidence = rules.eval_price_move(
            prev.close, last.close, tw.params.get("pct", 15)
        )
        if fired:
            alerts.append(fire_tripwire(
                session, tw, company, evidence,
                headline=f"{company.ticker} moved {evidence['change_pct']}% on the day",
                body=(f"{company.name} ({company.ticker}) closed {last.close} vs "
                      f"{prev.close} prior — a {evidence['change_pct']}% move "
                      f"on {last.date.isoformat()}."),
                send_email=send_email,
            ))

    trailing = [b.volume for b in bars[1:31] if b.volume is not None]
    trailing_avg = (
        Decimal(sum(trailing)) / Decimal(len(trailing)) if trailing else None
    )
    for tw in _armed(session, company.id, "volume_spike"):
        fired, evidence = rules.eval_volume_spike(
            last.volume, trailing_avg, tw.params.get("mult", 4)
        )
        if fired:
            alerts.append(fire_tripwire(
                session, tw, company, evidence,
                headline=f"{company.ticker} volume spike: {last.volume:,}",
                body=(f"{company.name} traded {last.volume:,} shares on "
                      f"{last.date.isoformat()} vs a 30-day average of "
                      f"{evidence['trailing_30d_avg']}."),
                send_email=send_email,
            ))
    return alerts


def evaluate_fact_tripwires(
    session: Session, company: Company, metrics: dict | None = None,
    send_email=send_operator_email,
) -> list[Alert]:
    """TW-1 guidance_breach, TW-7 runway_low, TW-8 warrant_cliff — after fact
    writes (and the compute refresh they trigger). `metrics` is the
    compute_company_metrics result dict when available."""
    from app.compute.refresh import latest_metrics

    alerts: list[Alert] = []
    aisc = latest_fact(session, company.id, "aisc_reported")
    guidance_high = latest_fact(session, company.id, "aisc_guidance_high")
    for tw in _armed(session, company.id, "guidance_breach"):
        fired, evidence = rules.eval_guidance_breach(
            aisc.value_numeric if aisc else None,
            guidance_high.value_numeric if guidance_high else None,
        )
        if fired:
            alerts.append(fire_tripwire(
                session, tw, company, evidence,
                headline=f"{company.ticker} AISC printed above guidance",
                body=(f"{company.name} reported AISC {evidence['aisc_reported']} vs "
                      f"guidance high {evidence['aisc_guidance_high']}."),
                send_email=send_email,
            ))

    stored = metrics
    if stored is None:
        rows = latest_metrics(session, company.id)
        stored = {
            k: type("R", (), {
                "value": r.value, "ok": r.status == "ok",
                "flags": (r.inputs or {}).get("flags", {}),
            })()
            for k, r in rows.items()
        }

    runway = stored.get("runway_months")
    for tw in _armed(session, company.id, "runway_low"):
        fired, evidence = rules.eval_runway_low(
            runway.value if runway is not None and runway.ok else None,
            tw.params.get("months", 6),
            bool(runway.flags.get("self_funding")) if runway is not None else False,
        )
        if fired:
            alerts.append(fire_tripwire(
                session, tw, company, evidence,
                headline=f"{company.ticker} runway below {tw.params.get('months', 6)} months",
                body=(f"{company.name} computed cash runway is "
                      f"{evidence['runway_months']} months."),
                send_email=send_email,
            ))

    cliff = stored.get("warrant_cliff_days")
    for tw in _armed(session, company.id, "warrant_cliff"):
        fired, evidence = rules.eval_warrant_cliff(
            cliff.value if cliff is not None and cliff.ok else None,
            tw.params.get("days", 60),
        )
        if fired:
            alerts.append(fire_tripwire(
                session, tw, company, evidence,
                headline=f"{company.ticker} ITM warrants expire in {evidence['warrant_cliff_days']} days",
                body=(f"{company.name} has in-the-money warrants expiring within "
                      f"{tw.params.get('days', 60)} days."),
                send_email=send_email,
            ))
    return alerts


def evaluate_news_tripwires(
    session: Session, company: Company, doc: Document,
    send_email=send_operator_email,
) -> list[Alert]:
    """TW-2/3/4/9 — after news classification."""
    classification = doc.classification or {}
    event_type = classification.get("event_type")
    summary = classification.get("summary", doc.title)
    alerts: list[Alert] = []

    for tw_type, wanted in (
        ("financing_announced", "financing"),
        ("assay_release", "assay"),
        ("resource_update", "resource_update"),
    ):
        for tw in _armed(session, company.id, tw_type):
            fired, evidence = rules.eval_news_type(event_type, wanted)
            if fired:
                evidence["document_id"] = str(doc.id)
                alerts.append(fire_tripwire(
                    session, tw, company, evidence,
                    headline=f"{company.ticker}: {doc.title}",
                    body=summary,
                    send_email=send_email,
                ))

    try:
        text = Path(doc.local_path).read_text(errors="replace")
    except OSError:
        text = doc.title
    for tw in _armed(session, company.id, "custom_keyword"):
        fired, evidence = rules.eval_custom_keyword(
            f"{doc.title}\n{text}", tw.params.get("keyword")
        )
        if fired:
            evidence["document_id"] = str(doc.id)
            alerts.append(fire_tripwire(
                session, tw, company, evidence,
                headline=f"{company.ticker}: keyword '{tw.params['keyword']}' matched",
                body=f"{doc.title}\n\n{summary}",
                send_email=send_email,
            ))
    return alerts


def evaluate_document_tripwires(
    session: Session, company: Company, doc: Document,
    send_email=send_operator_email,
) -> list[Alert]:
    """TW-4 document path — a new NI 43-101 ingested."""
    alerts: list[Alert] = []
    for tw in _armed(session, company.id, "resource_update"):
        fired, evidence = rules.eval_resource_doc_ingest(doc.doc_type)
        if fired:
            evidence["document_id"] = str(doc.id)
            alerts.append(fire_tripwire(
                session, tw, company, evidence,
                headline=f"{company.ticker}: new NI 43-101 ingested",
                body=f"A new technical report was ingested: {doc.title}",
                send_email=send_email,
            ))
    return alerts
