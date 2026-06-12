"""Provenance gate (§12.4) — the integrity control. Deterministic, post-generation,
never bypassed.

No AI-generated prose containing a number that cannot be traced to the fact
store may ever be published.
"""
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

NUMERIC_TOKEN_RE = re.compile(r"\$?\d[\d,]*(?:\.\d+)?%?")

# §12.4 step 4 — forbidden-imperatives list (inlined per audit finding F-3)
FORBIDDEN_PATTERNS = [
    re.compile(r"\bbuy\b", re.IGNORECASE),
    re.compile(r"\bsell\b", re.IGNORECASE),
    re.compile(r"\bhold rating\b", re.IGNORECASE),
    re.compile(r"\byou should\b", re.IGNORECASE),
    re.compile(r"\bwe recommend\b", re.IGNORECASE),
]


def normalize_token(token: str) -> Decimal | None:
    cleaned = token.strip().lstrip("$").rstrip("%").replace(",", "")
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def sig_figs(value: Decimal, n: int) -> Decimal:
    if value == 0:
        return Decimal("0")
    sign = -1 if value < 0 else 1
    magnitude = abs(value)
    exponent = magnitude.adjusted()  # position of most significant digit
    quantum = Decimal(1).scaleb(exponent - n + 1)
    return sign * magnitude.quantize(quantum, rounding=ROUND_HALF_UP)


def _variants(value: Decimal) -> set[Decimal]:
    """The allowed representations of one source value: exact, 2/3/4 significant
    figures, and thousand/million/billion scalings of each (prose like "$12.5
    million" for 12,500,000 stays traceable). Comma variants are covered by
    token normalization."""
    out = {value}
    for n in (2, 3, 4):
        out.add(sig_figs(value, n))
    scaled = set()
    for v in out:
        for scale in (Decimal("1e3"), Decimal("1e6"), Decimal("1e9")):
            scaled.add((v / scale).normalize())
        scaled.add(abs(v))
    out |= scaled
    return {v.normalize() for v in out}


def build_allowed_set(fact_sheet: dict) -> set[Decimal]:
    """Every value_numeric in the fact sheet, every computed metric value,
    inventory/dilutive row values — each at 2/3/4 sig figs (§12.4 step 2)."""
    allowed: set[Decimal] = set()

    def add(raw):
        if raw is None:
            return
        try:
            value = Decimal(str(raw))
        except InvalidOperation:
            return
        allowed.update(_variants(value))

    for fact in fact_sheet.get("facts", []):
        add(fact.get("value"))
    for metric in fact_sheet.get("metrics", {}).values():
        add(metric.get("value"))
    for row in fact_sheet.get("inventory", []):
        add(row.get("quantity"))
        add(row.get("grade"))
    for row in fact_sheet.get("dilutive", []):
        add(row.get("count"))
        add(row.get("strike"))
    for item in fact_sheet.get("news", []):
        for num in item.get("numbers", []):
            add(num.get("value"))
    price = fact_sheet.get("price") or {}
    for key in ("last_close", "week52_high", "week52_low"):
        add(price.get(key))
    score = fact_sheet.get("score") or {}
    for value in score.values():
        add(value)
    position = fact_sheet.get("position") or {}
    for key in ("shares", "avg_cost", "market_value", "pnl_abs", "pnl_pct"):
        add(position.get(key))
    return allowed


def check_prose(prose: str, allowed: set[Decimal]) -> list[str]:
    """Returns violations (empty list = pass). Calendar years 1900–2100 and
    prose counts 1–10 are always allowed (§12.4 step 2)."""
    violations = []
    for raw in NUMERIC_TOKEN_RE.findall(prose):
        value = normalize_token(raw)
        if value is None:
            continue
        if value == value.to_integral_value():
            i = int(value)
            if 1900 <= i <= 2100 or 1 <= i <= 10:
                continue
        if value.normalize() not in allowed:
            violations.append(f"number {raw!r} not traceable to the fact sheet")
    for pattern in FORBIDDEN_PATTERNS:
        match = pattern.search(prose)
        if match:
            violations.append(f"forbidden imperative {match.group(0)!r}")
    return violations


def check_sections(sections: dict[str, str], allowed: set[Decimal]) -> list[str]:
    violations = []
    for key, prose in sections.items():
        for violation in check_prose(prose, allowed):
            violations.append(f"section {key}: {violation}")
    return violations
