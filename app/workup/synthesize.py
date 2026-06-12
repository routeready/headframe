"""Synthesis call (§12.3) — one call per workup, MODEL_SYNTH, temp 0.3.

Output: JSON {"2", "3", "4", "5", "8"}. Sections 1, 6, 7, 9, 10 are pure data
renders — the LLM never touches them (§12.1, audit F-4).
"""
import json

from sqlalchemy.orm import Session

from app.config import get_settings
from app.extraction.llm import LlmClient
from app.workup.prompts import RETRY_SUFFIX, SYNTH_SYSTEM, SYNTH_USER

SYNTH_SECTION_KEYS = ("2", "3", "4", "5", "8")


class SynthesisError(ValueError):
    pass


def synthesize_sections(
    session: Session,
    llm: LlmClient,
    fact_sheet: dict,
    company_id,
    violations: list[str] | None = None,
) -> dict[str, str]:
    user = SYNTH_USER.format(
        fact_sheet_json=json.dumps(fact_sheet, indent=1, default=str),
        risk_shape=fact_sheet["risk_shape"]["shape"],
        risk_rule=fact_sheet["risk_shape"]["rule"],
    )
    if violations:
        user += RETRY_SUFFIX.format(violations="\n".join(f"- {v}" for v in violations))
    raw = llm.call_json(
        session,
        purpose="synthesize",
        system=SYNTH_SYSTEM,
        user=user,
        model=get_settings().MODEL_SYNTH,
        max_tokens=8192,
        temperature=0.3,
        company_id=company_id,
    )
    missing = [k for k in SYNTH_SECTION_KEYS if not isinstance(raw.get(k), str)]
    if missing:
        raise SynthesisError(f"synthesis output missing sections: {missing}")
    return {k: raw[k] for k in SYNTH_SECTION_KEYS}
