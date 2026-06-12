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


def pull_daily_prices(
    session: Session, provider: PriceProvider, lookback_days: int = 7
) -> dict[uuid.UUID, list[Bar]]:
    """Daily EOD pull for all active companies. Returns new bars per company so
    the caller can enqueue TW-5/6 evaluations (§13.3, §14).

    A failed pull for one company logs prices.fetch_failed and the previous
    close stays current — the §11.2 staleness flag covers prolonged gaps.
    """
    end = date.today()
    start = end - timedelta(days=lookback_days)
    new_bars: dict[uuid.UUID, list[Bar]] = {}
    companies = session.scalars(select(Company).where(Company.is_active.is_(True))).all()
    for company in companies:
        try:
            bars = provider.eod(company.yf_symbol, start, end)
        except Exception:  # noqa: BLE001
            logger.warning("prices.fetch_failed symbol=%s", company.yf_symbol)
            continue
        existing = set(
            session.scalars(
                select(PriceEOD.date).where(
                    PriceEOD.company_id == company.id,
                    PriceEOD.date >= start,
                )
            )
        )
        fresh = [b for b in bars if b.date not in existing]
        upsert_bars(session, company.id, fresh)
        if fresh:
            new_bars[company.id] = fresh
    return new_bars


def pull_fx(session: Session, provider: PriceProvider, pair_symbol: str = "USDCAD=X") -> int:
    """Daily USD/CAD close from the active provider into fx_rates (§9.1)."""
    end = date.today()
    bars = provider.eod(pair_symbol, end - timedelta(days=7), end)
    written = 0
    for b in bars:
        before = session.scalars(
            select(FxRate).where(FxRate.pair == "USDCAD", FxRate.date == b.date)
        ).first()
        if before is None:
            upsert_fx(session, "USDCAD", b.date, b.close)
            written += 1
    return written


def fx_rate_on(session: Session, day: date, pair: str = "USDCAD"):
    """FX close of `day`; if missing (weekend/holiday), most recent prior close (§9.1)."""
    row = session.scalars(
        select(FxRate)
        .where(FxRate.pair == pair, FxRate.date <= day)
        .order_by(FxRate.date.desc())
        .limit(1)
    ).first()
    return row.rate if row else None
