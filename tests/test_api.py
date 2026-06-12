from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_llm
from app.db import get_db
from app.extraction.llm import LlmClient
from app.main import create_app
from app.models.queries import write_fact
from tests.fake_anthropic import FakeAnthropic, json_response
from tests.factories import fact_kwargs, make_company, make_document
from tests.test_compute_refresh import make_full_company, setup_market
from tests.test_workup import GOLDEN_SECTIONS

D = Decimal


@pytest.fixture()
def client(db_session, monkeypatch):
    monkeypatch.chdir_done = False
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session

    def fake_llm():
        return LlmClient(FakeAnthropic(lambda kwargs: json_response(GOLDEN_SECTIONS)))

    app.dependency_overrides[get_llm] = fake_llm
    return TestClient(app)


def test_companies_list_empty(client):
    assert client.get("/api/companies").json() == []


def test_add_company_resolves_and_arms(client, db_session):
    resp = client.post("/api/companies", json={
        "ticker": "\xa0dry ", "exchange": "TSXV", "stage": "explorer",
        "primary_commodity": "gold",
    })
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["ticker"] == "DRY"
    assert body["name"] == "Dryden Gold Corp."
    tws = client.get(f"/api/companies/{body['id']}/tripwires").json()
    assert len(tws) >= 4


def test_add_company_unresolvable_422(client):
    resp = client.post("/api/companies", json={
        "ticker": "ZZZZ", "exchange": "TSXV", "stage": "explorer",
        "primary_commodity": "gold",
    })
    assert resp.status_code == 422
    assert "probed" in resp.json()["error"]["message"]


def test_company_detail_and_patch(client, db_session):
    c = make_company(db_session, ticker="DRY")
    resp = client.get(f"/api/companies/{c.id}")
    assert resp.status_code == 200
    assert resp.json()["workup"] is None

    resp = client.patch(f"/api/companies/{c.id}", json={"mgmt_notes": "Solid team."})
    assert resp.status_code == 200
    assert c.mgmt_notes == "Solid team."


def test_prices_endpoint(client, db_session):
    setup_market(db_session)
    c = make_full_company(db_session, ticker="PRC")
    resp = client.get(f"/api/companies/{c.id}/prices?days=365")
    assert resp.status_code == 200
    assert len(resp.json()) >= 1


def test_upload_document(client, db_session, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c = make_company(db_session, ticker="UPL")
    resp = client.post(
        f"/api/companies/{c.id}/documents",
        data={"doc_type": "mdna", "restricted": "false"},
        files={"file": ("q1.pdf", b"%PDF-1.4 test", "application/pdf")},
    )
    assert resp.status_code == 201
    assert resp.json()["extraction_status"] == "pending"

    bad = client.post(
        f"/api/companies/{c.id}/documents",
        data={"doc_type": "mdna"},
        files={"file": ("evil.exe", b"x", "application/octet-stream")},
    )
    assert bad.status_code == 422


def test_regenerate_bypasses_debounce(client, db_session):
    setup_market(db_session)
    c = make_full_company(db_session, ticker="RGN")
    from app.compute.refresh import compute_refresh

    compute_refresh(db_session, today=date(2026, 6, 12))
    first = client.post(f"/api/companies/{c.id}/regenerate")
    assert first.status_code == 200
    assert first.json() == {"version": 1, "status": "published"}
    # immediately again — manual regen ignores the 6h debounce (§17.5)
    second = client.post(f"/api/companies/{c.id}/regenerate")
    assert second.json()["version"] == 2


def test_inventory_editor(client, db_session, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c = make_company(db_session, ticker="INV")
    resp = client.post(f"/api/companies/{c.id}/inventory", json=[{
        "project_name": "Main", "category": "mi", "metal": "gold",
        "quantity": 1000000, "unit": "oz", "grade": 2.0, "grade_unit": "g/t",
        "effective_date": "2026-02-01",
    }])
    assert resp.status_code == 201
    rows = client.get(f"/api/companies/{c.id}/inventory").json()
    assert len(rows) == 1

    deleted = client.delete(f"/api/companies/{c.id}/inventory/{rows[0]['id']}")
    assert deleted.status_code == 200
    assert client.get(f"/api/companies/{c.id}/inventory").json() == []


def test_dilutive_editor_arms_tw8(client, db_session, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c = make_company(db_session, ticker="DIL")
    resp = client.post(f"/api/companies/{c.id}/dilutive", json=[{
        "kind": "warrant", "count": 1000000, "strike": 0.5,
        "strike_currency": "CAD", "expiry": "2027-06-30", "as_of": "2026-03-31",
    }])
    assert resp.status_code == 201
    tws = client.get(f"/api/companies/{c.id}/tripwires").json()
    assert any(t["tw_type"] == "warrant_cliff" for t in tws)


def test_tripwire_create_patch(client, db_session):
    c = make_company(db_session, ticker="TWX")
    created = client.post(f"/api/companies/{c.id}/tripwires",
                          json={"keyword": "Levack"}).json()
    assert created["tw_type"] == "custom_keyword"
    assert created["created_by"] == "operator"

    patched = client.patch(f"/api/tripwires/{created['id']}",
                           json={"params": {"keyword": "Crean Hill"}, "status": "disabled"})
    assert patched.json()["status"] == "disabled"
    assert patched.json()["params"]["keyword"] == "Crean Hill"

    rearmed = client.patch(f"/api/tripwires/{created['id']}", json={"status": "armed"})
    assert rearmed.json()["status"] == "armed"


def test_alerts_feed_and_read(client, db_session):
    from tests.test_emailer_worker import make_alert

    c = make_company(db_session, ticker="ALT")
    alert = make_alert(db_session, c)
    feed = client.get("/api/alerts?unread=true").json()
    assert len(feed) == 1

    client.post(f"/api/alerts/{alert.id}/read")
    assert client.get("/api/alerts?unread=true").json() == []

    make_alert(db_session, c)
    make_alert(db_session, c)
    assert client.post("/api/alerts/read-all").json()["marked"] == 2


def test_positions_and_portfolio(client, db_session):
    setup_market(db_session)
    c = make_full_company(db_session, ticker="POS")
    resp = client.put(f"/api/positions/{c.id}", json={
        "shares": 12000, "avg_cost": 0.80, "cost_currency": "CAD",
    })
    assert resp.status_code == 200
    row = resp.json()
    assert row["market_value"] == 12000.0  # 12000 × $1.00 close
    assert row["pnl_abs"] == 2400.0

    lens = client.get("/api/portfolio").json()
    assert lens["totals"]["book_value"] == 12000.0
    assert lens["barbell"]["targets"] is None  # D-08: no invented default

    bad = client.put("/api/portfolio/targets",
                     json={"compounder": 50, "torque": 30, "lottery": 10})
    assert bad.status_code == 422

    ok = client.put("/api/portfolio/targets",
                    json={"compounder": 50, "torque": 30, "lottery": 20})
    assert ok.status_code == 200
    lens = client.get("/api/portfolio").json()
    assert lens["barbell"]["targets"]["compounder"] == 50.0
    assert lens["barbell"]["deviation_pp"] is not None

    assert client.delete(f"/api/positions/{c.id}").status_code == 200


def test_review_queue_actions(client, db_session):
    c = make_company(db_session, ticker="REV")
    doc = make_document(db_session, c)
    parked = write_fact(db_session, **fact_kwargs(
        c, doc, value_numeric=D("5000000"), extraction_confidence=D("0.4"),
    ), needs_review=True)
    queue = client.get("/api/review").json()
    assert len(queue["facts"]) == 1
    assert queue["facts"][0]["confidence"] == 0.4

    resp = client.post(f"/api/review/facts/{parked.id}", json={"action": "approve"})
    assert resp.json()["action"] == "approved"
    assert client.get("/api/review").json()["facts"] == []

    parked2 = write_fact(db_session, **fact_kwargs(
        c, doc, value_numeric=D("7000000"), extraction_confidence=D("0.3"),
    ), needs_review=True)
    resp = client.post(f"/api/review/facts/{parked2.id}",
                       json={"action": "edit", "value": 7100000})
    assert resp.json()["action"] == "edited"

    parked3 = write_fact(db_session, **fact_kwargs(
        c, doc, value_numeric=D("1"), extraction_confidence=D("0.2"),
    ), needs_review=True)
    resp = client.post(f"/api/review/facts/{parked3.id}", json={"action": "reject"})
    assert resp.json()["action"] == "rejected"


def test_manual_fact_override(client, db_session):
    c = make_company(db_session, ticker="MAN")
    resp = client.post("/api/facts", json={
        "company_id": str(c.id), "fact_type": "cash_and_equivalents",
        "value": 9000000, "unit": "CAD", "currency": "CAD", "as_of": "2026-06-01",
    })
    assert resp.status_code == 201
    assert resp.json()["method"] == "manual"

    bad = client.post("/api/facts", json={
        "company_id": str(c.id), "fact_type": "made_up_thing",
        "value": 1, "unit": "CAD", "as_of": "2026-06-01",
    })
    assert bad.status_code == 422


def test_system_health_and_metals(client, db_session):
    health = client.get("/api/system").json()
    assert health["db_ok"] is True
    assert health["metals"]["nickel"]["stale"] is True

    resp = client.post("/api/metals", json={
        "metal": "nickel", "price_usd": 7.25, "as_of": "2026-06-10",
    })
    assert resp.status_code == 201
    assert resp.json()["manual"] is True

    bad = client.post("/api/metals", json={
        "metal": "unobtainium", "price_usd": 1, "as_of": "2026-06-10",
    })
    assert bad.status_code == 422


def test_kill_switch_toggle(client, monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        assert client.post("/api/system/email-kill-switch").json()["email_kill_switch"] is True
        assert client.post("/api/system/email-kill-switch").json()["email_kill_switch"] is False
    finally:
        get_settings.cache_clear()


def test_jobs_endpoint(client, db_session):
    from app.models import JobRun
    from datetime import datetime, timezone

    db_session.add(JobRun(job_name="prices_daily", status="ok",
                          started_at=datetime.now(timezone.utc)))
    db_session.flush()
    runs = client.get("/api/jobs?limit=50").json()
    assert runs[0]["job_name"] == "prices_daily"


def test_error_envelope_shape(client):
    resp = client.get("/api/companies/00000000-0000-0000-0000-000000000000")
    assert resp.status_code == 404
    body = resp.json()
    assert body["error"]["code"] == "404"
    assert "message" in body["error"]
