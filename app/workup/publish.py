"""Workup generation, gating, versioning, and regen triggers (§12.1, §12.4–12.6)."""
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.extraction.llm import LlmClient
from app.models import Alert, Company, Tripwire, Workup
from app.workup.assemble import build_fact_sheet
from app.workup.provenance import build_allowed_set, check_sections
from app.workup.synthesize import synthesize_sections

logger = logging.getLogger(__name__)

REGEN_DEBOUNCE = timedelta(hours=6)  # §12.6

# §12.5 — verbatim
INTEGRITY_NOTE = (
    "Figures in this workup are extracted from the cited source documents as of "
    "the dates shown and may contain extraction errors — hover any number for its "
    "source and as-of date. Sections 2–5 and 8 are AI-written commentary "
    "constrained to the fact sheet; the provenance gate verified every figure, "
    "but the judgment is yours."
)

SECTION_TITLES = {
    "1": "Snapshot",
    "2": "Valuation",
    "3": "Cost & margin",
    "4": "Treasury & runway",
    "5": "Share structure",
    "6": "Management & backers",
    "7": "Catalysts & tripwires",
    "8": "Risk shape",
    "9": "Score",
    "10": "Position & context",
}

# fact-sheet metric keys whose data feeds each LLM-commented section
SECTION_DATA_KEYS = {
    "2": ("market_cap_basic", "market_cap_fd", "ev",
          "aueq_oz_pp", "aueq_oz_mi", "aueq_oz_mii",
          "cueq_lb_pp", "cueq_lb_mi", "cueq_lb_mii",
          "ev_per_aueq_oz_pp", "ev_per_aueq_oz_mi", "ev_per_aueq_oz_mii",
          "ev_per_cueq_lb_pp", "ev_per_cueq_lb_mi", "ev_per_cueq_lb_mii",
          "peer_percentile_valuation"),
    "3": ("aisc_vs_guidance", "margin_at_spot"),
    "4": ("burn_q_avg", "runway_months"),
    "5": ("itm_warrant_pct", "total_dilution_pct", "exercise_proceeds_itm",
          "warrant_cliff_days"),
}


def _metric_slice(fact_sheet: dict, keys: tuple[str, ...]) -> dict:
    return {k: v for k, v in fact_sheet["metrics"].items() if k in keys}


def build_data_sections(session: Session, company: Company, fact_sheet: dict) -> dict:
    """Sections 1, 6, 7, 9, 10 — pure data renders, no LLM (§12.1)."""
    tripwires = session.scalars(
        select(Tripwire).where(Tripwire.company_id == company.id)
    ).all()
    recent_alerts = session.scalars(
        select(Alert)
        .where(Alert.company_id == company.id)
        .order_by(Alert.created_at.desc())
        .limit(10)
    ).all()

    score = fact_sheet["score"]
    composite = score.get("composite_score")
    if composite is None:
        missing = []
        metrics = fact_sheet["metrics"]
        for name, key in (
            ("valuation", "subscore_valuation"),
            ("treasury", "subscore_treasury"),
            ("structure", "subscore_structure"),
            ("operations", "subscore_operations"),
        ):
            if score.get(key) is None:
                stage = fact_sheet["company"]["stage"]
                if name == "operations" and stage == "explorer":
                    continue  # zero weight (§11.9)
                missing.append(name)
        score_prose = f"Score pending — missing: {', '.join(missing) or 'inputs'}"
    else:
        score_prose = ""

    stage = fact_sheet["company"]["stage"]
    return {
        "1": {
            "title": SECTION_TITLES["1"],
            "prose": "",
            "data": {
                **fact_sheet["company"],
                "price": fact_sheet["price"],
                "market_cap_basic": fact_sheet["metrics"].get("market_cap_basic"),
                "market_cap_fd": fact_sheet["metrics"].get("market_cap_fd"),
                "ev": fact_sheet["metrics"].get("ev"),
            },
        },
        "6": {
            "title": SECTION_TITLES["6"],
            # mgmt_notes rendered verbatim — no LLM pass (audit F-4)
            "prose": company.mgmt_notes or "Coverage note pending.",
            "data": {},
        },
        "7": {
            "title": SECTION_TITLES["7"],
            "prose": "",
            "data": {
                "tripwires": [
                    {"tw_type": t.tw_type, "label": t.label, "status": t.status,
                     "params": t.params,
                     "fired_at": t.fired_at.isoformat() if t.fired_at else None}
                    for t in tripwires
                ],
                "recent_alerts": [
                    {"headline": a.headline, "severity": a.severity,
                     "created_at": a.created_at.isoformat()}
                    for a in recent_alerts
                ],
            },
        },
        "9": {
            "title": SECTION_TITLES["9"],
            "prose": score_prose,
            "data": fact_sheet["score"],
        },
        "10": {
            "title": SECTION_TITLES["10"],
            "prose": INTEGRITY_NOTE,
            "data": {"position": fact_sheet["position"]},
        },
    }


def generate_workup(
    session: Session,
    company: Company,
    llm: LlmClient,
    today: date | None = None,
    notify=None,  # callable(subject, body) — wired to the emailer by the worker
) -> Workup:
    """Assemble → synthesize → provenance gate (one retry) → publish or
    failed_provenance (prior published version stays live)."""
    fact_sheet = build_fact_sheet(session, company, today)
    data_sections = build_data_sections(session, company, fact_sheet)
    allowed = build_allowed_set(fact_sheet)

    synth = synthesize_sections(session, llm, fact_sheet, company.id)
    violations = check_sections(synth, allowed)
    if violations:
        logger.warning("provenance.retry company=%s violations=%s", company.ticker, violations)
        synth = synthesize_sections(session, llm, fact_sheet, company.id, violations)
        violations = check_sections(synth, allowed)

    next_version = (
        session.scalar(
            select(func.coalesce(func.max(Workup.version), 0)).where(
                Workup.company_id == company.id
            )
        )
        + 1
    )

    sections = dict(data_sections)
    explorer = company.stage == "explorer"
    for key in ("2", "3", "4", "5", "8"):
        if key == "3" and explorer:
            prose = "Not applicable — pre-production."
        else:
            prose = synth[key]
        sections[key] = {
            "title": SECTION_TITLES[key],
            "prose": prose,
            "data": _metric_slice(fact_sheet, SECTION_DATA_KEYS.get(key, ())),
        }
    sections["8"]["data"] = fact_sheet["risk_shape"]

    status = "failed_provenance" if violations else "published"
    workup = Workup(
        company_id=company.id,
        version=next_version,
        status=status,
        sections=sections if not violations else None,
        fact_sheet=fact_sheet,
        composite_score=fact_sheet["score"].get("composite_score"),
        risk_shape=fact_sheet["risk_shape"]["shape"],
        model_used=get_settings().MODEL_SYNTH,
    )
    session.add(workup)
    session.flush()

    if violations:
        logger.error(
            "provenance.failed company=%s version=%d violations=%s",
            company.ticker, next_version, violations,
        )
        if notify is not None:
            notify(
                f"{company.ticker}: workup failed provenance gate",
                "The regenerated workup contained untraceable figures and was NOT "
                "published; the prior published version stays live.\n\nViolations:\n"
                + "\n".join(f"- {v}" for v in violations),
            )
    return workup


def latest_published_workup(session: Session, company_id) -> Workup | None:
    return session.scalars(
        select(Workup)
        .where(Workup.company_id == company_id, Workup.status == "published")
        .order_by(Workup.version.desc())
        .limit(1)
    ).first()


def should_regen(session: Session, company_id, now: datetime | None = None) -> bool:
    """Debounce: at most one regen per company per 6h (§12.6). Manual regens
    bypass this but still pass the full gate (§17.5)."""
    now = now or datetime.now(timezone.utc)
    latest = session.scalars(
        select(Workup)
        .where(Workup.company_id == company_id)
        .order_by(Workup.generated_at.desc())
        .limit(1)
    ).first()
    if latest is None:
        return True
    generated = latest.generated_at
    if generated.tzinfo is None:
        generated = generated.replace(tzinfo=timezone.utc)
    return now - generated >= REGEN_DEBOUNCE


# fact types whose new/superseding write is a material change (§12.6)
MATERIAL_FACT_TYPES = {
    "shares_basic", "shares_fd", "cash_and_equivalents", "total_debt",
    "aisc_reported", "aisc_guidance_low", "aisc_guidance_high",
}


def is_material_change(summary: dict) -> bool:
    """Given a process_document summary, does it trigger a workup regen (§12.6)?"""
    if summary.get("inventory") or summary.get("dilutive"):
        return True
    return bool(MATERIAL_FACT_TYPES & set(summary.get("facts_written", ())))
