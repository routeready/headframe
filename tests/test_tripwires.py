from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.models import Alert, PriceEOD, Tripwire
from app.tripwires import rules
from app.tripwires.dispatch import (
    evaluate_document_tripwires,
    evaluate_fact_tripwires,
    evaluate_news_tripwires,
    evaluate_price_tripwires,
)
from tests.factories import fact_kwargs, make_company, make_document
from app.models.queries import write_fact

D = Decimal


# --- rule evaluators: one firing + one non-firing case each (§20) ---

def test_tw1_guidance_breach():
    fired, evidence = rules.eval_guidance_breach(D("1450"), D("1400"))
    assert fired and evidence["aisc_reported"] == "1450"
    assert rules.eval_guidance_breach(D("1350"), D("1400")) == (False, {})
    assert rules.eval_guidance_breach(None, D("1400")) == (False, {})


def test_tw2_financing():
    fired, evidence = rules.eval_news_type("financing", "financing")
    assert fired and evidence == {"event_type": "financing"}
    assert rules.eval_news_type("assay", "financing") == (False, {})


def test_tw3_assay():
    assert rules.eval_news_type("assay", "assay")[0] is True
    assert rules.eval_news_type("corporate", "assay")[0] is False


def test_tw4_resource_update():
    assert rules.eval_news_type("resource_update", "resource_update")[0] is True
    assert rules.eval_news_type("guidance", "resource_update")[0] is False
    assert rules.eval_resource_doc_ingest("ni43101")[0] is True
    assert rules.eval_resource_doc_ingest("mdna")[0] is False


def test_tw5_price_move():
    fired, evidence = rules.eval_price_move(D("1.00"), D("1.15"), 15)
    assert fired and evidence["change_pct"] == "15.00"
    fired, evidence = rules.eval_price_move(D("1.00"), D("0.84"), 15)
    assert fired  # -16% also fires (abs)
    assert rules.eval_price_move(D("1.00"), D("1.10"), 15) == (False, {})
    assert rules.eval_price_move(None, D("1.10"), 15) == (False, {})


def test_tw6_volume_spike():
    fired, evidence = rules.eval_volume_spike(2_000_000, D("400000"), 4)
    assert fired and evidence["volume"] == 2_000_000
    assert rules.eval_volume_spike(1_000_000, D("400000"), 4) == (False, {})
    assert rules.eval_volume_spike(None, D("400000"), 4) == (False, {})


def test_tw7_runway_low():
    fired, evidence = rules.eval_runway_low(D("5.5"), 6)
    assert fired and evidence["runway_months"] == "5.5"
    assert rules.eval_runway_low(D("8"), 6) == (False, {})
    assert rules.eval_runway_low(None, 6, self_funding=True) == (False, {})


def test_tw8_warrant_cliff():
    fired, evidence = rules.eval_warrant_cliff(D("45"), 60)
    assert fired and evidence["warrant_cliff_days"] == "45"
    assert rules.eval_warrant_cliff(D("90"), 60) == (False, {})
    assert rules.eval_warrant_cliff(None, 60) == (False, {})


def test_tw9_custom_keyword():
    fired, evidence = rules.eval_custom_keyword("Drilling at Levack continues", "Levack")
    assert fired and evidence == {"keyword": "Levack"}
    assert rules.eval_custom_keyword("Drilling continues", "Levack") == (False, {})
    assert rules.eval_custom_keyword("anything", None) == (False, {})


# --- dispatch integration ---

def add_tripwire(db_session, company, tw_type, params=None, status="armed"):
    tw = Tripwire(company_id=company.id, tw_type=tw_type, params=params or {},
                  label=tw_type, status=status, created_by="system")
    db_session.add(tw)
    db_session.flush()
    return tw


def add_prices(db_session, company, closes, volumes=None):
    start = date(2026, 6, 11)
    d = start
    rows = []
    for i, close in enumerate(closes):
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        rows.append(PriceEOD(company_id=company.id, date=d, close=D(str(close)),
                             volume=(volumes[i] if volumes else 100000), currency="CAD"))
        d -= timedelta(days=1)
    db_session.add_all(rows)
    db_session.flush()


def test_price_move_fires_alert_and_emails_nothing_for_info(db_session):
    c = make_company(db_session, ticker="DRY")
    tw = add_tripwire(db_session, c, "price_move", {"pct": 15})
    add_prices(db_session, c, [1.20, 1.00, 1.00])  # +20% day move
    emails = []
    alerts = evaluate_price_tripwires(db_session, c, send_email=lambda s, b: emails.append(s))
    assert len(alerts) == 1
    assert alerts[0].severity == "info"  # TW-5 is info → digest, not immediate email
    assert emails == []
    assert tw.status == "fired"
    assert tw.evidence["change_pct"] == "20.00"


def test_fired_tripwire_does_not_refire(db_session):
    c = make_company(db_session, ticker="DRY")
    add_tripwire(db_session, c, "price_move", {"pct": 15}, status="fired")
    add_prices(db_session, c, [1.20, 1.00])
    alerts = evaluate_price_tripwires(db_session, c, send_email=lambda s, b: True)
    assert alerts == []  # stays fired until operator re-arms (§7.11)


def test_volume_spike_fires(db_session):
    c = make_company(db_session, ticker="DRY")
    add_tripwire(db_session, c, "volume_spike", {"mult": 4})
    add_prices(db_session, c, [1.0] * 31, volumes=[2_000_000] + [100_000] * 30)
    alerts = evaluate_price_tripwires(db_session, c, send_email=lambda s, b: True)
    assert len(alerts) == 1
    assert alerts[0].severity == "info"


def test_guidance_breach_material_emails_immediately(db_session):
    c = make_company(db_session, ticker="WRLG", stage="producer")
    doc = make_document(db_session, c)
    write_fact(db_session, **fact_kwargs(c, doc, fact_type="aisc_reported",
               value_numeric=D("1500"), unit="USD/oz", currency="USD",
               period_end=date(2026, 3, 31)))
    write_fact(db_session, **fact_kwargs(c, doc, fact_type="aisc_guidance_high",
               value_numeric=D("1400"), unit="USD/oz", currency="USD",
               period_end=date(2026, 12, 31)))
    add_tripwire(db_session, c, "guidance_breach")
    emails = []
    alerts = evaluate_fact_tripwires(db_session, c, send_email=lambda s, b: emails.append(s) or True)
    assert len(alerts) == 1
    assert alerts[0].severity == "material"
    assert alerts[0].emailed_at is not None
    assert emails == ["[Headframe] WRLG: guidance_breach"]


def test_news_tripwires_financing_and_keyword(db_session, tmp_path):
    c = make_company(db_session, ticker="NICU", name="Magna Mining Inc.")
    add_tripwire(db_session, c, "financing_announced")
    add_tripwire(db_session, c, "custom_keyword", {"keyword": "Levack"})
    path = tmp_path / "news.txt"
    path.write_text("Magna Mining announces financing; Levack drilling update.")
    doc = make_document(db_session, c, doc_type="news_release", local_path=str(path),
                        title="Magna announces $25M financing")
    doc.classification = {"event_type": "financing", "summary": "A $25M bought deal."}
    db_session.flush()

    emails = []
    alerts = evaluate_news_tripwires(db_session, c, doc,
                                     send_email=lambda s, b: emails.append(s) or True)
    assert len(alerts) == 2
    severities = {a.severity for a in alerts}
    assert severities == {"material", "info"}  # TW-2 material, TW-9 info
    assert len(emails) == 1  # only the material one emailed immediately
    evidence_docs = {a.tripwire_id for a in alerts}
    assert len(evidence_docs) == 2


def test_document_ingest_fires_resource_update(db_session):
    c = make_company(db_session, ticker="DRY")
    add_tripwire(db_session, c, "resource_update")
    doc = make_document(db_session, c, doc_type="ni43101", title="Gold Rock 43-101")
    alerts = evaluate_document_tripwires(db_session, c, doc, send_email=lambda s, b: True)
    assert len(alerts) == 1
    assert alerts[0].severity == "material"
    tw = db_session.scalars(select(Tripwire).where(Tripwire.company_id == c.id)).one()
    assert tw.evidence["document_id"] == str(doc.id)


def test_runway_low_fires_from_stored_metrics(db_session):
    from app.compute.refresh import write_metric
    from app.compute.metrics import MetricResult

    c = make_company(db_session, ticker="DRY")
    add_tripwire(db_session, c, "runway_low", {"months": 6})
    write_metric(db_session, c.id, "runway_months",
                 MetricResult(value=D("4.2"), status="ok"), "months")
    db_session.flush()
    alerts = evaluate_fact_tripwires(db_session, c, send_email=lambda s, b: True)
    assert len(alerts) == 1
    assert alerts[0].severity == "material"


def test_warrant_cliff_fires_from_metrics_dict(db_session):
    from app.compute.metrics import MetricResult

    c = make_company(db_session, ticker="DRY")
    add_tripwire(db_session, c, "warrant_cliff", {"days": 60})
    metrics = {"warrant_cliff_days": MetricResult(value=D("30"), status="ok")}
    alerts = evaluate_fact_tripwires(db_session, c, metrics, send_email=lambda s, b: True)
    assert len(alerts) == 1
    assert alerts[0].severity == "info"
