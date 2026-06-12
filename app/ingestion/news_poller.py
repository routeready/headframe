"""Per-company news acquisition (§9.3), every NEWS_POLL_MINUTES:

1. Company website_rss if set.
2. Newswire RSS feeds (GlobeNewswire, Newsfile, CNW) — match items whose
   title or body contains the company's newswire_query (case-insensitive).
3. Sector feed (resourceclips.ca) — matched the same way.

Each matched item → documents row (doc_type=news_release, ingest_source=rss),
full text fetched via httpx (fall back to RSS summary if fetch fails),
deduped by sha256 of normalized text.
"""
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.documents import normalize_text, store_document
from app.ingestion.feeds import NEWSWIRE_FEEDS, SECTOR_FEEDS
from app.models import Company, Document

logger = logging.getLogger(__name__)


def _default_fetch_feed(url: str):
    import feedparser

    return feedparser.parse(url)


def _default_fetch_url(url: str) -> str | None:
    import httpx

    try:
        resp = httpx.get(url, timeout=30, follow_redirects=True)
        resp.raise_for_status()
        return resp.text
    except Exception:  # noqa: BLE001 — fall back to RSS summary (§9.3)
        return None


def _entry_published(entry) -> datetime | None:
    raw = entry.get("published") or entry.get("updated")
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _entry_text(entry) -> str:
    summary = entry.get("summary", "") or ""
    if entry.get("content"):
        summary = " ".join(c.get("value", "") for c in entry["content"]) or summary
    return summary


def poll_news(
    session: Session,
    fetch_feed=_default_fetch_feed,
    fetch_url=_default_fetch_url,
) -> list[Document]:
    """Returns newly created documents (for classification queueing, §10.2)."""
    companies = session.scalars(select(Company).where(Company.is_active.is_(True))).all()
    if not companies:
        return []

    feed_urls: list[str] = []
    for company in companies:
        if company.website_rss:
            feed_urls.append(company.website_rss)
    feed_urls.extend(NEWSWIRE_FEEDS)
    feed_urls.extend(SECTOR_FEEDS)

    created: list[Document] = []
    for url in dict.fromkeys(feed_urls):  # de-dupe, keep order
        try:
            feed = fetch_feed(url)
        except Exception:  # noqa: BLE001 — a dead feed must not kill the poll
            logger.warning("news.feed_failed url=%s", url)
            continue
        entries = getattr(feed, "entries", None) or feed.get("entries", [])
        for entry in entries:
            title = entry.get("title", "") or ""
            body = _entry_text(entry)
            haystack = f"{title}\n{body}".lower()
            for company in companies:
                query = (company.newswire_query or company.name).lower()
                if query not in haystack:
                    continue
                link = entry.get("link")
                full_text = fetch_url(link) if link else None
                text = full_text or body or title
                doc = store_document(
                    session,
                    company,
                    doc_type="news_release",
                    content=normalize_text(text).encode(),
                    title=title or "(untitled news item)",
                    source_url=link,
                    ingest_source="rss",
                    published_at=_entry_published(entry),
                    file_ext=".txt",
                )
                if doc is not None:
                    created.append(doc)
    return created
