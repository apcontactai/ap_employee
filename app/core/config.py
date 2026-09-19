from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import SecretStr, field_validator, model_validator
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
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_discovery_url: str | None = None
    oidc_allowed_algorithms: str = "RS256"
    oidc_clock_skew_seconds: int = 60
    oidc_http_timeout_seconds: float = 5.0
    oidc_jwks_cache_seconds: int = 300
    browser_session_cookie_name: str = "ap_browser_session"
    browser_session_cookie_path: str = "/api/v1"
    browser_session_cookie_samesite: str = "lax"
    browser_session_lifetime_seconds: int = 8 * 60 * 60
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

    @field_validator("oidc_allowed_algorithms")
    @classmethod
    def require_asymmetric_oidc_algorithms(cls, value: str) -> str:
        allowed = {
            "RS256", "RS384", "RS512",
            "PS256", "PS384", "PS512",
            "ES256", "ES384", "ES512",
            "EdDSA",
        }
        algorithms = [item.strip() for item in value.split(",") if item.strip()]
        if not algorithms or len(algorithms) != len(set(algorithms)):
            raise ValueError("OIDC_ALLOWED_ALGORITHMS must contain unique algorithms.")
        if not set(algorithms).issubset(allowed):
            raise ValueError("OIDC_ALLOWED_ALGORITHMS must contain only asymmetric algorithms.")
        return ",".join(algorithms)

    @field_validator("oidc_clock_skew_seconds")
    @classmethod
    def validate_clock_skew(cls, value: int) -> int:
        if value < 0 or value > 300:
            raise ValueError("OIDC_CLOCK_SKEW_SECONDS must be between 0 and 300.")
        return value

    @field_validator("oidc_http_timeout_seconds")
    @classmethod
    def validate_oidc_timeout(cls, value: float) -> float:
        if value <= 0 or value > 30:
            raise ValueError("OIDC_HTTP_TIMEOUT_SECONDS must be greater than 0 and at most 30.")
        return value

    @field_validator("oidc_jwks_cache_seconds")
    @classmethod
    def validate_oidc_cache_lifetime(cls, value: int) -> int:
        if value <= 0 or value > 3600:
            raise ValueError("OIDC_JWKS_CACHE_SECONDS must be between 1 and 3600.")
        return value

    @field_validator("browser_session_cookie_name")
    @classmethod
    def validate_browser_session_cookie_name(cls, value: str) -> str:
        if not value or value != value.strip() or any(character in value for character in " ;,=\t\r\n"):
            raise ValueError("BROWSER_SESSION_COOKIE_NAME must be a valid cookie name.")
        return value

    @field_validator("browser_session_cookie_path")
    @classmethod
    def validate_browser_session_cookie_path(cls, value: str) -> str:
        if not value.startswith("/") or any(character in value for character in "\r\n;"):
            raise ValueError("BROWSER_SESSION_COOKIE_PATH must be an absolute cookie path.")
        return value

    @field_validator("browser_session_cookie_samesite")
    @classmethod
    def validate_browser_session_cookie_samesite(cls, value: str) -> str:
        normalized = value.lower()
        if normalized not in {"lax", "strict"}:
            raise ValueError("BROWSER_SESSION_COOKIE_SAMESITE must be lax or strict.")
        return normalized

    @field_validator("browser_session_lifetime_seconds")
    @classmethod
    def validate_browser_session_lifetime(cls, value: int) -> int:
        if value < 300 or value > 24 * 60 * 60:
            raise ValueError(
                "BROWSER_SESSION_LIFETIME_SECONDS must be between 300 and 86400."
            )
        return value

    @model_validator(mode="after")
    def validate_oidc_configuration(self) -> "Settings":
        if self.oidc_issuer is not None and not self.oidc_issuer.strip():
            raise ValueError("OIDC_ISSUER cannot be blank.")
        if self.oidc_audience is not None and not self.oidc_audience.strip():
            raise ValueError("OIDC_AUDIENCE cannot be blank.")
        if self.oidc_discovery_url is not None and not self.oidc_discovery_url.strip():
            raise ValueError("OIDC_DISCOVERY_URL cannot be blank.")

        if self.app_environment not in {"development", "testing"}:
            for name, value in (
                ("OIDC_ISSUER", self.oidc_issuer),
                ("OIDC_DISCOVERY_URL", self.oidc_discovery_url),
            ):
                if value is not None and urlparse(value).scheme.lower() != "https":
                    raise ValueError(f"{name} must use HTTPS outside development/testing.")
        return self

    @property
    def oidc_algorithm_allowlist(self) -> tuple[str, ...]:
        return tuple(self.oidc_allowed_algorithms.split(","))

    @property
    def browser_session_cookie_secure(self) -> bool:
        return self.app_environment not in {"development", "testing"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
