"""Tripwire evaluators (§13.1) — pure functions, no I/O. Each returns
(fired, evidence)."""
from datetime import date
from decimal import Decimal


def eval_guidance_breach(
    aisc_reported: Decimal | None, aisc_guidance_high: Decimal | None
) -> tuple[bool, dict]:
    """TW-1: new aisc_reported > current aisc_guidance_high."""
    if aisc_reported is None or aisc_guidance_high is None:
        return False, {}
    fired = aisc_reported > aisc_guidance_high
    return fired, {
        "aisc_reported": str(aisc_reported),
        "aisc_guidance_high": str(aisc_guidance_high),
    } if fired else {}


def eval_news_type(event_type: str | None, wanted: str) -> tuple[bool, dict]:
    """TW-2 (financing), TW-3 (assay), TW-4 news path (resource_update)."""
    fired = event_type == wanted
    return fired, {"event_type": event_type} if fired else {}


def eval_price_move(
    prev_close: Decimal | None, close: Decimal | None, pct: float
) -> tuple[bool, dict]:
    """TW-5: abs(1-day close change) ≥ pct (default 15%)."""
    if prev_close in (None, 0) or close is None:
        return False, {}
    change_pct = (close - prev_close) / prev_close * 100
    fired = abs(change_pct) >= Decimal(str(pct))
    return fired, {
        "prev_close": str(prev_close),
        "close": str(close),
        "change_pct": str(change_pct.quantize(Decimal("0.01"))),
    } if fired else {}


def eval_volume_spike(
    volume: int | None, trailing_avg: Decimal | None, mult: float
) -> tuple[bool, dict]:
    """TW-6: volume ≥ mult × trailing-30-trading-day avg volume (default 4×)."""
    if volume is None or trailing_avg in (None, 0):
        return False, {}
    fired = Decimal(volume) >= Decimal(str(mult)) * trailing_avg
    return fired, {
        "volume": volume,
        "trailing_30d_avg": str(trailing_avg),
        "mult": mult,
    } if fired else {}


def eval_runway_low(
    runway_months: Decimal | None, months: float, self_funding: bool = False
) -> tuple[bool, dict]:
    """TW-7: computed runway crosses below `months` (default 6)."""
    if self_funding or runway_months is None:
        return False, {}
    fired = runway_months < Decimal(str(months))
    return fired, {
        "runway_months": str(runway_months),
        "threshold_months": months,
    } if fired else {}


def eval_warrant_cliff(cliff_days: Decimal | None, days: float) -> tuple[bool, dict]:
    """TW-8: ITM warrant expiry within `days` (default 60)."""
    if cliff_days is None:
        return False, {}
    fired = cliff_days <= Decimal(str(days))
    return fired, {
        "warrant_cliff_days": str(cliff_days),
        "threshold_days": days,
    } if fired else {}


def eval_custom_keyword(text: str, keyword: str | None) -> tuple[bool, dict]:
    """TW-9: matched news item text contains keyword (case-insensitive)."""
    if not keyword:
        return False, {}
    fired = keyword.lower() in text.lower()
    return fired, {"keyword": keyword} if fired else {}


def eval_resource_doc_ingest(doc_type: str) -> tuple[bool, dict]:
    """TW-4 document path: a new NI 43-101 was ingested."""
    fired = doc_type == "ni43101"
    return fired, {"trigger": "ni43101_ingested"} if fired else {}
