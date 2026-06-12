"""Daily and weekly digests (§13.4)."""
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.emailer.send import send_operator_email
from app.extraction.llm import llm_spend_24h
from app.ingestion.metals import MANUAL_STALE_DAYS, metal_staleness_days
from app.models import Alert, Company, Document, Position, PriceEOD, Tripwire, Workup

logger = logging.getLogger(__name__)


def render_daily_digest(session: Session) -> tuple[str, list[Alert]]:
    """Batched info alerts not yet emailed (§13.4). Returns (body, alerts)."""
    alerts = session.scalars(
        select(Alert)
        .where(Alert.severity == "info", Alert.emailed_at.is_(None))
        .order_by(Alert.created_at)
    ).all()
    if not alerts:
        return "", []
    lines = ["Info alerts since the last digest:", ""]
    for alert in alerts:
        company = session.get(Company, alert.company_id)
        lines.append(f"- [{company.ticker}] {alert.headline}")
        lines.append(f"  {alert.body.splitlines()[0] if alert.body else ''}")
    return "\n".join(lines), list(alerts)


def send_daily_digest(session: Session, send_email=send_operator_email) -> bool:
    body, alerts = render_daily_digest(session)
    if not alerts:
        return False
    sent = send_email(f"[{get_settings().APP_NAME}] Daily digest", body)
    if sent:
        now = datetime.now(timezone.utc)
        for alert in alerts:
            alert.emailed_at = now
        session.flush()
    return sent


def _seven_day_move(session: Session, company: Company) -> Decimal | None:
    bars = session.scalars(
        select(PriceEOD)
        .where(PriceEOD.company_id == company.id)
        .order_by(PriceEOD.date.desc())
        .limit(6)
    ).all()
    if len(bars) < 2 or bars[-1].close == 0:
        return None
    return ((bars[0].close - bars[-1].close) / bars[-1].close * 100).quantize(
        Decimal("0.1")
    )


def render_weekly_digest(session: Session) -> str:
    """New/updated workups, fired tripwires, biggest movers, portfolio P&L,
    data-health nags (§13.4)."""
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    lines = []

    workups = session.scalars(
        select(Workup).where(Workup.generated_at >= week_ago, Workup.status == "published")
    ).all()
    lines.append("== Workups published this week ==")
    if workups:
        for w in workups:
            company = session.get(Company, w.company_id)
            lines.append(f"- {company.ticker} v{w.version} ({w.risk_shape})")
    else:
        lines.append("(none)")

    fired = session.scalars(
        select(Tripwire).where(Tripwire.status == "fired", Tripwire.fired_at >= week_ago)
    ).all()
    lines.append("")
    lines.append("== Tripwires fired ==")
    if fired:
        for t in fired:
            company = session.get(Company, t.company_id)
            lines.append(f"- {company.ticker}: {t.label}")
    else:
        lines.append("(none)")

    companies = session.scalars(select(Company).where(Company.is_active.is_(True))).all()
    movers = []
    for company in companies:
        move = _seven_day_move(session, company)
        if move is not None:
            movers.append((move, company))
    movers.sort(key=lambda pair: abs(pair[0]), reverse=True)
    lines.append("")
    lines.append("== Biggest movers (5 trading days) ==")
    for move, company in movers[:5]:
        lines.append(f"- {company.ticker}: {move:+}%")
    if not movers:
        lines.append("(no price data)")

    positions = session.scalars(select(Position)).all()
    book = Decimal("0")
    pnl = Decimal("0")
    incomplete = 0
    for p in positions:
        if p.shares is None or p.avg_cost is None:
            incomplete += 1
            continue
        bar = session.scalars(
            select(PriceEOD).where(PriceEOD.company_id == p.company_id)
            .order_by(PriceEOD.date.desc()).limit(1)
        ).first()
        if bar is None:
            continue
        value = p.shares * bar.close
        book += value
        pnl += value - p.shares * p.avg_cost
    lines.append("")
    lines.append("== Portfolio ==")
    lines.append(f"Book value: ${book:,.0f} CAD · P&L: ${pnl:,.0f}")
    if incomplete:
        lines.append(f"({incomplete} position(s) awaiting shares/avg cost — complete in console)")

    lines.append("")
    lines.append("== Data health ==")
    nags = []
    nickel_stale = metal_staleness_days(session, "nickel")
    if nickel_stale is None or nickel_stale > MANUAL_STALE_DAYS:
        nags.append(
            f"- Nickel price is {'missing' if nickel_stale is None else f'{nickel_stale}d stale'} "
            "— enter it manually in the console (D-04)"
        )
    failed_docs = session.scalars(
        select(Document).where(Document.extraction_status == "failed")
    ).all()
    if failed_docs:
        nags.append(f"- {len(failed_docs)} document(s) failed extraction — see review queue")
    spend = llm_spend_24h(session)
    budget = Decimal(str(get_settings().LLM_DAILY_BUDGET_USD))
    if spend > budget * Decimal("0.8"):
        nags.append(f"- LLM spend ${spend} approaching the ${budget} daily budget")
    lines.extend(nags or ["(all green)"])

    return "\n".join(lines)


def send_weekly_digest(session: Session, send_email=send_operator_email) -> bool:
    body = render_weekly_digest(session)
    return send_email(f"[{get_settings().APP_NAME}] Weekly digest", body)
