# Headframe

A locally hosted, single-user research platform for junior mining equities
(TSXV / TSX / CSE): provenance-tracked fact extraction from public disclosure,
systematized analyst workups, and tripwire monitoring with email alerts.

Spec: `docs/DESIGN_BIBLE.md` (single source of truth).

## Setup

```sh
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp .env.example .env          # fill in keys
docker compose up -d          # postgres on host port 5433
make migrate                  # alembic upgrade head
make seed                     # seed coverage universe (§19)
make dev                      # API on :8002
make worker                   # scheduler process
```

## Tests

```sh
make test
```

Everything runs offline — fake providers, FakeAnthropic, SMTP capture shim.
No network, no API keys, no database server required.

## Backup & restore (§18)

Nightly `pg_dump` to `data/backups/headframe-YYYYMMDD.sql.gz` (retain 14) plus
a `MANIFEST.txt` listing the dump and `data/docs/`. Restore:

```sh
createdb headframe
gunzip -c data/backups/headframe-YYYYMMDD.sql.gz | psql headframe
# point data/docs at your copy of the docs tree
```

## Deployment (§22 — Mac Mini)

```sh
.venv/bin/python scripts/install_launchd.py   # generates the two LaunchAgents
launchctl load ~/Library/LaunchAgents/com.routeready.headframe.api.plist
launchctl load ~/Library/LaunchAgents/com.routeready.headframe.worker.plist
```

`BIND_HOST` should be the Mac Mini's Tailscale IPv4 (`tailscale ip -4`); the
tailnet is the perimeter — no public exposure, no auth. Nothing macOS-specific
exists outside `scripts/install_launchd.py`; a Linux VPS runs the same two
processes under systemd.
