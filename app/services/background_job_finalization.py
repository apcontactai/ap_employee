"""Fence and close a claimed technical attempt in the caller's transaction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from sqlalchemy import func, null, select, text
from sqlalchemy.orm import Session

from app.db.session import validated_tenant_context
from app.domain.enums import BackgroundJobRunOutcome, BackgroundJobStatus
from app.domain.models import BackgroundJob, BackgroundJobRun
from app.services.background_job_claims import ClaimedJob
from app.services.controlled_job_routing import reject_generic_controlled_job


class TechnicalFailureCode(str, Enum):
    EXECUTION_ERROR = "EXECUTION_ERROR"
    TIMEOUT = "TIMEOUT"
    TRANSIENT_PRE_EXECUTION_FAILURE = "TRANSIENT_PRE_EXECUTION_FAILURE"


@dataclass(frozen=True)
class TechnicalFailure:
    code: TechnicalFailureCode

    def __post_init__(self) -> None:
        if not isinstance(self.code, TechnicalFailureCode):
            raise ValueError("A controlled technical failure code is required.")

    def payload(self) -> dict[str, str]:
        return {"kind": "TECHNICAL", "code": self.code.value}


class StaleJobClaimError(RuntimeError):
    """The persisted claim is absent, changed, closed, or expired."""


def _lock_and_validate(db: Session, claim: ClaimedJob) -> tuple[BackgroundJob, BackgroundJobRun, datetime]:
    if not isinstance(claim, ClaimedJob):
        raise ValueError("A durable job claim is required.")
    if validated_tenant_context(db) != claim.organization_id:
        raise ValueError("Validated tenant context is required for job finalization.")
    if db.get_bind().dialect.name != "postgresql":
        raise RuntimeError("Job finalization requires PostgreSQL.")

    # Avoid an unrelated pending ORM write being flushed before the fence.
    with db.no_autoflush:
        job = db.scalar(
            select(BackgroundJob).where(
                BackgroundJob.organization_id == claim.organization_id,
                BackgroundJob.id == claim.job_id,
            ).with_for_update(of=BackgroundJob).execution_options(populate_existing=True)
        )
        if job is None:
            raise StaleJobClaimError("Job claim is no longer current.")
        run = db.scalar(
            select(BackgroundJobRun).where(
                BackgroundJobRun.organization_id == claim.organization_id,
                BackgroundJobRun.job_id == claim.job_id,
                BackgroundJobRun.id == claim.run_id,
            ).with_for_update(of=BackgroundJobRun).execution_options(populate_existing=True)
        )
        if run is None:
            raise StaleJobClaimError("Job claim is no longer current.")
        finish_time = db.scalar(select(func.clock_timestamp()))

    if finish_time is None or finish_time.utcoffset() is None:
        raise RuntimeError("PostgreSQL did not return an aware finish timestamp.")
    if (
        job.status != BackgroundJobStatus.RUNNING
        or job.attempt_count != claim.attempt_number
        or run.attempt_number != claim.attempt_number
        or run.finished_at is not None
        or run.outcome is not None
        or run.failure is not None
        or job.lease_owner != claim.lease_owner
        or run.lease_owner != claim.lease_owner
        or job.lease_expires_at is None
        or finish_time >= job.lease_expires_at
    ):
        raise StaleJobClaimError("Job claim is no longer current.")
    return job, run, finish_time


def complete_claimed_job(db: Session, *, claim: ClaimedJob) -> None:
    """Close the current attempt successfully; the caller alone commits."""
    if not isinstance(claim, ClaimedJob):
        raise ValueError("A durable job claim is required.")
    if db.get_bind().dialect.name == "postgresql" and db.scalar(text("SELECT pg_has_role(session_user,'ap_employee_worker','MEMBER')")):
        raise StaleJobClaimError("Worker success requires the complete protected executor.")
    reject_generic_controlled_job(db, claim.job_id)
    job, run, finish_time = _lock_and_validate(db, claim)
    job.status = BackgroundJobStatus.COMPLETED
    job.lease_owner = None
    job.lease_expires_at = None
    job.updated_at = finish_time
    run.finished_at = finish_time
    run.outcome = BackgroundJobRunOutcome.COMPLETED
    run.failure = null()
    db.flush()


def fail_claimed_job(
    db: Session, *, claim: ClaimedJob, failure: TechnicalFailure,
) -> None:
    """Record a safe technical failure without assigning retry policy."""
    if not isinstance(failure, TechnicalFailure):
        raise ValueError("A controlled technical failure is required.")
    if not isinstance(claim, ClaimedJob):
        raise ValueError("A durable job claim is required.")
    if db.get_bind().dialect.name == "postgresql" and db.scalar(text("SELECT pg_has_role(session_user,'ap_employee_worker','MEMBER')")):
        db.execute(text("SELECT ap_execution.fail_claimed_step(:job,:run,:attempt,:owner,:code)"),
                   {"job":claim.job_id,"run":claim.run_id,"attempt":claim.attempt_number,
                    "owner":claim.lease_owner,"code":failure.code.value})
        return
    reject_generic_controlled_job(db, claim.job_id)
    job, run, finish_time = _lock_and_validate(db, claim)
    payload = failure.payload()
    job.status = BackgroundJobStatus.FAILED_TECHNICAL
    job.last_failure = payload
    job.lease_owner = None
    job.lease_expires_at = None
    job.updated_at = finish_time
    run.finished_at = finish_time
    run.outcome = BackgroundJobRunOutcome.FAILED_TECHNICAL
    run.failure = payload.copy()
    db.flush()
