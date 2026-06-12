"""Positions CRUD + portfolio lens (§7.13, §15, §16.4)."""
import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.serializers import num, one_day_move
from app.db import get_db
from app.ingestion.prices import fx_rate_on, latest_close
from app.models import Company, PortfolioTarget, Position, Tripwire
from app.workup.publish import latest_published_workup

router = APIRouter(prefix="/api", tags=["portfolio"])


def _position_row(db: Session, position: Position) -> dict:
    company = db.get(Company, position.company_id)
    close = latest_close(db, position.company_id)
    market_value = pnl_abs = pnl_pct = None
    incomplete = position.shares is None or position.avg_cost is None
    if not incomplete and close is not None:
        avg_cost_cad = position.avg_cost
        if position.cost_currency == "USD":
            fx = fx_rate_on(db, date.today())
            avg_cost_cad = position.avg_cost * fx if fx is not None else None
        market_value = position.shares * close.close
        if avg_cost_cad is not None:
            cost = position.shares * avg_cost_cad
            pnl_abs = market_value - cost
            pnl_pct = (pnl_abs / cost * 100) if cost else None
    workup = latest_published_workup(db, position.company_id)
    tripwires = db.scalars(
        select(Tripwire).where(Tripwire.company_id == position.company_id)
    ).all()
    return {
        "company_id": str(position.company_id),
        "ticker": company.ticker,
        "name": company.name,
        "shares": num(position.shares),
        "avg_cost": num(position.avg_cost),
        "cost_currency": position.cost_currency,
        "opened_at": position.opened_at.isoformat() if position.opened_at else None,
        "note": position.note,
        "last_close": num(close.close) if close else None,
        "market_value": num(market_value),
        "pnl_abs": num(pnl_abs),
        "pnl_pct": num(pnl_pct),
        "one_day_move_pct": one_day_move(db, position.company_id),
        "risk_shape": workup.risk_shape if workup else "unclassified",
        "tripwires": {
            "armed": sum(1 for t in tripwires if t.status == "armed"),
            "fired": sum(1 for t in tripwires if t.status == "fired"),
        },
        "incomplete": incomplete,
    }


@router.get("/positions")
def list_positions(db: Session = Depends(get_db)):
    rows = db.scalars(select(Position)).all()
    return [_position_row(db, p) for p in rows]


class PositionPut(BaseModel):
    shares: float
    avg_cost: float
    cost_currency: str = "CAD"
    opened_at: date | None = None
    note: str | None = None


@router.put("/positions/{company_id}")
def put_position(
    company_id: uuid.UUID, payload: PositionPut, db: Session = Depends(get_db)
):
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="company not found")
    position = db.scalars(
        select(Position).where(Position.company_id == company_id)
    ).first()
    if position is None:
        position = Position(company_id=company_id)
        db.add(position)
    position.shares = Decimal(str(payload.shares))
    position.avg_cost = Decimal(str(payload.avg_cost))
    position.cost_currency = payload.cost_currency
    position.opened_at = payload.opened_at
    position.note = payload.note
    db.flush()
    return _position_row(db, position)


@router.delete("/positions/{company_id}")
def delete_position(company_id: uuid.UUID, db: Session = Depends(get_db)):
    position = db.scalars(
        select(Position).where(Position.company_id == company_id)
    ).first()
    if position is None:
        raise HTTPException(status_code=404, detail="position not found")
    db.delete(position)
    db.flush()
    return {"deleted": str(company_id)}


@router.get("/portfolio")
def portfolio_lens(db: Session = Depends(get_db)):
    """Rows + totals + barbell allocation vs targets (§16.4)."""
    rows = [_position_row(db, p) for p in db.scalars(select(Position)).all()]
    complete = [r for r in rows if not r["incomplete"] and r["market_value"] is not None]
    book_value = sum(r["market_value"] for r in complete)
    day_move_abs = 0.0
    for r in complete:
        if r["one_day_move_pct"] is not None and r["market_value"]:
            prev = r["market_value"] / (1 + r["one_day_move_pct"] / 100)
            day_move_abs += r["market_value"] - prev
    by_shape: dict[str, float] = {"compounder": 0.0, "torque": 0.0, "lottery": 0.0,
                                  "unclassified": 0.0}
    for r in complete:
        by_shape[r.get("risk_shape") or "unclassified"] += r["market_value"]
    allocation = {
        shape: (value / book_value * 100 if book_value else 0.0)
        for shape, value in by_shape.items()
    }
    for r in rows:
        r["weight_pct"] = (
            r["market_value"] / book_value * 100
            if book_value and r.get("market_value") else None
        )

    target = db.scalars(
        select(PortfolioTarget).where(PortfolioTarget.key == "default")
    ).first()
    # DECISION-REGISTER: D-08 — no invented default; UI prompts until set
    targets = (
        {
            "compounder": num(target.compounder),
            "torque": num(target.torque),
            "lottery": num(target.lottery),
        }
        if target
        else None
    )
    deviation = None
    if targets:
        deviation = {
            shape: allocation.get(shape, 0.0) - targets[shape] for shape in targets
        }
    return {
        "rows": rows,
        "totals": {
            "book_value": book_value,
            "day_move_abs": day_move_abs,
            "day_move_pct": (
                day_move_abs / (book_value - day_move_abs) * 100
                if book_value and book_value != day_move_abs else None
            ),
        },
        "barbell": {"allocation": allocation, "targets": targets, "deviation_pp": deviation},
        "incomplete_positions": [r["ticker"] for r in rows if r["incomplete"]],
    }


class TargetsPut(BaseModel):
    compounder: float
    torque: float
    lottery: float


@router.put("/portfolio/targets")
def put_targets(payload: TargetsPut, db: Session = Depends(get_db)):
    total = payload.compounder + payload.torque + payload.lottery
    if abs(total - 100) > 0.01:
        raise HTTPException(status_code=422, detail=f"targets must sum to 100 (got {total})")
    target = db.scalars(
        select(PortfolioTarget).where(PortfolioTarget.key == "default")
    ).first()
    if target is None:
        target = PortfolioTarget(key="default", compounder=Decimal("0"),
                                 torque=Decimal("0"), lottery=Decimal("0"))
        db.add(target)
    target.compounder = Decimal(str(payload.compounder))
    target.torque = Decimal(str(payload.torque))
    target.lottery = Decimal(str(payload.lottery))
    db.flush()
    return {
        "compounder": num(target.compounder),
        "torque": num(target.torque),
        "lottery": num(target.lottery),
    }
