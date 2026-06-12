"""LLM client wrapper: cost ledger, budget guard, cache, JSON parsing (§10.6).

Every call writes an llm_calls row with token counts from the API response;
est_cost_usd computed from MODEL_RATES (D-05). When the rolling-24h ledger sum
exceeds LLM_DAILY_BUDGET_USD, LLM jobs pause — BudgetExceededError propagates
to the queue, which holds (nothing lost).
"""
import hashlib
import json
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import MODEL_RATES, get_settings
from app.models import LlmCall

logger = logging.getLogger(__name__)


class BudgetExceededError(RuntimeError):
    pass


class LlmResponseError(ValueError):
    pass


def strip_code_fences(text: str) -> str:
    text = text.strip()
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    return match.group(1) if match else text


def parse_json_response(text: str) -> dict:
    try:
        return json.loads(strip_code_fences(text))
    except json.JSONDecodeError as e:
        raise LlmResponseError(f"model did not return valid JSON: {e}") from e


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    rate_in, rate_out = MODEL_RATES.get(model, (3.00, 15.00))
    cost = (
        Decimal(input_tokens) * Decimal(str(rate_in))
        + Decimal(output_tokens) * Decimal(str(rate_out))
    ) / Decimal(1_000_000)
    return cost.quantize(Decimal("0.0001"))


def llm_spend_24h(session: Session) -> Decimal:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    total = session.scalar(
        select(func.coalesce(func.sum(LlmCall.est_cost_usd), 0)).where(
            LlmCall.created_at >= cutoff
        )
    )
    return Decimal(total)


def budget_exceeded(session: Session) -> bool:
    return llm_spend_24h(session) > Decimal(str(get_settings().LLM_DAILY_BUDGET_USD))


class ExtractionCache:
    """File-based cache keyed on (sha256, schema_name, model, prompt_version) —
    a re-queued document never re-bills (§10.6)."""

    def __init__(self, cache_dir: str | Path | None = None):
        self.cache_dir = Path(
            cache_dir or Path(get_settings().DATA_DIR) / "cache" / "extraction"
        )

    def _path(self, key_parts: tuple[str, ...]) -> Path:
        digest = hashlib.sha256("|".join(key_parts).encode()).hexdigest()
        return self.cache_dir / f"{digest}.json"

    def get(self, *key_parts: str) -> dict | None:
        path = self._path(key_parts)
        if path.exists():
            return json.loads(path.read_text())
        return None

    def put(self, *key_parts: str, value: dict) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._path(key_parts).write_text(json.dumps(value))


class LlmClient:
    """Thin wrapper over the Anthropic SDK; tests inject a FakeAnthropic."""

    def __init__(self, client=None):
        self._client = client

    @property
    def client(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(api_key=get_settings().ANTHROPIC_API_KEY)
        return self._client

    def call_json(
        self,
        session: Session,
        *,
        purpose: str,  # classify | extract | synthesize
        system: str,
        user: str,
        model: str,
        max_tokens: int,
        temperature: float,
        document_id: uuid.UUID | None = None,
        company_id: uuid.UUID | None = None,
    ) -> dict:
        if budget_exceeded(session):
            raise BudgetExceededError(
                f"rolling-24h LLM spend exceeds budget "
                f"(${get_settings().LLM_DAILY_BUDGET_USD}); queue holds"
            )
        response = self.client.messages.create(
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        text = "".join(b.text for b in response.content if getattr(b, "type", "text") == "text")
        session.add(
            LlmCall(
                purpose=purpose,
                model=model,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                est_cost_usd=estimate_cost_usd(
                    model, response.usage.input_tokens, response.usage.output_tokens
                ),
                document_id=document_id,
                company_id=company_id,
            )
        )
        session.flush()
        return parse_json_response(text)
