"""Dedicated service API. No human routes, human credentials or runtime DB fallback."""

from contextlib import asynccontextmanager
from dataclasses import dataclass
import re
from threading import Lock
from time import monotonic
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.email_ingress.runtime import ServiceRuntime
from app.security.oidc import (
    OidcTokenVerifier,
    OidcVerifierConfiguration,
    InvalidAccessToken,
    OidcProviderUnavailable,
)
from app.services.errors import ResourceNotFoundError
from app.services.intake import (
    submit_intake,
    intake_status,
    UploadInput,
    IntakeError,
    IntakeConflict,
)
from app.services.intake_principal import write


class MachineSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MACHINE_INTAKE_",
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,
    )
    database_url: SecretStr
    service_identity_id: UUID
    organization_id: UUID
    issuer: str = Field(min_length=1, max_length=512)
    audience: str = Field(min_length=1, max_length=255)
    discovery_url: str = Field(min_length=1, max_length=1024)
    allowed_algorithms: str = "RS256"
    app_environment: str = "production"


@dataclass(frozen=True)
class MachinePrincipal:
    organization_id: UUID
    service_identity_id: UUID
    issuer: str
    subject: str


class RateBound:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.tokens = 5.0
        self.last = clock()
        self.upload = False
        self.lock = Lock()

    def enter(self, upload):
        with self.lock:
            now = self.clock()
            self.tokens = min(5.0, self.tokens + (now - self.last) * 0.5)
            self.last = now
            if self.tokens < 1 or (upload and self.upload):
                raise HTTPException(429, "MACHINE_RATE_LIMIT")
            self.tokens -= 1
            if upload:
                self.upload = True

    def leave(self, upload):
        if upload:
            with self.lock:
                self.upload = False


class MachineBodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        total = 0

        async def bounded():
            nonlocal total
            value = await receive()
            total += len(value.get("body", b""))
            if total > 51 * 1024 * 1024:
                raise HTTPException(413, "INTAKE_SIZE_LIMIT")
            return value

        await self.app(scope, bounded, send)


def create_app(*, settings=None, verifier=None, storage=None, runtime=None):
    @asynccontextmanager
    async def lifespan(application):
        config = settings or MachineSettings()
        service = runtime or ServiceRuntime(
            config.database_url.get_secret_value(),
            config.service_identity_id,
            config.organization_id,
            "MACHINE_INTAKE",
            environment=config.app_environment,
        )
        service.startup()
        oidc = verifier or OidcTokenVerifier(
            OidcVerifierConfiguration(
                config.issuer,
                config.audience,
                config.discovery_url,
                tuple(config.allowed_algorithms.split(",")),
            )
        )
        with Session(service.engine) as db:
            _, binding = service.bind(db)
            if (binding["machine_issuer"], binding["machine_audience"]) != (
                config.issuer,
                config.audience,
            ):
                raise ValueError("MACHINE_OIDC_CONFIGURATION")
            db.rollback()
        if storage is None:
            store = service.storage()
        else:
            store = storage
        (
            application.state.config,
            application.state.runtime,
            application.state.verifier,
            application.state.storage,
        ) = (config, service, oidc, store)
        application.state.rate = RateBound()
        try:
            yield
        finally:
            service.close()
            if storage is None and hasattr(store, "close"):
                store.close()

    application = FastAPI(
        title="Machine canonical intake",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.add_middleware(MachineBodyLimit)

    async def operate(request, organization_id, submission_id=None):
        upload = request.method == "POST"
        rate = request.app.state.rate
        entered = False
        try:
            headers = request.scope["headers"]
            for name in (
                b"authorization",
                b"x-organization-id",
                b"idempotency-key",
                b"content-length",
            ):
                if sum(k.lower() == name for k, v in headers) > 1:
                    raise HTTPException(400, "DUPLICATE_AUTHORITY_HEADER")
            if any(k.lower() in (b"x-user-id", b"cookie") for k, v in headers):
                raise HTTPException(401, "MACHINE_BEARER_REQUIRED")
            bearer = request.headers.get("authorization", "")
            if not bearer.startswith("Bearer ") or not 0 < len(bearer[7:]) <= 8192:
                raise HTTPException(401, "MACHINE_BEARER_REQUIRED")
            rate.enter(upload)
            entered = True
            try:
                identity = await run_in_threadpool(
                    request.app.state.verifier.verify, bearer[7:]
                )
            except InvalidAccessToken:
                raise HTTPException(401, "MACHINE_TOKEN_INVALID") from None
            except OidcProviderUnavailable:
                raise HTTPException(503, "MACHINE_IDP_UNAVAILABLE") from None
            service = request.app.state.runtime
            with service.engine.connect() as connection:
                with Session(
                    bind=connection, expire_on_commit=False, autoflush=False
                ) as db:
                    principal, binding = service.bind(db)
                    machine = MachinePrincipal(
                        principal.organization_id,
                        principal.service_identity_id,
                        identity.issuer,
                        identity.subject,
                    )
                    if (
                        identity.issuer,
                        identity.subject,
                        binding["machine_audience"],
                    ) != (
                        binding["machine_issuer"],
                        binding["machine_subject"],
                        request.app.state.config.audience,
                    ):
                        write(
                            db,
                            principal,
                            "audit",
                            {
                                "code": "authorization_denied",
                                "id": machine.service_identity_id,
                                "metadata": {},
                            },
                        )
                        db.commit()
                        raise HTTPException(403, "MACHINE_BINDING_DENIED")
                    if (
                        organization_id != machine.organization_id
                        or request.headers.get("x-organization-id")
                        != str(machine.organization_id)
                    ):
                        write(
                            db,
                            principal,
                            "audit",
                            {
                                "code": "authorization_denied",
                                "id": machine.service_identity_id,
                                "metadata": {},
                            },
                        )
                        db.commit()
                        raise HTTPException(403, "MACHINE_TENANT_DENIED")
                    db.commit()
                    if not upload:
                        result = intake_status(
                            db, tenant=principal, submission_id=submission_id
                        )
                        db.rollback()
                        return JSONResponse(
                            result, headers={"Cache-Control": "no-store"}
                        )
                    key = request.headers.get("idempotency-key", "")
                    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key):
                        raise HTTPException(400, "INTAKE_REQUEST_INVALID")
                    lock_key = "machine-upload:" + str(machine.service_identity_id)
                    locked = db.scalar(
                        text("SELECT pg_try_advisory_lock(hashtextextended(:key,0))"),
                        {"key": lock_key},
                    )
                    db.commit()
                    if not locked:
                        raise HTTPException(429, "MACHINE_UPLOAD_IN_PROGRESS")
                    try:
                        # Session lock spans byte I/O; no transaction does. This
                        # excludes duplicate processes without holding row locks.
                        async with request.form(
                            max_files=10, max_fields=2, max_part_size=20 * 1024 * 1024
                        ) as form:
                            if set(form) - {
                                "files",
                                "source_system",
                                "external_reference",
                            }:
                                raise HTTPException(400, "INTAKE_REQUEST_INVALID")
                            files = form.getlist("files")
                            if not files or any(
                                not isinstance(f, UploadFile) for f in files
                            ):
                                raise HTTPException(400, "INTAKE_REQUEST_INVALID")
                            if any(
                                len(form.getlist(k)) > 1
                                for k in ("source_system", "external_reference")
                            ):
                                raise HTTPException(400, "INTAKE_REQUEST_INVALID")
                            metadata = {
                                k: form[k]
                                for k in ("source_system", "external_reference")
                                if k in form
                            }
                            if any(not isinstance(v, str) for v in metadata.values()):
                                raise HTTPException(400, "INTAKE_REQUEST_INVALID")
                            result = await run_in_threadpool(
                                submit_intake,
                                db,
                                storage=request.app.state.storage,
                                tenant=principal,
                                idempotency_key=key,
                                inputs=[
                                    UploadInput(
                                        f.filename or "document", f.content_type, f.file
                                    )
                                    for f in files
                                ],
                                settings=service.canonical_settings,
                                channel="API",
                                metadata=metadata,
                            )
                            service.event("machine_accepted")
                            return JSONResponse(
                                result,
                                status_code=202,
                                headers={"Cache-Control": "no-store"},
                            )
                    finally:
                        db.rollback()
                        try:
                            db.execute(
                                text(
                                    "SELECT pg_advisory_unlock(hashtextextended(:key,0))"
                                ),
                                {"key": lock_key},
                            )
                            db.commit()
                        except DBAPIError:
                            connection.invalidate()
        except StarletteHTTPException as error:
            if isinstance(error, HTTPException):
                raise
            count = error.status_code == 400 and str(error.detail).startswith(
                "Too many files"
            )
            raise HTTPException(
                413 if count else 400,
                "INTAKE_FILE_COUNT" if count else "INTAKE_REQUEST_INVALID",
            ) from None
        except IntakeConflict:
            request.app.state.runtime.event("machine_conflict")
            raise HTTPException(409, "INTAKE_IDEMPOTENCY_CONFLICT") from None
        except ResourceNotFoundError:
            raise HTTPException(404, "INTAKE_RECEIPT_UNAVAILABLE") from None
        except IntakeError as error:
            code = str(error)
            raise HTTPException(
                (
                    503
                    if code == "INTAKE_VALIDATION_UNAVAILABLE"
                    else (
                        413
                        if code in ("INTAKE_SIZE_LIMIT", "INTAKE_FILE_COUNT")
                        else 400
                    )
                ),
                code,
            ) from None
        except ValueError:
            raise HTTPException(403, "MACHINE_AUTHORITY_DENIED") from None
        except DBAPIError as error:
            if getattr(error.orig, "sqlstate", None) in ("P0001", "42501"):
                raise HTTPException(403, "MACHINE_AUTHORITY_DENIED") from None
            raise HTTPException(503, "MACHINE_INTAKE_UNAVAILABLE") from None
        finally:
            if entered:
                rate.leave(upload)

    @application.post(
        "/api/v1/organizations/{organization_id}/integrations/intake-submissions"
    )
    async def upload(request: Request, organization_id: UUID):
        return await operate(request, organization_id)

    @application.get(
        "/api/v1/organizations/{organization_id}/integrations/intake-submissions/{submission_id}"
    )
    async def read(request: Request, organization_id: UUID, submission_id: UUID):
        return await operate(request, organization_id, submission_id)

    return application


app = create_app()
