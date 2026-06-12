import uuid
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_company, get_llm
from app.api.serializers import company_summary, metric_payload, num
from app.compute.refresh import compute_refresh, latest_metrics
from app.db import get_db
from app.ingestion.price_provider import get_price_provider, sanitize_ticker
from app.ingestion.prices import backfill_company_prices
from app.ingestion.uploads import UploadError, handle_upload
from app.models import Alert, Company, Document, PriceEOD, Tripwire
from app.models.company import derive_commodity_basis
from app.models.queries import (
    current_dilutive,
    current_inventory,
    write_dilutive_rows,
    write_inventory_rows,
)
from app.seeding import resolve_with_fallback
from app.tripwires.arming import ensure_default_tripwires
from app.tripwires.dispatch import evaluate_document_tripwires
from app.workup.publish import generate_workup, latest_published_workup

router = APIRouter(prefix="/api/companies", tags=["companies"])


@router.get("")
def list_companies(db: Session = Depends(get_db)):
    companies = db.scalars(select(Company).order_by(Company.ticker)).all()
    return [company_summary(db, c) for c in companies]


class CompanyCreate(BaseModel):
    ticker: str
    exchange: str  # the guess; the resolver settles it
    name: str | None = None
    stage: str
    primary_commodity: str
    jurisdiction: str | None = None


@router.post("", status_code=201)
def add_company(payload: CompanyCreate, db: Session = Depends(get_db)):
    """Add-coverage flow (§17.3): sanitize → resolve → insert → backfill 3y →
    auto-arm tripwires. Unresolvable symbols fail loudly with the probe detail."""
    ticker = sanitize_ticker(payload.ticker)
    existing = db.scalars(select(Company).where(Company.ticker == ticker)).first()
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"{ticker} is already covered")

    provider = get_price_provider()
    info, result = resolve_with_fallback(provider, ticker, payload.exchange)
    if info is None:
        raise HTTPException(status_code=422, detail=f"could not resolve {ticker}: {result}")

    company = Company(
        ticker=ticker,
        exchange=result,
        name=info.name or payload.name or ticker,
        stage=payload.stage,
        primary_commodity=payload.primary_commodity,
        commodity_basis=derive_commodity_basis(payload.primary_commodity),
        jurisdiction=payload.jurisdiction,
        yf_symbol=info.symbol,
        newswire_query=info.name or payload.name or ticker,
    )
    db.add(company)
    db.flush()
    backfill_company_prices(db, provider, company, years=3)
    ensure_default_tripwires(db, company)
    return company_summary(db, company)


class CompanyPatch(BaseModel):
    stage: str | None = None
    primary_commodity: str | None = None
    commodity_basis: str | None = None
    jurisdiction: str | None = None
    mgmt_notes: str | None = None
    recovery_override: float | None = None
    website_rss: str | None = None
    newswire_query: str | None = None
    is_active: bool | None = None


@router.patch("/{company_id}")
def patch_company(
    payload: CompanyPatch,
    company: Company = Depends(get_company),
    db: Session = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    if "primary_commodity" in data and "commodity_basis" not in data:
        data["commodity_basis"] = derive_commodity_basis(data["primary_commodity"])
    if "recovery_override" in data and data["recovery_override"] is not None:
        data["recovery_override"] = Decimal(str(data["recovery_override"]))
    for key, value in data.items():
        setattr(company, key, value)
    db.flush()
    return company_summary(db, company)


@router.get("/{company_id}")
def get_company_detail(
    company: Company = Depends(get_company), db: Session = Depends(get_db)
):
    workup = latest_published_workup(db, company.id)
    metrics = latest_metrics(db, company.id)
    documents = db.scalars(
        select(Document)
        .where(Document.company_id == company.id)
        .order_by(Document.fetched_at.desc())
    ).all()
    tripwires = db.scalars(
        select(Tripwire).where(Tripwire.company_id == company.id)
    ).all()
    alerts = db.scalars(
        select(Alert)
        .where(Alert.company_id == company.id)
        .order_by(Alert.created_at.desc())
        .limit(20)
    ).all()
    return {
        **company_summary(db, company),
        "mgmt_notes": company.mgmt_notes,
        "recovery_override": num(company.recovery_override),
        "website_rss": company.website_rss,
        "newswire_query": company.newswire_query,
        "yf_symbol": company.yf_symbol,
        "jurisdiction": company.jurisdiction,
        "workup": {
            "version": workup.version,
            "status": workup.status,
            "sections": workup.sections,
            "risk_shape": workup.risk_shape,
            "composite_score": num(workup.composite_score),
            "generated_at": workup.generated_at.isoformat(),
        } if workup else None,
        "metrics": {k: metric_payload(v) for k, v in metrics.items()},
        "documents": [
            {
                "id": str(d.id), "doc_type": d.doc_type, "title": d.title,
                "ingest_source": d.ingest_source, "restricted": d.restricted,
                "extraction_status": d.extraction_status,
                "published_at": d.published_at.isoformat() if d.published_at else None,
                "fetched_at": d.fetched_at.isoformat(),
                "classification": d.classification,
            }
            for d in documents
        ],
        "tripwires": [
            {
                "id": str(t.id), "tw_type": t.tw_type, "label": t.label,
                "status": t.status, "params": t.params,
                "fired_at": t.fired_at.isoformat() if t.fired_at else None,
                "evidence": t.evidence, "created_by": t.created_by,
            }
            for t in tripwires
        ],
        "alerts": [
            {
                "id": str(a.id), "headline": a.headline, "severity": a.severity,
                "created_at": a.created_at.isoformat(),
                "read_at": a.read_at.isoformat() if a.read_at else None,
            }
            for a in alerts
        ],
    }


@router.get("/{company_id}/prices")
def get_prices(
    days: int = 365,
    company: Company = Depends(get_company),
    db: Session = Depends(get_db),
):
    cutoff = date.today() - timedelta(days=days)
    bars = db.scalars(
        select(PriceEOD)
        .where(PriceEOD.company_id == company.id, PriceEOD.date >= cutoff)
        .order_by(PriceEOD.date)
    ).all()
    return [
        {
            "date": b.date.isoformat(), "open": num(b.open), "high": num(b.high),
            "low": num(b.low), "close": num(b.close), "volume": b.volume,
        }
        for b in bars
    ]


@router.post("/{company_id}/documents", status_code=201)
async def upload_document(
    doc_type: str = Form(...),
    restricted: bool = Form(False),
    file: UploadFile = File(...),
    company: Company = Depends(get_company),
    db: Session = Depends(get_db),
):
    content = await file.read()
    try:
        doc = handle_upload(
            db, company, filename=file.filename or "upload.pdf",
            content=content, doc_type=doc_type, restricted=restricted,
        )
    except UploadError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    evaluate_document_tripwires(db, company, doc)
    return {"id": str(doc.id), "title": doc.title, "extraction_status": doc.extraction_status}


@router.post("/{company_id}/regenerate")
def regenerate(
    company: Company = Depends(get_company),
    db: Session = Depends(get_db),
    llm=Depends(get_llm),
):
    """Manual regen bypasses the 6h debounce but still passes the full gate (§17.5)."""
    from app.emailer.send import send_operator_email

    workup = generate_workup(db, company, llm, notify=send_operator_email)
    return {"version": workup.version, "status": workup.status}


# --- inventory editor (§15) ---

class InventoryRowIn(BaseModel):
    project_name: str
    category: str
    metal: str
    quantity: float
    unit: str
    grade: float | None = None
    grade_unit: str | None = None
    effective_date: date


@router.get("/{company_id}/inventory")
def get_inventory(company: Company = Depends(get_company), db: Session = Depends(get_db)):
    return [
        {
            "id": str(r.id), "project_name": r.project_name, "category": r.category,
            "metal": r.metal, "quantity": num(r.quantity), "unit": r.unit,
            "grade": num(r.grade), "grade_unit": r.grade_unit,
            "effective_date": r.effective_date.isoformat(),
        }
        for r in current_inventory(db, company.id)
    ]


@router.post("/{company_id}/inventory", status_code=201)
def post_inventory(
    rows: list[InventoryRowIn],
    company: Company = Depends(get_company),
    db: Session = Depends(get_db),
):
    """POST supersedes per §7.7 rules — all prior rows for the same project."""
    if not rows:
        raise HTTPException(status_code=422, detail="no rows supplied")
    from app.ingestion.documents import store_document

    # operator-entered rows cite a synthetic manual-entry document
    doc = store_document(
        db, company, doc_type="other",
        content=f"manual inventory entry {date.today().isoformat()} {uuid.uuid4()}".encode(),
        title="Manual inventory entry", ingest_source="manual",
    )
    by_project: dict[str, list[dict]] = {}
    eff: dict[str, date] = {}
    for row in rows:
        by_project.setdefault(row.project_name, []).append(
            {
                "category": row.category, "metal": row.metal,
                "quantity": Decimal(str(row.quantity)), "unit": row.unit,
                "grade": Decimal(str(row.grade)) if row.grade is not None else None,
                "grade_unit": row.grade_unit,
            }
        )
        eff[row.project_name] = row.effective_date
    for project, project_rows in by_project.items():
        write_inventory_rows(
            db, company_id=company.id, project_name=project, rows=project_rows,
            effective_date=eff[project], source_document_id=doc.id,
        )
    compute_refresh(db, companies=[company])
    return get_inventory(company, db)


@router.delete("/{company_id}/inventory/{row_id}")
def delete_inventory(
    row_id: uuid.UUID,
    company: Company = Depends(get_company),
    db: Session = Depends(get_db),
):
    from app.models import MineralInventory

    row = db.get(MineralInventory, row_id)
    if row is None or row.company_id != company.id:
        raise HTTPException(status_code=404, detail="inventory row not found")
    db.delete(row)
    db.flush()
    return {"deleted": str(row_id)}


# --- dilutive editor (§15) ---

class DilutiveRowIn(BaseModel):
    kind: str
    count: int
    strike: float
    strike_currency: str = "CAD"
    expiry: date
    as_of: date


@router.get("/{company_id}/dilutive")
def get_dilutive(company: Company = Depends(get_company), db: Session = Depends(get_db)):
    return [
        {
            "id": str(r.id), "kind": r.kind, "count": r.count, "strike": num(r.strike),
            "strike_currency": r.strike_currency, "expiry": r.expiry.isoformat(),
            "as_of": r.as_of.isoformat(),
        }
        for r in current_dilutive(db, company.id)
    ]


@router.post("/{company_id}/dilutive", status_code=201)
def post_dilutive(
    rows: list[DilutiveRowIn],
    company: Company = Depends(get_company),
    db: Session = Depends(get_db),
):
    if not rows:
        raise HTTPException(status_code=422, detail="no rows supplied")
    from app.ingestion.documents import store_document

    doc = store_document(
        db, company, doc_type="other",
        content=f"manual dilutive entry {date.today().isoformat()} {uuid.uuid4()}".encode(),
        title="Manual dilutive entry", ingest_source="manual",
    )
    write_dilutive_rows(
        db, company_id=company.id,
        rows=[
            {
                "kind": r.kind, "count": r.count, "strike": Decimal(str(r.strike)),
                "strike_currency": r.strike_currency, "expiry": r.expiry,
            }
            for r in rows
        ],
        as_of=max(r.as_of for r in rows),
        source_document_id=doc.id,
    )
    ensure_default_tripwires(db, company)  # dilutive data can arm TW-8
    compute_refresh(db, companies=[company])
    return get_dilutive(company, db)


@router.delete("/{company_id}/dilutive/{row_id}")
def delete_dilutive(
    row_id: uuid.UUID,
    company: Company = Depends(get_company),
    db: Session = Depends(get_db),
):
    from app.models import DilutiveSecurity

    row = db.get(DilutiveSecurity, row_id)
    if row is None or row.company_id != company.id:
        raise HTTPException(status_code=404, detail="dilutive row not found")
    db.delete(row)
    db.flush()
    return {"deleted": str(row_id)}
