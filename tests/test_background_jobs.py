"""Deterministic creation contract; PostgreSQL security/races have live tests."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.db.session import establish_validated_tenant_context
from app.domain.enums import BackgroundJobStatus, EmployeeStatus, EmployeeType, WorkItemStatus, WorkItemType
from app.domain.models import APWorkItem, BackgroundJob, Employee, Organization
from app.services.background_jobs import (
    JobIdempotencyConflict,
    JobType,
    WorkItemStepPayload,
    enqueue_job,
)


@pytest.fixture
def work_item_id(api_context, seeded_tenant):
    with api_context.session_factory.begin() as db:
        employee = Employee(
            organization_id=seeded_tenant.organization_one_id,
            name="Job foundation test employee",
            employee_type=EmployeeType.ACCOUNTS_PAYABLE,
            status=EmployeeStatus.ACTIVE,
        )
        db.add(employee)
        db.flush()
        work_item = APWorkItem(
            organization_id=seeded_tenant.organization_one_id,
            employee_id=employee.id,
            work_type=WorkItemType.INVOICE,
            status=WorkItemStatus.NEW,
        )
        db.add(work_item)
        db.flush()
        return work_item.id


def _enqueue(db, organization_id, work_item_id, **overrides):
    arguments = {
        "organization_id": organization_id,
        "job_type": JobType.AP_WORK_ITEM_STEP,
        "payload": WorkItemStepPayload(work_item_id=work_item_id),
        "correlation_id": uuid4(),
        "idempotency_key": "work-item-step:1",
    }
    arguments.update(overrides)
    return enqueue_job(db, **arguments)


def test_enqueue_uses_caller_transaction_for_business_change_and_job(
    api_context, seeded_tenant, work_item_id, monkeypatch,
):
    organization_id = seeded_tenant.organization_one_id
    with api_context.session_factory() as db:
        establish_validated_tenant_context(db, organization_id)
        organization = db.get(Organization, organization_id)
        original_name = organization.name
        organization.name = "Uncommitted business change"
        db.flush()

        def forbidden_commit():
            raise AssertionError("enqueue_job committed internally")

        monkeypatch.setattr(db, "commit", forbidden_commit)
        job = _enqueue(db, organization_id, work_item_id)
        job_id = job.id
        assert job.status == BackgroundJobStatus.PENDING
        assert job.attempt_count == 0
        assert db.get(BackgroundJob, job_id) is job
        db.rollback()

    with api_context.session_factory() as db:
        assert db.get(BackgroundJob, job_id) is None
        assert db.get(Organization, organization_id).name == original_name

    with api_context.session_factory() as db:
        establish_validated_tenant_context(db, organization_id)
        _enqueue(db, organization_id, work_item_id)
        db.commit()
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(BackgroundJob)) == 1


def test_registration_payload_tenant_and_idempotency_fail_closed(
    api_context, seeded_tenant, work_item_id,
):
    organization_id = seeded_tenant.organization_one_id
    with api_context.session_factory() as db:
        with pytest.raises(ValueError, match="Validated tenant"):
            _enqueue(db, organization_id, work_item_id)
        establish_validated_tenant_context(db, organization_id)
        with pytest.raises(ValueError, match="Unregistered job type"):
            _enqueue(db, organization_id, work_item_id, job_type="ARBITRARY")
        with pytest.raises(ValueError, match="Invalid registered job payload"):
            _enqueue(db, organization_id, work_item_id,
                     payload={"work_item_id": str(work_item_id), "command": "unsafe"})
        with pytest.raises(ValueError, match="unavailable in this tenant"):
            _enqueue(db, organization_id, uuid4())
        with pytest.raises(ValueError, match="canonical non-empty"):
            _enqueue(db, organization_id, work_item_id, idempotency_key=" ")
        job = _enqueue(db, organization_id, work_item_id)
        assert _enqueue(db, organization_id, work_item_id).id == job.id
        with pytest.raises(JobIdempotencyConflict):
            _enqueue(db, organization_id, work_item_id,
                     run_after=datetime(2030, 1, 1, tzinfo=timezone.utc))
        db.rollback()
