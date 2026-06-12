"""Price persistence: backfill + daily upsert (§9.1)."""
import logging
import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.price_provider import Bar, PriceProvider
from app.models import Company, FxRate, PriceEOD

logger = logging.getLogger(__name__)


def upsert_bars(session: Session, company_id: uuid.UUID, bars: list[Bar]) -> int:
    """Idempotent insert keyed on (company_id, date)."""
    if not bars:
        return 0
    existing = set(
        session.scalars(
            select(PriceEOD.date).where(
                PriceEOD.company_id == company_id,
                PriceEOD.date.in_([b.date for b in bars]),
            )
        )
    )
    written = 0
    for b in bars:
        if b.date in existing:
            continue
        session.add(
            PriceEOD(
                company_id=company_id,
                date=b.date,
                open=b.open,
                high=b.high,
                low=b.low,
                close=b.close,
                volume=b.volume,
                currency="CAD",  # TSX/TSXV/CSE → CAD (§7.2)
            )
        )
        written += 1
    session.flush()
    return written


def backfill_company_prices(
    session: Session, provider: PriceProvider, company: Company, years: int = 3
) -> int:
    end = date.today()
    start = end - timedelta(days=365 * years)
    bars = provider.eod(company.yf_symbol, start, end)
    if not bars:
        logger.warning("prices.fetch_failed symbol=%s", company.yf_symbol)
        return 0
    return upsert_bars(session, company.id, bars)


def latest_close(session: Session, company_id: uuid.UUID) -> PriceEOD | None:
    return session.scalars(
        select(PriceEOD)
        .where(PriceEOD.company_id == company_id)
        .order_by(PriceEOD.date.desc())
        .limit(1)
    ).first()


def upsert_fx(session: Session, pair: str, day: date, rate) -> None:
    existing = session.scalars(
        select(FxRate).where(FxRate.pair == pair, FxRate.date == day)
    ).first()
    if existing is None:
        session.add(FxRate(pair=pair, date=day, rate=rate))
        session.flush()


def fx_rate_on(session: Session, day: date, pair: str = "USDCAD"):
    """FX close of `day`; if missing (weekend/holiday), most recent prior close (§9.1)."""
    row = session.scalars(
        select(FxRate)
        .where(FxRate.pair == pair, FxRate.date <= day)
        .order_by(FxRate.date.desc())
        .limit(1)
    ).first()
    return row.rate if row else None
