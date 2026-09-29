"""Disposable PostgreSQL proofs for bounded retry and expired-lease recovery."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
from threading import Event
from time import sleep
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.core.config import get_settings
from app.db.session import establish_validated_tenant_context
from app.domain.enums import (
    BackgroundJobRunOutcome, BackgroundJobStatus, EmployeeStatus, EmployeeType,
    WorkItemStatus, WorkItemType,
)
from app.domain.models import APWorkItem, BackgroundJob, BackgroundJobRun, Employee, Organization
from app.services.background_job_claims import claim_next_job
from app.services.background_job_finalization import (
    StaleJobClaimError, TechnicalFailure, TechnicalFailureCode,
    complete_claimed_job, fail_claimed_job,
)
from app.services.background_job_recovery import (
    StaleJobRecoveryError, disposition_failed_job, recover_next_expired_job,
)
from app.services.background_jobs import JobType, enqueue_job


HEAD = "0022_background_job_retry_recovery"
PREVIOUS = "0021_background_job_finalization"


@pytest.fixture(scope="module")
def database():
    migration_url = os.environ.get("TEST_DATABASE_URL")
    runtime_url = os.environ.get("TEST_RUNTIME_DATABASE_URL")
    assert migration_url and runtime_url
    migration, runtime = make_url(migration_url), make_url(runtime_url)
    assert migration.get_backend_name() == runtime.get_backend_name() == "postgresql"
    assert migration.database == runtime.database == "ap_employee_test"
    assert migration.host == runtime.host and migration.port == runtime.port
    assert migration.username == "ap_employee_migration"
    assert runtime.username == "ap_employee_user"
    migration_engine = create_engine(migration_url, poolclass=QueuePool, pool_pre_ping=True)
    with migration_engine.connect() as connection:
        assert inspect(connection).get_table_names(schema="public") == []
    previous_url = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = migration_url
    get_settings.cache_clear()
    config = Config("alembic.ini")
    runtime_engine = None
    try:
        command.upgrade(config, PREVIOUS)
        with migration_engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS
        legacy_org, legacy_job, legacy_run = uuid4(), uuid4(), uuid4()
        legacy_expired_job, legacy_expired_run = uuid4(), uuid4()
        with migration_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO organizations (id, name) VALUES (:id, :name)"
            ), {"id": legacy_org, "name": f"M3 0021 history {legacy_org}"})
            connection.execute(text(
                "SELECT set_config('app.current_organization_id', :id, true)"
            ), {"id": str(legacy_org)})
            connection.execute(text(
                "INSERT INTO background_jobs "
                "(id, organization_id, job_type, payload_version, payload, correlation_id, "
                "idempotency_key, status, attempt_count, max_attempts, run_after, "
                "timeout_seconds, last_failure) VALUES "
                "(:id, :org, 'AP_WORK_ITEM_STEP', 1, '{}', :correlation, :key, "
                "'COMPLETED', 1, 3, clock_timestamp(), 300, "
                "'{\"legacy\":\"preserved\"}'::jsonb)"
            ), {"id": legacy_job, "org": legacy_org, "correlation": uuid4(),
                "key": f"legacy:{legacy_job}"})
            connection.execute(text(
                "INSERT INTO background_job_runs "
                "(id, organization_id, job_id, attempt_number, lease_owner, "
                "started_at, finished_at, outcome) VALUES "
                "(:id, :org, :job, 1, 'legacy-worker', clock_timestamp(), "
                "clock_timestamp(), 'COMPLETED')"
            ), {"id": legacy_run, "org": legacy_org, "job": legacy_job})
            connection.execute(text(
                "INSERT INTO background_jobs "
                "(id, organization_id, job_type, payload_version, payload, correlation_id, "
                "idempotency_key, status, attempt_count, max_attempts, run_after, "
                "timeout_seconds) VALUES "
                "(:id, :org, 'AP_WORK_ITEM_STEP', 1, '{}', :correlation, :key, "
                "'DEAD_LETTER', 1, 3, clock_timestamp(), 300)"
            ), {"id": legacy_expired_job, "org": legacy_org, "correlation": uuid4(),
                "key": f"legacy-expired:{legacy_expired_job}"})
            connection.execute(text(
                "INSERT INTO background_job_runs "
                "(id, organization_id, job_id, attempt_number, lease_owner, "
                "started_at, finished_at, outcome, failure) VALUES "
                "(:id, :org, :job, 1, 'legacy-worker', clock_timestamp(), "
                "clock_timestamp(), 'LEASE_EXPIRED', NULL)"
            ), {"id": legacy_expired_run, "org": legacy_org, "job": legacy_expired_job})
            legacy_expired_before = connection.scalar(text(
                "SELECT to_jsonb(r) FROM background_job_runs AS r WHERE id=:id"
            ), {"id": legacy_expired_run})
        command.upgrade(config, HEAD)
        with migration_engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
            connection.execute(text(
                "SELECT set_config('app.current_organization_id', :id, true)"
            ), {"id": str(legacy_org)})
            assert connection.scalar(text(
                "SELECT last_failure FROM background_jobs WHERE id=:id"
            ), {"id": legacy_job}) == {"legacy": "preserved"}
            assert connection.scalar(text(
                "SELECT outcome FROM background_job_runs WHERE id=:id"
            ), {"id": legacy_run}) == "COMPLETED"
            assert connection.scalar(text(
                "SELECT to_jsonb(r) FROM background_job_runs AS r WHERE id=:id"
            ), {"id": legacy_expired_run}) == legacy_expired_before
        with migration_engine.begin() as connection:
            connection.execute(text(
                "GRANT SELECT, UPDATE ON TABLE ap_work_items TO ap_employee_user"
            ))
        runtime_engine = create_engine(
            runtime_url, poolclass=QueuePool, pool_size=5, max_overflow=0, pool_pre_ping=True,
        )
        yield migration_engine, runtime_engine, (
            legacy_org, legacy_expired_job, legacy_expired_run,
        )
    finally:
        if runtime_engine is not None:
            runtime_engine.dispose()
        with migration_engine.begin() as connection:
            for organization_id in connection.scalars(text("SELECT id FROM organizations")):
                connection.execute(text(
                    "SELECT set_config('app.current_organization_id', :id, true)"
                ), {"id": str(organization_id)})
                for table in ("background_job_runs", "background_jobs", "ap_work_items", "employees"):
                    connection.execute(text(f"DELETE FROM {table}"))
            connection.execute(text("SELECT set_config('app.current_organization_id', '', true)"))
            connection.execute(text("DELETE FROM organizations"))
        command.downgrade(config, "base")
        with migration_engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        migration_engine.dispose()
        if previous_url is None:
            os.environ.pop("MIGRATION_DATABASE_URL", None)
        else:
            os.environ["MIGRATION_DATABASE_URL"] = previous_url
        get_settings.cache_clear()


@pytest.fixture
def tenant(database):
    with Session(database[0], expire_on_commit=False) as db:
        organization = Organization(name=f"M3 retry disposable {uuid4()}")
        db.add(organization)
        db.flush()
        establish_validated_tenant_context(db, organization.id)
        employee = Employee(
            organization_id=organization.id, name="Retry test employee",
            employee_type=EmployeeType.ACCOUNTS_PAYABLE, status=EmployeeStatus.ACTIVE,
        )
        db.add(employee)
        db.flush()
        work_item = APWorkItem(
            organization_id=organization.id, employee_id=employee.id,
            work_type=WorkItemType.INVOICE, status=WorkItemStatus.NEW,
        )
        db.add(work_item)
        db.flush()
        result = organization.id, work_item.id
        db.commit()
        return result


def _factory(database):
    return sessionmaker(bind=database[1], expire_on_commit=False)


def _claimed(database, tenant):
    organization_id, work_item_id = tenant
    with _factory(database)() as db:
        establish_validated_tenant_context(db, organization_id)
        job = enqueue_job(
            db, organization_id=organization_id, job_type=JobType.AP_WORK_ITEM_STEP,
            payload={"work_item_id": str(work_item_id)}, correlation_id=uuid4(),
            idempotency_key=f"retry:{uuid4()}",
        )
        job_id = job.id
        db.commit()
    with _factory(database)() as db:
        establish_validated_tenant_context(db, organization_id)
        claim = claim_next_job(db, organization_id=organization_id, lease_owner="worker-1")
        assert claim is not None and claim.job_id == job_id
        db.commit()
        return claim


def _fail(database, claim, code):
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        fail_claimed_job(db, claim=claim, failure=TechnicalFailure(code))
        db.commit()


def _state(database, claim):
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        job = db.get(BackgroundJob, claim.job_id)
        runs = db.scalars(select(BackgroundJobRun).where(
            BackgroundJobRun.job_id == claim.job_id
        ).order_by(BackgroundJobRun.attempt_number)).all()
        return job, runs


def _expire(database, claim):
    with database[0].begin() as connection:
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(claim.organization_id)})
        connection.execute(text(
            "UPDATE background_jobs SET lease_expires_at=clock_timestamp() - interval '1 second' "
            "WHERE id=:id"
        ), {"id": claim.job_id})


def test_legacy_lease_expired_history_survives_and_new_rows_are_checked(database):
    engine, _, (organization_id, _, legacy_run_id) = database
    with engine.connect() as connection:
        valid, definition = connection.execute(text(
            "SELECT convalidated, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid='background_job_runs'::regclass "
            "AND conname='ck_background_job_runs_lease_expired_failure'"
        )).one()
        assert valid is False
        assert "TIMEOUT" in definition
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(organization_id)})
        assert connection.execute(text(
            "SELECT outcome, failure FROM background_job_runs WHERE id=:id"
        ), {"id": legacy_run_id}).one() == ("LEASE_EXPIRED", None)
        # NOT VALID exempts the old row from the initial scan, not from a
        # future UPDATE of that row.
        with pytest.raises(DBAPIError):
            connection.execute(text(
                "UPDATE background_job_runs SET failure=NULL WHERE id=:id"
            ), {"id": legacy_run_id})
        connection.rollback()

    invalid_job, valid_job, valid_run = uuid4(), uuid4(), uuid4()
    with engine.connect() as connection:
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(organization_id)})
        connection.execute(text(
            "INSERT INTO background_jobs "
            "(id, organization_id, job_type, payload_version, payload, correlation_id, "
            "idempotency_key, status, attempt_count, max_attempts, run_after, "
            "timeout_seconds) VALUES "
            "(:id, :org, 'AP_WORK_ITEM_STEP', 1, '{}', :correlation, :key, "
            "'DEAD_LETTER', 1, 3, clock_timestamp(), 300)"
        ), {"id": invalid_job, "org": organization_id, "correlation": uuid4(),
            "key": f"invalid-expired:{invalid_job}"})
        with pytest.raises(DBAPIError):
            connection.execute(text(
                "INSERT INTO background_job_runs "
                "(id, organization_id, job_id, attempt_number, lease_owner, "
                "started_at, finished_at, outcome, failure) VALUES "
                "(:id, :org, :job, 1, 'worker', clock_timestamp(), "
                "clock_timestamp(), 'LEASE_EXPIRED', NULL)"
            ), {"id": uuid4(), "org": organization_id, "job": invalid_job})
        connection.rollback()

    with engine.begin() as connection:
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(organization_id)})
        connection.execute(text(
            "INSERT INTO background_jobs "
            "(id, organization_id, job_type, payload_version, payload, correlation_id, "
            "idempotency_key, status, attempt_count, max_attempts, run_after, "
            "timeout_seconds) VALUES "
            "(:id, :org, 'AP_WORK_ITEM_STEP', 1, '{}', :correlation, :key, "
            "'DEAD_LETTER', 1, 3, clock_timestamp(), 300)"
        ), {"id": valid_job, "org": organization_id, "correlation": uuid4(),
            "key": f"valid-expired:{valid_job}"})
        connection.execute(text(
            "INSERT INTO background_job_runs "
            "(id, organization_id, job_id, attempt_number, lease_owner, "
            "started_at, finished_at, outcome, failure) VALUES "
            "(:id, :org, :job, 1, 'worker', clock_timestamp(), "
            "clock_timestamp(), 'LEASE_EXPIRED', CAST(:failure AS jsonb))"
        ), {"id": valid_run, "org": organization_id, "job": valid_job,
            "failure": '{"kind":"TECHNICAL","code":"TIMEOUT"}'})
        assert connection.execute(text(
            "SELECT outcome, failure FROM background_job_runs WHERE id=:id"
        ), {"id": valid_run}).one() == (
            "LEASE_EXPIRED", {"kind": "TECHNICAL", "code": "TIMEOUT"},
        )


def test_retry_policy_due_claim_and_monotonic_attempt(database, tenant):
    claim = _claimed(database, tenant)
    _fail(database, claim, TechnicalFailureCode.TRANSIENT_PRE_EXECUTION_FAILURE)
    original, runs = _state(database, claim)
    assert original.status == BackgroundJobStatus.FAILED_TECHNICAL
    assert len(runs) == 1
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        before = db.scalar(select(func.clock_timestamp()))
        assert disposition_failed_job(
            db, organization_id=claim.organization_id, job_id=claim.job_id,
        ) == BackgroundJobStatus.RETRY
        after = db.scalar(select(func.clock_timestamp()))
        db.commit()
    job, runs = _state(database, claim)
    assert job.status == BackgroundJobStatus.RETRY
    assert job.attempt_count == 1 and len(runs) == 1
    assert job.last_failure == runs[0].failure == {
        "kind": "TECHNICAL", "code": "TRANSIENT_PRE_EXECUTION_FAILURE",
    }
    assert before + timedelta(seconds=30) <= job.run_after <= after + timedelta(seconds=30)
    assert job.updated_at + timedelta(seconds=30) == job.run_after
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        assert claim_next_job(db, organization_id=claim.organization_id, lease_owner="early") is None
    with database[0].begin() as connection:
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(claim.organization_id)})
        connection.execute(text(
            "UPDATE background_jobs SET run_after=clock_timestamp() - interval '1 second' "
            "WHERE id=:id"
        ), {"id": claim.job_id})
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        next_claim = claim_next_job(db, organization_id=claim.organization_id, lease_owner="worker-2")
        assert next_claim is not None and next_claim.attempt_number == 2
        assert next_claim.run_id != claim.run_id
        db.commit()
    _, runs = _state(database, claim)
    assert [run.attempt_number for run in runs] == [1, 2]
    assert runs[0].outcome == BackgroundJobRunOutcome.FAILED_TECHNICAL
    _fail(database, next_claim, TechnicalFailureCode.TRANSIENT_PRE_EXECUTION_FAILURE)
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        disposition_failed_job(db, organization_id=claim.organization_id, job_id=claim.job_id)
        db.commit()
    job, _ = _state(database, claim)
    assert job.status == BackgroundJobStatus.RETRY
    assert job.run_after == job.updated_at + timedelta(seconds=60)


@pytest.mark.parametrize("code", [
    TechnicalFailureCode.EXECUTION_ERROR, TechnicalFailureCode.TIMEOUT,
])
def test_unknown_outcome_dead_letters_without_replay(database, tenant, code):
    claim = _claimed(database, tenant)
    _fail(database, claim, code)
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        assert disposition_failed_job(
            db, organization_id=claim.organization_id, job_id=claim.job_id,
        ) == BackgroundJobStatus.DEAD_LETTER
        db.commit()
    job, runs = _state(database, claim)
    assert job.status == BackgroundJobStatus.DEAD_LETTER
    assert job.attempt_count == 1 and len(runs) == 1
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        assert claim_next_job(db, organization_id=claim.organization_id, lease_owner="no-replay") is None
        with pytest.raises(StaleJobRecoveryError):
            disposition_failed_job(db, organization_id=claim.organization_id, job_id=claim.job_id)


def test_exhaustion_and_disposition_rollback(database, tenant):
    claim = _claimed(database, tenant)
    _fail(database, claim, TechnicalFailureCode.TRANSIENT_PRE_EXECUTION_FAILURE)
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        disposition_failed_job(db, organization_id=claim.organization_id, job_id=claim.job_id)
        db.rollback()
    assert _state(database, claim)[0].status == BackgroundJobStatus.FAILED_TECHNICAL
    # Seed coherent third-attempt history with migration authority; only the
    # eventual disposition is under test, and no worker execution exists.
    with database[0].begin() as connection:
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(claim.organization_id)})
        connection.execute(text(
            "UPDATE background_jobs SET attempt_count=3 WHERE id=:id"
        ), {"id": claim.job_id})
        connection.execute(text(
            "INSERT INTO background_job_runs "
            "(id, organization_id, job_id, attempt_number, lease_owner, "
            "started_at, finished_at, outcome, failure) VALUES "
            "(:id, :org, :job, 3, 'worker-3', clock_timestamp(), clock_timestamp(), "
            "'FAILED_TECHNICAL', CAST(:failure AS jsonb))"
        ), {"id": uuid4(), "org": claim.organization_id, "job": claim.job_id,
            "failure": '{"kind":"TECHNICAL","code":"TRANSIENT_PRE_EXECUTION_FAILURE"}'})
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        assert disposition_failed_job(
            db, organization_id=claim.organization_id, job_id=claim.job_id,
        ) == BackgroundJobStatus.DEAD_LETTER
        db.commit()
    job, runs = _state(database, claim)
    assert job.attempt_count == 3 and len(runs) == 2


def test_expired_recovery_closes_once_and_fences_old_claim(database, tenant):
    claim = _claimed(database, tenant)
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        assert recover_next_expired_job(db, organization_id=claim.organization_id) is None
    _expire(database, claim)
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        recovered = recover_next_expired_job(db, organization_id=claim.organization_id)
        assert recovered is not None
        assert (recovered.job_id, recovered.run_id, recovered.attempt_number) == (
            claim.job_id, claim.run_id, 1,
        )
        assert recovered.status == BackgroundJobStatus.DEAD_LETTER
        db.commit()
    job, runs = _state(database, claim)
    assert job.status == BackgroundJobStatus.DEAD_LETTER
    assert job.attempt_count == 1 and job.lease_owner is job.lease_expires_at is None
    assert job.last_failure == runs[0].failure == {"kind": "TECHNICAL", "code": "TIMEOUT"}
    assert runs[0].outcome == BackgroundJobRunOutcome.LEASE_EXPIRED
    assert runs[0].finished_at == job.updated_at and len(runs) == 1
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        assert recover_next_expired_job(db, organization_id=claim.organization_id) is None
        with pytest.raises(StaleJobClaimError):
            complete_claimed_job(db, claim=claim)
        with pytest.raises(StaleJobClaimError):
            fail_claimed_job(db, claim=claim, failure=TechnicalFailure(TechnicalFailureCode.TIMEOUT))


def test_recovery_rollback_and_tenant_fail_closed(database, tenant):
    claim = _claimed(database, tenant)
    _expire(database, claim)
    with _factory(database)() as db:
        with pytest.raises(ValueError, match="Validated tenant"):
            recover_next_expired_job(db, organization_id=claim.organization_id)
        with pytest.raises(ValueError, match="Validated tenant"):
            disposition_failed_job(db, organization_id=claim.organization_id, job_id=claim.job_id)
    with _factory(database)() as db:
        establish_validated_tenant_context(db, uuid4())
        assert recover_next_expired_job(db, organization_id=db.info["validated_tenant_organization_id"]) is None
        with pytest.raises(StaleJobRecoveryError):
            disposition_failed_job(
                db, organization_id=db.info["validated_tenant_organization_id"], job_id=claim.job_id,
            )
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        recover_next_expired_job(db, organization_id=claim.organization_id)
        db.rollback()
    job, runs = _state(database, claim)
    assert job.status == BackgroundJobStatus.RUNNING and runs[0].finished_at is None


def test_competing_recovery_skips_locked_job(database, tenant):
    first = _claimed(database, tenant)
    second = _claimed(database, tenant)
    _expire(database, first)
    _expire(database, second)
    factory = _factory(database)
    first_ready, release = Event(), Event()

    def hold_first():
        with factory() as db:
            establish_validated_tenant_context(db, first.organization_id)
            recovered = recover_next_expired_job(db, organization_id=first.organization_id)
            first_ready.set()
            assert release.wait(timeout=10)
            db.commit()
            return recovered

    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(hold_first)
        assert first_ready.wait(timeout=10)
        try:
            with factory() as db:
                establish_validated_tenant_context(db, first.organization_id)
                other = recover_next_expired_job(db, organization_id=first.organization_id)
                assert other is not None
                db.commit()
        finally:
            release.set()
        held = future.result(timeout=10)
    assert {held.job_id, other.job_id} == {first.job_id, second.job_id}
    assert all(_state(database, claim)[1][0].outcome == BackgroundJobRunOutcome.LEASE_EXPIRED
               for claim in (first, second))


@pytest.mark.parametrize("finalize_as_failure", [False, True])
def test_recovery_races_finalizer_and_disposition_serializes(
    database, tenant, finalize_as_failure,
):
    claim = _claimed(database, tenant)
    _expire(database, claim)
    factory = _factory(database)
    ready, release = Event(), Event()

    def hold_recovery():
        with factory() as db:
            establish_validated_tenant_context(db, claim.organization_id)
            recovered = recover_next_expired_job(db, organization_id=claim.organization_id)
            ready.set()
            assert release.wait(timeout=10)
            db.commit()
            return recovered

    def late_finalizer():
        with factory() as db:
            establish_validated_tenant_context(db, claim.organization_id)
            if finalize_as_failure:
                fail_claimed_job(
                    db, claim=claim,
                    failure=TechnicalFailure(TechnicalFailureCode.EXECUTION_ERROR),
                )
            else:
                complete_claimed_job(db, claim=claim)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(hold_recovery)
        assert ready.wait(timeout=10)
        second = pool.submit(late_finalizer)
        sleep(0.05)
        assert not second.done()
        release.set()
        assert first.result(timeout=10) is not None
        with pytest.raises(StaleJobClaimError):
            second.result(timeout=10)
    job, runs = _state(database, claim)
    assert job.status == BackgroundJobStatus.DEAD_LETTER
    assert runs[0].outcome == BackgroundJobRunOutcome.LEASE_EXPIRED


def test_two_disposition_callers_serialize(database, tenant):
    claim = _claimed(database, tenant)
    _fail(database, claim, TechnicalFailureCode.TRANSIENT_PRE_EXECUTION_FAILURE)
    factory = _factory(database)
    ready, release = Event(), Event()

    def first():
        with factory() as db:
            establish_validated_tenant_context(db, claim.organization_id)
            result = disposition_failed_job(
                db, organization_id=claim.organization_id, job_id=claim.job_id,
            )
            ready.set()
            assert release.wait(timeout=10)
            db.commit()
            return result

    def second():
        with factory() as db:
            establish_validated_tenant_context(db, claim.organization_id)
            return disposition_failed_job(
                db, organization_id=claim.organization_id, job_id=claim.job_id,
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_result = pool.submit(first)
        assert ready.wait(timeout=10)
        second_result = pool.submit(second)
        sleep(0.05)
        assert not second_result.done()
        release.set()
        assert first_result.result(timeout=10) == BackgroundJobStatus.RETRY
        with pytest.raises(StaleJobRecoveryError):
            second_result.result(timeout=10)
    job, runs = _state(database, claim)
    assert job.status == BackgroundJobStatus.RETRY and len(runs) == 1


def test_two_recoverers_do_not_close_same_run_twice(database, tenant):
    claim = _claimed(database, tenant)
    _expire(database, claim)
    factory = _factory(database)
    ready, release = Event(), Event()

    def first():
        with factory() as db:
            establish_validated_tenant_context(db, claim.organization_id)
            recovered = recover_next_expired_job(db, organization_id=claim.organization_id)
            ready.set()
            assert release.wait(timeout=10)
            db.commit()
            return recovered

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_result = pool.submit(first)
        assert ready.wait(timeout=10)
        try:
            with factory() as db:
                establish_validated_tenant_context(db, claim.organization_id)
                assert recover_next_expired_job(db, organization_id=claim.organization_id) is None
        finally:
            release.set()
        assert first_result.result(timeout=10) is not None
    job, runs = _state(database, claim)
    assert job.status == BackgroundJobStatus.DEAD_LETTER
    assert len(runs) == 1 and runs[0].outcome == BackgroundJobRunOutcome.LEASE_EXPIRED


def test_retry_claim_skips_locked_due_retry(database, tenant):
    first = _claimed(database, tenant)
    second = _claimed(database, tenant)
    for claim in (first, second):
        _fail(database, claim, TechnicalFailureCode.TRANSIENT_PRE_EXECUTION_FAILURE)
        with _factory(database)() as db:
            establish_validated_tenant_context(db, claim.organization_id)
            disposition_failed_job(
                db, organization_id=claim.organization_id, job_id=claim.job_id,
            )
            db.commit()
    with database[0].begin() as connection:
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(first.organization_id)})
        connection.execute(text(
            "UPDATE background_jobs SET run_after=clock_timestamp() - interval '2 seconds' "
            "WHERE id=:id"
        ), {"id": first.job_id})
        connection.execute(text(
            "UPDATE background_jobs SET run_after=clock_timestamp() - interval '1 second' "
            "WHERE id=:id"
        ), {"id": second.job_id})
    factory = _factory(database)
    with factory() as first_db, factory() as second_db:
        establish_validated_tenant_context(first_db, first.organization_id)
        establish_validated_tenant_context(second_db, first.organization_id)
        claim_a = claim_next_job(
            first_db, organization_id=first.organization_id, lease_owner="retry-a",
        )
        claim_b = claim_next_job(
            second_db, organization_id=first.organization_id, lease_owner="retry-b",
        )
        assert claim_a.job_id == first.job_id
        assert claim_b.job_id == second.job_id
        assert claim_a.attempt_number == claim_b.attempt_number == 2
        first_db.commit()
        second_db.commit()


def test_uncontrolled_failure_payloads_fail_database_checks(database, tenant):
    claim = _claimed(database, tenant)
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        for payload in (
            '{"kind":"TECHNICAL","code":"UNKNOWN"}',
            '{"kind":"TECHNICAL","code":"TRANSIENT_PRE_EXECUTION_FAILURE","detail":"secret"}',
        ):
            with pytest.raises(DBAPIError):
                db.execute(text(
                    "UPDATE background_jobs SET status='FAILED_TECHNICAL', "
                    "last_failure=CAST(:payload AS jsonb), lease_owner=NULL, "
                    "lease_expires_at=NULL WHERE id=:id"
                ), {"payload": payload, "id": claim.job_id})
            db.rollback()
        with pytest.raises(DBAPIError):
            db.execute(text(
                "UPDATE background_job_runs SET finished_at=clock_timestamp(), "
                "outcome='LEASE_EXPIRED', failure=CAST(:failure AS jsonb) WHERE id=:id"
            ), {"failure": '{"kind":"TECHNICAL","code":"TRANSIENT_PRE_EXECUTION_FAILURE"}',
                "id": claim.run_id})
        db.rollback()


def test_grants_rls_canonical_checks_and_guarded_downgrade(database, tenant):
    migration_engine = database[0]
    with migration_engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT c.relname, pg_get_userbyid(c.relowner), c.relrowsecurity, "
            "c.relforcerowsecurity FROM pg_class c WHERE c.relname IN "
            "('background_jobs', 'background_job_runs')"
        )).all()
        assert len(rows) == 2
        assert all(owner == "ap_employee_migration" and enabled and forced
                   for _, owner, enabled, forced in rows)
        for table, expected in (
            ("background_jobs", {"status", "attempt_count", "lease_owner",
                                 "lease_expires_at", "updated_at", "last_failure", "run_after"}),
            ("background_job_runs", {"finished_at", "outcome", "failure"}),
        ):
            assert connection.scalar(text(
                "SELECT has_table_privilege('ap_employee_user', :table, 'UPDATE')"
            ), {"table": table}) is False
            assert connection.scalar(text(
                "SELECT has_table_privilege('ap_employee_user', :table, 'DELETE')"
            ), {"table": table}) is False
            assert {column["name"] for column in inspect(connection).get_columns(table)
                    if connection.scalar(text(
                        "SELECT has_column_privilege('ap_employee_user', :table, "
                        ":column, 'UPDATE')"
                    ), {"table": table, "column": column["name"]})} == expected
        assert connection.scalar(text(
            "SELECT indexdef FROM pg_indexes WHERE indexname='ix_background_jobs_expired_lease'"
        )) is not None
    claim = _claimed(database, tenant)
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        with pytest.raises(DBAPIError):
            db.execute(text(
                "UPDATE background_job_runs SET outcome='LEASE_EXPIRED', "
                "finished_at=clock_timestamp(), failure=CAST(:failure AS jsonb) "
                "WHERE id=:id"
            ), {"id": claim.run_id, "failure": '{"kind":"TECHNICAL","code":"EXECUTION_ERROR"}'})
        db.rollback()
        with pytest.raises(DBAPIError):
            db.execute(text(
                "UPDATE background_job_runs SET attempt_number=2 WHERE id=:id"
            ), {"id": claim.run_id})
        db.rollback()
    _expire(database, claim)
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        recover_next_expired_job(db, organization_id=claim.organization_id)
        db.commit()
    with pytest.raises(RuntimeError, match="Refusing to downgrade 0022"):
        command.downgrade(Config("alembic.ini"), PREVIOUS)
    with migration_engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
