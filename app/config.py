"""Settings — every variable the system reads (§6).

pydantic-settings fails fast at startup with a named error when a required
variable is missing.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# DECISION-REGISTER: D-05 — per-MTok USD rates (input, output) verified against
# https://platform.claude.com/docs/en/pricing on 2026-06-12 (build time).
MODEL_RATES: dict[str, tuple[float, float]] = {
    "claude-haiku-4-5-20251001": (1.00, 5.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-opus-4-8": (5.00, 25.00),
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- core ---
    APP_NAME: str = "Headframe"
    APP_ENV: str = "dev"  # dev | prod | test
    API_PORT: int = 8002
    BIND_HOST: str = "127.0.0.1"
    DATABASE_URL: str  # required — named error if missing
    OPERATOR_EMAIL: str  # required — all alerts/digests go here

    # --- anthropic ---
    ANTHROPIC_API_KEY: str = ""
    MODEL_EXTRACT: str = "claude-haiku-4-5-20251001"
    MODEL_SYNTH: str = "claude-sonnet-4-6"
    LLM_DAILY_BUDGET_USD: float = 10.0

    # --- market data ---
    PRICE_PROVIDER: str = "yfinance"  # yfinance | eodhd | fake
    EODHD_API_KEY: str = ""
    FX_PAIR: str = "USDCAD=X"
    METALS_PROVIDER: str = "yfinance"  # yfinance | fake

    # --- ingestion ---
    SEDAR_POLL_ENABLED: bool = True
    NEWS_POLL_MINUTES: int = 30

    # --- email ---
    SMTP_HOST: str = "smtp.zoho.com"
    SMTP_PORT: int = 465
    SMTP_USER: str = ""
    SMTP_PASS: str = ""
    SMTP_FROM: str = ""
    ALERT_FROM_NAME: str = "Headframe"

    # --- worker ---
    RUN_SCHEDULER: bool = True
    TZ: str = "America/Toronto"

    # --- paths (not env-driven; relative to repo root) ---
    DATA_DIR: str = "data"


@lru_cache
def get_settings() -> Settings:
    return Settings()
