"""Seed logic (§19) — importable so tests run it against FakeProvider fixtures.

Unresolved or ambiguous tickers append to seeds/SEED_REPORT.md and are
skipped — the seed never halts.
"""
import csv
import logging
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.price_provider import (
    EXCHANGE_SUFFIX,
    PriceProvider,
    sanitize_ticker,
)
from app.ingestion.prices import backfill_company_prices
from app.models import Company, Position
from app.models.company import derive_commodity_basis
from app.tripwires.arming import ensure_default_tripwires

logger = logging.getLogger(__name__)


def resolve_with_fallback(provider: PriceProvider, ticker: str, exchange_guess: str):
    """Try the guessed exchange suffix first, then the other Canadian suffixes (§17.3, §19).

    Returns (symbol_info, exchange) or (None, probe_detail).
    """
    ticker = sanitize_ticker(ticker)
    order = [exchange_guess] + [e for e in ("TSX", "TSXV", "CSE") if e != exchange_guess]
    probes = []
    for exchange in order:
        symbol = ticker + EXCHANGE_SUFFIX[exchange]
        info = provider.resolve(symbol)
        if info is not None:
            return info, exchange
        probes.append(symbol)
    return None, f"probed {', '.join(probes)} — no history returned"


def seed_companies(
    session: Session,
    provider: PriceProvider,
    csv_path: str | Path = "seeds/SEED_COMPANIES.csv",
    report_path: str | Path = "seeds/SEED_REPORT.md",
    backfill: bool = True,
) -> dict:
    csv_path = Path(csv_path)
    report_path = Path(report_path)
    inserted, skipped = [], []

    with open(csv_path, newline="") as f:
        rows = list(csv.DictReader(f))

    for row in rows:
        ticker = sanitize_ticker(row["ticker"])  # §9.1 sanitizer applies to this CSV too
        existing = session.scalars(
            select(Company).where(Company.ticker == ticker)
        ).first()
        if existing is not None:
            continue

        info, result = resolve_with_fallback(provider, ticker, row["exchange_guess"])
        if info is None:
            skipped.append((ticker, result))
            logger.warning("seed.unresolved ticker=%s detail=%s", ticker, result)
            continue

        exchange = result
        name = info.name or row["name_guess"]  # provider name overrides name_guess
        company = Company(
            ticker=ticker,
            exchange=exchange,
            name=name,
            stage=row["stage"],
            primary_commodity=row["primary_commodity"],
            commodity_basis=derive_commodity_basis(row["primary_commodity"]),
            jurisdiction=row["jurisdiction"],
            yf_symbol=info.symbol,
            newswire_query=name,
        )
        session.add(company)
        session.flush()
        inserted.append(company)

        if backfill:
            backfill_company_prices(session, provider, company, years=3)
        ensure_default_tripwires(session, company)

        if row["position"].strip().lower() == "true":
            # DECISION-REGISTER: D-06 — seeded NULL; UI prompts until filled
            session.add(Position(company_id=company.id, shares=None, avg_cost=None))
            session.flush()

    if skipped:
        with open(report_path, "a") as f:
            f.write(f"\n## Seed run {date.today().isoformat()}\n\n")
            for ticker, detail in skipped:
                f.write(f"- **{ticker}**: {detail}\n")

    return {"inserted": [c.ticker for c in inserted], "skipped": [t for t, _ in skipped]}
