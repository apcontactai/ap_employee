"""Live disposable PostgreSQL proofs for fenced attempt finalization."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
import os
from threading import Event
from time import sleep
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import establish_validated_tenant_context
from app.domain.enums import (
    BackgroundJobRunOutcome, BackgroundJobStatus, EmployeeStatus, EmployeeType,
    WorkItemStatus, WorkItemType,
)
from app.domain.models import APWorkItem, BackgroundJob, BackgroundJobRun, Employee, Organization
from app.services.background_job_claims import ClaimedJob, claim_next_job
from app.services.background_job_finalization import (
    StaleJobClaimError, TechnicalFailure, TechnicalFailureCode,
    complete_claimed_job, fail_claimed_job,
)
from app.services.background_jobs import JobType, enqueue_job


HEAD = "0021_background_job_finalization"


@pytest.fixture(scope="module")
def pg_finalization_database():
    migration_url = os.environ.get("TEST_DATABASE_URL")
    runtime_url = os.environ.get("TEST_RUNTIME_DATABASE_URL")
    assert migration_url and runtime_url
    migration = make_url(migration_url)
    runtime = make_url(runtime_url)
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
        command.upgrade(config, "0020_background_job_claim_attempts")
        with migration_engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
                "0020_background_job_claim_attempts"
            )
        legacy_org, legacy_job, legacy_run = _seed_valid_0020_history(migration_engine)
        command.upgrade(config, HEAD)
        with migration_engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
            connection.execute(text(
                "SELECT set_config('app.current_organization_id', :id, true)"
            ), {"id": str(legacy_org)})
            assert connection.scalar(text(
                "SELECT status FROM background_jobs WHERE id=:id"
            ), {"id": legacy_job}) == "COMPLETED"
            assert connection.scalar(text(
                "SELECT last_failure FROM background_jobs WHERE id=:id"
            ), {"id": legacy_job}) == {"legacy": "reason"}
            assert connection.scalar(text(
                "SELECT outcome FROM background_job_runs WHERE id=:id"
            ), {"id": legacy_run}) == "COMPLETED"
            assert connection.scalar(text(
                "SELECT failure FROM background_job_runs WHERE id=:id"
            ), {"id": legacy_run}) == {"legacy": True}
            assert connection.scalar(text(
                "SELECT pg_typeof(last_failure)::text FROM background_jobs WHERE id=:id"
            ), {"id": legacy_job}) == "jsonb"
            assert connection.scalar(text(
                "SELECT pg_typeof(failure)::text FROM background_job_runs WHERE id=:id"
            ), {"id": legacy_run}) == "jsonb"
        with migration_engine.begin() as connection:
            connection.execute(text(
                "GRANT SELECT, UPDATE ON TABLE ap_work_items TO ap_employee_user"
            ))
        runtime_engine = create_engine(
            runtime_url, poolclass=QueuePool, pool_size=4, max_overflow=0,
            pool_pre_ping=True,
        )
        yield migration_engine, runtime_engine, (legacy_org, legacy_job, legacy_run)
    finally:
        if runtime_engine is not None:
            runtime_engine.dispose()
        with migration_engine.begin() as connection:
            for organization_id in connection.scalars(text("SELECT id FROM organizations")):
                connection.execute(text(
                    "SELECT set_config('app.current_organization_id', :id, true)"
                ), {"id": str(organization_id)})
                for table in ("background_job_runs", "background_jobs",
                              "ap_work_items", "employees"):
                    connection.execute(text(f"DELETE FROM {table}"))
            connection.execute(text(
                "SELECT set_config('app.current_organization_id', '', true)"
            ))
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


def _seed_valid_0020_history(engine):
    organization_id, job_id, run_id = uuid4(), uuid4(), uuid4()
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO organizations (id, name) VALUES (:id, :name)"
        ), {"id": organization_id, "name": f"M3 legacy {organization_id}"})
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(organization_id)})
        connection.execute(text(
            "INSERT INTO background_jobs (id, organization_id, job_type, "
            "payload_version, payload, correlation_id, idempotency_key, status, "
            "attempt_count, max_attempts, run_after, timeout_seconds, last_failure) "
            "VALUES (:id, :org, 'AP_WORK_ITEM_STEP', 1, '{}', :correlation, "
            ":key, 'COMPLETED', 1, 3, clock_timestamp(), 300, :last_failure)"
        ), {"id": job_id, "org": organization_id, "correlation": uuid4(),
            "key": f"legacy:{job_id}", "last_failure": '{"legacy":"reason"}'})
        connection.execute(text(
            "INSERT INTO background_job_runs (id, organization_id, job_id, "
            "attempt_number, lease_owner, started_at, finished_at, outcome, failure) "
            "VALUES (:id, :org, :job, 1, 'legacy-worker', clock_timestamp(), "
            "clock_timestamp(), 'COMPLETED', :failure)"
        ), {"id": run_id, "org": organization_id, "job": job_id,
            "failure": '{"legacy":true}'})
    return organization_id, job_id, run_id


@pytest.fixture
def tenant(pg_finalization_database):
    engine = pg_finalization_database[0]
    with Session(engine, expire_on_commit=False) as db:
        organization = Organization(name=f"M3 finalize {uuid4()}")
        db.add(organization)
        db.flush()
        establish_validated_tenant_context(db, organization.id)
        employee = Employee(
            organization_id=organization.id, name="Finalization test employee",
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
    factory = _factory(database)
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        job = enqueue_job(
            db, organization_id=organization_id, job_type=JobType.AP_WORK_ITEM_STEP,
            payload={"work_item_id": str(work_item_id)}, correlation_id=uuid4(),
            idempotency_key=f"finalize:{uuid4()}",
        )
        job_id = job.id
        db.commit()
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        claim = claim_next_job(db, organization_id=organization_id, lease_owner="worker-1")
        assert claim is not None and claim.job_id == job_id
        db.commit()
        return claim


def _state(database, claim):
    with _factory(database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        return db.get(BackgroundJob, claim.job_id), db.get(BackgroundJobRun, claim.run_id)


def test_success_and_repeated_conflicts(pg_finalization_database, tenant, monkeypatch):
    claim = _claimed(pg_finalization_database, tenant)
    with _factory(pg_finalization_database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        monkeypatch.setattr(db, "commit", lambda: pytest.fail("service committed"))
        complete_claimed_job(db, claim=claim)
        assert db.in_transaction()
        db.flush()
        db.rollback()
    job, run = _state(pg_finalization_database, claim)
    assert job.status == BackgroundJobStatus.RUNNING and run.finished_at is None

    with _factory(pg_finalization_database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        complete_claimed_job(db, claim=claim)
        db.commit()
    job, run = _state(pg_finalization_database, claim)
    assert job.status == BackgroundJobStatus.COMPLETED
    assert job.attempt_count == claim.attempt_number == 1
    assert job.lease_owner is job.lease_expires_at is None
    assert run.outcome == BackgroundJobRunOutcome.COMPLETED
    assert run.finished_at == job.updated_at
    assert run.failure is None and job.last_failure is None
    with _factory(pg_finalization_database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        with pytest.raises(StaleJobClaimError):
            complete_claimed_job(db, claim=claim)
        with pytest.raises(StaleJobClaimError):
            fail_claimed_job(db, claim=claim, failure=TechnicalFailure(TechnicalFailureCode.TIMEOUT))


def test_technical_failure_and_repeated_conflicts(pg_finalization_database, tenant, monkeypatch):
    claim = _claimed(pg_finalization_database, tenant)
    failure = TechnicalFailure(TechnicalFailureCode.EXECUTION_ERROR)
    with pytest.raises(ValueError, match="controlled"):
        TechnicalFailure("raw exception text")
    with _factory(pg_finalization_database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        monkeypatch.setattr(db, "commit", lambda: pytest.fail("service committed"))
        fail_claimed_job(db, claim=claim, failure=failure)
        db.rollback()
    job, run = _state(pg_finalization_database, claim)
    assert job.status == BackgroundJobStatus.RUNNING and run.finished_at is None

    with _factory(pg_finalization_database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        fail_claimed_job(db, claim=claim, failure=failure)
        db.commit()
    job, run = _state(pg_finalization_database, claim)
    assert job.status == BackgroundJobStatus.FAILED_TECHNICAL
    assert job.last_failure == run.failure == {"kind": "TECHNICAL", "code": "EXECUTION_ERROR"}
    assert job.attempt_count == claim.attempt_number
    assert job.lease_owner is job.lease_expires_at is None
    assert run.outcome == BackgroundJobRunOutcome.FAILED_TECHNICAL
    assert run.finished_at == job.updated_at
    with _factory(pg_finalization_database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        assert claim_next_job(
            db, organization_id=claim.organization_id, lease_owner="worker-2",
        ) is None
    with _factory(pg_finalization_database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        with pytest.raises(StaleJobClaimError):
            fail_claimed_job(db, claim=claim, failure=failure)
        with pytest.raises(StaleJobClaimError):
            complete_claimed_job(db, claim=claim)


@pytest.mark.parametrize("change", [
    {"run_id": uuid4()}, {"attempt_number": 2}, {"lease_owner": "worker-2"},
])
def test_wrong_claim_identity_rejected(pg_finalization_database, tenant, change):
    claim = _claimed(pg_finalization_database, tenant)
    with _factory(pg_finalization_database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        with pytest.raises(StaleJobClaimError):
            complete_claimed_job(db, claim=replace(claim, **change))
        db.rollback()
    job, run = _state(pg_finalization_database, claim)
    assert job.status == BackgroundJobStatus.RUNNING and run.finished_at is None


def test_persisted_expiry_and_later_attempt_fence(pg_finalization_database, tenant):
    claim = _claimed(pg_finalization_database, tenant)
    engine = pg_finalization_database[0]
    with engine.begin() as connection:
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(claim.organization_id)})
        connection.execute(text(
            "UPDATE background_jobs SET lease_expires_at=clock_timestamp() "
            "WHERE id=:id"
        ), {"id": claim.job_id})
    with _factory(pg_finalization_database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        with pytest.raises(StaleJobClaimError):
            complete_claimed_job(db, claim=replace(
                claim, lease_expires_at=claim.lease_expires_at + timedelta(days=1),
            ))
        db.rollback()
    # Simulate a future legitimate reclaim with migration authority; Slice 3
    # itself supplies no recovery/reclaim operation.
    with engine.begin() as connection:
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(claim.organization_id)})
        connection.execute(text(
            "UPDATE background_jobs SET attempt_count=2, lease_owner='worker-2', "
            "lease_expires_at="
            "clock_timestamp() + interval '5 minutes' WHERE id=:id"
        ), {"id": claim.job_id})
        connection.execute(text(
            "INSERT INTO background_job_runs (id, organization_id, job_id, "
            "attempt_number, lease_owner, started_at) VALUES "
            "(:id, :org, :job, 2, 'worker-2', clock_timestamp())"
        ), {"id": uuid4(), "org": claim.organization_id, "job": claim.job_id})
    with _factory(pg_finalization_database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        with pytest.raises(StaleJobClaimError):
            fail_claimed_job(
                db, claim=claim, failure=TechnicalFailure(TechnicalFailureCode.TIMEOUT),
            )


def test_tenant_binding_and_rls_fail_closed(pg_finalization_database, tenant):
    claim = _claimed(pg_finalization_database, tenant)
    factory = _factory(pg_finalization_database)
    with factory() as db:
        with pytest.raises(ValueError, match="Validated tenant"):
            complete_claimed_job(db, claim=claim)
        assert db.get(BackgroundJob, claim.job_id) is None
    with factory() as db:
        other_tenant = uuid4()
        establish_validated_tenant_context(db, other_tenant)
        with pytest.raises(ValueError, match="Validated tenant"):
            complete_claimed_job(db, claim=claim)
        assert db.get(BackgroundJob, claim.job_id) is None
        with pytest.raises(StaleJobClaimError):
            complete_claimed_job(db, claim=replace(claim, organization_id=other_tenant))


@pytest.mark.parametrize("second_fails", [False, True])
def test_competing_finalizers_have_one_authoritative_outcome(
    pg_finalization_database, tenant, second_fails,
):
    claim = _claimed(pg_finalization_database, tenant)
    factory = _factory(pg_finalization_database)
    first_flushed = Event()
    release_first = Event()
    second_started = Event()

    def first():
        with factory() as db:
            establish_validated_tenant_context(db, claim.organization_id)
            complete_claimed_job(db, claim=claim)
            first_flushed.set()
            assert release_first.wait(timeout=10)
            db.commit()

    def second():
        with factory() as db:
            establish_validated_tenant_context(db, claim.organization_id)
            db.scalar(select(func.now()))
            second_started.set()
            if second_fails:
                fail_claimed_job(
                    db, claim=claim,
                    failure=TechnicalFailure(TechnicalFailureCode.EXECUTION_ERROR),
                )
            else:
                complete_claimed_job(db, claim=claim)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_future = pool.submit(first)
        try:
            assert first_flushed.wait(timeout=10)
            second_future = pool.submit(second)
            assert second_started.wait(timeout=10)
            sleep(0.05)
            assert not second_future.done()  # It is waiting on the job row lock.
        finally:
            release_first.set()
        first_future.result(timeout=10)
        with pytest.raises(StaleJobClaimError):
            second_future.result(timeout=10)
    job, run = _state(pg_finalization_database, claim)
    assert job.status == BackgroundJobStatus.COMPLETED
    assert run.outcome == BackgroundJobRunOutcome.COMPLETED
    assert run.failure is None


def test_grants_rls_and_closed_history_integrity(pg_finalization_database, tenant):
    migration_engine = pg_finalization_database[0]
    for table, name in (
        ("background_jobs", "ck_background_jobs_technical_failure"),
        ("background_job_runs", "ck_background_job_runs_technical_failure"),
    ):
        declared = {check.name: str(check.sqltext)
                    for check in Base.metadata.tables[table].constraints
                    if check.name == name}
        assert name in declared
        assert "::jsonb" in declared[name]
        assert "EXECUTION_ERROR" in declared[name] and "TIMEOUT" in declared[name]
    with migration_engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT c.relname, pg_get_userbyid(c.relowner), c.relrowsecurity, "
            "c.relforcerowsecurity FROM pg_class c "
            "WHERE c.relname IN ('background_jobs', 'background_job_runs')"
        )).all()
        assert len(rows) == 2
        assert all(owner == "ap_employee_migration" and enabled and forced
                   for _, owner, enabled, forced in rows)
        for table, allowed in (
            ("background_jobs", {"status", "attempt_count", "lease_owner",
                                 "lease_expires_at", "updated_at", "last_failure"}),
            ("background_job_runs", {"finished_at", "outcome", "failure"}),
        ):
            assert {privilege: connection.scalar(text(
                "SELECT has_table_privilege('ap_employee_user', :table, :privilege)"
            ), {"table": table, "privilege": privilege})
                for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE")} == {
                    "SELECT": True, "INSERT": True, "UPDATE": False, "DELETE": False,
                }
            assert {column["name"] for column in inspect(connection).get_columns(table)
                    if connection.scalar(text(
                        "SELECT has_column_privilege('ap_employee_user', :table, "
                        ":column, 'UPDATE')"
                    ), {"table": table, "column": column["name"]})} == allowed
        policies = connection.execute(text(
            "SELECT polname, polcmd, polpermissive FROM pg_policy "
            "WHERE polrelid='background_job_runs'::regclass"
        )).all()
        assert ("runtime_open_job_run_insert", "a", False) in policies
        assert ("runtime_close_job_run_once", "w", False) in policies
        assert ("tenant_isolation_background_job_runs", "*", True) in policies
        checks = set(connection.scalars(text(
            "SELECT conname FROM pg_constraint WHERE conrelid IN "
            "('background_jobs'::regclass, 'background_job_runs'::regclass)"
        )))
        assert {"ck_background_jobs_technical_failure",
                "ck_background_job_runs_technical_failure"} <= checks

    claim = _claimed(pg_finalization_database, tenant)
    factory = _factory(pg_finalization_database)
    with factory() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        with pytest.raises(DBAPIError):
            db.execute(text(
                "UPDATE background_job_runs SET attempt_number=2 WHERE id=:id"
            ), {"id": claim.run_id})
        db.rollback()
        with pytest.raises(DBAPIError):
            db.execute(text(
                "INSERT INTO background_job_runs (id, organization_id, job_id, "
                "attempt_number, lease_owner, started_at, finished_at, outcome) "
                "VALUES (:id, :org, :job, 2, 'fabricated', clock_timestamp(), "
                "clock_timestamp(), 'COMPLETED')"
            ), {"id": uuid4(), "org": claim.organization_id, "job": claim.job_id})
        db.rollback()
        complete_claimed_job(db, claim=claim)
        db.commit()
    with factory() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        assert db.execute(text(
            "UPDATE background_job_runs SET finished_at=clock_timestamp() "
            "WHERE id=:id"
        ), {"id": claim.run_id}).rowcount == 0
        with pytest.raises(DBAPIError):
            db.execute(text("DELETE FROM background_job_runs WHERE id=:id"),
                       {"id": claim.run_id})
        db.rollback()


def test_runtime_sql_duplicate_keys_are_canonical_and_extra_keys_fail(
    pg_finalization_database, tenant,
):
    factory = _factory(pg_finalization_database)
    claim = _claimed(pg_finalization_database, tenant)
    duplicate = '{"code":"secret text","code":"TIMEOUT","kind":"TECHNICAL"}'
    with factory() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        db.execute(text(
            "UPDATE background_jobs SET status='FAILED_TECHNICAL', "
            "last_failure=CAST(:failure AS jsonb), lease_owner=NULL, "
            "lease_expires_at=NULL WHERE id=:id"
        ), {"failure": duplicate, "id": claim.job_id})
        db.execute(text(
            "UPDATE background_job_runs SET finished_at=clock_timestamp(), "
            "outcome='FAILED_TECHNICAL', failure=CAST(:failure AS jsonb) "
            "WHERE id=:id"
        ), {"failure": duplicate, "id": claim.run_id})
        db.commit()
    with factory() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        job = db.get(BackgroundJob, claim.job_id)
        run = db.get(BackgroundJobRun, claim.run_id)
        assert job.last_failure == run.failure == {
            "kind": "TECHNICAL", "code": "TIMEOUT",
        }
        stored = db.scalar(text(
            "SELECT last_failure::text FROM background_jobs WHERE id=:id"
        ), {"id": claim.job_id})
        assert "secret text" not in stored
        assert stored.count('"code"') == 1
        stored_run = db.scalar(text(
            "SELECT failure::text FROM background_job_runs WHERE id=:id"
        ), {"id": claim.run_id})
        assert "secret text" not in stored_run
        assert stored_run.count('"code"') == 1

    other_claim = _claimed(pg_finalization_database, tenant)
    extra = '{"kind":"TECHNICAL","code":"TIMEOUT","secret":"value"}'
    with factory() as db:
        establish_validated_tenant_context(db, other_claim.organization_id)
        with pytest.raises(DBAPIError):
            db.execute(text(
                "UPDATE background_jobs SET status='FAILED_TECHNICAL', "
                "last_failure=CAST(:failure AS jsonb), lease_owner=NULL, "
                "lease_expires_at=NULL WHERE id=:id"
            ), {"failure": extra, "id": other_claim.job_id})
        db.rollback()
        with pytest.raises(DBAPIError):
            db.execute(text(
                "UPDATE background_job_runs SET finished_at=clock_timestamp(), "
                "outcome='FAILED_TECHNICAL', failure=CAST(:failure AS jsonb) "
                "WHERE id=:id"
            ), {"failure": extra, "id": other_claim.run_id})
        db.rollback()
    job, run = _state(pg_finalization_database, other_claim)
    assert job.status == BackgroundJobStatus.RUNNING
    assert run.finished_at is run.outcome is run.failure is None


def test_downgrade_refuses_failed_technical_history(pg_finalization_database, tenant):
    claim = _claimed(pg_finalization_database, tenant)
    with _factory(pg_finalization_database)() as db:
        establish_validated_tenant_context(db, claim.organization_id)
        fail_claimed_job(
            db, claim=claim, failure=TechnicalFailure(TechnicalFailureCode.TIMEOUT),
        )
        db.commit()
    with pytest.raises(RuntimeError, match="FAILED_TECHNICAL"):
        command.downgrade(Config("alembic.ini"), "0020_background_job_claim_attempts")
    with pg_finalization_database[0].connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
