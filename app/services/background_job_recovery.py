"""Tenant-scoped, deterministic technical failure disposition and lease recovery."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.session import validated_tenant_context
from app.domain.enums import BackgroundJobRunOutcome, BackgroundJobStatus
from app.domain.models import BackgroundJob, BackgroundJobRun
from app.services.background_job_finalization import (
    TechnicalFailure, TechnicalFailureCode,
)
from app.services.background_jobs import JOB_DEFINITIONS, JobType
from app.services.controlled_job_routing import reject_generic_controlled_job


class StaleJobRecoveryError(RuntimeError):
    """The persisted failure or expired attempt is no longer coherent/current."""


@dataclass(frozen=True)
class RecoveredJob:
    organization_id: UUID
    job_id: UUID
    run_id: UUID
    attempt_number: int
    status: BackgroundJobStatus


def _require_tenant_postgresql(db: Session, organization_id: UUID) -> None:
    if not isinstance(organization_id, UUID) or validated_tenant_context(db) != organization_id:
        raise ValueError("Validated tenant context is required for job recovery.")
    if db.get_bind().dialect.name != "postgresql":
        raise RuntimeError("Job recovery requires PostgreSQL.")


def _registered_policy(job: BackgroundJob) -> None:
    definition = JOB_DEFINITIONS[JobType.AP_WORK_ITEM_STEP]
    if (
        job.job_type != JobType.AP_WORK_ITEM_STEP.value
        or job.payload_version != definition.payload_version
        or job.max_attempts != definition.max_attempts
        or job.timeout_seconds != definition.timeout_seconds
        or not 1 <= job.attempt_count <= job.max_attempts
    ):
        raise StaleJobRecoveryError("Job technical state is unavailable.")


def _failure_code(payload: object) -> TechnicalFailureCode:
    if not isinstance(payload, dict):
        raise StaleJobRecoveryError("Job technical state is unavailable.")
    try:
        code = TechnicalFailureCode(payload["code"])
    except (KeyError, TypeError, ValueError) as error:
        raise StaleJobRecoveryError("Job technical state is unavailable.") from error
    if payload != TechnicalFailure(code).payload():
        raise StaleJobRecoveryError("Job technical state is unavailable.")
    return code


def _live_time(db: Session) -> datetime:
    instant = db.scalar(select(func.clock_timestamp()))
    if instant is None or instant.utcoffset() is None:
        raise RuntimeError("PostgreSQL did not return an aware recovery timestamp.")
    return instant


def _apply_disposition(
    job: BackgroundJob, *, code: TechnicalFailureCode, decision_time: datetime,
) -> BackgroundJobStatus:
    # Unknown external outcomes are never replayed automatically. This one
    # code is only valid when no consequential handler effect has occurred.
    if (
        code is TechnicalFailureCode.TRANSIENT_PRE_EXECUTION_FAILURE
        and job.attempt_count < job.max_attempts
    ):
        delay = min(30 * (2 ** (job.attempt_count - 1)), 300)
        job.status = BackgroundJobStatus.RETRY
        job.run_after = decision_time + timedelta(seconds=delay)
    else:
        job.status = BackgroundJobStatus.DEAD_LETTER
    job.updated_at = decision_time
    return job.status


def disposition_failed_job(
    db: Session, *, organization_id: UUID, job_id: UUID,
) -> BackgroundJobStatus:
    """Dispose one closed technical attempt; the caller alone commits."""
    if db.get_bind().dialect.name == "postgresql" and db.scalar(text("SELECT pg_has_role(session_user,'ap_employee_worker','MEMBER')")):
        return BackgroundJobStatus(db.scalar(text("SELECT ap_execution.dispose_failed_step(:job)"), {"job":job_id}))
    _require_tenant_postgresql(db, organization_id)
    if not isinstance(job_id, UUID):
        raise ValueError("A job UUID is required.")
    reject_generic_controlled_job(db, job_id)
    with db.no_autoflush:
        job = db.scalar(
            select(BackgroundJob).where(
                BackgroundJob.organization_id == organization_id,
                BackgroundJob.id == job_id,
            ).with_for_update(of=BackgroundJob).execution_options(populate_existing=True)
        )
        if job is None or job.status != BackgroundJobStatus.FAILED_TECHNICAL:
            raise StaleJobRecoveryError("Job technical state is unavailable.")
        _registered_policy(job)
        code = _failure_code(job.last_failure)
        # Closed history is read without FOR UPDATE: the restrictive runtime
        # UPDATE policy only exposes open runs to row-locking SELECT.
        run = db.scalar(
            select(BackgroundJobRun).where(
                BackgroundJobRun.organization_id == organization_id,
                BackgroundJobRun.job_id == job_id,
                BackgroundJobRun.attempt_number == job.attempt_count,
            ).execution_options(populate_existing=True)
        )
        if (
            run is None
            or run.outcome != BackgroundJobRunOutcome.FAILED_TECHNICAL
            or run.finished_at is None
            or run.failure != job.last_failure
            or job.lease_owner is not None
            or job.lease_expires_at is not None
        ):
            raise StaleJobRecoveryError("Job technical state is unavailable.")
        decision_time = _live_time(db)
    status = _apply_disposition(job, code=code, decision_time=decision_time)
    db.flush()
    return status


def recover_next_expired_job(
    db: Session, *, organization_id: UUID,
) -> RecoveredJob | None:
    """Close one expired attempt and dispose it atomically; caller commits."""
    if db.get_bind().dialect.name == "postgresql" and db.scalar(text("SELECT pg_has_role(session_user,'ap_employee_worker','MEMBER')")):
        actual = db.scalar(text("SELECT organization_id FROM public.service_identities WHERE database_role_name=session_user AND status='ACTIVE' AND purpose='AP_WORK_ITEM_STEP'"))
        if actual != organization_id:
            raise ValueError("Authenticated worker recovery assertion failed.")
        raw = db.scalar(text("SELECT ap_execution.recover_expired_step()"))
        return None if raw is None else RecoveredJob(UUID(raw["organization_id"]),UUID(raw["job_id"]),UUID(raw["run_id"]),raw["attempt_number"],BackgroundJobStatus(raw["status"]))
    _require_tenant_postgresql(db, organization_id)
    with db.no_autoflush:
        job = db.scalar(
            select(BackgroundJob).where(
                BackgroundJob.organization_id == organization_id,
                BackgroundJob.status == BackgroundJobStatus.RUNNING,
                BackgroundJob.lease_expires_at <= func.clock_timestamp(),
            )
            .order_by(BackgroundJob.lease_expires_at, BackgroundJob.id)
            .limit(1)
            .with_for_update(of=BackgroundJob, skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if job is None:
            return None
        reject_generic_controlled_job(db, job.id)
        _registered_policy(job)
        run = db.scalar(
            select(BackgroundJobRun).where(
                BackgroundJobRun.organization_id == organization_id,
                BackgroundJobRun.job_id == job.id,
                BackgroundJobRun.attempt_number == job.attempt_count,
            ).with_for_update(of=BackgroundJobRun).execution_options(populate_existing=True)
        )
        if (
            run is None
            or run.finished_at is not None
            or run.outcome is not None
            or run.failure is not None
            or run.lease_owner != job.lease_owner
        ):
            raise StaleJobRecoveryError("Job technical state is unavailable.")
        recovered_at = _live_time(db)
        if job.lease_expires_at is None or recovered_at < job.lease_expires_at:
            return None
    payload = TechnicalFailure(TechnicalFailureCode.TIMEOUT).payload()
    run.finished_at = recovered_at
    run.outcome = BackgroundJobRunOutcome.LEASE_EXPIRED
    run.failure = payload.copy()
    job.status = BackgroundJobStatus.FAILED_TECHNICAL
    job.last_failure = payload
    job.lease_owner = None
    job.lease_expires_at = None
    status = _apply_disposition(
        job, code=TechnicalFailureCode.TIMEOUT, decision_time=recovered_at,
    )
    db.flush()
    return RecoveredJob(organization_id, job.id, run.id, job.attempt_count, status)
