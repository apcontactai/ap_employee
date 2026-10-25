from __future__ import annotations

from base64 import b64decode
from binascii import Error as BinasciiError
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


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
    development_browser_user_id: UUID | None = None
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_discovery_url: str | None = None
    oidc_allowed_algorithms: str = "RS256"
    oidc_clock_skew_seconds: int = 60
    oidc_http_timeout_seconds: float = 5.0
    oidc_jwks_cache_seconds: int = 300
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_redirect_uri: str | None = None
    oidc_login_transaction_key: SecretStr | None = None
    oidc_login_transaction_lifetime_seconds: int = 5 * 60
    browser_frontend_origin: str | None = None
    browser_post_login_path: str = "/"
    browser_session_cookie_name: str = "ap_browser_session"
    browser_session_cookie_path: str = "/api/v1"
    browser_session_cookie_samesite: str = "lax"
    browser_session_lifetime_seconds: int = 8 * 60 * 60
    database_url: str = "postgresql+psycopg://localhost:5432/ap_employee"
    migration_database_url: SecretStr | None = None
    worker_database_url: SecretStr | None = None
    worker_service_identity_id: UUID | None = None
    worker_organization_id: UUID | None = None
    worker_poll_base_seconds: float = Field(1.0, ge=0.05, le=30, allow_inf_nan=False)
    worker_poll_max_seconds: float = Field(10.0, ge=0.05, le=60, allow_inf_nan=False)
    worker_poll_jitter_fraction: float = Field(0.1, ge=0, le=0.25, allow_inf_nan=False)
    worker_shutdown_grace_seconds: float = Field(30.0, ge=0.05, le=300, allow_inf_nan=False)
    worker_connect_timeout_seconds: int = Field(5, ge=1, le=30)
    worker_instance_id: UUID | None = None
    document_storage_root: Path = Path("data/documents")
    max_document_size_bytes: int = Field(20 * 1024 * 1024, ge=1, le=20 * 1024 * 1024)
    intake_max_files: int = Field(10, ge=1, le=10)
    intake_max_total_bytes: int = Field(50 * 1024 * 1024, ge=1, le=50 * 1024 * 1024)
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

    @field_validator("migration_database_url")
    @classmethod
    def require_postgres_migration_url(
        cls, value: SecretStr | None,
    ) -> SecretStr | None:
        if value is None:
            return None

        raw_url = value.get_secret_value()
        if not raw_url.strip():
            raise ValueError("MIGRATION_DATABASE_URL cannot be blank.")
        try:
            backend = make_url(raw_url).get_backend_name()
        except ArgumentError as error:
            raise ValueError(
                "MIGRATION_DATABASE_URL must be a valid PostgreSQL SQLAlchemy URL."
            ) from error
        if backend != "postgresql":
            raise ValueError("MIGRATION_DATABASE_URL must use PostgreSQL.")
        return value

    @field_validator("worker_database_url")
    @classmethod
    def require_postgres_worker_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        try:
            url = make_url(value.get_secret_value())
        except ArgumentError as error:
            raise ValueError("WORKER_DATABASE_URL must be a valid PostgreSQL URL.") from error
        if (url.get_backend_name() != "postgresql" or not url.username or
                url.username in {"ap_employee_worker", "ap_employee_migration",
                                 "ap_employee_user", "postgres"}):
            raise ValueError("WORKER_DATABASE_URL requires a dedicated worker LOGIN.")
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

    @field_validator("oidc_login_transaction_lifetime_seconds")
    @classmethod
    def validate_oidc_login_transaction_lifetime(cls, value: int) -> int:
        if value < 60 or value > 15 * 60:
            raise ValueError(
                "OIDC_LOGIN_TRANSACTION_LIFETIME_SECONDS must be between 60 and 900."
            )
        return value

    @field_validator("oidc_client_secret", "oidc_login_transaction_key")
    @classmethod
    def validate_oidc_secret_not_blank(
        cls, value: SecretStr | None, info,
    ) -> SecretStr | None:
        if value is None:
            return None
        secret = value.get_secret_value()
        if not secret or not secret.strip():
            raise ValueError(f"{info.field_name.upper()} cannot be blank.")
        if info.field_name == "oidc_login_transaction_key":
            try:
                decoded = b64decode(secret.encode("ascii"), altchars=b"-_", validate=True)
            except (BinasciiError, ValueError, UnicodeEncodeError) as error:
                raise ValueError(
                    "OIDC_LOGIN_TRANSACTION_KEY must be a URL-safe base64 Fernet key."
                ) from error
            if len(decoded) != 32:
                raise ValueError(
                    "OIDC_LOGIN_TRANSACTION_KEY must decode to exactly 32 bytes."
                )
        return value

    @field_validator("browser_post_login_path")
    @classmethod
    def validate_browser_post_login_path(cls, value: str) -> str:
        if not value.startswith("/") or value.startswith("//"):
            raise ValueError("BROWSER_POST_LOGIN_PATH must be a local absolute path.")
        if "\\" in value or any(ord(character) < 32 for character in value):
            raise ValueError("BROWSER_POST_LOGIN_PATH contains unsafe characters.")
        parsed = urlparse(value)
        if parsed.scheme or parsed.netloc or parsed.fragment:
            raise ValueError("BROWSER_POST_LOGIN_PATH must be a local path without a fragment.")
        if len(value) > 2048:
            raise ValueError("BROWSER_POST_LOGIN_PATH is too long.")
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
        if self.oidc_client_id is not None and not self.oidc_client_id.strip():
            raise ValueError("OIDC_CLIENT_ID cannot be blank.")

        for name, value in (
            ("OIDC_REDIRECT_URI", self.oidc_redirect_uri),
            ("BROWSER_FRONTEND_ORIGIN", self.browser_frontend_origin),
        ):
            if value is None:
                continue
            parsed = urlparse(value)
            if (
                parsed.scheme.lower() not in {"http", "https"}
                or not parsed.netloc
                or parsed.username is not None
                or parsed.password is not None
                or parsed.fragment
            ):
                raise ValueError(f"{name} must be an absolute HTTP(S) URL without credentials or a fragment.")
            if name == "BROWSER_FRONTEND_ORIGIN" and (
                parsed.path not in {"", "/"} or parsed.query
            ):
                raise ValueError("BROWSER_FRONTEND_ORIGIN must contain only an origin.")

        if self.app_environment not in {"development", "testing"}:
            for name, value in (
                ("OIDC_ISSUER", self.oidc_issuer),
                ("OIDC_DISCOVERY_URL", self.oidc_discovery_url),
            ):
                if value is not None and urlparse(value).scheme.lower() != "https":
                    raise ValueError(f"{name} must use HTTPS outside development/testing.")
            for name, value in (
                ("OIDC_REDIRECT_URI", self.oidc_redirect_uri),
                ("BROWSER_FRONTEND_ORIGIN", self.browser_frontend_origin),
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

    def require_migration_database_url(self) -> str:
        """Return migration authority configuration only at migration boundaries."""

        if self.migration_database_url is None:
            raise RuntimeError(
                "MIGRATION_DATABASE_URL is required for Alembic migrations; "
                "DATABASE_URL is runtime-only and is not used as a fallback."
            )
        return self.migration_database_url.get_secret_value()

    def require_worker_configuration(self) -> tuple[str, UUID, UUID]:
        """Return deployment-owned worker connection and tenant assignment."""

        if (
            self.worker_database_url is None
            or self.worker_service_identity_id is None
            or self.worker_organization_id is None
        ):
            raise RuntimeError("Worker database URL, service identity and organization are required.")
        return (
            self.worker_database_url.get_secret_value(),
            self.worker_service_identity_id,
            self.worker_organization_id,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
