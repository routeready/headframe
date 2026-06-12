"""News classification (§10.2). Filings carry doc_type from ingestion;
only news_release documents are classified."""
import logging
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.extraction.llm import LlmClient
from app.extraction.prompts import CLASSIFY_SYSTEM, CLASSIFY_USER
from app.extraction.schemas import EVENT_TYPES, ClassificationResult
from app.models import Document

logger = logging.getLogger(__name__)


def classify_news(session: Session, doc: Document, llm: LlmClient) -> ClassificationResult:
    text = Path(doc.local_path).read_text(errors="replace")
    raw = llm.call_json(
        session,
        purpose="classify",
        system=CLASSIFY_SYSTEM,
        user=CLASSIFY_USER.format(title=doc.title, body=text[:3000]),
        model=get_settings().MODEL_EXTRACT,
        max_tokens=4096,
        temperature=0.0,
        document_id=doc.id,
        company_id=doc.company_id,
    )
    try:
        result = ClassificationResult.model_validate(raw)
    except ValidationError as e:
        raise ValueError(f"classification response failed schema validation: {e}") from e
    if result.event_type not in EVENT_TYPES:
        result.event_type = "other"
    doc.classification = result.model_dump(mode="json")
    session.flush()
    return result
