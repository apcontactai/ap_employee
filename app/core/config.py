from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration loaded from environment variables and local .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "AI Accounts Payable Employee"
    app_environment: str = "development"
    development_auth_enabled: bool = False
    database_url: str = "postgresql+psycopg://localhost:5432/ap_employee"
    document_storage_root: Path = Path("data/documents")
    max_document_size_bytes: int = 20 * 1024 * 1024
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.8-flash"

    @field_validator("database_url")
    @classmethod
    def require_postgres_outside_tests(cls, value: str, info) -> str:
        environment = info.data.get("app_environment", "development")

        if environment != "testing" and not value.startswith("postgresql"):
            raise ValueError(
                "DATABASE_URL must use PostgreSQL outside the test environment"
            )

        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
