"""Scheduler / worker process (§14). APScheduler, timezone America/Toronto.

Every job: wrapped in try/except → job_runs row; failures never kill the
process; jobs are idempotent (unique keys + sha256 dedupe make re-runs
double-write nothing).
"""
import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import Company, Document, JobRun

logger = logging.getLogger(__name__)

# pending workup regen requests (company ids) — populated by the extraction
# queue on material fact changes, drained (debounced) by workup_regen_queue
_REGEN_PENDING: set = set()
_BUDGET_ALERTED = {"at": None}


def request_regen(company_id) -> None:
    _REGEN_PENDING.add(company_id)


def run_job(name: str, fn) -> None:
    """Wrapper: one job_runs row per execution; exceptions logged, never raised."""
    with session_scope() as session:
        run = JobRun(job_name=name, status="ok", started_at=datetime.now(timezone.utc))
        session.add(run)
        session.flush()
        try:
            detail = fn(session)
            run.detail = detail if isinstance(detail, dict) else {"result": detail}
        except Exception as e:  # noqa: BLE001 — failures never kill the process (§14)
            session.rollback()
            logger.exception("job.failed name=%s", name)
            run = JobRun(
                job_name=name, status="error",
                started_at=datetime.now(timezone.utc),
                detail={"error": str(e)[:2000]},
            )
            session.add(run)
        run.finished_at = datetime.now(timezone.utc)


# --- job bodies (each takes a session, returns a detail dict) ---

def job_prices_daily(session) -> dict:
    from app.ingestion.price_provider import get_price_provider
    from app.ingestion.prices import pull_daily_prices, pull_fx
    from app.tripwires.dispatch import evaluate_price_tripwires

    provider = get_price_provider()
    new_bars = pull_daily_prices(session, provider)
    fx_written = pull_fx(session, provider, get_settings().FX_PAIR)
    fired = 0
    for company_id in new_bars:
        company = session.get(Company, company_id)
        fired += len(evaluate_price_tripwires(session, company))
    return {"companies_updated": len(new_bars), "fx_rows": fx_written, "alerts": fired}


def job_metals_daily(session) -> dict:
    from app.ingestion.metals import get_metals_provider, upsert_metal_price

    quotes = get_metals_provider().latest()
    for q in quotes:
        upsert_metal_price(session, q.metal, q.date, q.price_usd)
    return {"quotes": len(quotes)}


def job_news_poll(session) -> dict:
    from app.ingestion.news_poller import poll_news

    created = poll_news(session)
    return {"new_documents": len(created)}


def job_sedar_poll(session) -> dict:
    from app.ingestion.sedar_fetcher import fetch_sedar_documents
    from app.tripwires.dispatch import evaluate_document_tripwires

    created = fetch_sedar_documents(session)
    for doc in created:
        company = session.get(Company, doc.company_id)
        evaluate_document_tripwires(session, company, doc)
    return {"new_documents": len(created)}


def job_extraction_queue(session) -> dict:
    from app.compute.refresh import compute_refresh
    from app.extraction.extract import process_document
    from app.extraction.llm import BudgetExceededError, ExtractionCache, LlmClient
    from app.tripwires.dispatch import evaluate_fact_tripwires, evaluate_news_tripwires
    from app.workup.publish import is_material_change

    pending = session.scalars(
        select(Document).where(Document.extraction_status == "pending").limit(10)
    ).all()
    llm = LlmClient()
    cache = ExtractionCache()
    processed = 0
    for doc in pending:
        company = session.get(Company, doc.company_id)
        try:
            summary = process_document(session, doc, llm, cache)
        except BudgetExceededError:
            logger.warning("extraction.budget_hold — queue paused, nothing lost")
            break
        processed += 1
        if summary.get("classification") is not None:
            evaluate_news_tripwires(session, company, doc)
        if summary["facts_written"] or summary["inventory"] or summary["dilutive"]:
            results = compute_refresh(session, companies=[company])
            evaluate_fact_tripwires(session, company, results.get(company.id))
            if is_material_change(summary):
                request_regen(company.id)
    return {"processed": processed, "pending_remaining": len(pending) - processed}


def job_compute_refresh(session) -> dict:
    from app.compute.refresh import compute_refresh

    results = compute_refresh(session)
    return {"companies": len(results)}


def job_workup_regen_queue(session) -> dict:
    from app.emailer.send import send_operator_email
    from app.extraction.llm import LlmClient
    from app.workup.publish import generate_workup, should_regen

    done = 0
    for company_id in list(_REGEN_PENDING):
        if not should_regen(session, company_id):
            continue  # debounced: at most one regen per company per 6h (§12.6)
        company = session.get(Company, company_id)
        generate_workup(session, company, LlmClient(), notify=send_operator_email)
        _REGEN_PENDING.discard(company_id)
        done += 1
    return {"regenerated": done, "still_pending": len(_REGEN_PENDING)}


def job_weekly_workup_refresh(session) -> dict:
    companies = session.scalars(select(Company).where(Company.is_active.is_(True))).all()
    for company in companies:
        request_regen(company.id)
        # weekly refresh ignores debounce by forcing through the queue next poll
    return {"queued": len(companies)}


def job_daily_digest(session) -> dict:
    from app.emailer.digests import send_daily_digest

    return {"sent": send_daily_digest(session)}


def job_weekly_digest(session) -> dict:
    from app.emailer.digests import send_weekly_digest

    return {"sent": send_weekly_digest(session)}


def job_backup_nightly(session) -> dict:
    from app.backup import backup_nightly

    return backup_nightly(session)


def job_budget_check(session) -> dict:
    from app.emailer.send import send_operator_email
    from app.extraction.llm import budget_exceeded, llm_spend_24h

    exceeded = budget_exceeded(session)
    if exceeded:
        today = datetime.now(timezone.utc).date()
        if _BUDGET_ALERTED["at"] != today:  # one alert email per day, not per hour
            send_operator_email(
                f"[{get_settings().APP_NAME}] LLM budget exceeded — jobs paused",
                f"Rolling-24h LLM spend ${llm_spend_24h(session)} exceeds the "
                f"${get_settings().LLM_DAILY_BUDGET_USD} budget. Extraction and "
                "synthesis queues hold until spend rolls off; nothing is lost.",
            )
            _BUDGET_ALERTED["at"] = today
    return {"exceeded": exceeded}


def build_scheduler():
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.interval import IntervalTrigger

    tz = get_settings().TZ
    poll_minutes = get_settings().NEWS_POLL_MINUTES
    sched = BlockingScheduler(timezone=tz)

    def add(name, fn, trigger):
        sched.add_job(lambda fn=fn, name=name: run_job(name, fn), trigger,
                      id=name, max_instances=1, coalesce=True)

    add("prices_daily", job_prices_daily,
        CronTrigger(day_of_week="mon-fri", hour=18, minute=30, timezone=tz))
    add("metals_daily", job_metals_daily,
        CronTrigger(day_of_week="mon-fri", hour=18, minute=40, timezone=tz))
    add("news_poll", job_news_poll,
        CronTrigger(hour="6-20", minute=f"*/{min(poll_minutes, 59)}", timezone=tz))
    if get_settings().SEDAR_POLL_ENABLED:
        add("sedar_poll", job_sedar_poll, CronTrigger(hour=7, minute=10, timezone=tz))
    add("extraction_queue", job_extraction_queue, IntervalTrigger(seconds=30))
    add("compute_refresh", job_compute_refresh, CronTrigger(hour=19, minute=0, timezone=tz))
    add("workup_regen_queue", job_workup_regen_queue, IntervalTrigger(seconds=60))
    add("weekly_workup_refresh", job_weekly_workup_refresh,
        CronTrigger(day_of_week="sun", hour=6, minute=0, timezone=tz))
    add("daily_digest", job_daily_digest, CronTrigger(hour=7, minute=0, timezone=tz))
    add("weekly_digest", job_weekly_digest,
        CronTrigger(day_of_week="mon", hour=7, minute=0, timezone=tz))
    add("backup_nightly", job_backup_nightly, CronTrigger(hour=2, minute=30, timezone=tz))
    add("budget_check", job_budget_check, IntervalTrigger(hours=1))
    return sched


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    if not get_settings().RUN_SCHEDULER:
        logger.info("RUN_SCHEDULER=false — worker exiting")
        return
    logger.info("worker starting — timezone %s", get_settings().TZ)
    build_scheduler().start()


if __name__ == "__main__":
    main()
