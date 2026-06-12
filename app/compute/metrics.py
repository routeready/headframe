"""Computation engine (§11) — every formula, pure functions, no I/O.

All functions take plain values/dataclasses and return a MetricResult
(value, status, inputs_used, flags). Canonical currency for displayed
monetary metrics: CAD. Absence of a fact is never zero — it is
insufficient_data, end to end.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

STALE_DAYS = 200  # §11.2
RUNWAY_DISPLAY_CAP = Decimal("60")  # §11.5 — UI shows "60+"
EXPLORER_MC_THRESHOLD_CAD = Decimal("150000000")  # §11.8


@dataclass
class MetricResult:
    value: Decimal | None
    status: str  # ok | insufficient_data
    inputs: dict = field(default_factory=dict)
    flags: dict = field(default_factory=dict)
    value_text: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def insufficient(missing: list[str], **inputs) -> MetricResult:
    return MetricResult(
        value=None, status="insufficient_data",
        inputs={**inputs, "missing": missing},
    )


def stale_flag(as_of: date | None, today: date) -> bool:
    """Stock facts older than 200 days carry stale_inputs=true (§11.2)."""
    return as_of is not None and (today - as_of).days > STALE_DAYS


# --- §11.1 market cap & EV ---

def market_cap(last_close: Decimal | None, shares: Decimal | None,
               shares_as_of: date | None = None, today: date | None = None) -> MetricResult:
    if last_close is None or shares is None:
        return insufficient(
            [n for n, v in (("last_close", last_close), ("shares", shares)) if v is None]
        )
    flags = {}
    if today and stale_flag(shares_as_of, today):
        flags["stale_inputs"] = True
    return MetricResult(
        value=last_close * shares, status="ok",
        inputs={"last_close": str(last_close), "shares": str(shares)},
        flags=flags,
    )


def enterprise_value(
    market_cap_basic: Decimal | None,
    total_debt_cad: Decimal | None,
    cash_cad: Decimal | None,
    debt_fact_exists: bool,
    flags: dict | None = None,
) -> MetricResult:
    """ev = mc + debt − cash. Missing debt fact → insufficient (absence ≠ 0, §8);
    an extracted total_debt = 0 is fine."""
    missing = []
    if market_cap_basic is None:
        missing.append("market_cap_basic")
    if not debt_fact_exists or total_debt_cad is None:
        missing.append("total_debt")
    if cash_cad is None:
        missing.append("cash_and_equivalents")
    if missing:
        return insufficient(missing)
    return MetricResult(
        value=market_cap_basic + total_debt_cad - cash_cad,
        status="ok",
        inputs={
            "market_cap_basic": str(market_cap_basic),
            "total_debt_cad": str(total_debt_cad),
            "cash_cad": str(cash_cad),
        },
        flags=dict(flags or {}),
    )


# --- §11.3 metal-equivalent ounces / pounds ---

@dataclass(frozen=True)
class InventoryRow:
    category: str  # pp | mi | inferred
    metal: str
    quantity: Decimal
    unit: str  # oz | lb | t


def equivalent_units(
    rows: list[InventoryRow],
    category_set: tuple[str, ...],
    commodity_basis: str,
    avg20: dict[str, Decimal],  # metal -> USD avg20
    recovery: Decimal = Decimal("1.0"),  # D-07 default: in-situ equivalence
) -> MetricResult:
    """AuEq oz (precious) or CuEq lb (base) over the given categories.

    Unmappable rows (e.g. tonnes without grade) are excluded and the metric
    carries partial_inventory=true.
    """
    numeraire = "gold" if commodity_basis == "precious" else "copper"
    numeraire_price = avg20.get(numeraire)
    if numeraire_price is None or numeraire_price == 0:
        return insufficient([f"avg20_{numeraire}"])

    selected = [r for r in rows if r.category in category_set]
    if not selected:
        return insufficient([f"inventory rows in {category_set}"])

    total = Decimal("0")
    flags: dict = {}
    used = []
    for row in selected:
        price = avg20.get(row.metal)
        if row.unit not in ("oz", "lb") or (row.metal != numeraire and price is None):
            flags["partial_inventory"] = True
            continue
        if row.metal == numeraire:
            # native unit already matches the numeraire's unit
            if (commodity_basis == "precious" and row.unit != "oz") or (
                commodity_basis == "base" and row.unit != "lb"
            ):
                flags["partial_inventory"] = True
                continue
            total += row.quantity
        else:
            # qty × (price_metal / price_numeraire) × recovery — units cancel
            # into numeraire units (§11.3)
            total += row.quantity * (price / numeraire_price) * recovery
        used.append(
            {"metal": row.metal, "category": row.category, "quantity": str(row.quantity)}
        )
    if not used:
        return insufficient(["mappable inventory rows"])
    return MetricResult(value=total, status="ok", inputs={"rows": used}, flags=flags)


def ev_per_equivalent_unit(ev: Decimal | None, eq_units: Decimal | None) -> MetricResult:
    if ev is None or eq_units is None or eq_units == 0:
        return insufficient(
            [n for n, v in (("ev", ev), ("equivalent_units", eq_units)) if not v]
        )
    return MetricResult(
        value=ev / eq_units, status="ok",
        inputs={"ev": str(ev), "eq_units": str(eq_units)},
    )


# --- §11.5 cash runway ---

def cash_runway(
    cash_cad: Decimal | None,
    quarterly_flows: list[tuple[Decimal, Decimal]],  # [(cfo, cfi)] trailing quarters, newest first
) -> MetricResult:
    """burn_q = −(cfo + cfi), averaged over trailing 4 quarters (minimum 2)."""
    if cash_cad is None:
        return insufficient(["cash_and_equivalents"])
    if len(quarterly_flows) < 2:
        return insufficient(["at least 2 reported quarters of cash flow"])
    flows = quarterly_flows[:4]
    burns = [-(cfo + cfi) for cfo, cfi in flows]
    burn_q = sum(burns) / Decimal(len(burns))
    inputs = {"cash_cad": str(cash_cad), "burn_q_avg": str(burn_q),
              "quarters_used": len(burns)}
    if burn_q <= 0:
        return MetricResult(
            value=None, status="ok", inputs=inputs, flags={"self_funding": True}
        )
    runway = cash_cad / (burn_q / Decimal(3))
    flags = {}
    if runway > RUNWAY_DISPLAY_CAP:
        flags["display_cap"] = "60+"
    return MetricResult(value=runway, status="ok", inputs=inputs, flags=flags)


def burn_q_avg(quarterly_flows: list[tuple[Decimal, Decimal]]) -> MetricResult:
    if len(quarterly_flows) < 2:
        return insufficient(["at least 2 reported quarters of cash flow"])
    flows = quarterly_flows[:4]
    burns = [-(cfo + cfi) for cfo, cfi in flows]
    avg = sum(burns) / Decimal(len(burns))
    return MetricResult(value=avg, status="ok", inputs={"quarters_used": len(burns)})


# --- §11.6 share structure & overhang ---

@dataclass(frozen=True)
class DilutiveRow:
    kind: str  # warrant | option
    count: int
    strike_cad: Decimal
    expiry: date


def share_structure(
    rows: list[DilutiveRow] | None,
    shares_basic: Decimal | None,
    last_close: Decimal | None,
    today: date,
) -> dict[str, MetricResult]:
    """itm_warrant_pct, total_dilution_pct, exercise_proceeds_itm, warrant_cliff_days."""
    if rows is None or not rows:
        miss = insufficient(["dilutive_securities"])
        return {
            "itm_warrant_pct": miss, "total_dilution_pct": miss,
            "exercise_proceeds_itm": miss, "warrant_cliff_days": miss,
        }
    if shares_basic is None or last_close is None:
        miss = insufficient(
            [n for n, v in (("shares_basic", shares_basic), ("last_close", last_close))
             if v is None]
        )
        return {
            "itm_warrant_pct": miss, "total_dilution_pct": miss,
            "exercise_proceeds_itm": miss, "warrant_cliff_days": miss,
        }

    unexpired = [r for r in rows if r.expiry >= today]
    itm_warrants = [
        r for r in unexpired if r.kind == "warrant" and r.strike_cad <= last_close
    ]
    itm_count = Decimal(sum(r.count for r in itm_warrants))
    total_unexpired = Decimal(sum(r.count for r in unexpired))

    itm_pct = itm_count / shares_basic * 100
    total_pct = total_unexpired / shares_basic * 100
    proceeds = sum((Decimal(r.count) * r.strike_cad for r in itm_warrants), Decimal("0"))
    cliff = min((r.expiry for r in itm_warrants), default=None)
    inputs = {
        "shares_basic": str(shares_basic), "last_close": str(last_close),
        "itm_warrants": str(itm_count), "total_unexpired": str(total_unexpired),
    }
    return {
        "itm_warrant_pct": MetricResult(value=itm_pct, status="ok", inputs=inputs),
        "total_dilution_pct": MetricResult(value=total_pct, status="ok", inputs=inputs),
        "exercise_proceeds_itm": MetricResult(value=proceeds, status="ok", inputs=inputs),
        "warrant_cliff_days": (
            MetricResult(value=Decimal((cliff - today).days), status="ok", inputs=inputs)
            if cliff is not None
            else MetricResult(value=None, status="ok", inputs=inputs,
                              flags={"no_itm_warrants": True})
        ),
    }


# --- §11.7 producer cost & margin ---

def aisc_vs_guidance(
    aisc_latest: Decimal | None,
    guidance_low: Decimal | None,
    guidance_high: Decimal | None,
) -> MetricResult:
    if aisc_latest is None or guidance_low is None or guidance_high is None:
        return insufficient(
            [n for n, v in (("aisc_reported", aisc_latest),
                            ("aisc_guidance_low", guidance_low),
                            ("aisc_guidance_high", guidance_high)) if v is None]
        )
    if aisc_latest < guidance_low:
        verdict = "below"
    elif aisc_latest <= guidance_high:
        verdict = "within"
    else:
        verdict = "above"
    return MetricResult(
        value=None, value_text=verdict, status="ok",
        inputs={"aisc": str(aisc_latest), "low": str(guidance_low), "high": str(guidance_high)},
    )


def margin_at_spot(
    metal_avg20_usd: Decimal | None, aisc_latest_usd: Decimal | None
) -> MetricResult:
    if metal_avg20_usd is None or aisc_latest_usd is None:
        return insufficient(
            [n for n, v in (("metal_avg20", metal_avg20_usd), ("aisc_reported", aisc_latest_usd))
             if v is None]
        )
    margin = metal_avg20_usd - aisc_latest_usd
    pct = margin / metal_avg20_usd * 100 if metal_avg20_usd else None
    return MetricResult(
        value=margin, status="ok",
        inputs={"avg20": str(metal_avg20_usd), "aisc": str(aisc_latest_usd),
                "margin_pct_of_spot": str(pct)},
    )
