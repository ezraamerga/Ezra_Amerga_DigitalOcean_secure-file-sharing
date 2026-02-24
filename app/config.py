"""Application configuration loaded from environment variables.

Uses pydantic-settings to read values from the environment (or a .env file).
All settings can be overridden at deploy time without changing code.

Environment variables:
    DATABASE_URL  — PostgreSQL connection string
    SECRET_KEY    — HMAC signing key (must persist across restarts)
    STORAGE_DIR   — Non-public directory where uploaded files are stored
    BASE_URL      — Public-facing URL used to build signed download links
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql://postgres:postgres@db:5432/fileshare"
    SECRET_KEY: str = "change-me-in-production"
    STORAGE_DIR: str = "./storage"
    BASE_URL: str = "http://localhost:8000"

    model_config = {"env_file": ".env"}


settings = Settings()

# DigitalOcean (and some other PaaS providers) inject DATABASE_URL with
# the "postgres://" scheme, but SQLAlchemy 2.x requires "postgresql://".
if settings.DATABASE_URL.startswith("postgres://"):
    settings.DATABASE_URL = settings.DATABASE_URL.replace(
        "postgres://", "postgresql://", 1
    )
