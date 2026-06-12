"""Nightly backup + retention pruning (§18)."""
import gzip
import logging
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Alert, JobRun, LlmCall

logger = logging.getLogger(__name__)

RETAIN_DUMPS = 14
RETENTION_DAYS = {"alerts": 365, "job_runs": 90, "llm_calls": 365}


def backup_dir() -> Path:
    return Path(get_settings().DATA_DIR) / "backups"


def run_pg_dump(today: date | None = None) -> Path | None:
    """pg_dump to data/backups/headframe-YYYYMMDD.sql.gz; non-postgres URLs
    (tests) skip with a warning."""
    settings = get_settings()
    if not settings.DATABASE_URL.startswith("postgresql"):
        logger.warning("backup.skipped reason=non_postgres_url")
        return None
    today = today or date.today()
    out_dir = backup_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"headframe-{today.strftime('%Y%m%d')}.sql.gz"
    dsn = settings.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    result = subprocess.run(
        ["pg_dump", "--no-owner", dsn], capture_output=True, timeout=600
    )
    if result.returncode != 0:
        logger.error("backup.pg_dump_failed stderr=%s", result.stderr[-500:])
        return None
    with gzip.open(target, "wb") as f:
        f.write(result.stdout)
    return target


def prune_dumps() -> int:
    dumps = sorted(backup_dir().glob("headframe-*.sql.gz"))
    removed = 0
    for old in dumps[:-RETAIN_DUMPS]:
        old.unlink()
        removed += 1
    return removed


def write_manifest() -> Path:
    """MANIFEST.txt lists the dumps and data/docs so a copy of data/ + the
    dump is a full restore (§18)."""
    out_dir = backup_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    docs_dir = Path(get_settings().DATA_DIR) / "docs"
    lines = [f"generated: {datetime.now(timezone.utc).isoformat()}", "", "dumps:"]
    for dump in sorted(out_dir.glob("headframe-*.sql.gz")):
        lines.append(f"  {dump.name} ({dump.stat().st_size} bytes)")
    lines.append("")
    lines.append("documents:")
    if docs_dir.exists():
        for path in sorted(docs_dir.rglob("*")):
            if path.is_file():
                lines.append(f"  {path.relative_to(docs_dir.parent)}")
    manifest = out_dir / "MANIFEST.txt"
    manifest.write_text("\n".join(lines) + "\n")
    return manifest


def prune_retention(session: Session, now: datetime | None = None) -> dict[str, int]:
    """alerts 365d, job_runs 90d, llm_calls 365d (§18). Workup versions: keep all."""
    now = now or datetime.now(timezone.utc)
    counts = {}
    for name, model, days in (
        ("alerts", Alert, RETENTION_DAYS["alerts"]),
        ("job_runs", JobRun, RETENTION_DAYS["job_runs"]),
        ("llm_calls", LlmCall, RETENTION_DAYS["llm_calls"]),
    ):
        cutoff = now - timedelta(days=days)
        result = session.execute(delete(model).where(model.created_at < cutoff))
        counts[name] = result.rowcount or 0
    session.flush()
    return counts


def backup_nightly(session: Session) -> dict:
    dump = run_pg_dump()
    removed = prune_dumps()
    write_manifest()
    pruned = prune_retention(session)
    return {"dump": str(dump) if dump else None, "dumps_removed": removed, "pruned": pruned}
