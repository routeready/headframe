"""Offline test environment (§20): fake providers, no network, no API keys, SQLite DB."""
import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("OPERATOR_EMAIL", "test@example.com")
os.environ.setdefault("PRICE_PROVIDER", "fake")
os.environ.setdefault("METALS_PROVIDER", "fake")
os.environ["ANTHROPIC_API_KEY"] = ""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture()
def db_session(tmp_path):
    """Fresh SQLite database per test with all tables created."""
    from app.models import Base

    engine = create_engine(
        f"sqlite:///{tmp_path}/test.db", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()
