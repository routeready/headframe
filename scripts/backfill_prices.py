"""Backfill 3 years of EOD prices for every active company (§9.1)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from app.db import session_scope
from app.ingestion.price_provider import get_price_provider
from app.ingestion.prices import backfill_company_prices
from app.models import Company


def main() -> None:
    provider = get_price_provider()
    with session_scope() as session:
        companies = session.scalars(select(Company).where(Company.is_active.is_(True))).all()
        for company in companies:
            n = backfill_company_prices(session, provider, company, years=3)
            print(f"{company.ticker}: {n} bars")


if __name__ == "__main__":
    main()
