"""Guarded live PostgreSQL proof for the M3 job foundation.

Both TEST_DATABASE_URL (migration role) and TEST_RUNTIME_DATABASE_URL
(restricted role) must name the same empty disposable database. No fallback to
DATABASE_URL is permitted.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import StringIO
import os
from threading import Barrier
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import establish_validated_tenant_context
from app.domain.enums import EmployeeStatus, EmployeeType, WorkItemStatus, WorkItemType
from app.domain.models import APWorkItem, BackgroundJob, BackgroundJobRun, Employee, Organization
from app.services.background_jobs import JobType, enqueue_job


HEAD = "0019_background_job_foundation"
PREVIOUS = "0018_m2_derived_result_provenance"
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
TEST_RUNTIME_DATABASE_URL = os.environ.get("TEST_RUNTIME_DATABASE_URL")


def test_job_schema_is_current_head_and_tenant_safe():
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == [HEAD]
    assert script.get_revision(HEAD).down_revision == PREVIOUS
    jobs = Base.metadata.tables["background_jobs"]
    runs = Base.metadata.tables["background_job_runs"]
    assert {"organization_id", "job_type", "payload_version", "payload",
            "correlation_id", "idempotency_key", "status", "attempt_count",
            "max_attempts", "run_after", "timeout_seconds", "lease_owner",
            "lease_expires_at", "last_failure"} <= set(jobs.c.keys())
    assert "uq_background_jobs_org_type_idempotency" in {
        constraint.name for constraint in jobs.constraints
    }
    relationship = next(
        constraint for constraint in runs.foreign_key_constraints
        if constraint.name == "fk_background_job_runs_job_organization"
    )
    assert [part.parent.name for part in relationship.elements] == ["job_id", "organization_id"]
    assert [part.column.name for part in relationship.elements] == ["id", "organization_id"]


def test_offline_migration_sql_contains_rls_and_minimum_grants(monkeypatch):
    monkeypatch.setenv(
        "MIGRATION_DATABASE_URL",
        "postgresql+psycopg://localhost/m3_offline_sql_only",
    )
    get_settings.cache_clear()
    try:
        output = StringIO()
        config = Config("alembic.ini", output_buffer=output)
        command.upgrade(config, f"{PREVIOUS}:{HEAD}", sql=True)
        sql = output.getvalue()
        assert "CREATE TABLE background_jobs" in sql
        assert "CREATE TABLE background_job_runs" in sql
        for table in ("background_jobs", "background_job_runs"):
            assert f'ALTER TABLE "{table}" OWNER TO ap_employee_migration' in sql
            assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
            assert f'CREATE POLICY "tenant_isolation_{table}"' in sql
            assert f"GRANT SELECT, INSERT ON TABLE {table} TO ap_employee_user" in sql
            assert f"GRANT UPDATE ON TABLE {table}" not in sql
    finally:
        get_settings.cache_clear()


def _safe_urls():
    assert TEST_DATABASE_URL is not None and TEST_RUNTIME_DATABASE_URL is not None
    migration = make_url(TEST_DATABASE_URL)
    runtime = make_url(TEST_RUNTIME_DATABASE_URL)
    forbidden = {None, "ap_employee", "postgres", "template0", "template1"}
    assert migration.get_backend_name() == runtime.get_backend_name() == "postgresql"
    assert migration.database not in forbidden and runtime.database == migration.database
    assert runtime.host == migration.host and runtime.port == migration.port
    assert migration.username == "ap_employee_migration"
    assert runtime.username == "ap_employee_user"
    return migration, runtime


@pytest.fixture(scope="module")
def pg_job_database():
    if not TEST_DATABASE_URL or not TEST_RUNTIME_DATABASE_URL:
        pytest.skip("Explicit disposable PostgreSQL migration/runtime URLs are unavailable.")
    _safe_urls()
    migration_engine = create_engine(TEST_DATABASE_URL, poolclass=QueuePool, pool_pre_ping=True)
    with migration_engine.connect() as connection:
        assert inspect(connection).get_table_names(schema="public") == [], (
            "Refusing to use a non-empty disposable PostgreSQL database."
        )
    previous_url = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = TEST_DATABASE_URL
    get_settings.cache_clear()
    config = Config("alembic.ini")
    runtime_engine = None
    try:
        command.upgrade(config, PREVIOUS)
        with migration_engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS
        command.upgrade(config, HEAD)
        with migration_engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
        # The existing M1.6 grant template is applied to the primary database,
        # not automatically to disposable databases. Mirror only the work-item
        # read/update permissions needed for this isolated creation test.
        with migration_engine.begin() as connection:
            connection.execute(text(
                "GRANT SELECT, UPDATE ON TABLE ap_work_items TO ap_employee_user"
            ))
        runtime_engine = create_engine(
            TEST_RUNTIME_DATABASE_URL, poolclass=QueuePool, pool_size=3,
            max_overflow=0, pool_pre_ping=True,
        )
        yield migration_engine, runtime_engine
    finally:
        if runtime_engine is not None:
            runtime_engine.dispose()
        # New job rows are removed only from this guarded disposable database.
        with migration_engine.begin() as connection:
            organization_ids = connection.scalars(text("SELECT id FROM organizations")).all()
            for organization_id in organization_ids:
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


@pytest.fixture(scope="module")
def pg_job_tenants(pg_job_database):
    migration_engine, _ = pg_job_database
    factory = sessionmaker(bind=migration_engine, expire_on_commit=False)
    organization_ids: list[UUID] = []
    work_item_ids: list[UUID] = []
    for label in ("A", "B"):
        with factory() as db:
            organization = Organization(name=f"M3 disposable {label} {uuid4()}")
            db.add(organization)
            db.flush()
            organization_ids.append(organization.id)
            establish_validated_tenant_context(db, organization.id)
            employee = Employee(
                organization_id=organization.id, name=f"M3 {label}",
                employee_type=EmployeeType.ACCOUNTS_PAYABLE,
                status=EmployeeStatus.ACTIVE,
            )
            db.add(employee)
            db.flush()
            work_item = APWorkItem(
                organization_id=organization.id, employee_id=employee.id,
                work_type=WorkItemType.INVOICE, status=WorkItemStatus.NEW,
            )
            db.add(work_item)
            db.flush()
            work_item_ids.append(work_item.id)
            db.commit()
    return organization_ids, work_item_ids


def _enqueue(db: Session, organization_id: UUID, work_item_id: UUID, key: str):
    return enqueue_job(
        db, organization_id=organization_id,
        job_type=JobType.AP_WORK_ITEM_STEP,
        payload={"work_item_id": str(work_item_id)},
        correlation_id=uuid4(), idempotency_key=key,
    )


def test_migration_ownership_rls_and_exact_runtime_grants(pg_job_database):
    migration_engine, _ = pg_job_database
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
            policies = connection.execute(text(
                "SELECT polname, pg_get_expr(polqual, polrelid), "
                "pg_get_expr(polwithcheck, polrelid) FROM pg_policy "
                "WHERE polrelid = to_regclass(:table)"
            ), {"table": table}).all()
            assert len(policies) == 1
            assert policies[0][0] == f"tenant_isolation_{table}"
            assert "app.current_organization_id" in policies[0][1]
            assert "app.current_organization_id" in policies[0][2]
            grants = {privilege: connection.scalar(text(
                "SELECT has_table_privilege('ap_employee_user', :table, :privilege)"
            ), {"table": table, "privilege": privilege})
                for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE",
                                  "TRUNCATE", "REFERENCES", "TRIGGER")}
            assert grants == {
                "SELECT": True, "INSERT": True, "UPDATE": False,
                "DELETE": False, "TRUNCATE": False,
                "REFERENCES": False, "TRIGGER": False,
            }


def test_runtime_rls_and_tenant_relationships(pg_job_database, pg_job_tenants):
    migration_engine, runtime_engine = pg_job_database
    organization_ids, work_item_ids = pg_job_tenants
    a, b = organization_ids
    runtime_factory = sessionmaker(bind=runtime_engine, expire_on_commit=False)
    with runtime_factory() as db:
        establish_validated_tenant_context(db, a)
        job = _enqueue(db, a, work_item_ids[0], f"rls:{uuid4()}")
        job_id = job.id
        db.commit()
        db.add(BackgroundJobRun(
            organization_id=a, job_id=job_id, attempt_number=1,
            lease_owner="rls-sentinel", started_at=datetime.now(timezone.utc),
            finished_at=datetime.now(timezone.utc), outcome="COMPLETED",
        ))
        db.commit()
        assert len(db.scalars(select(BackgroundJobRun)).all()) == 1

    with runtime_factory() as db:
        assert db.scalars(select(BackgroundJob)).all() == []
        assert db.scalars(select(BackgroundJobRun)).all() == []
        with pytest.raises(DBAPIError):
            db.add(BackgroundJob(
                organization_id=a, job_type=JobType.AP_WORK_ITEM_STEP.value,
                payload_version=1, payload={"work_item_id": str(work_item_ids[0])},
                correlation_id=uuid4(), idempotency_key=f"no-tenant:{uuid4()}",
                max_attempts=3, timeout_seconds=300,
                run_after=datetime.now(timezone.utc),
            ))
            db.flush()
        db.rollback()
        with pytest.raises(DBAPIError):
            db.add(BackgroundJobRun(
                organization_id=a, job_id=job_id, attempt_number=2,
                lease_owner="test", started_at=datetime.now(timezone.utc),
                finished_at=datetime.now(timezone.utc), outcome="COMPLETED",
            ))
            db.flush()
        db.rollback()

    with runtime_factory() as db:
        establish_validated_tenant_context(db, b)
        assert db.get(BackgroundJob, job_id) is None
        assert db.scalars(select(BackgroundJobRun)).all() == []
        with pytest.raises(DBAPIError):
            db.add(BackgroundJob(
                organization_id=a, job_type=JobType.AP_WORK_ITEM_STEP.value,
                payload_version=1, payload={"work_item_id": str(work_item_ids[0])},
                correlation_id=uuid4(), idempotency_key=f"wrong-tenant:{uuid4()}",
                max_attempts=3, timeout_seconds=300,
                run_after=datetime.now(timezone.utc),
            ))
            db.flush()
        db.rollback()
        with pytest.raises(DBAPIError):
            db.add(BackgroundJobRun(
                organization_id=a, job_id=job_id, attempt_number=2,
                lease_owner="test", started_at=datetime.now(timezone.utc),
                finished_at=datetime.now(timezone.utc), outcome="COMPLETED",
            ))
            db.flush()
        db.rollback()
        with pytest.raises(DBAPIError):
            db.add(BackgroundJobRun(
                organization_id=b, job_id=job_id, attempt_number=2,
                lease_owner="test", started_at=datetime.now(timezone.utc),
                finished_at=datetime.now(timezone.utc), outcome="COMPLETED",
            ))
            db.flush()
        db.rollback()

    # Migration authority also remains under FORCE RLS; use the correct
    # tenant context to prove the composite FK rejects cross-tenant linkage.
    with migration_engine.connect() as connection:
        connection.execute(text(
            "SELECT set_config('app.current_organization_id', :id, true)"
        ), {"id": str(b)})
        with pytest.raises(IntegrityError) as error:
            connection.execute(text(
                "INSERT INTO background_job_runs "
                "(id, organization_id, job_id, attempt_number, lease_owner, "
                "started_at, finished_at, outcome) VALUES "
                "(:id, :org, :job, 2, 'test', now(), now(), 'COMPLETED')"
            ), {"id": uuid4(), "org": b, "job": job_id})
        assert error.value.orig.sqlstate == "23503"
        connection.rollback()


def test_caller_commit_rollback_and_concurrent_idempotency(pg_job_database, pg_job_tenants):
    _, runtime_engine = pg_job_database
    organization_id = pg_job_tenants[0][0]
    work_item_id = pg_job_tenants[1][0]
    factory = sessionmaker(bind=runtime_engine, expire_on_commit=False)
    rollback_key = f"rollback:{uuid4()}"
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        work_item = db.get(APWorkItem, work_item_id)
        original_priority = work_item.priority
        work_item.priority = original_priority + 1
        db.flush()
        job = _enqueue(db, organization_id, work_item_id, rollback_key)
        job_id = job.id
        db.rollback()
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        assert db.get(BackgroundJob, job_id) is None
        assert db.get(APWorkItem, work_item_id).priority == original_priority

    commit_key = f"commit:{uuid4()}"
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        job_id = _enqueue(db, organization_id, work_item_id, commit_key).id
        db.commit()
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        assert db.get(BackgroundJob, job_id).idempotency_key == commit_key
    with factory() as db:
        other_organization_id = pg_job_tenants[0][1]
        establish_validated_tenant_context(db, other_organization_id)
        other_job_id = _enqueue(
            db, other_organization_id, pg_job_tenants[1][1], commit_key
        ).id
        db.commit()
        assert other_job_id != job_id

    race_key = f"race:{uuid4()}"
    barrier = Barrier(2)

    def contender():
        with factory() as db:
            establish_validated_tenant_context(db, organization_id)
            barrier.wait(timeout=10)
            job = _enqueue(db, organization_id, work_item_id, race_key)
            db.commit()
            return job.id

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(lambda _: contender(), range(2)))
    assert ids[0] == ids[1]
    with factory() as db:
        establish_validated_tenant_context(db, organization_id)
        assert len(db.scalars(select(BackgroundJob).where(
            BackgroundJob.idempotency_key == race_key
        )).all()) == 1


def test_history_is_insert_only_for_runtime(pg_job_database, pg_job_tenants):
    migration_engine, runtime_engine = pg_job_database
    a = pg_job_tenants[0][0]
    work_item_id = pg_job_tenants[1][0]
    factory = sessionmaker(bind=runtime_engine, expire_on_commit=False)
    with factory() as db:
        establish_validated_tenant_context(db, a)
        job_id = _enqueue(db, a, work_item_id, f"history:{uuid4()}").id
        db.commit()
    with factory() as db:
        establish_validated_tenant_context(db, a)
        run = BackgroundJobRun(
            organization_id=a, job_id=job_id, attempt_number=1,
            lease_owner="history-test", started_at=datetime.now(timezone.utc),
            finished_at=datetime.now(timezone.utc), outcome="COMPLETED",
        )
        db.add(run)
        db.commit()
        run_id = run.id
    with factory() as db:
        establish_validated_tenant_context(db, a)
        assert db.get(BackgroundJobRun, run_id) is not None
        with pytest.raises(DBAPIError):
            db.execute(text(
                "UPDATE background_job_runs SET lease_owner='rewritten' WHERE id=:id"
            ), {"id": run_id})
        db.rollback()
        with pytest.raises(DBAPIError):
            db.execute(text("DELETE FROM background_job_runs WHERE id=:id"),
                       {"id": run_id})
        db.rollback()
