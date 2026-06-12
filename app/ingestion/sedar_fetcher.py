"""SEDAR+ document fetcher (§9.4) — best-effort by design.

SEDAR+ has no API and is brittle to scrape. This fetcher is an accelerator,
not a dependency: manual upload is the first-class, guaranteed path. Polite —
1 request / 3 seconds, identifying User-Agent, hard cap 50 requests per run.
Any failure degrades to a logged warning; a SEDAR+ HTML change must never
crash the worker.
"""
import logging
import time
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.documents import store_document
from app.models import Company, Document

logger = logging.getLogger(__name__)

SEARCH_URL = "https://www.sedarplus.ca/csa-party/service/searchDocuments"
USER_AGENT = "Headframe/1.0 (single-user personal research; operator contact in repo)"
REQUEST_INTERVAL_S = 3.0
MAX_REQUESTS_PER_RUN = 50

# SEDAR+ filing-type substrings → our doc_type
WANTED_TYPES = {
    "technical report": "ni43101",
    "43-101": "ni43101",
    "md&a": "mdna",
    "management's discussion": "mdna",
    "financial statements": "financials",
    "interim financial": "financials",
    "annual financial": "financials",
}


def _classify_filing(filing_type: str) -> str | None:
    lowered = filing_type.lower()
    for needle, doc_type in WANTED_TYPES.items():
        if needle in lowered:
            return doc_type
    return None


def _default_search(client, company: Company) -> list[dict]:
    """Query the public SEDAR+ search endpoint for recent filings.

    Returns a list of {filing_type, title, url, published_at} dicts. The
    endpoint shape is undocumented and may change — callers treat any
    exception as a logged warning.
    """
    resp = client.post(
        SEARCH_URL,
        json={
            "freeText": company.name,
            "fromDate": None,
            "size": 20,
        },
        headers={"User-Agent": USER_AGENT},
        timeout=30,
    )
    resp.raise_for_status()
    hits = resp.json().get("hits", [])
    out = []
    for hit in hits:
        out.append(
            {
                "filing_type": hit.get("documentType", ""),
                "title": hit.get("title") or hit.get("documentType", "SEDAR+ filing"),
                "url": hit.get("documentUrl"),
                "published_at": hit.get("submittedDate"),
            }
        )
    return out


def fetch_sedar_documents(
    session: Session,
    search=None,
    download=None,
) -> list[Document]:
    """Daily per-company poll (§14 sedar_poll). Injectable search/download for tests."""
    import httpx

    client = httpx.Client()
    search = search or (lambda company: _default_search(client, company))
    download = download or (
        lambda url: httpx.get(
            url, headers={"User-Agent": USER_AGENT}, timeout=60, follow_redirects=True
        ).content
    )

    created: list[Document] = []
    requests_made = 0
    companies = session.scalars(select(Company).where(Company.is_active.is_(True))).all()
    for company in companies:
        if requests_made >= MAX_REQUESTS_PER_RUN:
            logger.warning("sedar.request_cap_reached cap=%d", MAX_REQUESTS_PER_RUN)
            break
        try:
            filings = search(company)
            requests_made += 1
        except Exception:  # noqa: BLE001 — degrade to a logged warning (§9.4)
            logger.warning("sedar.search_failed company=%s", company.ticker)
            continue
        for filing in filings:
            doc_type = _classify_filing(filing.get("filing_type", ""))
            if doc_type is None or not filing.get("url"):
                continue
            if requests_made >= MAX_REQUESTS_PER_RUN:
                logger.warning("sedar.request_cap_reached cap=%d", MAX_REQUESTS_PER_RUN)
                break
            try:
                time.sleep(REQUEST_INTERVAL_S)
                content = download(filing["url"])
                requests_made += 1
            except Exception:  # noqa: BLE001
                logger.warning(
                    "sedar.download_failed company=%s url=%s", company.ticker, filing["url"]
                )
                continue
            published = None
            if filing.get("published_at"):
                try:
                    published = datetime.fromisoformat(filing["published_at"]).replace(
                        tzinfo=timezone.utc
                    )
                except ValueError:
                    pass
            doc = store_document(
                session,
                company,
                doc_type=doc_type,
                content=content,
                title=filing["title"],
                source_url=filing["url"],
                ingest_source="sedar",
                published_at=published,
                file_ext=".pdf",
            )
            if doc is not None:
                created.append(doc)
    return created
