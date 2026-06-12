# Headframe — build agent rules
- Spec: docs/DESIGN_BIBLE.md is the single source of truth. Do not widen scope (§25).
- Machine: Mac Mini (Apple Silicon). Homebrew at /opt/homebrew/bin. Docker = OrbStack.
- Python: 3.12 in ./.venv only. Never install globally. pip inside venv (no --break-system-packages needed).
- Tests: `make test` must be green before every commit. Tests run offline — fake providers only;
  never call yfinance/Anthropic/SMTP from tests.
- Money: every monetary column/value carries a currency. Absence of a fact is never zero —
  it is insufficient_data, end to end.
- Provenance gate (§12.4) and validation gates (§10.5) are never bypassed, even "temporarily".
- Ambiguity: implement the §24 default, mark `# DECISION-REGISTER: D-xx`, continue. Do not stop to ask.
- Prompts live in app/extraction/prompts.py and app/workup/prompts.py as versioned constants.
- Secrets only via .env; never log them; never commit .env.
- Ports: API 8002, Postgres 5433 (8001/5432 are taken on this machine).
- Commit per phase: `phase-N: summary`.
