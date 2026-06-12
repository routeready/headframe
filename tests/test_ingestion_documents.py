import logging
from pathlib import Path

import feedparser
from sqlalchemy import select

from app.ingestion.documents import normalize_text, store_document
from app.ingestion.news_poller import poll_news
from app.ingestion.sedar_fetcher import fetch_sedar_documents
from app.ingestion.uploads import UploadError, handle_upload
from app.models import Document
from tests.factories import make_company

FEED_FIXTURE = str(Path("tests/fixtures/feeds/newswire.xml").resolve())


def test_store_document_dedupes_by_sha256(db_session, tmp_path):
    c = make_company(db_session)
    doc = store_document(
        db_session, c, doc_type="mdna", content=b"hello world", title="A",
        ingest_source="manual", docs_root=tmp_path,
    )
    assert doc is not None
    assert doc.extraction_status == "pending"
    assert Path(doc.local_path).read_bytes() == b"hello world"

    dup = store_document(
        db_session, c, doc_type="mdna", content=b"hello world", title="B",
        ingest_source="rss", docs_root=tmp_path,
    )
    assert dup is None
    assert len(db_session.scalars(select(Document)).all()) == 1


def test_normalize_text_collapses_whitespace():
    assert normalize_text("  a\n\n b\tc  ") == "a b c"


def test_poll_news_matches_companies_and_dedupes(db_session, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    dry = make_company(db_session, ticker="DRY", name="Dryden Gold Corp.",
                       newswire_query="Dryden Gold")
    make_company(db_session, ticker="NICU", name="Magna Mining Inc.", stage="producer",
                 primary_commodity="nickel", newswire_query="Magna Mining")

    fetch_feed = lambda url: feedparser.parse(FEED_FIXTURE)  # noqa: E731
    fetch_url = lambda url: None  # force RSS-summary fallback  # noqa: E731

    created = poll_news(db_session, fetch_feed=fetch_feed, fetch_url=fetch_url)
    titles = sorted(d.title for d in created)
    assert len(created) == 2  # unrelated item not matched
    assert any("Dryden" in t for t in titles)
    assert any("Magna" in t for t in titles)
    dry_doc = next(d for d in created if d.company_id == dry.id)
    assert dry_doc.doc_type == "news_release"
    assert dry_doc.ingest_source == "rss"
    assert dry_doc.published_at is not None

    # second poll: same items dedupe to nothing
    again = poll_news(db_session, fetch_feed=fetch_feed, fetch_url=fetch_url)
    assert again == []


def test_poll_news_dead_feed_logs_and_continues(db_session, tmp_path, monkeypatch, caplog):
    monkeypatch.chdir(tmp_path)
    make_company(db_session, ticker="DRY", name="Dryden Gold Corp.")

    def exploding_fetch(url):
        raise RuntimeError("dead feed")

    with caplog.at_level(logging.WARNING):
        created = poll_news(db_session, fetch_feed=exploding_fetch)
    assert created == []
    assert any("news.feed_failed" in r.message for r in caplog.records)


def test_sedar_fetcher_failure_degrades_to_warning(db_session, caplog):
    make_company(db_session, ticker="DRY", name="Dryden Gold Corp.")

    def exploding_search(company):
        raise RuntimeError("SEDAR+ HTML changed")

    with caplog.at_level(logging.WARNING):
        created = fetch_sedar_documents(db_session, search=exploding_search)
    assert created == []
    assert any("sedar.search_failed" in r.message for r in caplog.records)


def test_sedar_fetcher_stores_wanted_filings(db_session, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_company(db_session, ticker="DRY", name="Dryden Gold Corp.")

    def search(company):
        return [
            {"filing_type": "NI 43-101 Technical Report", "title": "Gold Rock 43-101",
             "url": "https://example.com/43101.pdf", "published_at": "2026-06-01"},
            {"filing_type": "News release (other)", "title": "ignored",
             "url": "https://example.com/nr.pdf", "published_at": None},
        ]

    def download(url):
        return b"%PDF-1.4 fixture"

    monkeypatch.setattr("app.ingestion.sedar_fetcher.REQUEST_INTERVAL_S", 0)
    created = fetch_sedar_documents(db_session, search=search, download=download)
    assert len(created) == 1
    assert created[0].doc_type == "ni43101"
    assert created[0].ingest_source == "sedar"


def test_upload_validates_and_stores(db_session, tmp_path):
    c = make_company(db_session)
    doc = handle_upload(
        db_session, c, filename="Q1-MDNA.pdf", content=b"%PDF-1.4 data",
        doc_type="mdna", docs_root=tmp_path,
    )
    assert doc.ingest_source == "manual"
    assert doc.extraction_status == "pending"

    try:
        handle_upload(db_session, c, filename="evil.exe", content=b"x",
                      doc_type="other", docs_root=tmp_path)
        raise AssertionError("expected UploadError")
    except UploadError:
        pass

    try:
        handle_upload(db_session, c, filename="dup.pdf", content=b"%PDF-1.4 data",
                      doc_type="mdna", docs_root=tmp_path)
        raise AssertionError("expected UploadError for duplicate")
    except UploadError as e:
        assert "sha256" in str(e)


def test_restricted_upload_flagged(db_session, tmp_path):
    c = make_company(db_session)
    doc = handle_upload(
        db_session, c, filename="northern-miner.html", content=b"<html>paywalled</html>",
        doc_type="other", restricted=True, docs_root=tmp_path,
    )
    assert doc.restricted is True
