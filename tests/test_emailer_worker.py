from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import app.db as app_db
from app.backup import prune_retention, run_pg_dump, write_manifest
from app.emailer.digests import render_weekly_digest, send_daily_digest
from app.emailer.send import (
    email_killed,
    send_operator_email,
    set_email_kill_switch,
)
from app.models import Alert, Base, JobRun, LlmCall, PriceEOD, Tripwire
from app.worker import job_budget_check, run_job
from tests.factories import make_company

D = Decimal


class SmtpCapture:
    """SMTP capture shim (§20) — records messages instead of sending."""

    sent: list = []

    def __init__(self, host, port):
        self.host = host
        self.port = port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, user, password):
        pass

    def send_message(self, msg):
        SmtpCapture.sent.append(msg)


@pytest.fixture()
def smtp_env(monkeypatch, tmp_path):
    monkeypatch.setenv("SMTP_USER", "u")
    monkeypatch.setenv("SMTP_PASS", "p")
    monkeypatch.setenv("SMTP_FROM", "headframe@example.com")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.config import get_settings

    get_settings.cache_clear()
    SmtpCapture.sent = []
    yield
    get_settings.cache_clear()


def test_send_operator_email_via_capture(smtp_env):
    ok = send_operator_email("[Headframe] test", "body", transport_factory=SmtpCapture)
    assert ok is True
    assert len(SmtpCapture.sent) == 1
    msg = SmtpCapture.sent[0]
    assert msg["Subject"] == "[Headframe] test"
    assert msg["To"] == "test@example.com"


def test_kill_switch_suppresses_email_only(smtp_env):
    assert email_killed() is False
    set_email_kill_switch(True)
    assert email_killed() is True
    ok = send_operator_email("subject", "body", transport_factory=SmtpCapture)
    assert ok is False
    assert SmtpCapture.sent == []
    set_email_kill_switch(False)
    assert email_killed() is False


def make_alert(db_session, company, severity="info", **kw):
    tw = Tripwire(company_id=company.id, tw_type="price_move", params={},
                  label="1-day price move", status="fired", created_by="system")
    db_session.add(tw)
    db_session.flush()
    alert = Alert(tripwire_id=tw.id, company_id=company.id,
                  headline=kw.get("headline", "moved 20%"),
                  body=kw.get("body", "details"), severity=severity)
    db_session.add(alert)
    db_session.flush()
    return alert


def test_daily_digest_batches_info_alerts(db_session):
    c = make_company(db_session, ticker="DRY")
    a1 = make_alert(db_session, c)
    a2 = make_alert(db_session, c, headline="volume spike")
    emails = []
    sent = send_daily_digest(db_session, send_email=lambda s, b: emails.append((s, b)) or True)
    assert sent is True
    subject, body = emails[0]
    assert "Daily digest" in subject
    assert "moved 20%" in body and "volume spike" in body
    assert a1.emailed_at is not None and a2.emailed_at is not None

    # second run: nothing left to batch
    assert send_daily_digest(db_session, send_email=lambda s, b: True) is False


def test_weekly_digest_renders_from_fixtures(db_session):
    c = make_company(db_session, ticker="DRY")
    make_alert(db_session, c)
    tw = db_session.scalars(select(Tripwire)).first()
    tw.fired_at = datetime.now(timezone.utc)
    start = date(2026, 6, 11)
    d = start
    for close in (1.2, 1.0, 1.0, 1.0, 1.0, 1.0):
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        db_session.add(PriceEOD(company_id=c.id, date=d, close=D(str(close)),
                                currency="CAD"))
        d -= timedelta(days=1)
    db_session.flush()
    body = render_weekly_digest(db_session)
    assert "== Tripwires fired ==" in body
    assert "DRY: 1-day price move" in body
    assert "Biggest movers" in body
    assert "DRY: +20.0%" in body
    assert "Nickel price is missing" in body  # data-health nag (D-04)


@pytest.fixture()
def worker_db(tmp_path, monkeypatch):
    """Point the global engine at a temp file DB with tables created."""
    engine = create_engine(f"sqlite:///{tmp_path}/worker.db",
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    monkeypatch.setattr(app_db, "_engine", engine)
    monkeypatch.setattr(app_db, "_SessionLocal",
                        sessionmaker(bind=engine, expire_on_commit=False))
    yield engine
    engine.dispose()


def test_run_job_writes_job_runs_row(worker_db):
    run_job("test_ok", lambda session: {"answer": 42})
    Session = sessionmaker(bind=worker_db)
    with Session() as s:
        runs = s.scalars(select(JobRun)).all()
        assert len(runs) == 1
        assert runs[0].status == "ok"
        assert runs[0].detail == {"answer": 42}
        assert runs[0].finished_at is not None


def test_run_job_records_error_without_raising(worker_db):
    def explode(session):
        raise RuntimeError("boom")

    run_job("test_err", explode)  # must not raise (§14)
    Session = sessionmaker(bind=worker_db)
    with Session() as s:
        runs = s.scalars(select(JobRun).where(JobRun.job_name == "test_err")).all()
        assert len(runs) == 1
        assert runs[0].status == "error"
        assert "boom" in runs[0].detail["error"]


def test_budget_check_job(db_session):
    db_session.add(LlmCall(purpose="extract", model="claude-haiku-4-5-20251001",
                           input_tokens=1, output_tokens=1, est_cost_usd=D("11")))
    db_session.flush()
    detail = job_budget_check(db_session)
    assert detail["exceeded"] is True


def test_backup_prune_retention(db_session):
    old = datetime.now(timezone.utc) - timedelta(days=400)
    c = make_company(db_session, ticker="DRY")
    alert = make_alert(db_session, c)
    alert.created_at = old
    db_session.add(JobRun(job_name="x", status="ok",
                          started_at=old, created_at=old))
    db_session.add(LlmCall(purpose="extract", model="m", input_tokens=1,
                           output_tokens=1, est_cost_usd=D("0.01"), created_at=old))
    db_session.flush()
    counts = prune_retention(db_session)
    assert counts == {"alerts": 1, "job_runs": 1, "llm_calls": 1}


def test_pg_dump_skips_on_sqlite(smtp_env):
    assert run_pg_dump() is None  # non-postgres URL → warning + skip


def test_manifest_written(smtp_env, tmp_path):
    manifest = write_manifest()
    assert manifest.exists()
    assert "dumps:" in manifest.read_text()
