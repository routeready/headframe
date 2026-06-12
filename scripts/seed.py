"""Seed the coverage universe from seeds/SEED_COMPANIES.csv (§19)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import session_scope
from app.ingestion.price_provider import get_price_provider
from app.seeding import seed_companies


def main() -> None:
    provider = get_price_provider()
    with session_scope() as session:
        result = seed_companies(session, provider)
    print(f"inserted: {', '.join(result['inserted']) or '(none)'}")
    if result["skipped"]:
        print(f"skipped (see seeds/SEED_REPORT.md): {', '.join(result['skipped'])}")


if __name__ == "__main__":
    main()
