# HEADFRAME — Design Bible & Autonomous Build Specification

**Rev 1.0 (personal scope, post-audit) — 2026-06-12**
**Scope decision:** Headframe v1 is a **single-user personal research platform** for the operator. No customers, no billing, no public exposure. The schema and module boundaries are kept clean so a SaaS layer can bolt on later if v1 earns it; everything billing/compliance-related is parked in Appendix A, not deleted.
Working name: **Headframe** (the structure that stands over a mine shaft). Operator may rename; the name appears only in `config/branding.py` and `.env` (`APP_NAME`) so a rename is a one-line change.
Repo: `routeready/headframe` · Operator: Bill ([dannytwodips@gmail.com](mailto:dannytwodips@gmail.com)) · Build agent: Claude Code

-----

## §0 — How to use this document (read first, build agent)

This document is the **single source of truth** for an autonomous start-to-finish build. Rules of engagement:

1. **Build in phase order (§21).** Each phase has a Definition of Done (DoD) including passing tests. Do not start phase N+1 until phase N’s DoD passes. Commit at every phase boundary with message `phase-N: <summary>`.
1. **Never invent financial data.** Anywhere data is unavailable, emit the literal status `insufficient_data` through the full stack (DB → API → UI). There are no placeholder numbers in this system, ever.
1. **Never guess on ambiguity.** Every decision that could be ambiguous is resolved in this document. If you hit a genuine gap, implement the configurable default named in §24 (Operator Decision Register), mark it `# DECISION-REGISTER: D-xx` in code, and continue. Do not stop the build to ask.
1. **Do not widen scope.** §25 lists explicitly excluded features. If a feature is not in this document, it is not in v1.
1. **The provenance gate (§12.4) is non-negotiable.** No AI-generated prose containing a number that cannot be traced to the fact store may ever be published. This is the product’s integrity guarantee and a compliance control.
1. **All tests run offline.** Live network calls (yfinance, EODHD, Anthropic, SMTP) are behind provider interfaces with recorded/fake implementations for tests (§20). `pytest` must pass with no network and no API keys.
1. **Machine context:** Build happens on the operator’s Mac Mini (`therobotmachine`, 192.168.2.252, user `bill`, Apple Silicon). Homebrew binaries live at `/opt/homebrew/bin/`. Docker is provided by OrbStack. Use a project-local venv at `.venv`. A `CLAUDE.md` (content in §22.4) must be created at repo root in Phase 0.

-----

## §1 — Product definition

### 1.1 What Headframe is

A locally hosted, single-user web platform that generates **systematized analyst workups** of junior mining equities (TSXV / TSX / CSE) the operator covers, each backed by a provenance-tracked fact store extracted from public disclosure, plus **tripwire monitoring** that emails the operator when thesis-critical numbers print (AISC vs guidance, financings, assays, resource updates, price/volume events, runway erosion, warrant cliffs).

The point is **judgment systematized**: EV/oz peer comps, AISC-vs-guidance tracking, share-structure and warrant-overhang audits, cash-runway math, risk-shape classification (Compounder / Torque / Lottery), and a weighted composite score — auto-refreshed, with every number traceable to a source document and an as-of date. It replaces the manual deep-workup the operator currently does by hand per name.

### 1.2 Who uses it

One person: the operator, on his own devices, over his Tailscale network. There are no accounts, no tiers, no login (network-level access control, §22). Because there are no third-party recipients, the platform is **explicitly position-aware**: it stores the operator’s actual positions and renders portfolio views the SaaS version could not legally offer.

### 1.3 What v1 ships

- Coverage universe: operator-curated, seeded with 6 companies (§19), addable in-app. Practical ceiling ~50.
- Per company: auto-generated workup (10 sections, §12.1), regenerated on material fact change or weekly.
- Tripwire engine with 9 tripwire types (§13), per-company arming, email alerts to the operator + in-app feed.
- **Portfolio lens** (§16.4): positions table (ticker, shares, avg cost) → live value, P&L, and barbell allocation (% of book in Compounder / Torque / Lottery shapes) against the classifier.
- Weekly Monday digest email to the operator.

### 1.4 What v1 explicitly does NOT ship (see §25 and Appendix A)

No auth, billing, or multi-user anything. No user-facing AI chat. No universe-wide screener. No real-time quotes. No SEDI insider data. No transaction ledger / tax tracking (positions are a current-state snapshot, operator-edited).

-----

## §2 — Integrity & data posture (these shape the build)

The legal-compliance apparatus of the SaaS design is parked (Appendix A). What survives is the subset that protects the *operator’s own decisions*, plus the data-sourcing posture that keeps a future SaaS pivot cheap:

2.1 **The provenance gate stays (§12.4).** Its job here isn’t regulatory — it’s making sure the operator never sizes a position off a hallucinated number. No AI-generated prose containing a figure untraceable to the fact store is ever published, even to an audience of one.

2.2 **Positions drive context, not censorship.** The `positions` table (§7.13) feeds the portfolio lens and is shown in workup section 10 (“You hold 12,000 shares @ $1.84 avg” style line) so every workup is read with skin-in-the-game visible. The synthesis prompt still avoids buy/sell imperatives — not for compliance, but because the product’s value is structured evidence, not exhortation; the operator makes the calls.

2.3 **Data sourcing, personal-use posture.** Price data via yfinance (free, covers `.V`/`.TO`/`.CN`) — fine for personal EOD use; the `PriceProvider` interface (§9.1) means a licensed vendor (EODHD) slots in without refactoring if this ever serves third parties. Public disclosure documents (SEDAR+) are stored and cited. Paywalled sources the operator personally subscribes to (e.g., Northern Miner) **may** be ingested for his own use via manual upload — they are tagged `restricted=true` on the `documents` row and would be the first thing purged in a SaaS pivot.

2.4 **No tier logic anywhere.** Code contains no concept of free/pro/sample. Gating, if it ever comes, arrives as middleware in front of an API that today assumes one trusted user.

-----

## §3 — Architecture overview

```
                        ┌─────────────────────────────────────────┐
                        │                INGESTION                │
   Price provider ─prices─▶│ price_provider      metals_provider     │
   Newswire RSS ──news─▶│ news_poller         sedar_fetcher       │──▶ raw docs on disk
   SEDAR+ ─filings────▶ │ manual_upload (console)                   │    (data/docs/)
                        └──────────────┬──────────────────────────┘
                                       ▼
                        ┌─────────────────────────────────────────┐
                        │           EXTRACTION (Claude API)       │
                        │ doc classifier → section selector →     │
                        │ structured extraction → fact validator  │──▶ extracted_facts,
                        └──────────────┬──────────────────────────┘    mineral_inventory,
                                       ▼                               dilutive_securities
                        ┌─────────────────────────────────────────┐
                        │        COMPUTATION (pure Python)        │
                        │ EV, AuEq/CuEq, EV/oz, runway, overhang, │──▶ computed_metrics
                        │ percentiles, risk shape, scores         │
                        └──────────────┬──────────────────────────┘
                                       ▼
                ┌──────────────────────┴───────────────────────┐
                ▼                                              ▼
   ┌─────────────────────────┐                  ┌─────────────────────────┐
   │   WORKUP ENGINE         │                  │   TRIPWIRE ENGINE       │
   │ facts-in → prose-out    │                  │ numeric + news rules    │
   │ provenance gate         │                  │ → alerts → email/feed   │
   └───────────┬─────────────┘                  └───────────┬─────────────┘
               ▼                                            ▼
        ┌──────────────────────────────────────────────────────────┐
        │  FastAPI (REST, single trusted user) · React/Vite SPA    │
        │  Operator console (coverage, review queues, positions)   │
        └──────────────────────────────────────────────────────────┘

   Scheduler: a single worker process (APScheduler) owns all recurring jobs (§14).
   Everything runs on the Mac Mini, served on the Tailscale interface only (§22),
   portable to any Linux VPS.
```

Two OS processes in production: `api` (uvicorn) and `worker` (scheduler + queues). One PostgreSQL 16 instance (Docker/OrbStack) with pgvector installed (pgvector is **reserved for v2 semantic search**; v1 creates the extension but no vector columns — see §25).

-----

## §4 — Tech stack (pinned)

|Layer         |Choice                      |Version pin                          |
|--------------|----------------------------|-------------------------------------|
|Language      |Python                      |3.12.x                               |
|API           |FastAPI + uvicorn           |fastapi≥0.115, uvicorn[standard]≥0.30|
|ORM/migrations|SQLAlchemy 2.0 + Alembic    |sqlalchemy≥2.0.30, alembic≥1.13      |
|DB            |PostgreSQL 16 + pgvector ext|postgres:16 image (OrbStack)         |
|Scheduler     |APScheduler                 |≥3.10                                |
|HTTP client   |httpx                       |≥0.27                                |
|LLM SDK       |anthropic                   |latest                               |
|Prices        |yfinance                    |≥0.2.40                              |
|PDF text      |pymupdf (fitz)              |≥1.24                                |
|RSS           |feedparser                  |≥6.0                                 |
|Email         |smtplib (stdlib) via SMTP   |—                                    |
|Frontend      |React 18 + Vite + Tailwind  |—                                    |
|Charts        |recharts                    |—                                    |
|Tests         |pytest + pytest-asyncio     |—                                    |

Models (Claude API): extraction/classification tier `MODEL_EXTRACT=claude-haiku-4-5-20251001`; synthesis tier `MODEL_SYNTH=claude-sonnet-4-6`. Both are env-configurable; for the 4.6+ generation the dateless ID is the canonical model ID. Temperature 0 for extraction; 0.3 for synthesis. `max_tokens`: 4096 extraction, 8192 synthesis.

-----

## §5 — Repository layout

```
headframe/
├── CLAUDE.md                  # build-agent rules (content: §22.4)
├── README.md
├── .env.example               # §6 verbatim
├── docker-compose.yml         # postgres only
├── pyproject.toml             # deps per §4
├── alembic/                   # migrations
├── app/
│   ├── config.py              # pydantic-settings, reads .env
│   ├── branding.py            # APP_NAME, colors (one place)
│   ├── db.py                  # engine, session
│   ├── models/                # SQLAlchemy models, one file per domain (§7)
│   ├── ingestion/
│   │   ├── price_provider.py  # interface + EODHDProvider + FakeProvider
│   │   ├── metals.py
│   │   ├── news_poller.py
│   │   ├── sedar_fetcher.py
│   │   └── uploads.py
│   ├── extraction/
│   │   ├── classify.py        # doc + news classification
│   │   ├── extract.py         # structured extraction calls
│   │   ├── schemas.py         # JSON schemas for every extraction type
│   │   └── validate.py        # range/unit sanity checks
│   ├── compute/
│   │   ├── metrics.py         # every formula in §11, pure functions
│   │   ├── classify_risk.py   # §11.8 decision table
│   │   └── score.py           # §11.9
│   ├── workup/
│   │   ├── assemble.py        # fact sheet builder
│   │   ├── synthesize.py      # Claude synthesis call
│   │   ├── provenance.py      # §12.4 gate
│   │   └── publish.py
│   ├── tripwires/
│   │   ├── rules.py           # 8 evaluators (§13)
│   │   └── dispatch.py        # alert creation + email
│   ├── api/                   # routers (§15) — single trusted user, no auth layer
│   ├── emailer/               # templates + SMTP send (operator alerts/digests)
│   └── worker.py              # scheduler entrypoint (§14)
├── frontend/                  # React app (§16)
├── seeds/
│   └── SEED_COMPANIES.csv     # §19
├── scripts/
│   ├── seed.py
│   └── backfill_prices.py
└── tests/                     # mirrors app/, fixtures/ for recorded payloads
```

-----

## §6 — Configuration & secrets

`.env.example` — every variable the system reads. The build must fail fast at startup with a named error if a required var is missing (pydantic-settings).

```ini
# --- core ---
APP_NAME=Headframe
APP_ENV=dev                      # dev | prod
API_PORT=8002                    # 8001 is taken by MineReady on this machine
BIND_HOST=127.0.0.1              # prod: the Mac Mini's Tailscale IP (§22)
DATABASE_URL=postgresql+psycopg://headframe:headframe@localhost:5433/headframe
OPERATOR_EMAIL=dannytwodips@gmail.com   # all alerts/digests go here

# --- anthropic ---
ANTHROPIC_API_KEY=
MODEL_EXTRACT=claude-haiku-4-5-20251001
MODEL_SYNTH=claude-sonnet-4-6
LLM_DAILY_BUDGET_USD=10          # worker halts LLM jobs past this (§10.6)

# --- market data ---
PRICE_PROVIDER=yfinance          # yfinance | eodhd | fake
EODHD_API_KEY=                   # only if PRICE_PROVIDER=eodhd
FX_PAIR=USDCAD=X                 # yfinance symbol for USD/CAD
METALS_PROVIDER=yfinance         # yfinance | fake  (§9.2 futures-proxy mapping)

# --- ingestion ---
SEDAR_POLL_ENABLED=true
NEWS_POLL_MINUTES=30

# --- email (any SMTP; Zoho mineready.io account exists, or Gmail app password) ---
SMTP_HOST=smtp.zoho.com
SMTP_PORT=465
SMTP_USER=
SMTP_PASS=
SMTP_FROM=
ALERT_FROM_NAME=Headframe

# --- worker ---
RUN_SCHEDULER=true               # false in api process
TZ=America/Toronto
```

Port note: MineReady already occupies 8001 on `therobotmachine`; Headframe API binds **8002**, Postgres maps host port **5433** (5432 may be in use). Frontend dev server: Vite default 5173. In prod the built SPA is served by FastAPI itself (StaticFiles) so only one port matters.

-----

## §7 — Data model

All tables get `id` (UUID pk), `created_at`, `updated_at` unless noted. Types below are PostgreSQL. Monetary values are `numeric(20,4)` with an explicit `currency` column (`CAD`|`USD`) — **no money column exists without a currency column beside it.**

### 7.1 companies

|column           |type                    |notes                                                                                                    |
|-----------------|------------------------|---------------------------------------------------------------------------------------------------------|
|ticker           |text, unique w/ exchange|e.g. `NICU`                                                                                              |
|exchange         |text enum               |`TSX` | `TSXV` | `CSE`                                                                                   |
|name             |text                    |                                                                                                         |
|stage            |text enum               |`explorer` | `developer` | `producer` (operator-set, operator-editable)                                  |
|primary_commodity|text enum               |`gold` `silver` `copper` `nickel` `lithium` `uranium` `other`                                            |
|commodity_basis  |text enum               |`precious` → AuEq; `base` → CuEq. Derived: gold/silver→precious, else base. Stored, operator-overridable.|
|jurisdiction     |text                    |free text, e.g. `Ontario, Canada`                                                                        |
|eodhd_symbol     |text nullable           |provider-specific symbol if PRICE_PROVIDER=eodhd                                                         |
|yf_symbol        |text                    |yfinance symbol, e.g. `NICU.V` / `NICU.TO` / `XYZ.CN` — resolved at seed time (§19)                      |
|is_active        |bool default true       |                                                                                                         |
|mgmt_notes       |text nullable           |operator-curated prose for workup section 6                                                              |
|recovery_override|numeric(3,2) nullable   |§11.3, D-07                                                                                              |
|website_rss      |text nullable           |company newsroom RSS if it exists                                                                        |
|newswire_query   |text                    |search string for newswire RSS matching (§9.3), default = exact company name                             |

### 7.2 prices_eod

`(company_id, date)` unique. `open high low close volume numeric/bigint`, `currency` (from exchange: TSX/TSXV/CSE → CAD). Index on `(company_id, date desc)`.

### 7.3 metals_prices

`(metal, date)` unique. metal enum: `gold` `silver` `copper` `nickel`. `price_usd numeric(20,4)`, `unit` (`oz` for gold/silver, `lb` for copper/nickel).

### 7.4 fx_rates

`(pair, date)` unique. v1 pair: `USDCAD`. `rate numeric(12,6)`.

### 7.5 documents

|column           |type                |notes                                                               |
|-----------------|--------------------|--------------------------------------------------------------------|
|company_id       |fk                  |                                                                    |
|doc_type         |enum                |`ni43101` `mdna` `financials` `news_release` `presentation` `other` |
|title            |text                |                                                                    |
|source_url       |text nullable       |null for manual uploads                                             |
|local_path       |text                |under `data/docs/{company}/`                                        |
|sha256           |text unique         |dedupe + extraction cache key                                       |
|published_at     |timestamptz nullable|from source                                                         |
|fetched_at       |timestamptz         |                                                                    |
|ingest_source    |enum                |`sedar` `rss` `manual`                                              |
|restricted       |bool default false  |personal-use paywalled source (§2.3); purged first in any SaaS pivot|
|extraction_status|enum                |`pending` `extracted` `failed` `skipped`                            |

### 7.6 extracted_facts (scalar facts)

|column                   |type              |notes                                                 |
|-------------------------|------------------|------------------------------------------------------|
|company_id               |fk                |                                                      |
|fact_type                |enum              |full list in §8                                       |
|value_numeric            |numeric(24,6)     |                                                      |
|unit                     |text              |from §8 per fact_type                                 |
|currency                 |text nullable     |required when unit is a currency unit                 |
|period_start / period_end|date nullable     |for flow facts (quarterly figures)                    |
|as_of                    |date              |balance-sheet date or statement date — **required**   |
|source_document_id       |fk documents      |**required**                                          |
|extraction_confidence    |numeric(3,2)      |0–1 from extractor                                    |
|method                   |enum              |`llm` `manual` (operator override)                    |
|needs_review             |bool default false|true = parked in review queue, not yet current (§10.5)|
|superseded_by            |fk self nullable  |corrections chain; queries take latest non-superseded |

Uniqueness: one *current* fact per `(company_id, fact_type, period_end)` — enforced in application logic via the supersede chain, not a DB constraint.

### 7.7 mineral_inventory (tabular resource/reserve rows)

`company_id, project_name, category` enum(`pp`,`mi`,`inferred`), `metal` enum(gold silver copper nickel other), `quantity numeric(24,4)`, `unit` (`oz`|`lb`|`t`), `grade numeric(12,4) nullable`, `grade_unit nullable`, `effective_date date`, `source_document_id fk`, `superseded_by fk self nullable`. A new resource estimate supersedes ALL prior rows for the same `(company, project)`.

### 7.8 dilutive_securities

`company_id, kind` enum(`warrant`,`option`), `count bigint`, `strike numeric(12,4)`, `strike_currency`, `expiry date`, `as_of date`, `source_document_id fk`, `superseded_by`.

### 7.9 computed_metrics

Snapshot per computation run: `company_id, metric` (enum, §11.10), `value numeric(24,6) nullable`, `value_text text nullable` (categorical metrics, e.g. `aisc_vs_guidance`; exactly one of value/value_text is set), `unit`, `inputs jsonb` (fact ids + values used — the audit trail), `computed_at`, `status` enum(`ok`,`insufficient_data`). `(company_id, metric)` latest-wins via `computed_at`.

### 7.10 workups

`company_id, version int` (monotonic per company), `status` enum(`draft`,`published`,`failed_provenance`), `sections jsonb` (keyed 1–10, each `{title, prose, data}`), `fact_sheet jsonb` (exact synthesis input — reproducibility), `composite_score numeric(5,1) nullable`, `risk_shape` enum(`compounder`,`torque`,`lottery`,`unclassified`), `generated_at`, `model_used`.

### 7.11 tripwires

`company_id, tw_type` (enum, §13.1), `params jsonb` (per-type schema, §13.2), `label text` (human name shown in UI), `status` enum(`armed`,`fired`,`disabled`), `fired_at nullable`, `evidence jsonb nullable` (values/doc ids that fired it), `created_by` enum(`system`,`operator`). After firing, a tripwire stays `fired` until the operator re-arms or disables it (no auto-rearm in v1).

### 7.12 alerts

`tripwire_id fk, company_id fk, headline text, body text, severity` enum(`info`,`material`), `created_at`, `emailed_at timestamptz nullable` (set when the immediate/material email or the digest containing it was sent), `read_at timestamptz nullable` (operator marks read in the feed).

### 7.13 positions (the personal-scope replacement for users/watchlists)

`company_id unique fk, shares numeric(18,4), avg_cost numeric(12,4), cost_currency` (`CAD`|`USD`), `opened_at date nullable, note text nullable, updated_at`. Current-state snapshot only — no transaction history (§1.4). Derived live in API: `market_value = shares × last_close`, `pnl_abs`, `pnl_pct` (avg_cost converted to CAD at latest FX if needed). Seed: NICU and DRY rows created with shares/avg_cost left NULL → console shows “complete your position” prompt (operator fills in, D-06).

### 7.14 job_runs (observability)

`job_name, started_at, finished_at, status` enum(`ok`,`error`), `detail jsonb`. Every scheduled job writes one row. Console surfaces last 50.

### 7.15 llm_calls (cost ledger)

`purpose` enum(`classify`,`extract`,`synthesize`), `model, input_tokens, output_tokens, est_cost_usd numeric(10,4), document_id nullable, company_id nullable, created_at`. Feeds the daily budget guard (§10.6).

-----

## §8 — Fact taxonomy (the complete `fact_type` enum)

|fact_type                                         |unit                     |flow/stock|notes                                                             |
|--------------------------------------------------|-------------------------|----------|------------------------------------------------------------------|
|shares_basic                                      |shares                   |stock     |issued & outstanding                                              |
|shares_fd                                         |shares                   |stock     |fully diluted as reported                                         |
|cash_and_equivalents                              |currency                 |stock     |incl. short-term investments if reported together                 |
|total_debt                                        |currency                 |stock     |0 is a valid extracted value; absence ≠ 0                         |
|cfo_quarter                                       |currency                 |flow      |cash flow from operations, one quarter                            |
|cfi_quarter                                       |currency                 |flow      |cash flow from investing, one quarter                             |
|revenue_quarter                                   |currency                 |flow      |                                                                  |
|aisc_reported                                     |currency per oz or per lb|flow      |unit must match commodity_basis (`USD/oz` precious, `USD/lb` base)|
|cash_cost_reported                                |currency per oz/lb       |flow      |                                                                  |
|aisc_guidance_low / aisc_guidance_high            |currency per oz/lb       |flow (FY) |period = guidance fiscal year                                     |
|production_reported                               |oz or lb                 |flow      |quarterly, in commodity_basis equivalent units as reported        |
|production_guidance_low / production_guidance_high|oz or lb                 |flow (FY) |                                                                  |

Resource/reserve quantities live in `mineral_inventory` (§7.7); warrants/options in `dilutive_securities` (§7.8) — they are **not** fact_types. Any extraction yielding a quantity not in this enum is dropped and logged (`extraction.skipped_fact` log event); the enum is extended only by a human editing this document.

-----

## §9 — Ingestion

### 9.1 Prices — provider interface

```python
class PriceProvider(Protocol):
    def eod(self, symbol: str, start: date, end: date) -> list[Bar]: ...
    def resolve(self, symbol: str) -> SymbolInfo | None:  # exists? name? exchange? currency?
```

**Default implementation: `YFinanceProvider`** (free, personal use). Canadian symbol formats: `{ticker}.V` (TSXV), `{ticker}.TO` (TSX), `{ticker}.CN` (CSE), stored per company in `yf_symbol`. Implementation notes:

- **Ticker sanitizer (known operator gotcha):** strip non-breaking spaces (`\xa0`), regular whitespace, and uppercase every symbol before use — tickers pasted from spreadsheets carry `\xa0` prefixes that fail silently.
- `resolve()` = a 5-day history probe + `Ticker.info` name fetch wrapped in try/except; empty history → unresolved.
- yfinance is unofficial and occasionally flaky: every call retries 3× with backoff; a failed daily pull for a company logs `prices.fetch_failed` and the previous close stays current (staleness flag §11.2 covers prolonged gaps). Daily pulls are batched via `yf.download(tickers=..., period="5d")` in one request.
- `FakeProvider` reads fixture CSVs in `tests/fixtures/prices/` — used by tests and `PRICE_PROVIDER=fake`.
- **`EODHDProvider`** is implemented behind the same interface but inactive by default (EODHD lists TSXV under exchange code `V`, TSX under `TO`; requires All World Extended plan or higher). It exists so a licensed, commercially clean source is a one-line `.env` switch in a SaaS pivot — see Appendix A.

Backfill: `scripts/backfill_prices.py` pulls 3 years per company at seed time.
FX: daily `USDCAD=X` close from the active provider into `fx_rates` (stored as pair `USDCAD`). Conversion rule everywhere: **convert at the FX close of the metric’s `as_of` date; if missing (weekend/holiday), use the most recent prior close.**

### 9.2 Metals

Daily prices for gold, silver (USD/oz), copper, nickel (USD/lb) into `metals_prices`. **Default `YFinanceMetalsProvider`** uses front-month COMEX futures as spot proxies: gold `GC=F`, silver `SI=F`, copper `HG=F` (already USD/lb). **Nickel has no reliable free yfinance symbol** — honest v1 answer: nickel is **manual-entry** via the operator console (D-04) (value + as_of, written as a `metals_prices` row flagged in detail jsonb `{"manual": true}`); the console shows a nudge banner when the nickel price is >14 days stale. This matters because NICU is a nickel-copper story — stale nickel quietly corrupts its CuEq math, hence the loud nudge rather than a silent default. `FakeMetalsProvider` for tests. **Trailing-20-trading-day average** (`metal_avg20`) is computed nightly per metal and is the only metals figure the computation layer consumes (§11.3) — daily spot noise never moves equivalence math. For manual-entry metals, avg20 = the latest manual value (flagged `manual_avg=true`, shown with a ⚠ in valuation tables).

### 9.3 News

Per-company news acquisition, every `NEWS_POLL_MINUTES`:

1. Company `website_rss` if set.
1. Newswire RSS: poll the public RSS feeds of GlobeNewswire, Newsfile, and CNW (Canadian PR wires used by virtually all juniors); match items whose title or body contains the company’s `newswire_query` (case-insensitive). Feed URLs in `config/feeds.py` so dead feeds are a one-line fix.
1. Sector feed: `https://resourceclips.ca/feed/` (operator-validated source) — matched the same way.

Each matched item → `documents` row (`doc_type=news_release`, `ingest_source=rss`), full text fetched via httpx (fall back to RSS summary if fetch fails), deduped by sha256 of normalized text. Then queued for classification (§10.2).

### 9.4 SEDAR+ documents

SEDAR+ has **no API** and is brittle to scrape; design accordingly:

- `sedar_fetcher` runs daily per covered company: queries the public SEDAR+ search UI endpoints for new filings since last check, downloads PDFs of types: technical reports (NI 43-101), MD&A, interim/annual financial statements. Polite: 1 request/3s, identifying User-Agent, hard cap 50 requests/run. Wrapped in try/except that **degrades to a logged warning** — a SEDAR+ HTML change must never crash the worker.
- **Manual upload is a first-class path, not a fallback of shame:** console upload (company, doc_type, file) → same `documents` row (`ingest_source=manual`) → same extraction pipeline. The launch assumption is that the operator hand-feeds NI 43-101s and financials for the first ~50 companies; the fetcher is an accelerator, not a dependency. (This is the honest engineering answer to SEDAR+ fragility.)

-----

## §10 — Extraction pipeline (Claude API)

### 10.1 Flow

`documents.extraction_status=pending` → worker queue → (a) classify → (b) select text → (c) extract structured JSON → (d) validate → write facts → mark `extracted`. Any step failing twice → `failed` + review-queue surfacing.

### 10.2 Classification (news only; filings carry doc_type from ingestion)

Model `MODEL_EXTRACT`, temperature 0. Input: title + first 3,000 chars. Output JSON:

```json
{"event_type": "assay|financing|resource_update|guidance|production|operational|corporate|other",
 "summary": "<one sentence>", "tickers_mentioned": ["..."],
 "numbers": [{"label":"...", "value": 0.0, "unit":"..."}]}
```

`event_type` feeds the news tripwires (§13). The full prompt templates for every call in this section live in `app/extraction/prompts.py` as constants with `{placeholders}` — prompts are code, version-controlled, never inline f-strings scattered around.

### 10.3 Section selection (large PDFs)

NI 43-101s run 150–400 pages; never send whole documents. pymupdf extracts the table of contents; select sections whose titles match (case-insensitive) any of: `mineral resource`, `mineral reserve`, `summary`, `economic analysis`, `capital`, `operating cost`. Concatenate selected sections, cap at 60,000 characters (≈15K tokens); if no TOC, take pages 1–15 + any page whose text contains `Measured`, `Indicated`, or `Inferred` (cap still applies). MD&A/financials: cap 40,000 chars from the start (these front-load the balance sheet and cash flow discussion) **plus** any page containing `outstanding share`, `warrants`, or `cash flow` (the share-data tables sit at the back of MD&As).

### 10.4 Structured extraction

One call per document per target schema (model `MODEL_EXTRACT`, temp 0, JSON-only instruction, response parsed with a strip-code-fences guard). Schemas (full pydantic definitions in `app/extraction/schemas.py`):

- `BalanceSheetExtract`: cash_and_equivalents, total_debt, shares_basic, shares_fd, as_of, currency, confidence per field.
- `CashFlowExtract`: cfo_quarter, cfi_quarter, revenue_quarter, period_start, period_end, currency, confidence.
- `ResourceExtract`: rows of {project, category(pp|mi|inferred), metal, quantity, unit, grade, grade_unit}, effective_date, confidence.
- `DilutiveExtract`: rows of {kind, count, strike, strike_currency, expiry}, as_of, confidence.
- `CostGuidanceExtract`: aisc_reported / cash_cost_reported / production_reported with period, plus guidance low/high pairs with fiscal year, currency, unit, confidence.
  Every schema instructs: *“If a value is not explicitly stated in the text, return null. Never compute, infer, or estimate.”*

### 10.5 Validation before write (`app/extraction/validate.py`)

Deterministic sanity gates; a failed gate drops that field (not the document) and logs `extraction.range_reject`:

- shares_basic ∈ [1e6, 5e10]; shares_fd ≥ shares_basic.
- cash, debt ∈ [0, 1e10] in reporting currency.
- aisc/cash_cost ∈ [100, 10000] per oz (precious) or [0.5, 20] per lb (base).
- grade: gold/silver g/t ∈ (0, 100]; copper/nickel % ∈ (0, 30].
- resource quantity ∈ (0, 1e9] oz or (0, 1e11] lb.
- expiry dates within [today−1y, today+10y]; effective_date ≤ today.
- confidence < 0.6 → fact row written with `needs_review=true` (not current, excluded from compute/workups); operator approval in the review queue flips it current, edit writes a `manual` fact instead, reject discards (§17.2).

### 10.6 Cost controls

- Cache: extraction keyed on `(sha256, schema_name, model, prompt_version)` — a re-queued document never re-bills.
- Ledger: every call writes `llm_calls` with token counts from the API response; `est_cost_usd` computed from a `MODEL_RATES` dict in `config.py` (rates verified against the published pricing page at build time — D-05).
- Budget guard: when the rolling-24h ledger sum exceeds `LLM_DAILY_BUDGET_USD`, LLM jobs pause (queue holds, nothing lost) and an operator alert email fires.
- Volume estimate (sanity, not a promise): steady state ~50 companies ≈ 10–20 news classifications/day (~3K tokens in / 200 out each) + a few document extractions/week (~20K in / 1K out) + ~10 workup syntheses/week (~6K in / 3K out, Sonnet). Order of magnitude: low single-digit USD/day — the $10 default budget is generous headroom, not a constraint.

-----

## §11 — Computation engine (every formula, pure functions, no I/O)

All functions in `app/compute/metrics.py` take plain values/dataclasses and return `(value, status, inputs_used)`. **Canonical currency for all displayed monetary metrics: CAD.** USD-denominated facts convert per §9.1 FX rule. `last_close` = most recent `prices_eod.close` for the company.

### 11.1 Market cap & EV

- `market_cap_basic = last_close × shares_basic` (CAD)
- `market_cap_fd = last_close × shares_fd` (CAD)
- `ev = market_cap_basic + total_debt_cad − cash_cad`
- Missing shares_basic or last_close → every downstream metric returns `insufficient_data`. Missing total_debt (no fact at all) → EV computed with debt treated as unknown → `ev` status `insufficient_data` (absence ≠ zero, §8). An extracted `total_debt = 0` is fine.

### 11.2 Staleness

A stock fact (shares, cash, debt) older than 200 days (as_of) → metrics that consume it compute normally but carry flag `stale_inputs=true`, surfaced in UI as an amber dot with the as_of date. Nothing silently rots.

### 11.3 Metal-equivalent ounces / pounds

Inputs: `mineral_inventory` current rows + `metal_avg20` (USD, §9.2). Recovery factor default **1.0** (in-situ equivalence; per-company operator override `recovery_override` 0–1, D-07).
For `commodity_basis = precious` (per category c ∈ {pp, mi, inferred}):

```
aueq_oz(c) = Σ over rows in c:
  metal=gold   → qty_oz
  metal=silver → qty_oz × (avg20_silver / avg20_gold) × recovery
  metal=copper → qty_lb × (avg20_copper / avg20_gold) × recovery     # USD/lb ÷ USD/oz → oz per lb
  metal=nickel → qty_lb × (avg20_nickel / avg20_gold) × recovery
```

For `commodity_basis = base`, symmetric into `cueq_lb(c)` with copper as numeraire (gold/silver oz × avg20_metal/avg20_copper → lb-equivalents).
Unit guard: rows whose unit can’t map (e.g. tonnes without grade) are excluded and the metric carries flag `partial_inventory=true`.
Reporting rows: `pp`, `mi` (M&I excluding inferred), `mii` (= mi + inferred). If a company reports no `pp`, that row shows `—` (not zero).

### 11.4 EV per equivalent unit

`ev_per_aueq_oz(c) = ev / aueq_oz(c)` (CAD/oz) for precious; `ev_per_cueq_lb(c)` (CAD/lb) for base. Computed for each available category. **Peer comparisons use the `mii` row** (most universally available across juniors).

### 11.5 Cash runway

`burn_q = −(cfo_quarter + cfi_quarter)` per quarter, averaged over the trailing 4 reported quarters (minimum 2; fewer → `insufficient_data`).

- `burn_q ≤ 0` → company is self-funding → `runway_months = ∞` flag `self_funding=true`.
- else `runway_months = cash_cad / (burn_q_cad / 3)`, capped for display at 60 (UI shows `60+`).

### 11.6 Share structure & overhang

At `last_close`:

- `itm_warrants = Σ count where kind=warrant AND strike_cad ≤ last_close AND expiry ≥ today`
- `itm_warrant_pct = itm_warrants / shares_basic × 100`
- `total_dilution_pct = (Σ all unexpired warrants + options) / shares_basic × 100`
- `exercise_proceeds_itm = Σ (count × strike_cad)` over ITM unexpired warrants
- `warrant_cliff_days`: integer days from today to the nearest expiry among ITM unexpired warrants (null if none ITM). TW-8 fires when `warrant_cliff_days ≤ params.days`.
  USD strikes convert at the latest FX close.

### 11.7 Producer cost & margin (stage=producer/developer with reported AISC only)

- AISC trend table: last 4 reported `aisc_reported` with periods, alongside guidance band for the current fiscal year.
- `aisc_vs_guidance`: latest reported vs `[low, high]` → `below | within | above` (above triggers TW-1).
- `margin_at_spot = metal_avg20(primary) − aisc_latest`, same unit/currency as AISC (USD); display also as % of avg20.

### 11.8 Risk-shape classifier (deterministic decision table, evaluated top-down, first match wins)

|#                                                                                                |Condition                                                                                     |Shape       |
|-------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------|------------|
|1                                                                                                |stage=explorer AND no current `mineral_inventory` rows                                        |LOTTERY     |
|2                                                                                                |stage=explorer AND inventory exists AND market_cap_basic < $150M CAD                          |LOTTERY     |
|3                                                                                                |stage=explorer AND inventory exists AND market_cap_basic ≥ $150M                              |TORQUE      |
|4                                                                                                |stage=developer                                                                               |TORQUE      |
|5                                                                                                |stage=producer AND trailing-2-quarter Σ cfo_quarter > 0 AND aisc_vs_guidance ∈ {below, within}|COMPOUNDER  |
|6                                                                                                |stage=producer (otherwise)                                                                    |TORQUE      |
|7                                                                                                |required inputs missing for the matched rule                                                  |UNCLASSIFIED|
|The LLM never decides the shape; it writes the rationale prose for a shape it is *given* (§12.3).|                                                                                              |            |

### 11.9 Composite score (0–100)

Four sub-scores, each 0–100, weighted by stage profile:

|Sub-score |producer weights|developer|explorer|
|----------|----------------|---------|--------|
|Valuation |30              |30       |30      |
|Treasury  |20              |25       |35      |
|Structure |20              |25       |35      |
|Operations|30              |20       |0       |

Sub-score definitions (linear maps, clamped 0–100):

- **Valuation** = peer-percentile of `ev_per_*_mii` *inverted* (cheapest in cohort → 100). Cohort: covered companies with same stage AND commodity_basis; if cohort < 5, widen to same commodity_basis only; if still < 5 → sub-score `insufficient_data`.
- **Treasury** = map runway_months: ≤6 → 0; 24+ or self_funding → 100; linear between.
- **Structure** = 100 − 2×itm_warrant_pct − 1×(total_dilution_pct − itm_warrant_pct), floor 0. (Every ITM point costs 2; every further potential point costs 1.)
- **Operations** (producers/developers with AISC): below guidance → 90; within → 70; above → 25; plus up to +10 if margin_at_spot ≥ 40% of avg20. Explorers: weight 0 (renormalize is NOT applied — weights above are already per-stage and sum to 100).

`composite = Σ weight_i × subscore_i / 100`. **Any sub-score with `insufficient_data` → composite is not shown** (UI: “Score pending — missing: [list]”); partial scores invite false precision.
Management/backers (workup section 6) is deliberately **excluded** from the composite in v1 — it is qualitative, operator-curated prose; scoring it numerically would be theater.

### 11.10 `computed_metrics.metric` enum (complete)

`market_cap_basic, market_cap_fd, ev, aueq_oz_pp, aueq_oz_mi, aueq_oz_mii, cueq_lb_pp, cueq_lb_mi, cueq_lb_mii, ev_per_aueq_oz_pp, ev_per_aueq_oz_mi, ev_per_aueq_oz_mii, ev_per_cueq_lb_pp, ev_per_cueq_lb_mi, ev_per_cueq_lb_mii, burn_q_avg, runway_months, itm_warrant_pct, total_dilution_pct, exercise_proceeds_itm, warrant_cliff_days, margin_at_spot, aisc_vs_guidance, peer_percentile_valuation, subscore_valuation, subscore_treasury, subscore_structure, subscore_operations, composite_score`

-----

## §12 — Workup engine

### 12.1 The ten sections (fixed order, fixed ids)

1. **Snapshot** — name, ticker/exchange, stage, commodity, last close + date, 52-week range, market cap (basic & FD), EV. *(Pure data render — no LLM.)*
1. **Valuation** — EV/oz (or /lb) table by category, peer percentile, cohort definition shown. *(Data table + LLM commentary.)*
1. **Cost & margin** — AISC trend vs guidance, production reported vs guidance band, margin at spot. Producers/developers only; explorers show “Not applicable — pre-production.” *(Data + commentary.)*
1. **Treasury & runway** — cash (as-of), burn, runway, self-funding flag. *(Data + commentary.)*
1. **Share structure** — basic/FD, warrant table (count/strike/expiry/ITM), overhang metrics. *(Data + commentary.)*
1. **Management & backers** — operator-curated prose (`companies.mgmt_notes`), rendered **verbatim** (no LLM pass; the synthesis call covers sections 2,3,4,5,8 only — §12.3). Empty → “Coverage note pending.”
1. **Catalysts & tripwires** — armed tripwires with plain-language labels + recent fired alerts. *(Pure data render.)*
1. **Risk shape** — badge (COMPOUNDER/TORQUE/LOTTERY) + LLM rationale referencing the §11.8 rule that fired.
1. **Score** — composite + sub-score bars, or the pending message. *(Pure data render.)*
1. **Position & context** — the operator’s position from `positions` (shares, avg cost, live P&L) or “No position.” Plus the integrity note (§12.5). *(Pure data render.)*

### 12.2 Fact sheet (synthesis input)

`assemble.py` builds one JSON object: all current facts (with units, as_of, source doc titles), all computed metrics (with status), inventory rows, dilutive rows, risk shape + matched rule, score breakdown, last 5 classified news events. This exact object is stored on the workup row (`fact_sheet`) — a workup is reproducible from its stored input.

### 12.3 Synthesis call

One call per workup (`MODEL_SYNTH`, temp 0.3). System prompt (constant in `prompts.py`), core clauses:

- *You are writing generic, impersonal research commentary for sections 2,3,4,5,8 of a structured workup. You receive a fact sheet; every number you write MUST appear in it verbatim or as a listed computed metric. If a figure is missing, write “not disclosed” — never estimate.*
- *Forbidden: investment recommendations or imperatives (buy/sell/hold/should/recommend), price targets, predictions of returns, second-person financial guidance.*
- *Tone: direct, analytical, plain English; ≤ 120 words per section.*
  Output: JSON `{ "2": "...", "3": "...", "4": "...", "5": "...", "8": "..." }`.

### 12.4 Provenance gate (`provenance.py`) — the integrity control

Post-generation, deterministic:

1. Extract every numeric token from generated prose (regex over digits incl. `%`, `$`, thousands separators, decimals; normalize before compare).
1. Build the **allowed set**: every `value_numeric` in the fact sheet, every computed metric value, each at 2/3/4 significant figures + comma/uncomma variants; plus calendar years 1900–2100; plus integers 1–10 (prose counts like “three projects”); plus the values inside inventory/dilutive rows.
1. Any token not in the allowed set → violation. One retry with violations listed in the prompt. Second failure → workup `status=failed_provenance`, prior published version stays live, operator alert email fires.
1. Imperatives linter runs in the same pass with the same retry/fail behavior: rejects `buy`, `sell`, `hold rating`, `you should`, `we recommend` (case-insensitive) in generated prose. Not a legal requirement in personal scope (§2.2) — it keeps commentary evidential rather than exhortative, and it is already SaaS-ready (Appendix A).
   Test guarantee: a fixture fact sheet + a deliberately hallucinated prose sample must fail; the golden prose sample must pass (§20).

### 12.5 Integrity note (workup section 10, verbatim)

“Figures in this workup are extracted from the cited source documents as of the dates shown and may contain extraction errors — hover any number for its source and as-of date. Sections 2–5 and 8 are AI-written commentary constrained to the fact sheet; the provenance gate verified every figure, but the judgment is yours.”
(Appendix A holds the full legal disclaimer set required before any third party ever sees a workup.)

### 12.6 Regeneration triggers

- **Material fact change**: any new/superseding write to fact_types {shares_basic, shares_fd, cash_and_equivalents, total_debt, aisc_reported, aisc_guidance_low, aisc_guidance_high}, any `mineral_inventory` supersession, any `dilutive_securities` change → enqueue workup regen (debounced: at most one regen per company per 6h).
- **Weekly refresh**: Sundays 06:00 ET, all active companies (picks up price/metals drift in valuation tables).
- Manual: console Regenerate button.
  Publishing increments `version`; prior versions retained (audit trail), only latest `published` is served.

-----

## §13 — Tripwire engine

### 13.1 Types (complete enum) and default arming

|id  |tw_type            |Fires when                                                       |Default                                          |
|----|-------------------|-----------------------------------------------------------------|-------------------------------------------------|
|TW-1|guidance_breach    |new `aisc_reported` > current `aisc_guidance_high`               |auto-armed for every producer with guidance facts|
|TW-2|financing_announced|news classified `event_type=financing`                           |auto-armed, all companies                        |
|TW-3|assay_release      |news classified `event_type=assay`                               |auto-armed, explorers/developers                 |
|TW-4|resource_update    |new NI 43-101 ingested OR news `event_type=resource_update`      |auto-armed, all                                  |
|TW-5|price_move         |abs(1-day close change) ≥ `pct` (default 15%)                    |auto-armed, all                                  |
|TW-6|volume_spike       |volume ≥ `mult` × trailing-30-trading-day avg volume (default 4×)|auto-armed, all                                  |
|TW-7|runway_low         |computed runway_months crosses below `months` (default 6)        |auto-armed, explorers/developers                 |
|TW-8|warrant_cliff      |ITM warrant expiry within `days` (default 60)                    |auto-armed where dilutive data exists            |
|TW-9|custom_keyword     |matched news item text contains `keyword` (case-insensitive)     |operator-created only                            |

### 13.2 `params` jsonb schemas

TW-5 `{ "pct": 15 }` · TW-6 `{ "mult": 4 }` · TW-7 `{ "months": 6 }` · TW-8 `{ "days": 60 }` · TW-9 `{ "keyword": "Levack" }` · others `{}`. The operator can edit params per tripwire in the company Settings tab.

### 13.3 Evaluation model

Event-driven, not polled: each pipeline stage enqueues evaluations for the tripwires its outputs can affect — price job → TW-5/6; fact writes → TW-1/7/8; news classification → TW-2/3/4/9; document ingest (ni43101) → TW-4. Evaluators are pure functions in `rules.py`; firing writes `evidence` (the exact values/doc ids), creates an `alerts` row, severity `material` for TW-1/2/4/7, `info` otherwise.

### 13.4 Dispatch

- **Feed**: every alert appears immediately in the in-app alerts feed and on its company page; unread state tracked via `alerts.read_at`.
- **Email** (to `OPERATOR_EMAIL`): `material` alerts (TW-1/2/4/7) send immediately; `info` alerts batch into the daily digest (07:00 ET). Templates in `app/emailer/templates/`, subject pattern `[{APP_NAME}] {ticker}: {label}`. A kill-switch toggle in the console suppresses all email without disarming tripwires.
- **Weekly digest** (Mondays 07:00 ET): new/updated workups, fired tripwires, biggest movers among covered names, portfolio P&L summary, and any data-health nags (stale nickel, failed extractions, budget warnings).

-----

## §14 — Scheduler (worker process)

APScheduler in `worker.py`, timezone `America/Toronto`. Every job: wrapped in try/except → `job_runs` row; failures never kill the process; jobs are idempotent (re-running double-writes nothing thanks to unique keys and sha256 dedupe).

|Job                  |Schedule                                  |Does                                                             |
|---------------------|------------------------------------------|-----------------------------------------------------------------|
|prices_daily         |Mon–Fri 18:30                             |EOD bars for all active companies; enqueue TW-5/6 evals; FX close|
|metals_daily         |Mon–Fri 18:40                             |metals spot + recompute avg20                                    |
|news_poll            |every NEWS_POLL_MINUTES, 06:00–20:00 daily|§9.3; enqueue classification                                     |
|sedar_poll           |daily 07:10                               |§9.4 (if SEDAR_POLL_ENABLED)                                     |
|extraction_queue     |continuous (poll 30s)                     |classify + extract pending documents                             |
|compute_refresh      |daily 19:00 + after any fact write        |recompute metrics for affected companies                         |
|workup_regen_queue   |continuous (poll 60s)                     |debounced regen requests (§12.6)                                 |
|weekly_workup_refresh|Sun 06:00                                 |regen all active                                                 |
|daily_digest         |daily 07:00                               |batched info alerts                                              |
|weekly_digest        |Mon 07:00                                 |§13.4                                                            |
|backup_nightly       |daily 02:30                               |pg_dump + retention pruning (§18)                                |
|budget_check         |hourly                                    |§10.6 guard                                                      |

Ordering note: compute_refresh (19:00) runs after prices (18:30) and metals (18:40) so valuation metrics always use same-day closes.

-----

## §15 — API spec (FastAPI, single trusted user, no auth layer)

All routes under `/api`. JSON in/out. Errors: `{"error": {"code": "...", "message": "..."}}` via exception handlers. CORS: disabled in prod (SPA served same-origin by FastAPI StaticFiles); localhost:5173 allowed when `APP_ENV=dev`. There is **no auth dependency anywhere** — access control is network-level (§22).

|Method & path                                                                                     |Does                                                                                                                                                                                             |
|--------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
|GET /api/companies                                                                                |Coverage list + latest metric summary per company (score, shape, runway, ev/oz mii, 1d move, stale flags)                                                                                        |
|POST /api/companies                                                                               |Add coverage `{ticker, exchange, name?, stage, primary_commodity, jurisdiction?}` → sanitize → resolve (§9.1) → insert → enqueue 3y backfill + auto-arm tripwires. 422 with reason if unresolved.|
|PATCH /api/companies/{id}                                                                         |Edit any operator-editable field (stage, commodity, mgmt_notes, recovery_override, website_rss, newswire_query, is_active)                                                                       |
|GET /api/companies/{id}                                                                           |Latest **published** workup + metrics + documents list + armed/fired tripwires + recent alerts                                                                                                   |
|GET /api/companies/{id}/prices?days=365                                                           |OHLCV series                                                                                                                                                                                     |
|POST /api/companies/{id}/documents                                                                |Multipart upload (`doc_type`, `restricted`, file ≤50MB, pdf/html/txt) → documents row, `ingest_source=manual`                                                                                    |
|POST /api/companies/{id}/regenerate                                                               |Enqueue workup regen (bypasses debounce)                                                                                                                                                         |
|GET /api/companies/{id}/inventory · POST · DELETE /{row_id}                                       |Mineral inventory editor (POST supersedes per §7.7 rules)                                                                                                                                        |
|GET /api/companies/{id}/dilutive · POST · DELETE /{row_id}                                        |Warrant/option editor                                                                                                                                                                            |
|GET /api/companies/{id}/tripwires · PATCH /api/tripwires/{id} · POST /api/companies/{id}/tripwires|View; edit params/status (re-arm, disable); create TW-9 custom                                                                                                                                   |
|GET /api/alerts?unread=true · POST /api/alerts/{id}/read · POST /api/alerts/read-all              |Feed                                                                                                                                                                                             |
|GET /api/positions · PUT /api/positions/{company_id} · DELETE                                     |Position snapshot CRUD (`{shares, avg_cost, cost_currency, opened_at?, note?}`)                                                                                                                  |
|GET /api/portfolio                                                                                |Portfolio lens payload (§16.4): rows + totals + barbell allocation vs targets                                                                                                                    |
|PUT /api/portfolio/targets                                                                        |`{compounder, torque, lottery}` percentages summing to 100 (D-08)                                                                                                                                |
|GET /api/review                                                                                   |Queue: `needs_review` facts + `failed_provenance` workups                                                                                                                                        |
|POST /api/review/facts/{id}                                                                       |`{action: approve|edit|reject, value?, unit?}` — edit/approve writes the fact (method stays `llm` on approve, `manual` on edit)                                                                  |
|POST /api/facts                                                                                   |Manual fact override `{company_id, fact_type, value, unit, currency?, as_of, period_end?}` → method=`manual`, confidence=1.0, supersedes current                                                 |
|POST /api/metals                                                                                  |Manual metals entry `{metal, price_usd, as_of}` (§9.2 nickel path)                                                                                                                               |
|GET /api/system                                                                                   |Health: db ok, last run per job, 24h LLM spend vs budget, email kill-switch state, stale-metals warnings                                                                                         |
|POST /api/system/email-kill-switch                                                                |Toggle                                                                                                                                                                                           |
|GET /api/jobs?limit=50                                                                            |job_runs                                                                                                                                                                                         |

-----

## §16 — Frontend spec

### 16.1 Design direction (tokens — these are decisions, not suggestions)

Subject-grounded: drill core and the assay lab, not generic fintech-dark.
**Palette** (Tailwind config, exact hex): `greenstone-900 #121512` (page bg — dark green-charcoal, deliberately not pure black), `greenstone-800 #1B201B` (cards/surfaces), `bone #E8E6DF` (primary text), `assay-gold #C9A227` (accent: links, active states, score), `core-copper #B87350` (secondary accent: charts, tags), `vein-green #6FA176` (positive), `oxide-red #C24E3A` (negative/danger), `amber-flag #D98E32` (staleness dots, manual-data ⚠).
**Type** (self-hosted via @fontsource packages — no external font CDN on a tailnet-only app): `Archivo` 800 (page titles, ticker lockups — used sparingly), `Inter` (body/prose), `JetBrains Mono` with `font-variant-numeric: tabular-nums` for **every numeral in the product** — tables, scores, prices, the lot.
**Signature element — the core-log spine**: the workup page carries a vertical strip down the left edge styled as a drill-core log: ten interval markers (the ten sections) with depth-style tick labels, the in-view section highlighted in assay-gold as you scroll; clicking an interval scrolls to the section. The risk shape renders as an **assay tag** (bordered tag, mono type, slightly rotated) pinned to the snapshot band: `COMPOUNDER` in vein-green, `TORQUE` in core-copper, `LOTTERY` in oxide-red, `UNCLASSIFIED` in bone at 50% opacity.
**Provenance affordance**: every sourced number renders with a dotted underline; hover/tap opens a popover: value, unit, source document title, as_of, confidence, method (`llm`/`manual`). This is the visible face of the fact store.
Quality floor: visible keyboard focus, `prefers-reduced-motion` respected, responsive to phone width (tables collapse to stacked cards) — the operator will read this on an iPhone over Tailscale.

### 16.2 Pages

1. **Dashboard `/`** — alerts ticker strip (unread count), portfolio summary card (book value, day move, barbell bar), coverage table sortable by any column (ticker · name · stage badge · shape tag · score · 1d % · runway · EV/oz-mii (EV/lb-mii for base-basis names) · amber dots for stale inputs).
1. **Company `/c/{ticker}`** — snapshot band (section 1 data + assay tag + position chip if held) above tabs: **Workup** (sections 2–10 with core-log spine) · **Price** (recharts: close line + volume bars, range toggles 3M/1Y/3Y) · **Documents** (list + upload) · **Alerts** · **Settings** (tripwire manager, mgmt_notes editor, inventory & dilutive editors, recovery override, RSS/newswire fields).
1. **Portfolio `/portfolio`** — §16.4.
1. **Alerts `/alerts`** — filterable feed (company, severity, unread), mark read.
1. **Review `/review`** — two queues: low-confidence facts (approve/edit/reject with source-doc context shown) and failed-provenance workups (view violations, retry).
1. **System `/system`** — job health table, 24h/30d LLM spend chart, budget state, metals manual-entry form (nickel staleness banner lives here **and** as a global top banner when >14d stale), email kill switch, add-company form, backup status (§18).

### 16.3 State rules

- `insufficient_data` → render `—` with tooltip naming the missing inputs (verbatim from `computed_metrics.inputs`).
- `stale_inputs` → amber dot beside the value, tooltip shows the as_of date.
- Loading → skeletons, never spinners on full pages.
- Empty states instruct: a company with no documents shows “Upload the latest MD&A and NI 43-101 to populate treasury, structure, and resource data” with the upload control inline.

### 16.4 Portfolio lens

- Positions table: ticker · shares · avg cost · last close · market value (CAD) · P&L $ · P&L % · weight % of book · shape tag · armed/fired tripwire chips.
- **Barbell bar**: horizontal stacked bar of book value by risk shape vs operator targets (D-08; until targets set, show “Set your target allocation” inline form). Deviation per bucket shown as ±pp.
- Totals row: book value, day move $, day move %.
- Positions with NULL shares/avg_cost render at top with a “complete this position” prompt (seed state, §19).

-----

## §17 — Operator console semantics (behaviors that span pages)

17.1 **Manual fact override** always *supersedes*, never edits in place — the chain in §7.6 is the audit trail. Manual facts get confidence 1.0 and method `manual`; provenance popovers show “manual entry” as the source with the entry date.
17.2 **Review queue contract**: nothing with confidence < 0.6 becomes current without operator action (§10.5). Approve → current as-is; Edit → manual fact written instead; Reject → fact discarded, document stays `extracted`.
17.3 **Add-company flow** (one form): sanitize ticker → resolve against provider trying the guessed exchange first, then the other Canadian suffixes → insert → backfill 3y prices → auto-arm default tripwires per §13.1 → toast prompting “Upload latest MD&A + NI 43-101 to seed facts.” Unresolvable symbols fail loudly with the probe detail.
17.4 **Email kill switch** suppresses SMTP sends only; alerts still record and the feed still updates.
17.5 **Regenerate** is always available per company and from the failed-provenance queue; manual regens bypass the 6h debounce but still pass the full gate.

-----

## §18 — Data lifecycle & backups

- **Nightly `pg_dump`** (worker job `backup_nightly`, 02:30) to `data/backups/headframe-YYYYMMDD.sql.gz`, retain 14. `data/docs/` is the other stateful asset; the backup job writes a manifest (`data/backups/MANIFEST.txt`) listing both so a copy of `data/` + the dump is a full restore.
- Retention: `alerts` 365d, `job_runs` 90d, `llm_calls` 365d (pruned by `backup_nightly` after the dump). Workup versions: keep all (they’re small and they’re the research history).
- Restore procedure documented in README (createdb → psql < dump → point `data/docs`).

-----

## §19 — Seed data

`seeds/SEED_COMPANIES.csv` — **every ticker below is unverified by the spec author; the resolver (§9.1) is the source of truth.** Columns: `ticker,name_guess,exchange_guess,stage,primary_commodity,jurisdiction,position`

```csv
ticker,name_guess,exchange_guess,stage,primary_commodity,jurisdiction,position
NICU,Magna Mining,TSX,producer,nickel,"Sudbury, Ontario",true
DRY,Dryden Gold,TSXV,explorer,gold,"Dryden, Ontario",true
WRLG,West Red Lake Gold Mines,TSXV,producer,gold,"Red Lake, Ontario",false
LFLR,CONFIRM_NAME_WITH_OPERATOR,TSXV,explorer,gold,CONFIRM,false
SIG,Sitka Gold,TSXV,explorer,gold,"Yukon",false
ONYX,Onyx Gold,TSXV,explorer,gold,"Timmins, Ontario",false
```

`scripts/seed.py` behavior:

1. Sanitize each ticker (§9.1 sanitizer — the `\xa0` rule applies to this CSV too).
1. Resolve: try `exchange_guess` suffix first, then the other two Canadian suffixes (e.g. NICU tries `.TO`, then `.V`, then `.CN` — Magna graduated exchanges at some point, the resolver settles it).
1. Resolved → insert company (name from provider overrides `name_guess`), enqueue 3y backfill, auto-arm tripwires; `position=true` → insert `positions` row with NULL shares/avg_cost (operator completes in UI, D-06).
1. Unresolved or ambiguous → append to `seeds/SEED_REPORT.md` with the probe details and **skip — never halt.** The build finishes with whatever resolves; the operator fixes stragglers via the add-company form.
1. Stage/commodity from the CSV are operator-editable later; `stage` here is a starting assumption (Magna producer status, WRLG producer status — operator confirms, the classifier consumes whatever `stage` says).

-----

## §20 — Testing strategy

**Everything offline.** `make test` runs the full suite with `PRICE_PROVIDER=fake`, `METALS_PROVIDER=fake`, a `FakeAnthropic` client returning recorded JSON fixtures, and an SMTP capture shim. No env keys required; CI = `make test` green.

|Area                 |Required cases                                                                                                                                                                                                                                                                     |
|---------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
|compute/metrics      |every §11 formula; edge cases: missing debt (insufficient, not zero), self-funding runway, 1-quarter burn → insufficient, FD < basic rejected upstream, staleness flag at 200d boundary, USD→CAD conversion incl. weekend FX fallback, partial_inventory exclusion, display cap 60+|
|compute/classify_risk|all 7 rows of the §11.8 table, incl. rule-7 missing-input fallthrough                                                                                                                                                                                                              |
|compute/score        |per-stage weight profiles; cohort widening at <5; insufficient sub-score → no composite                                                                                                                                                                                            |
|extraction           |each schema round-trips a fixture; every §10.5 range gate has an in-range pass + out-of-range reject; confidence<0.6 routes to review; cache hit on identical (sha256, schema, model, prompt_version) makes zero client calls                                                      |
|provenance gate      |hallucinated-number fixture fails; golden prose passes; retry path; forbidden-imperatives linter; years/small-int allowlist                                                                                                                                                        |
|workup               |golden test: fixed fact-sheet fixture → sections 1,7,9,10 byte-stable; synthesized sections structurally valid (keys 2,3,4,5,8 present, ≤120 words each) via FakeAnthropic                                                                                                         |
|tripwires            |all 9 types: one firing + one non-firing case each; evidence payload contents; debounce on regen                                                                                                                                                                                   |
|ingestion            |ticker sanitizer (incl. `\xa0`); RSS dedupe by sha256; SEDAR fetcher failure degrades to warning; manual metals avg flag                                                                                                                                                           |
|portfolio            |value/P&L math incl. USD avg_cost conversion; barbell percentages; NULL-shares row surfaces prompt state                                                                                                                                                                           |
|api                  |TestClient smoke on every route; add-company resolve failure → 422; review actions; regenerate bypasses debounce                                                                                                                                                                   |
|frontend             |`vite build` exits 0; vitest smoke on the provenance popover and insufficient-data rendering                                                                                                                                                                                       |

Coverage floors: `app/compute/` and `app/workup/provenance.py` ≥ 95%; project ≥ 80%. Phase DoD (§21) enforces them.

-----

## §21 — Build sequence (phases, each with Definition of Done)

Work strictly in order; commit `phase-N: <summary>` at each boundary; **`make test` must be green before any phase is called done.**

|Phase|Builds                                                                                                                                                                                                                                |Definition of Done                                                                                 |
|-----|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------|
|0    |Repo scaffold: pyproject, venv, docker-compose (postgres:16 + pgvector ext created), alembic init, `config.py` (fail-fast on missing required vars), `branding.py`, CLAUDE.md (§22.4), Makefile (`make test`, `make dev`, `make seed`)|`make test` runs (placeholder test) green; `docker compose up -d` + alembic upgrade head works     |
|1    |All §7 models + migrations; `scripts/seed.py` against FakeProvider fixtures                                                                                                                                                           |Seed test creates resolvable companies, skips + reports unresolvable; supersede-chain helper tested|
|2    |Price/FX/metals providers (yfinance + fakes), sanitizer, backfill script, avg20 job                                                                                                                                                   |§20 ingestion cases pass; manual metals entry writes flagged rows                                  |
|3    |Documents: RSS poller + feeds config, SEDAR fetcher (defensive), upload endpoint, sha256 dedupe                                                                                                                                       |Fixture feeds parse; dedupe proven; fetcher failure logs warning and continues                     |
|4    |Extraction: classify, section selection, all 5 schemas, validators, review routing, llm_calls ledger, budget guard, cache                                                                                                             |§20 extraction cases pass with FakeAnthropic; budget pause tested                                  |
|5    |Compute: all §11 functions + computed_metrics writes                                                                                                                                                                                  |compute/ ≥95% coverage; every formula edge case green                                              |
|6    |Workup: assemble, synthesize, provenance gate, publish/versioning, regen triggers                                                                                                                                                     |Golden workup test; provenance pass/fail/retry; linter                                             |
|7    |Tripwires (9 evaluators), alerts, emailer + templates, full scheduler wiring (§14 jobs incl. backup_nightly)                                                                                                                          |All tripwire cases; digest renders from fixtures; job_runs written                                 |
|8    |API (§15) + frontend (§16) incl. portfolio lens, review, system pages; SPA served by FastAPI in prod mode                                                                                                                             |API smoke suite green; `vite build` exits 0; §20 frontend smokes                                   |
|9    |Deployment (§22): launchd plists, Tailscale bind, real backfill, first end-to-end workup on a resolved seed company using real keys                                                                                                   |Operator acceptance walkthrough (§21.1) all checked                                                |

### 21.1 Operator acceptance walkthrough (Phase 9 exit)

1. Open dashboard from MacBook via Tailscale URL; coverage table populated.
1. Upload a real MD&A for one company → facts appear with provenance popovers → review queue handles a low-confidence field.
1. Workup regenerates; every number in sections 2–5 hovers to a source.
1. Set a TW-5 threshold to 1% → next price job fires it → email arrives at OPERATOR_EMAIL.
1. Enter positions for NICU/DRY → portfolio lens shows P&L and barbell bar.
1. Pull the Mac Mini’s network for a minute mid-job → worker survives, job_runs shows the error, nothing crashes.

-----

## §22 — Deployment (Mac Mini `therobotmachine`)

22.1 **Processes**: Postgres via OrbStack (`docker compose up -d`, host port 5433). Two launchd LaunchAgents, `KeepAlive=true`, `EnvironmentVariables` including `PATH=/opt/homebrew/bin:/usr/bin:/bin`, logs to `~/Library/Logs/headframe/{api,worker}.log`:

- `com.routeready.headframe.api` → `.venv/bin/uvicorn app.main:app --host $BIND_HOST --port $API_PORT` with `RUN_SCHEDULER=false`
- `com.routeready.headframe.worker` → `.venv/bin/python -m app.worker`
  Plists generated by `scripts/install_launchd.py` from `.env`.

22.2 **Network**: `BIND_HOST` = the Mac Mini’s Tailscale IPv4 (`tailscale ip -4`). Access from MacBook/iPhone at `http://<tailscale-ip>:8002` (or MagicDNS hostname). **No public exposure, no Cloudflare Tunnel, no auth — the tailnet is the perimeter.** If the operator ever wants non-tailnet access, that’s the Appendix A trigger, not a config tweak.

22.3 **Portability**: nothing macOS-specific outside `scripts/install_launchd.py`; a Linux VPS runs the same two processes under systemd.

22.4 **CLAUDE.md (verbatim content, created in Phase 0)**

```markdown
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
```

-----

## §23 — Running cost model

|Item                                |Cost                                                                                                                                                                                                                                                                                                                                     |
|------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
|Price/FX/metals data (yfinance)     |$0                                                                                                                                                                                                                                                                                                                                       |
|SEDAR+/RSS ingestion                |$0                                                                                                                                                                                                                                                                                                                                       |
|Postgres/compute (existing Mac Mini)|$0 marginal                                                                                                                                                                                                                                                                                                                              |
|Claude API                          |Dominant cost. Steady state ~6–50 companies: 10–20 Haiku classifications/day (~3K in/200 out), a few Haiku document extractions/week (~20K in/1K out), ~10 Sonnet syntheses/week (~6K in/3K out). Order of magnitude **single-digit dollars per week**; rates table verified at build time (D-05); hard ceiling = `LLM_DAILY_BUDGET_USD`.|

-----

## §24 — Operator Decision Register

|ID  |Decision                                                                       |Default the build implements                                                                                                         |
|----|-------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------|
|D-01|Final product name                                                             |`Headframe` (rename = branding.py + APP_NAME)                                                                                        |
|D-02|~Pricing/tiers~                                                                |**Retired to Appendix A** (personal scope)                                                                                           |
|D-03|~EODHD plan purchase/licensing~                                                |**Retired to Appendix A**; EODHDProvider ships dormant                                                                               |
|D-04|Nickel price source                                                            |Manual console entry with 14-day staleness nudge (§9.2); automate later if it annoys                                                 |
|D-05|`MODEL_RATES` dict values                                                      |Build agent verifies current per-MTok rates from the official pricing page at build time and records the source URL in a code comment|
|D-06|Complete position rows (shares, avg cost) for NICU/DRY + add any other holdings|Seeded NULL; UI prompts until filled                                                                                                 |
|D-07|Per-company recovery_override                                                  |Default 1.0 (in-situ equivalence) until operator sets                                                                                |
|D-08|Barbell target allocation                                                      |Unset; portfolio page prompts (no invented default)                                                                                  |

-----

## §25 — Out of scope for v1 (parking lot)

**Appendix A (built spec exists, parked):** the entire SaaS layer — accounts/JWT auth, Stripe billing and tiers, entitlement middleware, generic-advice compliance framing, verbatim legal disclaimers, securities-lawyer launch gate, licensed price data (EODHD switch), restricted-document purge.
**v1.1 candidates (cheap, high-value, not now):** WhatsApp alert channel via the existing OpenClaw hub; structured-workup → script-source export for the mining shorts channel (one data backbone, two products); per-company NAV/DCF module.
**v2+:** AI chat over the corpus (pgvector columns + hybrid retrieval — extension already installed, MineReady pattern); universe-wide TSXV/CSE screener; SEDI insider filings; transaction ledger/ACB tax tracking; Playwright E2E; multi-user.

-----

## Appendix A — Parked SaaS layer (condensed from the Rev 0.x SaaS spec; do not build)

For the record so a pivot starts warm, the SaaS design resolved to: Free/Pro tiers ($49/mo, $470/yr, 7-day card-required trial); Stripe Checkout + customer portal, webhooks (`checkout.session.completed`, `customer.subscription.*`, `invoice.payment_failed`) maintaining a `subscriptions` table with nightly reconcile; JWT email/password auth; entitlement middleware gating non-sample companies; compliance posture = generic impersonal research under the NI 31-103 advising-generally framing — **requires**: no tailored output paths, per-workup operator-position disclosure blocks, verbatim site-wide + workup disclaimers, forbidden-imperatives linter (already built, §12.4), securities-lawyer sign-off before live mode, licensed market data (EODHDProvider, All World Extended+, terms verified for commercial display), and purge of all `restricted=true` documents. Trigger for un-parking: v1 has proven weekly personal use AND a deliberate decision to serve third parties.

-----

## §26 — Audit log (self-audit performed before delivery, Rev 1.0)

Method: full re-read plus mechanical cross-reference checks (env vars ↔ §6, fact_types ↔ §8, metrics ↔ §11.10, tripwire types ↔ §13.1, D-refs ↔ §24, section references, terminology sweep) after the personal-scope re-scope.

|#   |Severity    |Finding                                                                                                                                                         |Resolution                                                                     |
|----|------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
|F-1 |Minor       |§3 diagram still labeled “EODHD API” as the price source post-rescope                                                                                           |Relabeled “Price provider”                                                     |
|F-2 |Minor       |17 instances of “admin” role language inconsistent with single-operator scope                                                                                   |Swept to operator/console terminology                                          |
|F-3 |**Blocking**|§12.4 referenced “§2.4 forbidden strings” — §2.4 was rewritten in the re-scope; the linter’s string list no longer existed anywhere                             |String list inlined in §12.4                                                   |
|F-4 |**Blocking**|§12.1 section 6 said “LLM lightly edits” but §12.3’s synthesis contract outputs keys {2,3,4,5,8} only — an autonomous builder would stall or invent a sixth call|Section 6 renders mgmt_notes verbatim                                          |
|F-5 |**Blocking**|§10.5 routed low-confidence facts to “a needs_review flag in detail jsonb” — `extracted_facts` had no such column                                               |Added `needs_review bool` to §7.6; §10.5 reworded; review actions tied to §17.2|
|F-6 |**Blocking**|`aisc_vs_guidance` is categorical but `computed_metrics.value` was numeric-only                                                                                 |Added `value_text` column; exactly-one-of rule stated                          |
|F-7 |**Blocking**|§11.6 defined `warrant_cliff` as a date; TW-8 consumed it, but it appeared nowhere in the §11.10 metric enum and a date can’t live in a numeric metric          |Redefined as `warrant_cliff_days` (integer), added to enum, TW-8 rule restated |
|F-8 |Major       |`backup_nightly` was specified in §18 and §21 Phase 7 but absent from the §14 scheduler table                                                                   |Row added (02:30)                                                              |
|F-9 |Minor       |§9.2 nickel decision lacked its D-04 citation                                                                                                                   |Cited                                                                          |
|F-10|Minor       |Fonts unspecified for sourcing on a tailnet-only app (external CDN would fail offline)                                                                          |@fontsource self-hosting specified                                             |
|F-12|Minor       |§22.1 hardcoded `--port 8002` while §6 defines `API_PORT`                                                                                                       |Uses `$API_PORT`                                                               |
|F-13|Minor       |production_guidance facts existed in §8 but were rendered nowhere                                                                                               |Added to workup section 3                                                      |
|F-14|Minor       |Dashboard valuation column assumed AuEq basis for all names                                                                                                     |Basis-aware column noted                                                       |
|F-15|Minor       |§0 rule 6 still listed Stripe among live external services post-rescope                                                                                         |Corrected to yfinance/EODHD/Anthropic/SMTP                                     |

Verified clean: every D-ref resolves to §24; every fact_type consumed in §11/§12.6 exists in §8; all 9 tw_types consistent across §7.11/§13.1/§13.3; every env var referenced in prose exists in §6 with no orphans; §11.9 weight profiles each sum to 100; no remaining tier/billing/auth logic outside Appendix A.

**Known residual risks (disclosed, not fixable in a spec):** yfinance is unofficial and can break without notice (mitigated by provider interface + retries + staleness flags); SEDAR+ fetcher is best-effort by design (manual upload is the guaranteed path); seed tickers are unverified by the author (resolver + SEED_REPORT.md is the control); Claude extraction accuracy on dense NI 43-101 tables is the empirical unknown — the confidence gate, range validators, review queue, and provenance gate are the four layers standing between an extraction miss and the operator’s screen.