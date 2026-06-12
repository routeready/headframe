VENV := .venv/bin

.PHONY: test dev seed worker migrate

test:
	APP_ENV=test PRICE_PROVIDER=fake METALS_PROVIDER=fake \
	DATABASE_URL=sqlite:// OPERATOR_EMAIL=test@example.com \
	ANTHROPIC_API_KEY= $(VENV)/pytest -q

dev:
	$(VENV)/uvicorn app.main:app --reload --port 8002

worker:
	$(VENV)/python -m app.worker

seed:
	$(VENV)/python scripts/seed.py

migrate:
	$(VENV)/alembic upgrade head
