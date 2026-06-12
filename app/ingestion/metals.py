"""Metals prices (§9.2).

YFinanceMetalsProvider uses front-month COMEX futures as spot proxies:
gold GC=F, silver SI=F (USD/oz), copper HG=F (already USD/lb).

Nickel has no reliable free yfinance symbol — manual console entry (D-04),
written as a metals_prices row flagged {"manual": true}; console nudges when
>14 days stale. avg20 (trailing 20 trading days) is the only metals figure
the computation layer consumes; for manual-entry metals avg20 = the latest
manual value, flagged manual_avg=true.
"""
import csv
import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import MetalPrice

logger = logging.getLogger(__name__)

METAL_UNITS = {"gold": "oz", "silver": "oz", "copper": "lb", "nickel": "lb"}
YF_SYMBOLS = {"gold": "GC=F", "silver": "SI=F", "copper": "HG=F"}
MANUAL_STALE_DAYS = 14  # DECISION-REGISTER: D-04


@dataclass(frozen=True)
class MetalQuote:
    metal: str
    date: date
    price_usd: Decimal


class MetalsProvider(Protocol):
    def latest(self) -> list[MetalQuote]: ...


class YFinanceMetalsProvider:
    def latest(self) -> list[MetalQuote]:
        import yfinance as yf

        quotes: list[MetalQuote] = []
        for metal, symbol in YF_SYMBOLS.items():
            try:
                hist = yf.Ticker(symbol).history(period="5d", auto_adjust=False)
                if hist is None or hist.empty:
                    continue
                last = hist.iloc[-1]
                quotes.append(
                    MetalQuote(
                        metal=metal,
                        date=hist.index[-1].date(),
                        price_usd=Decimal(str(round(last["Close"], 4))),
                    )
                )
            except Exception:  # noqa: BLE001 — a flaky symbol must not kill the job
                logger.warning("metals.fetch_failed metal=%s symbol=%s", metal, symbol)
        return quotes


class FakeMetalsProvider:
    """Reads tests/fixtures/metals/{metal}.csv (date,price_usd)."""

    def __init__(self, fixture_dir: str | Path | None = None):
        self.fixture_dir = Path(fixture_dir or "tests/fixtures/metals")

    def latest(self) -> list[MetalQuote]:
        quotes = []
        for metal in YF_SYMBOLS:
            path = self.fixture_dir / f"{metal}.csv"
            if not path.exists():
                continue
            with open(path) as f:
                rows = list(csv.DictReader(f))
            if rows:
                last = rows[-1]
                quotes.append(
                    MetalQuote(
                        metal=metal,
                        date=date.fromisoformat(last["date"]),
                        price_usd=Decimal(last["price_usd"]),
                    )
                )
        return quotes


def get_metals_provider() -> MetalsProvider:
    from app.config import get_settings

    if get_settings().METALS_PROVIDER == "fake":
        return FakeMetalsProvider()
    return YFinanceMetalsProvider()


def upsert_metal_price(
    session: Session, metal: str, day: date, price_usd: Decimal, manual: bool = False
) -> MetalPrice:
    existing = session.scalars(
        select(MetalPrice).where(MetalPrice.metal == metal, MetalPrice.date == day)
    ).first()
    if existing is not None:
        return existing
    row = MetalPrice(
        metal=metal,
        date=day,
        price_usd=price_usd,
        unit=METAL_UNITS[metal],
        detail={"manual": True} if manual else None,
    )
    session.add(row)
    session.flush()
    return row


def record_manual_metal(
    session: Session, metal: str, price_usd: Decimal, as_of: date
) -> MetalPrice:
    """Manual console entry path (D-04) — used for nickel in v1."""
    return upsert_metal_price(session, metal, as_of, price_usd, manual=True)


def metal_avg20(session: Session, metal: str) -> tuple[Decimal | None, dict]:
    """Trailing-20-trading-day average; the only metals figure compute consumes (§9.2).

    Returns (value, flags). For manual-entry metals avg20 = the latest manual
    value with flags {"manual_avg": True} — shown with a ⚠ in valuation tables.
    """
    rows = session.scalars(
        select(MetalPrice)
        .where(MetalPrice.metal == metal)
        .order_by(MetalPrice.date.desc())
        .limit(20)
    ).all()
    if not rows:
        return None, {}
    latest = rows[0]
    if latest.detail and latest.detail.get("manual"):
        return latest.price_usd, {"manual_avg": True, "as_of": latest.date.isoformat()}
    avg = sum(r.price_usd for r in rows) / Decimal(len(rows))
    return avg.quantize(Decimal("0.0001")), {}


def metal_staleness_days(session: Session, metal: str, today: date | None = None) -> int | None:
    """Days since the latest stored price; None if no price exists."""
    latest = session.scalars(
        select(MetalPrice)
        .where(MetalPrice.metal == metal)
        .order_by(MetalPrice.date.desc())
        .limit(1)
    ).first()
    if latest is None:
        return None
    return ((today or date.today()) - latest.date).days
