"""Configuration settings for the Tether backend."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Config:
    """Base application configuration."""

    SECRET_KEY: str = os.environ.get("SECRET_KEY", "tether-dev-secret-change-in-production")
    DATABASE_PATH: str = os.environ.get(
        "DATABASE_PATH", str(BASE_DIR / "instance" / "tether.db")
    )
    TOKEN_MAX_AGE_SECONDS: int = int(os.environ.get("TOKEN_MAX_AGE_SECONDS", str(60 * 60 * 24 * 7)))
    CORS_ALLOW_ORIGIN: str = os.environ.get("CORS_ALLOW_ORIGIN", "*")
    DEBUG: bool = os.environ.get("FLASK_DEBUG", "false").lower() in {"1", "true", "yes"}
    TESTING: bool = False
    AUTO_SEED: bool = os.environ.get("AUTO_SEED", "true").lower() in {"1", "true", "yes"}
    BOOKING_FEE_AMOUNT: float = float(os.environ.get("BOOKING_FEE_AMOUNT", "15.0"))


class TestConfig(Config):
    """Configuration used by automated tests."""

    TESTING: bool = True
    SECRET_KEY: str = "tether-test-secret"
    AUTO_SEED: bool = True
