"""Compute orchestration: facts → formulas → computed_metrics rows (§7.9, §11).

Two passes: per-company metrics first, then cohort-dependent valuation
percentiles and scores (§11.9).
"""
import logging
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.compute import metrics as m
from app.compute import score as sc
from app.compute.classify_risk import classify_risk
from app.ingestion.metals import metal_avg20
from app.ingestion.prices import fx_rate_on, latest_close
from app.models import Company, ComputedMetric
from app.models.queries import current_dilutive, current_facts, current_inventory, latest_fact

logger = logging.getLogger(__name__)


def _to_cad(session: Session, value: Decimal, currency: str | None, as_of: date) -> Decimal | None:
    if currency in (None, "CAD"):
        return value
    fx = fx_rate_on(session, as_of)
    return value * fx if fx is not None else None


def _to_usd(session: Session, value: Decimal, currency: str | None, as_of: date) -> Decimal | None:
    if currency in (None, "USD"):
        return value
    fx = fx_rate_on(session, as_of)
    return value / fx if fx is not None else None


def write_metric(
    session: Session, company_id, metric: str, result: m.MetricResult, unit: str | None = None
) -> None:
    session.add(
        ComputedMetric(
            company_id=company_id,
            metric=metric,
            value=result.value,
            value_text=result.value_text,
            unit=unit,
            inputs={**result.inputs, **({"flags": result.flags} if result.flags else {})},
            status=result.status,
        )
    )


def latest_metrics(session: Session, company_id) -> dict[str, ComputedMetric]:
    """(company_id, metric) latest-wins via computed_at (§7.9)."""
    rows = session.scalars(
        select(ComputedMetric)
        .where(ComputedMetric.company_id == company_id)
        .order_by(ComputedMetric.computed_at)
    ).all()
    return {r.metric: r for r in rows}


def _quarterly_flows(session: Session, company_id) -> list[tuple[Decimal, Decimal]]:
    """[(cfo_cad, cfi_cad)] newest first, quarters where both flows exist."""
    cfo = {f.period_end: f for f in current_facts(session, company_id, "cfo_quarter")}
    cfi = {f.period_end: f for f in current_facts(session, company_id, "cfi_quarter")}
    flows = []
    for period_end in sorted(set(cfo) & set(cfi), reverse=True):
        f_cfo, f_cfi = cfo[period_end], cfi[period_end]
        cfo_cad = _to_cad(session, f_cfo.value_numeric, f_cfo.currency, f_cfo.as_of)
        cfi_cad = _to_cad(session, f_cfi.value_numeric, f_cfi.currency, f_cfi.as_of)
        if cfo_cad is not None and cfi_cad is not None:
            flows.append((cfo_cad, cfi_cad))
    return flows


def compute_company_metrics(
    session: Session, company: Company, today: date | None = None
) -> dict[str, m.MetricResult]:
    """First pass — everything except cohort percentiles and scores.
    Returns results keyed by metric name; also writes computed_metrics rows."""
    today = today or date.today()
    results: dict[str, m.MetricResult] = {}

    close_row = latest_close(session, company.id)
    last_close = close_row.close if close_row else None

    shares_basic = latest_fact(session, company.id, "shares_basic")
    shares_fd = latest_fact(session, company.id, "shares_fd")
    cash = latest_fact(session, company.id, "cash_and_equivalents")
    debt = latest_fact(session, company.id, "total_debt")

    mc = m.market_cap(
        last_close,
        shares_basic.value_numeric if shares_basic else None,
        shares_basic.as_of if shares_basic else None,
        today,
    )
    results["market_cap_basic"] = mc
    results["market_cap_fd"] = m.market_cap(
        last_close,
        shares_fd.value_numeric if shares_fd else None,
        shares_fd.as_of if shares_fd else None,
        today,
    )

    cash_cad = _to_cad(session, cash.value_numeric, cash.currency, cash.as_of) if cash else None
    debt_cad = _to_cad(session, debt.value_numeric, debt.currency, debt.as_of) if debt else None
    ev_flags = {}
    for fact in (cash, debt):
        if fact and m.stale_flag(fact.as_of, today):
            ev_flags["stale_inputs"] = True
    ev = m.enterprise_value(mc.value, debt_cad, cash_cad, debt is not None, ev_flags)
    results["ev"] = ev

    # equivalence + EV per unit (§11.3–11.4)
    avg20: dict[str, Decimal] = {}
    avg20_flags: dict = {}
    for metal in ("gold", "silver", "copper", "nickel"):
        value, flags = metal_avg20(session, metal)
        if value is not None:
            avg20[metal] = value
        if flags.get("manual_avg"):
            avg20_flags[f"manual_avg_{metal}"] = True
    inv_rows = [
        m.InventoryRow(category=r.category, metal=r.metal, quantity=r.quantity, unit=r.unit)
        for r in current_inventory(session, company.id)
    ]
    recovery = company.recovery_override or Decimal("1.0")  # D-07
    basis = company.commodity_basis
    eq_prefix = "aueq_oz" if basis == "precious" else "cueq_lb"
    ev_prefix = f"ev_per_{eq_prefix}"
    eq_unit = "oz" if basis == "precious" else "lb"
    for label, cats in (("pp", ("pp",)), ("mi", ("mi",)), ("mii", ("mi", "inferred"))):
        eq = m.equivalent_units(inv_rows, cats, basis, avg20, recovery)
        eq.flags.update(avg20_flags)
        results[f"{eq_prefix}_{label}"] = eq
        per = m.ev_per_equivalent_unit(ev.value, eq.value)
        per.flags.update(eq.flags)
        results[f"{ev_prefix}_{label}"] = per

    # runway (§11.5)
    flows = _quarterly_flows(session, company.id)
    results["burn_q_avg"] = m.burn_q_avg(flows)
    results["runway_months"] = m.cash_runway(cash_cad, flows)

    # share structure (§11.6) — USD strikes convert at the latest FX close
    dil_rows = []
    for r in current_dilutive(session, company.id):
        strike_cad = _to_cad(session, r.strike, r.strike_currency, today)
        if strike_cad is None:
            continue
        dil_rows.append(
            m.DilutiveRow(kind=r.kind, count=r.count, strike_cad=strike_cad, expiry=r.expiry)
        )
    structure = m.share_structure(
        dil_rows or None,
        shares_basic.value_numeric if shares_basic else None,
        last_close,
        today,
    )
    results.update(structure)

    # producer cost & margin (§11.7)
    aisc = latest_fact(session, company.id, "aisc_reported")
    g_low = latest_fact(session, company.id, "aisc_guidance_low")
    g_high = latest_fact(session, company.id, "aisc_guidance_high")
    results["aisc_vs_guidance"] = m.aisc_vs_guidance(
        aisc.value_numeric if aisc else None,
        g_low.value_numeric if g_low else None,
        g_high.value_numeric if g_high else None,
    )
    primary_avg20 = avg20.get(company.primary_commodity)
    aisc_usd = (
        _to_usd(session, aisc.value_numeric, aisc.currency, aisc.as_of) if aisc else None
    )
    results["margin_at_spot"] = m.margin_at_spot(primary_avg20, aisc_usd)

    units = {
        "market_cap_basic": "CAD", "market_cap_fd": "CAD", "ev": "CAD",
        f"{eq_prefix}_pp": eq_unit, f"{eq_prefix}_mi": eq_unit, f"{eq_prefix}_mii": eq_unit,
        f"{ev_prefix}_pp": f"CAD/{eq_unit}", f"{ev_prefix}_mi": f"CAD/{eq_unit}",
        f"{ev_prefix}_mii": f"CAD/{eq_unit}",
        "burn_q_avg": "CAD", "runway_months": "months",
        "itm_warrant_pct": "%", "total_dilution_pct": "%",
        "exercise_proceeds_itm": "CAD", "warrant_cliff_days": "days",
        "margin_at_spot": "USD",
    }
    for name, result in results.items():
        write_metric(session, company.id, name, result, units.get(name))
    session.flush()
    return results


def compute_risk_shape(
    session: Session, company: Company, results: dict[str, m.MetricResult]
) -> tuple[str, int]:
    has_inventory = bool(current_inventory(session, company.id))
    cfo_facts = current_facts(session, company.id, "cfo_quarter")
    cfo_sorted = sorted(cfo_facts, key=lambda f: f.period_end or f.as_of, reverse=True)
    cfo_2q = (
        sum(f.value_numeric for f in cfo_sorted[:2]) if len(cfo_sorted) >= 2 else None
    )
    avg = results.get("aisc_vs_guidance")
    return classify_risk(
        company.stage,
        has_inventory,
        results["market_cap_basic"].value if results["market_cap_basic"].ok else None,
        cfo_2q,
        avg.value_text if avg and avg.ok else None,
    )


def compute_refresh(
    session: Session, companies: list[Company] | None = None, today: date | None = None
) -> dict:
    """Full refresh: per-company metrics, then cohort percentiles + scores."""
    today = today or date.today()
    if companies is None:
        companies = list(
            session.scalars(select(Company).where(Company.is_active.is_(True)))
        )
    all_results: dict = {}
    for company in companies:
        all_results[company.id] = compute_company_metrics(session, company, today)

    # cohort pass (§11.9 valuation sub-score) — cohort always drawn from ALL
    # active covered companies, not just the ones being refreshed
    universe = list(session.scalars(select(Company).where(Company.is_active.is_(True))))
    ev_mii: dict = {}
    for comp in universe:
        if comp.id in all_results:
            prefix = "ev_per_aueq_oz" if comp.commodity_basis == "precious" else "ev_per_cueq_lb"
            res = all_results[comp.id].get(f"{prefix}_mii")
            value = res.value if res and res.ok else None
        else:
            stored = latest_metrics(session, comp.id)
            prefix = "ev_per_aueq_oz" if comp.commodity_basis == "precious" else "ev_per_cueq_lb"
            row = stored.get(f"{prefix}_mii")
            value = row.value if row is not None and row.status == "ok" else None
        if value is not None:
            ev_mii[comp.id] = (comp, value)

    for company in companies:
        results = all_results[company.id]
        prefix = "ev_per_aueq_oz" if company.commodity_basis == "precious" else "ev_per_cueq_lb"
        mine = results[f"{prefix}_mii"].value if results[f"{prefix}_mii"].ok else None

        cohort = [
            v for cid, (comp, v) in ev_mii.items()
            if comp.stage == company.stage and comp.commodity_basis == company.commodity_basis
        ]
        if len(cohort) < 5:
            cohort = [
                v for cid, (comp, v) in ev_mii.items()
                if comp.commodity_basis == company.commodity_basis
            ]
        valuation = sc.subscore_valuation(mine, cohort, len(cohort))
        results["peer_percentile_valuation"] = valuation
        results["subscore_valuation"] = valuation

        runway = results["runway_months"]
        treasury = sc.subscore_treasury(
            runway.value if runway.ok else None,
            bool(runway.flags.get("self_funding")),
        )
        results["subscore_treasury"] = treasury

        structure = sc.subscore_structure(
            results["itm_warrant_pct"].value if results["itm_warrant_pct"].ok else None,
            results["total_dilution_pct"].value if results["total_dilution_pct"].ok else None,
        )
        results["subscore_structure"] = structure

        avg_res = results["aisc_vs_guidance"]
        margin = results["margin_at_spot"]
        primary_avg20, _flags = metal_avg20(session, company.primary_commodity)
        operations = sc.subscore_operations(
            avg_res.value_text if avg_res.ok else None,
            margin.value if margin.ok else None,
            primary_avg20,
        )
        results["subscore_operations"] = operations

        composite = sc.composite_score(
            company.stage, valuation, treasury, structure, operations
        )
        results["composite_score"] = composite

        for name in (
            "peer_percentile_valuation", "subscore_valuation", "subscore_treasury",
            "subscore_structure", "subscore_operations", "composite_score",
        ):
            write_metric(session, company.id, name, results[name], "score")
    session.flush()
    return all_results
