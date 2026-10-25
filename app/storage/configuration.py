"""Lazy, redacted storage configuration; no production filesystem fallback."""
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Literal


class StorageConfigurationError(ValueError):
    pass


class StorageSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DOCUMENT_STORE_", env_file=".env",
                                     extra="ignore", hide_input_in_errors=True)
    backend: Literal["local", "s3"] = "local"
    bucket: str | None = Field(None, pattern=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
    endpoint: SecretStr | None = None
    region: str = Field("us-east-1", pattern=r"^[a-z0-9-]{1,40}$")
    access_key_id: SecretStr | None = None
    secret_access_key: SecretStr | None = None
    session_token: SecretStr | None = None
    ca_bundle: str | None = Field(None, max_length=1024)
    allow_insecure_local_test: bool = False
    connect_timeout_seconds: int = Field(3, ge=1, le=10)
    read_timeout_seconds: int = Field(10, ge=1, le=30)

    @field_validator("bucket")
    @classmethod
    def bucket_syntax(cls, value):
        if value and (".." in value or ".-" in value or "-." in value
                      or all(p.isdigit() for p in value.split("."))):
            raise ValueError("STORAGE_BUCKET_INVALID")
        return value

    def validate_environment(self, environment: str) -> None:
        if self.backend == "local":
            if environment not in ("development", "testing"):
                raise StorageConfigurationError("STORAGE_CONFIGURATION_INVALID")
            return
        if not self.bucket or bool(self.access_key_id) != bool(self.secret_access_key):
            raise StorageConfigurationError("STORAGE_CONFIGURATION_INVALID")
        for secret in (self.access_key_id, self.secret_access_key, self.session_token):
            if secret is not None and not secret.get_secret_value().strip():
                raise StorageConfigurationError("STORAGE_CONFIGURATION_INVALID")
        if self.endpoint is not None:
            try:
                endpoint = urlsplit(self.endpoint.get_secret_value())
                invalid = (not endpoint.hostname or endpoint.username is not None or endpoint.password is not None
                           or endpoint.query or endpoint.fragment or endpoint.path not in ("", "/")
                           or endpoint.port == 0)
            except ValueError:
                raise StorageConfigurationError("STORAGE_CONFIGURATION_INVALID") from None
            if invalid or (endpoint.scheme != "https" and not (
                    endpoint.scheme == "http" and self.allow_insecure_local_test and environment == "testing"
                    and endpoint.hostname in ("127.0.0.1", "localhost", "::1"))):
                raise StorageConfigurationError("STORAGE_CONFIGURATION_INVALID")
        if self.allow_insecure_local_test and environment != "testing":
            raise StorageConfigurationError("STORAGE_CONFIGURATION_INVALID")
        if self.ca_bundle is not None:
            from pathlib import Path
            if not Path(self.ca_bundle).is_file():
                raise StorageConfigurationError("STORAGE_CONFIGURATION_INVALID")


def load_storage_settings(environment: str) -> StorageSettings:
    try:
        settings = StorageSettings()
        settings.validate_environment(environment)
        return settings
    except (ValueError, TypeError):
        raise StorageConfigurationError("STORAGE_CONFIGURATION_INVALID") from None


def create_object_storage(settings: StorageSettings, max_size_bytes: int):
    """Construct only the configured S3 client; never fall back on an error."""
    try:
        import boto3
        from botocore.config import Config
        from app.storage.s3 import S3DocumentStorage
        credentials = {}
        if settings.access_key_id is not None:
            credentials = {
                "aws_access_key_id": settings.access_key_id.get_secret_value(),
                "aws_secret_access_key": settings.secret_access_key.get_secret_value(),
            }
        if settings.session_token is not None:
            credentials["aws_session_token"] = settings.session_token.get_secret_value()
        client = boto3.client("s3", region_name=settings.region,
            endpoint_url=settings.endpoint.get_secret_value() if settings.endpoint else None,
            use_ssl=True,
            verify=settings.ca_bundle or True,
            # SDK environment/shared-config endpoints are not application
            # authority. Explicit, application-validated endpoints still win;
            # absent one, use the SDK's normal HTTPS AWS service endpoint.
            config=Config(ignore_configured_endpoint_urls=True, signature_version="s3v4", max_pool_connections=2,
                connect_timeout=settings.connect_timeout_seconds, read_timeout=settings.read_timeout_seconds,
                retries={"total_max_attempts": 2, "mode": "standard"}, s3={"addressing_style": "path"}),
            **credentials)
        storage = S3DocumentStorage(client=client, bucket=settings.bucket, max_size_bytes=max_size_bytes)
        try:
            storage.verify_private_bucket()
        except BaseException:
            client.close()
            raise
        return storage
    except Exception:
        raise StorageConfigurationError("STORAGE_CONFIGURATION_INVALID") from None
