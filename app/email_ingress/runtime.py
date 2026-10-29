"""Explicit tenant-bound service engine and short, independently committed phases."""

from collections import Counter
import json
import logging
from uuid import UUID

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.services.intake_principal import ServiceIntakePrincipal, authorize_service


class IngressSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="EMAIL_INTAKE_",
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,
    )
    database_url: SecretStr
    service_identity_id: UUID
    organization_id: UUID
    route_id: UUID
    mailbox_identity: str = Field(min_length=1, max_length=255)
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(993, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=255)
    password: SecretStr
    mailbox: str = "INBOX"
    app_environment: str = "production"


def service_engine(raw, name):
    url = make_url(raw)
    if (
        url.drivername != "postgresql+psycopg"
        or not url.host
        or not url.database
        or url.query
        or url.username
        in (
            None,
            "postgres",
            "ap_employee_user",
            "ap_employee_worker",
            "ap_employee_migration",
            "ap_employee_execution_owner",
        )
    ):
        raise ValueError("INGRESS_DATABASE_CONFIGURATION")
    return create_engine(
        url,
        pool_size=1,
        max_overflow=0,
        pool_timeout=5,
        pool_pre_ping=True,
        hide_parameters=True,
        isolation_level="READ COMMITTED",
        connect_args={
            "connect_timeout": 5,
            "application_name": name,
            "options": "-c statement_timeout=15000 -c lock_timeout=3000",
        },
    )


class ServiceRuntime:
    def __init__(
        self, raw, service_id, organization_id, purpose, *, environment="production"
    ):
        self.engine = service_engine(raw, "ap_employee_" + purpose.lower())
        self.expected_service, self.expected_org, self.purpose = (
            service_id,
            organization_id,
            purpose,
        )
        self.canonical_settings = Settings(
            _env_file=None, app_environment=environment, database_url=raw
        )
        self.counts = Counter()

    def bind(self, db, **claim):
        actual = db.scalar(
            text("SELECT ap_execution.intake_context(:receipt,:job,:run,:attempt)"),
            {
                "receipt": claim.get("inbound_message_id"),
                "job": claim.get("job_id"),
                "run": claim.get("run_id"),
                "attempt": claim.get("attempt_number"),
            },
        )
        if (
            actual["organization_id"],
            actual["service_identity_id"],
            actual["purpose"],
        ) != (str(self.expected_org), str(self.expected_service), self.purpose):
            raise ValueError("INGRESS_CONFIGURED_IDENTITY_MISMATCH")
        return (
            ServiceIntakePrincipal(
                self.expected_org, self.expected_service, self.purpose, **claim
            ),
            actual,
        )

    def startup(self):
        with Session(self.engine) as db:
            db.execute(text("SET TRANSACTION READ ONLY"))
            self.bind(db)
            db.rollback()

    def event(self, code, **ids):
        self.counts[code] += 1
        logging.getLogger("ap_employee.ingress").info(
            json.dumps(
                {
                    "event": code,
                    **{
                        k: str(v)
                        for k, v in ids.items()
                        if k in ("receipt_id", "job_id", "run_id", "attempt")
                    },
                }
            )
        )

    def storage(self):
        from app.storage.configuration import (
            load_storage_settings,
            create_object_storage,
        )
        from app.storage.local import LocalFilesystemDocumentStorage

        config = load_storage_settings(self.canonical_settings.app_environment)
        if config.backend == "s3":
            return create_object_storage(
                config, self.canonical_settings.max_document_size_bytes
            )
        return LocalFilesystemDocumentStorage(
            self.canonical_settings.document_storage_root,
            self.canonical_settings.max_document_size_bytes,
        )

    def close(self):
        self.engine.dispose()
