"""Live PostgreSQL claim, lease, fencing, migration, and RLS proofs.

The imported fixture requires an empty disposable database and explicit
migration/runtime URLs; this module additionally requires ap_employee_test.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
from threading import Event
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
from app.db.session import establish_validated_tenant_context
from app.domain.enums import (
    BackgroundJobStatus, EmployeeStatus, EmployeeType, WorkItemStatus, WorkItemType,
)
from app.domain.models import APWorkItem, BackgroundJob, BackgroundJobRun, Employee, Organization
from app.services.background_job_claims import claim_next_job
from app.services.background_jobs import JobType, enqueue_job


HEAD = "0020_background_job_claim_attempts"


@pytest.fixture(scope="module")
def pg_claim_database():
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
        assert inspect(connection).get_table_names(schema="public") == [], (
            "Refusing to use a non-empty disposable PostgreSQL database."
        )
    previous_url = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = migration_url
    get_settings.cache_clear()
    config = Config("alembic.ini")
    runtime_engine = None
    try:
        command.upgrade(config, "0019_background_job_foundation")
        command.upgrade(config, HEAD)
        with migration_engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
        # Match the existing disposable Slice 1 fixture's narrow work-item grant.
        with migration_engine.begin() as connection:
            connection.execute(text(
                "GRANT SELECT, UPDATE ON TABLE ap_work_items TO ap_employee_user"
            ))
        runtime_engine = create_engine(
            runtime_url, poolclass=QueuePool, pool_size=3, max_overflow=0,
            pool_pre_ping=True,
        )
        yield migration_engine, runtime_engine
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


@pytest.fixture
def tenant(pg_claim_database):
    migration_engine, _ = pg_claim_database
    return _create_tenant(migration_engine)


def _create_tenant(migration_engine):
    with Session(migration_engine, expire_on_commit=False) as db:
        organization = Organization(name=f"M3 claim disposable {uuid4()}")
        db.add(organization)
        db.flush()
        establish_validated_tenant_context(db, organization.id)
        employee = Employee(
            organization_id=organization.id, name="Claim test employee",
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


def _factory(pg_claim_database):
    return sessionmaker(bind=pg_claim_database[1], expire_on_commit=False)


def _enqueue(db: Session, organization_id: UUID, work_item_id: UUID, **kwargs):
    return enqueue_job(
        db, organization_id=organization_id, job_type=JobType.AP_WORK_ITEM_STEP,
        payload={"work_item_id": str(work_item_id)}, correlation_id=uuid4(),
        idempotency_key=f"claim:{uuid4()}", **kwargs,
    )


def _claim(db: Session, organization_id: UUID, **kwargs):
    return claim_next_job(
        db, organization_id=organization_id, lease_owner="worker-1", **kwargs,
    )


def test_due_claim_opens_one_run_with_bounded_database_time(pg_claim_database, tenant):
    organization_id, work_item_id = tenant
    factory = _factory(pg_claim_database)
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        job_id = _enqueue(db, organization_id, work_item_id).id
        db.commit()

    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        # The transaction starts before the claim. Its now() must not be used
        # to shorten the lease granted when the row is actually locked.
        transaction_start = db.scalar(select(func.now()))
        db.execute(text("SELECT pg_sleep(0.05)"))
        claim = _claim(db, organization_id)
        assert claim is not None
        assert claim.organization_id == organization_id
        assert claim.job_id == job_id
        assert claim.attempt_number == 1
        assert claim.lease_owner == "worker-1"
        assert claim.lease_expires_at > transaction_start + timedelta(seconds=330)
        assert db.in_transaction()
        db.commit()

    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        job = db.get(BackgroundJob, job_id)
        runs = db.scalars(select(BackgroundJobRun).where(
            BackgroundJobRun.job_id == job_id
        )).all()
        assert job.status == BackgroundJobStatus.RUNNING
        assert job.attempt_count == 1
        assert job.lease_owner == "worker-1"
        assert job.lease_expires_at == claim.lease_expires_at
        assert len(runs) == 1
        assert runs[0].id == claim.run_id
        assert runs[0].attempt_number == job.attempt_count
        assert runs[0].finished_at is runs[0].outcome is runs[0].failure is None
        assert job.lease_expires_at - runs[0].started_at == timedelta(seconds=330)
        assert _claim(db, organization_id) is None
        with pytest.raises(ValueError, match="Invalid lease duration"):
            _claim(db, organization_id, lease_seconds=329)


def test_competing_claims_of_one_job_have_one_winner(pg_claim_database, tenant):
    organization_id, work_item_id = tenant
    factory = _factory(pg_claim_database)
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        job_id = _enqueue(db, organization_id, work_item_id).id
        db.commit()

    locked = Event()
    release = Event()

    def first_worker():
        with factory() as db:
            establish_validated_tenant_context(db, organization_id)
            claim = _claim(db, organization_id)
            assert claim is not None
            locked.set()
            assert release.wait(timeout=10)
            db.commit()
            return claim

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(first_worker)
        try:
            assert locked.wait(timeout=10)
            second = pool.submit(_contender, factory, organization_id)
            assert second.result(timeout=10) is None
        finally:
            release.set()
        winner = first.result(timeout=10)

    assert winner.job_id == job_id
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        assert db.get(BackgroundJob, job_id).attempt_count == 1
        assert db.scalar(select(func.count()).select_from(BackgroundJobRun).where(
            BackgroundJobRun.job_id == job_id
        )) == 1


def _contender(factory, organization_id):
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        claim = _claim(db, organization_id)
        db.commit()
        return claim


def test_skip_locked_claims_another_due_job(pg_claim_database, tenant):
    organization_id, work_item_id = tenant
    factory = _factory(pg_claim_database)
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        first_id = _enqueue(
            db, organization_id, work_item_id,
            run_after=datetime(2020, 1, 1, tzinfo=timezone.utc),
        ).id
        second_id = _enqueue(
            db, organization_id, work_item_id,
            run_after=datetime(2020, 1, 2, tzinfo=timezone.utc),
        ).id
        db.commit()

    with factory() as first, factory() as second:
        establish_validated_tenant_context(first, organization_id)
        establish_validated_tenant_context(second, organization_id)
        first_claim = _claim(first, organization_id)
        assert first_claim.job_id == first_id
        second_claim = _claim(second, organization_id)
        assert second_claim.job_id == second_id
        assert second_claim.run_id != first_claim.run_id
        second.commit()
        first.commit()


def test_due_state_attempt_and_registration_filters(pg_claim_database, tenant):
    organization_id, work_item_id = tenant
    migration_engine, _ = pg_claim_database
    factory = _factory(pg_claim_database)
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        not_due = _enqueue(
            db, organization_id, work_item_id,
            run_after=datetime(2100, 1, 1, tzinfo=timezone.utc),
        ).id
        state_ids = [_enqueue(db, organization_id, work_item_id).id for _ in range(6)]
        wrong_version = _enqueue(db, organization_id, work_item_id).id
        wrong_type = _enqueue(db, organization_id, work_item_id).id
        db.commit()

    states = (
        ("COMPLETED", 1, None, None),
        ("DEAD_LETTER", 1, None, None),
        ("CANCELLED", 0, None, None),
        ("RETRY", 1, None, None),  # set not due below; due RETRY is covered by Slice 4
        ("RETRY", 3, None, None),  # exhausted; PENDING with count > 0 is forbidden by 0019
        ("RUNNING", 1, "expired-worker", datetime(2020, 1, 1, tzinfo=timezone.utc)),
    )
    with migration_engine.begin() as connection:
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(organization_id)})
        for job_id, (status, count, owner, expiry) in zip(state_ids, states):
            connection.execute(text(
                "UPDATE background_jobs SET status=:status, attempt_count=:count, "
                "lease_owner=:owner, lease_expires_at=:expiry WHERE id=:id"
            ), {"status": status, "count": count, "owner": owner,
                "expiry": expiry, "id": job_id})
        connection.execute(text(
            "UPDATE background_jobs SET run_after='2100-01-01' WHERE id=:id"
        ), {"id": state_ids[3]})
        connection.execute(text(
            "UPDATE background_jobs SET payload_version=2 WHERE id=:id"
        ), {"id": wrong_version})
        connection.execute(text(
            "UPDATE background_jobs SET job_type='UNREGISTERED' WHERE id=:id"
        ), {"id": wrong_type})
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        assert _claim(db, organization_id) is None
        assert db.get(BackgroundJob, not_due).status == BackgroundJobStatus.PENDING
        assert all(db.get(BackgroundJob, job_id).attempt_count == count
                   for job_id, (_, count, _, _) in zip(state_ids, states))


def test_tenant_context_and_lease_inputs_fail_closed(pg_claim_database, tenant):
    organization_id, work_item_id = tenant
    factory = _factory(pg_claim_database)
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        _enqueue(db, organization_id, work_item_id)
        db.commit()

    with factory() as db:
        with pytest.raises(ValueError, match="Validated tenant"):
            _claim(db, organization_id)
        assert db.scalars(select(BackgroundJob)).all() == []
    with factory() as db:
        establish_validated_tenant_context(db, uuid4())
        with pytest.raises(ValueError, match="Validated tenant"):
            _claim(db, organization_id)
        assert db.scalars(select(BackgroundJob)).all() == []
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        for owner in ("", " worker", "x" * 129):
            with pytest.raises(ValueError, match="lease owner"):
                claim_next_job(db, organization_id=organization_id, lease_owner=owner)
        for seconds in (1, 329, 3601, True):
            with pytest.raises(ValueError, match="lease duration|Lease duration"):
                _claim(db, organization_id, lease_seconds=seconds)
        assert _claim(db, organization_id, lease_seconds=3600) is not None
        db.rollback()


def test_tenant_cannot_see_or_claim_another_tenants_job(pg_claim_database, tenant):
    migration_engine, _ = pg_claim_database
    organization_a, _ = tenant
    organization_b, work_item_b = _create_tenant(migration_engine)
    factory = _factory(pg_claim_database)
    with factory() as db:
        establish_validated_tenant_context(db, organization_b)
        job_b = _enqueue(db, organization_b, work_item_b).id
        db.commit()
    with factory() as db:
        establish_validated_tenant_context(db, organization_a)
        assert db.get(BackgroundJob, job_b) is None
        assert _claim(db, organization_a) is None
        assert db.execute(text(
            "UPDATE background_jobs SET updated_at=clock_timestamp() WHERE id=:id"
        ), {"id": job_b}).rowcount == 0
        db.rollback()
    with factory() as db:
        assert db.execute(text(
            "UPDATE background_jobs SET updated_at=clock_timestamp() WHERE id=:id"
        ), {"id": job_b}).rowcount == 0
        db.rollback()
    with factory() as db:
        establish_validated_tenant_context(db, organization_b)
        assert _claim(db, organization_b).job_id == job_b
        db.commit()


def test_caller_rollback_removes_transition_and_open_run(
    pg_claim_database, tenant, monkeypatch,
):
    organization_id, work_item_id = tenant
    factory = _factory(pg_claim_database)
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        job_id = _enqueue(db, organization_id, work_item_id).id
        db.commit()
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)

        def forbidden_commit():
            raise AssertionError("claim_next_job committed internally")

        monkeypatch.setattr(db, "commit", forbidden_commit)
        assert _claim(db, organization_id) is not None
        db.rollback()
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        job = db.get(BackgroundJob, job_id)
        assert job.status == BackgroundJobStatus.PENDING
        assert job.attempt_count == 0
        assert job.lease_owner is None and job.lease_expires_at is None
        assert db.scalar(select(func.count()).select_from(BackgroundJobRun).where(
            BackgroundJobRun.job_id == job_id
        )) == 0


def test_migration_owner_force_rls_exact_grants_and_open_run_check(pg_claim_database, tenant):
    migration_engine, runtime_engine = pg_claim_database
    organization_id, work_item_id = tenant
    with migration_engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT c.relname, pg_get_userbyid(c.relowner), c.relrowsecurity, "
            "c.relforcerowsecurity FROM pg_class c "
            "WHERE c.relname IN ('background_jobs', 'background_job_runs')"
        )).all()
        assert len(rows) == 2
        assert all(owner == "ap_employee_migration" and enabled and forced
                   for _, owner, enabled, forced in rows)
        for table in ("background_jobs", "background_job_runs"):
            assert connection.scalar(text(
                "SELECT count(*) FROM pg_policy WHERE polrelid=to_regclass(:table) "
                "AND polname=:policy"
            ), {"table": table, "policy": f"tenant_isolation_{table}"}) == 1
            grants = {privilege: connection.scalar(text(
                "SELECT has_table_privilege('ap_employee_user', :table, :privilege)"
            ), {"table": table, "privilege": privilege})
                for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE")}
            assert grants == {"SELECT": True, "INSERT": True,
                              "UPDATE": False, "DELETE": False}
        allowed = {"status", "attempt_count", "lease_owner", "lease_expires_at", "updated_at"}
        columns = inspect(connection).get_columns("background_jobs")
        assert {column["name"] for column in columns if connection.scalar(text(
            "SELECT has_column_privilege('ap_employee_user', 'background_jobs', "
            ":column, 'UPDATE')"
        ), {"column": column["name"]})} == allowed
        assert not any(connection.scalar(text(
            "SELECT has_column_privilege('ap_employee_user', 'background_job_runs', "
            ":column, 'UPDATE')"
        ), {"column": column["name"]}) for column in inspect(connection).get_columns(
            "background_job_runs"
        ))

    factory = sessionmaker(bind=runtime_engine, expire_on_commit=False)
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        job_id = _enqueue(db, organization_id, work_item_id).id
        db.commit()
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        with pytest.raises(DBAPIError):
            db.execute(text(
                "UPDATE background_jobs SET id=:replacement WHERE id=:id"
            ), {"replacement": uuid4(), "id": job_id})
        db.rollback()
        with pytest.raises(DBAPIError):
            db.execute(text("DELETE FROM background_jobs WHERE id=:id"), {"id": job_id})
        db.rollback()
        with pytest.raises(DBAPIError):
            db.execute(text(
                "INSERT INTO background_job_runs "
                "(id, organization_id, job_id, attempt_number, lease_owner, started_at, "
                "finished_at, outcome, failure) VALUES "
                "(:id, :org, :job, 1, 'bad-run', clock_timestamp(), NULL, "
                "'COMPLETED', NULL)"
            ), {"id": uuid4(), "org": organization_id, "job": job_id})
        db.rollback()


def test_downgrade_refuses_open_run_then_preserves_closed_row(pg_claim_database, tenant):
    migration_engine, runtime_engine = pg_claim_database
    organization_id, work_item_id = tenant
    factory = sessionmaker(bind=runtime_engine, expire_on_commit=False)
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        job_id = _enqueue(db, organization_id, work_item_id).id
        db.commit()
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        claim = _claim(db, organization_id)
        db.commit()

    config = Config("alembic.ini")
    with pytest.raises(RuntimeError, match="open job runs"):
        command.downgrade(config, "0019_background_job_foundation")
    with migration_engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD

    # Migration authority is still subject to FORCE RLS. Remove open runs
    # created by earlier tests in this disposable module before downgrade.
    with migration_engine.begin() as connection:
        for tenant_id in connection.scalars(text("SELECT id FROM organizations")):
            connection.execute(text(
                "SELECT set_config('app.current_organization_id', :id, true)"
            ), {"id": str(tenant_id)})
            connection.execute(text(
                "DELETE FROM background_job_runs WHERE finished_at IS NULL"
            ))
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(organization_id)})
        connection.execute(text(
            "UPDATE background_jobs SET status='PENDING', attempt_count=0, "
            "lease_owner=NULL, lease_expires_at=NULL WHERE id=:id"
        ), {"id": job_id})
        connection.execute(text(
            "INSERT INTO background_job_runs "
            "(id, organization_id, job_id, attempt_number, lease_owner, "
            "started_at, finished_at, outcome) VALUES "
            "(:id, :org, :job, 1, 'closed-test', clock_timestamp(), "
            "clock_timestamp(), 'COMPLETED')"
        ), {"id": claim.run_id, "org": organization_id, "job": job_id})
    try:
        command.downgrade(config, "0019_background_job_foundation")
        with migration_engine.connect() as connection:
            connection.execute(text(
                "SELECT set_config('app.current_organization_id', :id, true)"
            ), {"id": str(organization_id)})
            assert connection.scalar(text(
                "SELECT outcome FROM background_job_runs WHERE id=:id"
            ), {"id": claim.run_id}) == "COMPLETED"
            columns = {column["name"]: column for column in inspect(connection).get_columns(
                "background_job_runs"
            )}
            assert not columns["finished_at"]["nullable"]
            assert not columns["outcome"]["nullable"]
    finally:
        command.upgrade(config, HEAD)
