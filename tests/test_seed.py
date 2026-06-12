from sqlalchemy import select

from app.ingestion.price_provider import FakeProvider, sanitize_ticker
from app.models import Company, Position, PriceEOD, Tripwire
from app.seeding import seed_companies


def run_seed(db_session, tmp_path, csv_text=None):
    provider = FakeProvider("tests/fixtures/prices")
    csv_path = tmp_path / "SEED.csv"
    report_path = tmp_path / "SEED_REPORT.md"
    if csv_text is None:
        with open("seeds/SEED_COMPANIES.csv") as f:
            csv_text = f.read()
    csv_path.write_text(csv_text)
    result = seed_companies(db_session, provider, csv_path, report_path)
    return result, report_path


def test_seed_inserts_resolvable_skips_unresolvable(db_session, tmp_path):
    result, report = run_seed(db_session, tmp_path)
    assert sorted(result["inserted"]) == ["DRY", "NICU", "ONYX", "SIG", "WRLG"]
    assert result["skipped"] == ["LFLR"]
    assert report.exists()
    assert "LFLR" in report.read_text()


def test_seed_exchange_fallback(db_session, tmp_path):
    """NICU guessed TSX resolves at .TO; fixture exists only for NICU.TO."""
    result, _ = run_seed(db_session, tmp_path)
    nicu = db_session.scalars(select(Company).where(Company.ticker == "NICU")).one()
    assert nicu.yf_symbol == "NICU.TO"
    assert nicu.exchange == "TSX"
    assert nicu.name == "Magna Mining Inc."  # provider name overrides name_guess
    assert nicu.commodity_basis == "base"  # nickel → base


def test_seed_backfills_prices_and_arms_tripwires(db_session, tmp_path):
    run_seed(db_session, tmp_path)
    nicu = db_session.scalars(select(Company).where(Company.ticker == "NICU")).one()
    n_prices = len(
        db_session.scalars(select(PriceEOD).where(PriceEOD.company_id == nicu.id)).all()
    )
    assert n_prices > 50

    tw_types = {
        t.tw_type
        for t in db_session.scalars(select(Tripwire).where(Tripwire.company_id == nicu.id))
    }
    # producer with no guidance facts and no dilutive data yet
    assert tw_types == {"financing_announced", "resource_update", "price_move", "volume_spike"}

    dry = db_session.scalars(select(Company).where(Company.ticker == "DRY")).one()
    dry_tw = {
        t.tw_type
        for t in db_session.scalars(select(Tripwire).where(Tripwire.company_id == dry.id))
    }
    assert "assay_release" in dry_tw and "runway_low" in dry_tw


def test_seed_positions_created_null(db_session, tmp_path):
    run_seed(db_session, tmp_path)
    positions = db_session.scalars(select(Position)).all()
    tickers = {
        db_session.get(Company, p.company_id).ticker for p in positions
    }
    assert tickers == {"NICU", "DRY"}
    assert all(p.shares is None and p.avg_cost is None for p in positions)


def test_seed_is_idempotent(db_session, tmp_path):
    run_seed(db_session, tmp_path)
    result2, _ = run_seed(db_session, tmp_path)
    assert result2["inserted"] == []
    assert len(db_session.scalars(select(Company)).all()) == 5


def test_sanitizer_strips_nbsp_and_whitespace():
    assert sanitize_ticker("\xa0nicu ") == "NICU"
    assert sanitize_ticker(" dry\xa0\xa0") == "DRY"


def test_seed_sanitizes_csv_tickers(db_session, tmp_path):
    csv_text = (
        "ticker,name_guess,exchange_guess,stage,primary_commodity,jurisdiction,position\n"
        '\xa0sig ,Sitka Gold,TSXV,explorer,gold,"Yukon",false\n'
    )
    result, _ = run_seed(db_session, tmp_path, csv_text)
    assert result["inserted"] == ["SIG"]
