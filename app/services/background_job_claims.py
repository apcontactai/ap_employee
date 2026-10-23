"""Atomic, tenant-scoped PostgreSQL claims in the caller's transaction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, null, select, text
from sqlalchemy.orm import Session

from app.db.session import validated_tenant_context
from app.domain.enums import BackgroundJobStatus
from app.domain.models import BackgroundJob, BackgroundJobRun
from app.services.background_jobs import JOB_DEFINITIONS, JobType


MAX_LEASE_SECONDS = 3600
LEASE_GRACE_SECONDS = 30


@dataclass(frozen=True)
class ClaimedJob:
    organization_id: UUID
    job_id: UUID
    run_id: UUID
    attempt_number: int
    lease_owner: str
    lease_expires_at: datetime


def claim_next_job(
    db: Session,
    *,
    organization_id: UUID,
    lease_owner: str,
    lease_seconds: int | None = None,
) -> ClaimedJob | None:
    """Flush one claim and open run; only the caller may commit or roll back.

    The returned identity is usable only after the caller commits. The caller
    must not execute work in this transaction.
    """
    if db.get_bind().dialect.name == "postgresql" and db.scalar(text("SELECT pg_has_role(session_user,'ap_employee_worker','MEMBER')")):
        # IDs/owner from callers are assertions only. The database derives the
        # principal, tenant, attempt and lease owner independently.
        actual = db.scalar(text("SELECT organization_id FROM public.service_identities WHERE database_role_name=session_user AND status='ACTIVE' AND purpose='AP_WORK_ITEM_STEP'"))
        if actual != organization_id:
            raise ValueError("Authenticated worker claim assertion failed.")
        raw = db.scalar(text("SELECT ap_execution.claim_next_step(:seconds)"),
                        {"seconds": lease_seconds if lease_seconds is not None else 330})
        if raw is None:
            return None
        return ClaimedJob(UUID(raw["organization_id"]),UUID(raw["job_id"]),UUID(raw["run_id"]),
                          raw["attempt_number"],raw["lease_owner"],datetime.fromisoformat(raw["lease_expires_at"]))
    if not isinstance(organization_id, UUID) or validated_tenant_context(db) != organization_id:
        raise ValueError("Validated tenant context is required for job claiming.")
    if db.get_bind().dialect.name != "postgresql":
        raise RuntimeError("Job claiming requires PostgreSQL.")
    if (
        not isinstance(lease_owner, str)
        or not lease_owner
        or lease_owner != lease_owner.strip()
        or len(lease_owner) > 128
    ):
        raise ValueError("A canonical non-empty lease owner is required.")
    definition = JOB_DEFINITIONS[JobType.AP_WORK_ITEM_STEP]
    registered_minimum = definition.timeout_seconds + LEASE_GRACE_SECONDS
    if lease_seconds is not None and (
        type(lease_seconds) is not int
        or lease_seconds < registered_minimum
        or lease_seconds > MAX_LEASE_SECONDS
    ):
        raise ValueError("Invalid lease duration.")

    job = db.scalar(
        select(BackgroundJob)
        .where(
            BackgroundJob.organization_id == organization_id,
            BackgroundJob.job_type == JobType.AP_WORK_ITEM_STEP.value,
            BackgroundJob.payload_version == definition.payload_version,
            BackgroundJob.max_attempts == definition.max_attempts,
            BackgroundJob.timeout_seconds == definition.timeout_seconds,
            BackgroundJob.status.in_((BackgroundJobStatus.PENDING, BackgroundJobStatus.RETRY)),
            BackgroundJob.run_after <= func.clock_timestamp(),
            BackgroundJob.attempt_count < BackgroundJob.max_attempts,
        )
        .order_by(BackgroundJob.run_after, BackgroundJob.id)
        .limit(1)
        .with_for_update(of=BackgroundJob, skip_locked=True)
    )
    if job is None:
        return None

    minimum_seconds = job.timeout_seconds + LEASE_GRACE_SECONDS
    duration = minimum_seconds if lease_seconds is None else lease_seconds
    if duration < minimum_seconds or duration > MAX_LEASE_SECONDS:
        raise ValueError("Lease duration must cover job timeout plus 30 seconds and be <= 3600.")

    # PostgreSQL now()/CURRENT_TIMESTAMP would be the transaction start, which
    # may be much earlier than this row lock and would shorten the lease.
    started_at = db.scalar(select(func.clock_timestamp()))
    if started_at is None or started_at.utcoffset() is None:
        raise RuntimeError("PostgreSQL did not return an aware claim timestamp.")
    expires_at = started_at + timedelta(seconds=duration)
    attempt_number = job.attempt_count + 1
    job.status = BackgroundJobStatus.RUNNING
    job.attempt_count = attempt_number
    job.lease_owner = lease_owner
    job.lease_expires_at = expires_at
    job.updated_at = started_at
    run = BackgroundJobRun(
        organization_id=organization_id,
        job_id=job.id,
        attempt_number=attempt_number,
        lease_owner=lease_owner,
        started_at=started_at,
        finished_at=None,
        outcome=None,
        # JSON(None) is JSON null, not SQL NULL; the open-run CHECK needs SQL NULL.
        failure=null(),
    )
    db.add(run)
    db.flush()
    return ClaimedJob(
        organization_id=organization_id,
        job_id=job.id,
        run_id=run.id,
        attempt_number=attempt_number,
        lease_owner=lease_owner,
        lease_expires_at=expires_at,
    )
