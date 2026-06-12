"""Prompt templates for every extraction call (§10.2, §10.4).

Prompts are code: version-controlled constants with {placeholders}, never
inline f-strings scattered around. PROMPT_VERSION participates in the
extraction cache key (§10.6) — bump it whenever any prompt below changes.
"""

PROMPT_VERSION = "1"

NULL_RULE = (
    "If a value is not explicitly stated in the text, return null. "
    "Never compute, infer, or estimate."
)

CLASSIFY_SYSTEM = (
    "You classify junior-mining news releases. Respond with JSON only — no prose, "
    "no code fences."
)

CLASSIFY_USER = """Classify this news item.

Title: {title}

Body (first 3000 chars):
{body}

Respond with exactly this JSON shape:
{{"event_type": "assay|financing|resource_update|guidance|production|operational|corporate|other",
 "summary": "<one sentence>", "tickers_mentioned": ["..."],
 "numbers": [{{"label": "...", "value": 0.0, "unit": "..."}}]}}"""

EXTRACT_SYSTEM = (
    "You extract structured financial and technical data from mining-company "
    "disclosure documents. Respond with JSON only matching the requested schema — "
    "no prose, no code fences. " + NULL_RULE
)

BALANCE_SHEET_USER = """From the document text below, extract balance-sheet data.

Respond with exactly this JSON shape (every value object is {{"value": <number>, "confidence": <0-1>}} or null):
{{"cash_and_equivalents": {{"value": 0, "confidence": 0.0}},
 "total_debt": {{"value": 0, "confidence": 0.0}},
 "shares_basic": {{"value": 0, "confidence": 0.0}},
 "shares_fd": {{"value": 0, "confidence": 0.0}},
 "as_of": "YYYY-MM-DD", "currency": "CAD|USD"}}

Notes: cash includes short-term investments if reported together. total_debt of 0 is a
valid extracted value only when the document explicitly states no debt; absence is null.
{null_rule}

Document text:
{text}"""

CASH_FLOW_USER = """From the document text below, extract quarterly cash-flow data
for the most recent reported quarter.

Respond with exactly this JSON shape (value objects are {{"value": <number>, "confidence": <0-1>}} or null):
{{"cfo_quarter": {{"value": 0, "confidence": 0.0}},
 "cfi_quarter": {{"value": 0, "confidence": 0.0}},
 "revenue_quarter": {{"value": 0, "confidence": 0.0}},
 "period_start": "YYYY-MM-DD", "period_end": "YYYY-MM-DD", "currency": "CAD|USD"}}

{null_rule}

Document text:
{text}"""

RESOURCE_USER = """From the document text below, extract the mineral resource/reserve
statement rows.

Respond with exactly this JSON shape:
{{"rows": [{{"project": "...", "category": "pp|mi|inferred", "metal": "gold|silver|copper|nickel|other",
  "quantity": 0, "unit": "oz|lb|t", "grade": 0, "grade_unit": "g/t|%"}}],
 "effective_date": "YYYY-MM-DD", "confidence": 0.0}}

Category mapping: proven+probable reserves → "pp"; measured+indicated resources → "mi";
inferred resources → "inferred". Report contained metal quantities where stated.
{null_rule}

Document text:
{text}"""

DILUTIVE_USER = """From the document text below, extract outstanding warrants and options.

Respond with exactly this JSON shape:
{{"rows": [{{"kind": "warrant|option", "count": 0, "strike": 0.0,
  "strike_currency": "CAD|USD", "expiry": "YYYY-MM-DD"}}],
 "as_of": "YYYY-MM-DD", "confidence": 0.0}}

{null_rule}

Document text:
{text}"""

COST_GUIDANCE_USER = """From the document text below, extract reported costs, production,
and current fiscal-year guidance.

Respond with exactly this JSON shape (value objects are {{"value": <number>, "confidence": <0-1>}} or null):
{{"aisc_reported": {{"value": 0, "confidence": 0.0}},
 "cash_cost_reported": {{"value": 0, "confidence": 0.0}},
 "production_reported": {{"value": 0, "confidence": 0.0}},
 "period_start": "YYYY-MM-DD", "period_end": "YYYY-MM-DD",
 "aisc_guidance_low": {{"value": 0, "confidence": 0.0}},
 "aisc_guidance_high": {{"value": 0, "confidence": 0.0}},
 "production_guidance_low": {{"value": 0, "confidence": 0.0}},
 "production_guidance_high": {{"value": 0, "confidence": 0.0}},
 "guidance_fiscal_year": 2026, "currency": "CAD|USD", "unit": "oz|lb"}}

{null_rule}

Document text:
{text}"""
