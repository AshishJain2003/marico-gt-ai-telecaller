"""Central configuration (env / .env driven)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


def _export_env_file(path: Path) -> None:
    """Export non-empty values from .env to os.environ, so libraries that read the process environment
    see them. Empty values are skipped so they never shadow variables already set in the shell."""
    import os
    from dotenv import dotenv_values
    if path.exists():
        for k, v in dotenv_values(path).items():
            if v and k not in os.environ:
                os.environ[k] = v


_export_env_file(ROOT / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # LLM provider chain: tried in order; a provider with a bad key / no credits is skipped.
    LLM_PROVIDERS: str = "sarvam,gemini"
    SARVAM_CHAT_MODEL: str = "sarvam-105b"
    GEMINI_MODELS: str = "gemini-3.5-flash,gemini-3.5-flash-lite"  # second one is used if the first is overloaded
    LLM_REASONING_EFFORT: str = "low"              # low keeps phone-call latency down
    GEMINI_API_KEY: str = ""
    LLM_READ_TIMEOUT_S: float = 20.0               # max wait between streamed chunks before trying the next provider
    LLM_COOLDOWN_S: float = 120.0                  # skip an overloaded / timed-out model for this long

    # Voice
    SARVAM_API_KEY: str = ""

    # Business rules
    AS_OF_DATE: date = date(2026, 11, 20)
    DEMO_IGNORE_CALL_WINDOW: bool = True
    ALLOCATION_POLICY: str = "stock_cap"  # stock_cap | fair_share
    LEAD_TIME_DAYS: int = 2
    HOLD_TTL_MINUTES: int = 10
    LOW_CONF_THRESHOLD: float = 0.60
    CALLING_HOURS_START: str = "09:00"
    CALLING_HOURS_END: str = "21:00"
    MAX_TOOL_ROUNDS: int = 6

    # Paths / integration
    DB_PATH: Path = ROOT / "data" / "marico.db"
    RAW_XLSX: Path = ROOT / "data" / "raw" / "Marico_Synthetic_Data.xlsx"
    OUTPUT_DIR: Path = ROOT / "outputs"
    DMS_WEBHOOK_URL: str = "http://localhost:8000/mock-dms/orders"

    # Pricing for cost estimates (USD per million tokens) and FX. Defaults are Sarvam-105B list prices
    # (INR 10 in / INR 25 out per million tokens, introductory; cached input ~2.5% of input), the same
    # figures used in docs/D_business_impact.md. Override in .env if your provider or prices differ.
    USD_INR: float = 84.0
    PRICE_IN_PER_M: float = 10 / 84.0
    PRICE_OUT_PER_M: float = 25 / 84.0
    PRICE_CACHE_READ_PER_M: float = 0.25 / 84.0
    PRICE_CACHE_WRITE_PER_M: float = 10 / 84.0


settings = Settings()
