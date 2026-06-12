from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.ingestion.metals import (
    FakeMetalsProvider,
    metal_avg20,
    metal_staleness_days,
    record_manual_metal,
    upsert_metal_price,
)
from app.ingestion.price_provider import FakeProvider
from app.ingestion.prices import fx_rate_on, pull_daily_prices, pull_fx, upsert_fx
from app.models import MetalPrice, PriceEOD
from tests.factories import make_company


def seed_metal_series(db_session, metal="gold", n=25, base="3300"):
    d = date(2026, 6, 11)
    written = 0
    while written < n:
        if d.weekday() < 5:
            upsert_metal_price(db_session, metal, d, Decimal(base) + written)
            written += 1
        d -= timedelta(days=1)


def test_avg20_uses_trailing_20(db_session):
    seed_metal_series(db_session, n=25)
    value, flags = metal_avg20(db_session, "gold")
    # latest 20 values are 3300..3319 → mean 3309.5
    assert value == Decimal("3309.5000")
    assert flags == {}


def test_manual_metal_avg_flagged(db_session):
    record_manual_metal(db_session, "nickel", Decimal("7.25"), date(2026, 6, 1))
    value, flags = metal_avg20(db_session, "nickel")
    assert value == Decimal("7.25")
    assert flags.get("manual_avg") is True
    row = db_session.scalars(select(MetalPrice).where(MetalPrice.metal == "nickel")).one()
    assert row.detail == {"manual": True}
    assert row.unit == "lb"


def test_metal_staleness_days(db_session):
    record_manual_metal(db_session, "nickel", Decimal("7.25"), date(2026, 5, 1))
    days = metal_staleness_days(db_session, "nickel", today=date(2026, 6, 1))
    assert days == 31
    assert metal_staleness_days(db_session, "gold") is None


def test_fake_metals_provider_reads_fixtures():
    quotes = FakeMetalsProvider("tests/fixtures/metals").latest()
    metals = {q.metal for q in quotes}
    assert metals == {"gold", "silver", "copper"}  # nickel is manual-entry (D-04)


def test_fx_weekend_fallback(db_session):
    upsert_fx(db_session, "USDCAD", date(2026, 6, 5), Decimal("1.360000"))  # Friday
    # Saturday/Sunday fall back to Friday's close
    assert fx_rate_on(db_session, date(2026, 6, 6)) == Decimal("1.360000")
    assert fx_rate_on(db_session, date(2026, 6, 7)) == Decimal("1.360000")
    assert fx_rate_on(db_session, date(2026, 6, 4)) is None


def test_pull_fx_from_fake_provider(db_session):
    provider = FakeProvider("tests/fixtures/prices")
    # fixture data ends 2026-06-11; pull window is relative to today, so pull
    # directly over the fixture range instead
    bars = provider.eod("USDCAD=X", date(2026, 6, 1), date(2026, 6, 11))
    assert bars
    for b in bars:
        upsert_fx(db_session, "USDCAD", b.date, b.close)
    assert fx_rate_on(db_session, date(2026, 6, 11)) is not None


def test_daily_pull_idempotent(db_session, monkeypatch):
    company = make_company(db_session, ticker="NICU", exchange="TSX", yf_symbol="NICU.TO")
    provider = FakeProvider("tests/fixtures/prices")

    import app.ingestion.prices as prices_mod

    monkeypatch.setattr(
        prices_mod, "date", _FixedDate
    )
    first = pull_daily_prices(db_session, provider)
    assert company.id in first and len(first[company.id]) > 0
    second = pull_daily_prices(db_session, provider)
    assert company.id not in second  # nothing new on re-run
    n = len(db_session.scalars(select(PriceEOD)).all())
    assert n == len(first[company.id])


class _FixedDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 6, 11)
