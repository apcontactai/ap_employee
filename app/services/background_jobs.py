"""Creation of registered durable work in the caller's transaction.

This module does not execute jobs or grant worker authority.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Mapping
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import validated_tenant_context
from app.domain.enums import BackgroundJobStatus
from app.domain.models import APWorkItem, BackgroundJob


class JobType(str, Enum):
    AP_WORK_ITEM_STEP = "AP_WORK_ITEM_STEP"
    DOCUMENT_SECURITY_SCAN = "DOCUMENT_SECURITY_SCAN"
    DOCUMENT_UNDERSTANDING = "DOCUMENT_UNDERSTANDING"
    EMAIL_INTAKE = "EMAIL_INTAKE"


class WorkItemStepPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    work_item_id: UUID


class DocumentScanPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: UUID
    policy_version: Literal[1]


class DocumentUnderstandingPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: UUID
    pipeline_version: Literal[1]


class EmailIntakePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inbound_message_id: UUID
    recovery_generation: int = Field(default=0, ge=0, le=100)


@dataclass(frozen=True)
class JobDefinition:
    payload_version: int
    payload_model: type[BaseModel]
    max_attempts: int
    timeout_seconds: int


JOB_DEFINITIONS: Mapping[JobType, JobDefinition] = {
    JobType.EMAIL_INTAKE: JobDefinition(1, EmailIntakePayload, 3, 300),
    JobType.AP_WORK_ITEM_STEP: JobDefinition(
        payload_version=1,
        payload_model=WorkItemStepPayload,
        max_attempts=3,
        timeout_seconds=300,
    ),
    JobType.DOCUMENT_SECURITY_SCAN: JobDefinition(
        payload_version=1, payload_model=DocumentScanPayload, max_attempts=3, timeout_seconds=60,
    ),
    JobType.DOCUMENT_UNDERSTANDING: JobDefinition(
        payload_version=1,payload_model=DocumentUnderstandingPayload,max_attempts=3,timeout_seconds=180,
    ),
}


class JobIdempotencyConflict(ValueError):
    """A scoped idempotency key already names different work."""


def _registered_type(value: JobType | str) -> JobType:
    try:
        job_type = JobType(value)
        if job_type not in JOB_DEFINITIONS:
            raise ValueError
        return job_type
    except (TypeError, ValueError) as error:
        raise ValueError("Unregistered job type.") from error


def _same_logical_job(
    existing: BackgroundJob,
    *,
    payload: dict[str, object],
    definition: JobDefinition,
    requested_run_after: datetime | None,
) -> bool:
    if (
        existing.payload_version != definition.payload_version
        or existing.payload != payload
        or existing.max_attempts != definition.max_attempts
        or existing.timeout_seconds != definition.timeout_seconds
    ):
        return False
    if requested_run_after is not None:
        stored = existing.run_after
        if stored.tzinfo is None:
            stored = stored.replace(tzinfo=timezone.utc)
        if stored != requested_run_after:
            return False
    return True


def enqueue_job(
    db: Session,
    *,
    organization_id: UUID,
    job_type: JobType | str,
    payload: BaseModel | Mapping[str, object],
    correlation_id: UUID,
    idempotency_key: str,
    run_after: datetime | None = None,
) -> BackgroundJob:
    """Flush a job into the supplied transaction; the caller alone commits.

    A database uniqueness constraint arbitrates concurrent duplicate callers.
    A savepoint confines an insert conflict without rolling back the caller's
    unrelated business changes. The returned row may still be rolled back.
    """
    if validated_tenant_context(db) != organization_id:
        raise ValueError("Validated tenant context is required for job creation.")
    if not isinstance(organization_id, UUID) or not isinstance(correlation_id, UUID):
        raise ValueError("Job organization and correlation IDs must be UUIDs.")
    if (
        not isinstance(idempotency_key, str)
        or not idempotency_key
        or idempotency_key != idempotency_key.strip()
        or len(idempotency_key) > 256
    ):
        raise ValueError("A canonical non-empty idempotency key is required.")
    if run_after is not None and (
        not isinstance(run_after, datetime) or run_after.utcoffset() is None
    ):
        raise ValueError("run_after must be timezone-aware.")

    registered_type = _registered_type(job_type)
    if registered_type in (JobType.DOCUMENT_SECURITY_SCAN, JobType.DOCUMENT_UNDERSTANDING, JobType.EMAIL_INTAKE):
        raise ValueError("Document scanning intent is created by protected intake finalization.")
    definition = JOB_DEFINITIONS[registered_type]
    try:
        typed_payload = definition.payload_model.model_validate(payload)
    except ValidationError as error:
        raise ValueError("Invalid registered job payload.") from error
    payload_data = typed_payload.model_dump(mode="json")

    if registered_type == JobType.AP_WORK_ITEM_STEP:
        work_item_id = typed_payload.work_item_id
        exists = db.scalar(
            select(APWorkItem.id).where(
                APWorkItem.id == work_item_id,
                APWorkItem.organization_id == organization_id,
            )
        )
        if exists is None:
            raise ValueError("Referenced work item is unavailable in this tenant.")

    lookup = (
        BackgroundJob.organization_id == organization_id,
        BackgroundJob.job_type == registered_type.value,
        BackgroundJob.idempotency_key == idempotency_key,
    )
    existing = db.scalar(select(BackgroundJob).where(*lookup))
    if existing is not None:
        if not _same_logical_job(
            existing, payload=payload_data, definition=definition,
            requested_run_after=run_after,
        ):
            raise JobIdempotencyConflict("Idempotency key names different job work.")
        return existing

    job = BackgroundJob(
        organization_id=organization_id,
        job_type=registered_type.value,
        payload_version=definition.payload_version,
        payload=payload_data,
        correlation_id=correlation_id,
        idempotency_key=idempotency_key,
        status=BackgroundJobStatus.PENDING,
        attempt_count=0,
        max_attempts=definition.max_attempts,
        run_after=run_after or datetime.now(timezone.utc),
        timeout_seconds=definition.timeout_seconds,
    )
    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
    except IntegrityError:
        # The competing transaction may have committed the same scoped key.
        # Any other integrity failure remains an error from this transaction.
        existing = db.scalar(select(BackgroundJob).where(*lookup))
        if existing is None:
            raise
        if not _same_logical_job(
            existing, payload=payload_data, definition=definition,
            requested_run_after=run_after,
        ):
            raise JobIdempotencyConflict("Idempotency key names different job work.")
        return existing
    return job
