"""Disposable PostgreSQL proof for M3 controlled Employee authority foundation."""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import CheckConstraint, create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import (
    TenantContextBindingError, bind_configured_worker_context,
    establish_validated_tenant_context, validated_tenant_context,
)
from app.domain.employee_capabilities import (
    AP_DETERMINISTIC_CHECKS_ACTIONS,
    AP_DETERMINISTIC_CHECKS_KEY,
    AP_DETERMINISTIC_CHECKS_VERSION,
)


PREVIOUS = "0022_background_job_retry_recovery"
HEAD = "0023_controlled_employee_runtime"
EXPECTED_ROLES = {
    "TEST_DATABASE_URL": "ap_employee_migration",
    "TEST_RUNTIME_DATABASE_URL": "ap_employee_user",
    "TEST_WORKER_A_DATABASE_URL": "ap_employee_worker_test_a",
    "TEST_WORKER_A2_DATABASE_URL": "ap_employee_worker_test_a2",
    "TEST_WORKER_B_DATABASE_URL": "ap_employee_worker_test_b",
    "TEST_WORKER_UNMAPPED_DATABASE_URL": "ap_employee_worker_test_unmapped",
}


def _safe_urls() -> dict[str, str]:
    """Fail before any fixture migration if one test credential is unsafe."""

    urls: dict[str, str] = {}
    endpoint = None
    for key, role in EXPECTED_ROLES.items():
        raw = os.environ.get(key)
        assert raw, f"{key} is required for the PostgreSQL security tests."
        parsed = make_url(raw)
        assert parsed.get_backend_name() == "postgresql"
        assert parsed.database == "ap_employee_test"
        assert parsed.username == role
        current_endpoint = (parsed.host, parsed.port, parsed.database)
        if endpoint is None:
            endpoint = current_endpoint
        assert current_endpoint == endpoint
        with create_engine(raw).connect() as connection:
            assert connection.execute(text(
                "SELECT current_database(), session_user, current_user"
            )).one() == ("ap_employee_test", role, role)
            if key.startswith("TEST_WORKER_"):
                assert not connection.scalar(text(
                    "SELECT EXISTS (SELECT 1 FROM pg_database d "
                    "WHERE d.datname=current_database() AND "
                    "d.datdba=(SELECT oid FROM pg_roles WHERE rolname=session_user))"
                ))
                assert not connection.scalar(text(
                    "SELECT has_schema_privilege(session_user, 'public', 'CREATE')"
                ))
                assert connection.execute(text(
                    "SELECT rolcanlogin, rolinherit, rolsuper, rolcreaterole, "
                    "rolcreatedb, rolreplication, rolbypassrls "
                    "FROM pg_roles WHERE rolname = session_user"
                )).one() == (True, True, False, False, False, False, False)
                assert connection.scalar(text(
                    "SELECT count(*) FROM pg_auth_members "
                    "WHERE member=(SELECT oid FROM pg_roles WHERE rolname=session_user)"
                )) == 1
                assert connection.scalar(text(
                    "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r "
                    "ON r.oid=m.roleid WHERE m.member=(SELECT oid FROM pg_roles "
                    "WHERE rolname=session_user) AND r.rolname='ap_employee_worker' "
                    "AND NOT m.admin_option"
                )) == 1
                assert not connection.scalar(text(
                    "SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n "
                    "ON n.oid=c.relnamespace WHERE n.nspname='public' "
                    "AND c.relowner=(SELECT oid FROM pg_roles WHERE rolname=session_user))"
                ))
                assert not connection.scalar(text(
                    "SELECT EXISTS (SELECT 1 FROM pg_attribute col JOIN pg_class c "
                    "ON c.oid=col.attrelid JOIN pg_namespace n "
                    "ON n.oid=c.relnamespace, LATERAL aclexplode(col.attacl) a "
                    "WHERE n.nspname='public' AND a.grantee="
                    "(SELECT oid FROM pg_roles WHERE rolname=session_user))"
                ))
                assert not connection.scalar(text(
                    "SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n "
                    "ON n.oid=c.relnamespace, LATERAL aclexplode(c.relacl) a "
                    "WHERE n.nspname='public' AND a.grantee="
                    "(SELECT oid FROM pg_roles WHERE rolname=session_user))"
                ))
                assert not connection.scalar(text(
                    "SELECT EXISTS (SELECT 1 FROM pg_namespace n, "
                    "LATERAL aclexplode(n.nspacl) a WHERE n.nspname='public' "
                    "AND a.grantee=(SELECT oid FROM pg_roles WHERE rolname=session_user))"
                ))
        urls[key] = raw
    return urls


def _safe_admin_url(urls: dict[str, str]) -> str:
    """Allow admin authority only on the same disposable test database."""

    raw = os.environ.get("TEST_ADMIN_DATABASE_URL")
    assert raw, "TEST_ADMIN_DATABASE_URL is required for owner-contamination tests."
    parsed = make_url(raw)
    migration = make_url(urls["TEST_DATABASE_URL"])
    assert parsed.get_backend_name() == "postgresql"
    assert parsed.database == "ap_employee_test"
    assert parsed.username == "postgres"
    assert (parsed.host, parsed.port, parsed.database) == (
        migration.host, migration.port, migration.database
    )
    engine = create_engine(raw)
    try:
        with engine.connect() as connection:
            assert connection.execute(text(
                "SELECT current_database(), inet_server_port(), session_user, current_user"
            )).one() == ("ap_employee_test", 5433, "postgres", "postgres")
            assert connection.execute(text(
                "SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles "
                "WHERE rolname=session_user"
            )).one() == (True, True, True)
    finally:
        engine.dispose()
    return raw


def _restore_disposable_database_owner(admin_engine) -> None:
    with admin_engine.begin() as connection:
        assert connection.execute(text(
            "SELECT current_database(), inet_server_port(), session_user, current_user"
        )).one() == ("ap_employee_test", 5433, "postgres", "postgres")
        owner = connection.scalar(text(
            "SELECT pg_get_userbyid(datdba) FROM pg_database "
            "WHERE datname=current_database()"
        ))
        if owner != "ap_employee_migration":
            connection.execute(text(
                "ALTER DATABASE ap_employee_test OWNER TO ap_employee_migration"
            ))
        assert connection.scalar(text(
            "SELECT pg_get_userbyid(datdba) FROM pg_database "
            "WHERE datname=current_database()"
        )) == "ap_employee_migration"


def _tenant(connection, organization_id: UUID) -> None:
    connection.execute(text(
        "SELECT set_config('app.current_organization_id', :organization_id, true)"
    ), {"organization_id": str(organization_id)})


def _bootstrap_guard(script_name: str, block_name: str):
    script = (Path(__file__).resolve().parents[1] / "scripts" / "postgresql" /
              script_name).read_text(encoding="utf-8")
    delimiter = f"${block_name}$"
    start = script.index(f"DO {delimiter}")
    end = script.index(f"{delimiter};", start) + len(delimiter) + 1
    return text(script[start:end])


@contextmanager
def _configured_worker(monkeypatch, urls, ids, label="a"):
    """Test-only deployment environment; production binding accepts no override."""
    with monkeypatch.context() as context:
        context.setenv("WORKER_DATABASE_URL", urls[f"TEST_WORKER_{label.upper()}_DATABASE_URL"])
        context.setenv("WORKER_SERVICE_IDENTITY_ID", str(ids[f"service_{label}"]))
        context.setenv("WORKER_ORGANIZATION_ID", str(ids[label]))
        get_settings.cache_clear()
        try:
            yield
        finally:
            get_settings.cache_clear()


@pytest.fixture(scope="module")
def foundation():
    urls = _safe_urls()
    migration_engine = create_engine(urls["TEST_DATABASE_URL"], pool_pre_ping=True)
    assert inspect(migration_engine).get_table_names(schema="public") == [], (
        "Refusing to migrate a nonempty disposable database."
    )
    previous_url = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = urls["TEST_DATABASE_URL"]
    get_settings.cache_clear()
    config = Config("alembic.ini")
    api_engine = worker_engine = None
    ids = {
        "a": uuid4(), "b": uuid4(), "employee_a": uuid4(),
        "employee_b": uuid4(), "work_a": uuid4(), "work_b": uuid4(),
        "user_a": uuid4(), "membership_a": uuid4(), "vendor_a": uuid4(),
        "invoice_a": uuid4(), "version_a": uuid4(), "audit_a": uuid4(),
        "action_a": uuid4(), "service_a": uuid4(), "service_b": uuid4(),
    }
    try:
        command.upgrade(config, PREVIOUS)
        with migration_engine.begin() as connection:
            for label in ("a", "b"):
                connection.execute(text(
                    "INSERT INTO organizations (id, name) VALUES (:id, :name)"
                ), {"id": ids[label], "name": f"M3 0023 {label} {ids[label]}"})
                _tenant(connection, ids[label])
                connection.execute(text(
                    "INSERT INTO employees (id, organization_id, name, employee_type, status) "
                    "VALUES (:id, :organization_id, 'Legacy Employee', 'ACCOUNTS_PAYABLE', 'ACTIVE')"
                ), {"id": ids[f"employee_{label}"], "organization_id": ids[label]})
                connection.execute(text(
                    "INSERT INTO ap_work_items "
                    "(id, organization_id, employee_id, work_type, status, priority) "
                    "VALUES (:id, :organization_id, :employee_id, 'INVOICE', 'NEW', 100)"
                ), {"id": ids[f"work_{label}"], "organization_id": ids[label],
                    "employee_id": ids[f"employee_{label}"]})
            _tenant(connection, ids["a"])
            connection.execute(text(
                "INSERT INTO users (id, organization_id, email) "
                "VALUES (:id, :organization_id, :email)"
            ), {"id": ids["user_a"], "organization_id": ids["a"],
                "email": f"m3-{ids['user_a']}@example.test"})
            connection.execute(text(
                "INSERT INTO organization_memberships "
                "(id, organization_id, user_id, status) "
                "VALUES (:id, :organization_id, :user_id, 'ACTIVE')"
            ), {"id": ids["membership_a"], "organization_id": ids["a"],
                "user_id": ids["user_a"]})
            connection.execute(text(
                "INSERT INTO vendors (id, organization_id, name) "
                "VALUES (:id, :organization_id, 'Legacy Vendor')"
            ), {"id": ids["vendor_a"], "organization_id": ids["a"]})
            connection.execute(text(
                "INSERT INTO invoices (id, organization_id, vendor_id, status) "
                "VALUES (:id, :organization_id, :vendor_id, 'RECEIVED')"
            ), {"id": ids["invoice_a"], "organization_id": ids["a"],
                "vendor_id": ids["vendor_a"]})
            connection.execute(text(
                "INSERT INTO invoice_versions "
                "(id, organization_id, invoice_id, version_number, origin, vendor_id, "
                "created_by_actor_type, created_by_user_id) VALUES "
                "(:id, :organization_id, :invoice_id, 1, 'DIRECT_ENTRY', :vendor_id, "
                "'HUMAN', :user_id)"
            ), {"id": ids["version_a"], "organization_id": ids["a"],
                "invoice_id": ids["invoice_a"], "vendor_id": ids["vendor_a"],
                "user_id": ids["user_a"]})
            connection.execute(text(
                "UPDATE ap_work_items SET invoice_id=:invoice_id WHERE id=:id"
            ), {"invoice_id": ids["invoice_a"], "id": ids["work_a"]})
            connection.execute(text(
                "INSERT INTO audit_events "
                "(id, organization_id, actor_user_id, event_type, entity_type, entity_id, metadata) "
                "VALUES (:id, :organization_id, :user_id, 'legacy.authorization', "
                "'ap_work_item', :work_item_id, '{}')"
            ), {"id": ids["audit_a"], "organization_id": ids["a"],
                "user_id": ids["user_a"], "work_item_id": ids["work_a"]})
            connection.execute(text(
                "INSERT INTO employee_actions "
                "(id, organization_id, employee_id, work_item_id, action_type, status) "
                "VALUES (:id, :organization_id, :employee_id, :work_item_id, "
                "'CHECK_DUPLICATE', 'PENDING')"
            ), {"id": ids["action_a"], "organization_id": ids["a"],
                "employee_id": ids["employee_a"], "work_item_id": ids["work_a"]})
        command.upgrade(config, HEAD)
        with migration_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO service_identities "
                "(id, organization_id, database_role_name, purpose, status) "
                "VALUES (:id, :organization_id, :role, 'AP_WORK_ITEM_STEP', 'ACTIVE')"
            ), {"id": ids["service_a"], "organization_id": ids["a"],
                "role": EXPECTED_ROLES["TEST_WORKER_A_DATABASE_URL"]})
            connection.execute(text(
                "INSERT INTO service_identities "
                "(id, organization_id, database_role_name, purpose, status) "
                "VALUES (:id, :organization_id, :role, 'AP_WORK_ITEM_STEP', 'ACTIVE')"
            ), {"id": ids["service_b"], "organization_id": ids["b"],
                "role": EXPECTED_ROLES["TEST_WORKER_B_DATABASE_URL"]})
        api_engine = create_engine(urls["TEST_RUNTIME_DATABASE_URL"], pool_pre_ping=True)
        worker_engine = create_engine(urls["TEST_WORKER_A_DATABASE_URL"], pool_pre_ping=True)
        yield migration_engine, api_engine, worker_engine, ids, urls
    finally:
        if worker_engine is not None:
            worker_engine.dispose()
        if api_engine is not None:
            api_engine.dispose()
        with migration_engine.begin() as connection:
            inspector = inspect(connection)
            if inspector.has_table("organizations"):
                for organization_id in (ids["a"], ids["b"]):
                    _tenant(connection, organization_id)
                    for table in (
                        "employee_actions", "ap_tasks", "work_plan_revisions",
                        "employee_capability_assignments", "audit_events",
                        "background_job_runs", "background_jobs", "ap_work_items",
                        "invoice_versions", "invoices", "vendors", "employees",
                        "organization_memberships", "users",
                    ):
                        if not inspector.has_table(table):
                            continue
                        connection.execute(text(f"DELETE FROM {table}"))
                if inspector.has_table("service_identities"):
                    connection.execute(text("DELETE FROM service_identities"))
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


def test_contaminated_worker_group_blocks_0023_upgrade():
    """Contamination is confined to disposable object ACLs, never role DDL."""
    urls = _safe_urls()
    engine = create_engine(urls["TEST_DATABASE_URL"])
    assert inspect(engine).get_table_names(schema="public") == []
    previous_url = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = urls["TEST_DATABASE_URL"]
    get_settings.cache_clear()
    config = Config("alembic.ini")
    try:
        command.upgrade(config, PREVIOUS)
        with engine.begin() as connection:
            connection.execute(text(
                "GRANT SELECT ON employees TO ap_employee_worker"
            ))
        with pytest.raises(RuntimeError, match="pre-existing application authority"):
            command.upgrade(config, HEAD)
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS
    finally:
        if inspect(engine).has_table("employees"):
            with engine.begin() as connection:
                connection.execute(text(
                    "REVOKE SELECT ON employees FROM ap_employee_worker"
                ))
        if inspect(engine).has_table("alembic_version"):
            command.downgrade(config, "base")
            with engine.begin() as connection:
                connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        engine.dispose()
        if previous_url is None:
            os.environ.pop("MIGRATION_DATABASE_URL", None)
        else:
            os.environ["MIGRATION_DATABASE_URL"] = previous_url
        get_settings.cache_clear()


def test_public_schema_create_contamination_blocks_worker_group_bootstrap_and_upgrade():
    urls = _safe_urls()
    engine = create_engine(urls["TEST_DATABASE_URL"])
    assert inspect(engine).get_table_names(schema="public") == []
    previous_url = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = urls["TEST_DATABASE_URL"]
    get_settings.cache_clear()
    config = Config("alembic.ini")
    granted = False
    try:
        command.upgrade(config, PREVIOUS)
        with engine.connect() as connection:
            assert not connection.scalar(text(
                "SELECT has_schema_privilege('ap_employee_worker', 'public', 'CREATE')"
            ))
        with engine.begin() as connection:
            connection.execute(text("GRANT CREATE ON SCHEMA public TO PUBLIC"))
        granted = True
        with engine.connect() as connection:
            for role in ("ap_employee_worker", "ap_employee_worker_test_a"):
                assert connection.scalar(text(
                    "SELECT has_schema_privilege(:role, 'public', 'CREATE')"
                ), {"role": role})
            for script_name, block_name in (
                ("m3_worker_privilege_group.sql", "worker_group"),
                ("m3_worker_service_login.sql", "group_check"),
            ):
                with pytest.raises(DBAPIError):
                    with connection.begin_nested():
                        connection.execute(_bootstrap_guard(script_name, block_name))
        with pytest.raises(RuntimeError, match="pre-existing application authority"):
            command.upgrade(config, HEAD)
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS
    finally:
        if granted:
            with engine.begin() as connection:
                connection.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
                assert not connection.scalar(text(
                    "SELECT has_schema_privilege('ap_employee_worker', 'public', 'CREATE')"
                ))
        if inspect(engine).has_table("alembic_version"):
            command.downgrade(config, "base")
            with engine.begin() as connection:
                connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        engine.dispose()
        if previous_url is None:
            os.environ.pop("MIGRATION_DATABASE_URL", None)
        else:
            os.environ["MIGRATION_DATABASE_URL"] = previous_url
        get_settings.cache_clear()


def test_database_owner_contamination_blocks_worker_group_bootstrap_and_0023():
    urls = _safe_urls()
    admin_url = _safe_admin_url(urls)
    migration_engine = create_engine(urls["TEST_DATABASE_URL"])
    admin_engine = create_engine(admin_url)
    assert inspect(migration_engine).get_table_names(schema="public") == []
    previous_url = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = urls["TEST_DATABASE_URL"]
    get_settings.cache_clear()
    config = Config("alembic.ini")
    try:
        command.upgrade(config, PREVIOUS)
        with admin_engine.connect() as connection:
            transaction = connection.begin()
            try:
                connection.execute(text(
                    "ALTER DATABASE ap_employee_test OWNER TO ap_employee_worker"
                ))
                assert connection.scalar(text(
                    "SELECT pg_get_userbyid(datdba) FROM pg_database "
                    "WHERE datname=current_database()"
                )) == "ap_employee_worker"
                for script_name, block_name in (
                    ("m3_worker_privilege_group.sql", "worker_group"),
                    ("m3_worker_service_login.sql", "group_check"),
                ):
                    with pytest.raises(DBAPIError):
                        with connection.begin_nested():
                            connection.execute(_bootstrap_guard(script_name, block_name))
                migration = ScriptDirectory.from_config(config).get_revision(HEAD).module
                with Operations.context(MigrationContext.configure(connection)):
                    with pytest.raises(RuntimeError, match="pre-existing application authority"):
                        migration.upgrade()
            finally:
                transaction.rollback()
        _restore_disposable_database_owner(admin_engine)
        with migration_engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS
    finally:
        try:
            _restore_disposable_database_owner(admin_engine)
            if inspect(migration_engine).has_table("alembic_version"):
                command.downgrade(config, "base")
                with migration_engine.begin() as connection:
                    connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        finally:
            admin_engine.dispose()
            migration_engine.dispose()
            if previous_url is None:
                os.environ.pop("MIGRATION_DATABASE_URL", None)
            else:
                os.environ["MIGRATION_DATABASE_URL"] = previous_url
            get_settings.cache_clear()


def test_upgrade_preserves_legacy_and_catalog(foundation):
    migration_engine, _, _, ids, _ = foundation
    with migration_engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
        _tenant(connection, ids["a"])
        assert connection.execute(text(
            "SELECT action_version, plan_revision_id, capability_assignment_id, "
            "background_job_id, gate_decision FROM employee_actions WHERE id=:id"
        ), {"id": ids["action_a"]}).one() == (None, None, None, None, None)
        assert connection.execute(text(
            "SELECT actor_service_identity_id, actor_employee_id FROM audit_events WHERE id=:id"
        ), {"id": ids["audit_a"]}).one() == (None, None)
        assert connection.scalar(text(
            "SELECT count(*) FROM employee_capability_assignments"
        )) == 0
        assert connection.scalar(text(
            "SELECT count(*) FROM work_plan_revisions"
        )) == 0
        permission_id = connection.scalar(text(
            "SELECT id FROM permissions WHERE code='employee.capabilities.manage'"
        ))
        assert permission_id is not None
        assert not connection.scalar(text(
            "SELECT EXISTS (SELECT 1 FROM role_permissions WHERE permission_id=:id)"
        ), {"id": permission_id})
        assert AP_DETERMINISTIC_CHECKS_KEY == "AP_DETERMINISTIC_CHECKS"
        assert AP_DETERMINISTIC_CHECKS_VERSION == 1
        assert AP_DETERMINISTIC_CHECKS_ACTIONS == {
            ("CHECK_DUPLICATE", 1), ("VALIDATE_INVOICE", 1),
        }
    with migration_engine.begin() as connection:
        _tenant(connection, ids["a"])
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(text(
                    "INSERT INTO employee_actions "
                    "(id, organization_id, employee_id, work_item_id, action_type, "
                    "status, action_version) VALUES "
                    "(:id, :org, :employee, :work_item, 'VALIDATE_INVOICE', 'PENDING', 1)"
                ), {"id": uuid4(), "org": ids["a"], "employee": ids["employee_a"],
                    "work_item": ids["work_a"]})


def test_schema_rls_ownership_and_exact_worker_grants(foundation):
    migration_engine, _, _, _, _ = foundation
    # Independent revision-specific catalog: current ORM also contains 0025.
    columns_0023 = {
        "service_identities": {"id", "organization_id", "database_role_name", "purpose", "status", "created_at", "updated_at"},
        "employee_capability_assignments": {"id", "organization_id", "employee_id", "revision_number", "profile_key", "profile_version", "decision", "changed_by_membership_id", "created_at"},
        "work_plan_revisions": {"id", "organization_id", "work_item_id", "invoice_id", "source_invoice_version_id", "revision_number", "planner_key", "planner_version", "intended_action_type", "intended_action_version", "initiating_membership_id", "authorization_audit_event_id", "correlation_id", "accepted_at"},
    }
    checks_0023 = {
        "service_identities": {"ck_service_identities_purpose", "ck_service_identities_database_role_name", "ck_service_identities_status"},
        "employee_capability_assignments": {"ck_capability_assignments_revision", "ck_capability_assignments_profile", "ck_capability_assignments_decision"},
        "work_plan_revisions": {"ck_work_plan_revisions_revision", "ck_work_plan_revisions_planner", "ck_work_plan_revisions_action"},
    }
    with migration_engine.connect() as connection:
        inspector = inspect(connection)
        for table in ("service_identities", "employee_capability_assignments",
                      "work_plan_revisions"):
            assert table in inspector.get_table_names()
            assert {column["name"] for column in inspector.get_columns(table)} == columns_0023[table]
            assert {item["name"] for item in inspector.get_check_constraints(table)} == checks_0023[table]
            assert connection.scalar(text(
                "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid=to_regclass(:name)"
            ), {"name": table}) == "ap_employee_migration"
        for table, columns in {
            "ap_tasks": {"plan_revision_id"},
            "employee_actions": {"plan_revision_id", "action_version",
                                 "capability_assignment_id", "background_job_id",
                                 "gate_decision", "gate_checked_at",
                                 "gate_service_identity_id"},
            "audit_events": {"actor_service_identity_id", "actor_employee_id"},
        }.items():
            assert columns <= {item["name"] for item in inspector.get_columns(table)}
            assert columns <= set(Base.metadata.tables[table].c.keys())
        for table in ("service_identities", "employee_capability_assignments",
                      "work_plan_revisions"):
            assert connection.execute(text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE oid=to_regclass(:name)"
            ), {"name": table}).one() == (True, True)
            if table != "service_identities":
                assert connection.scalar(text(
                    "SELECT count(*) FROM pg_policies WHERE tablename=:name "
                    "AND policyname=:policy"
                ), {"name": table, "policy": f"tenant_isolation_{table}"}) == 1
        assert connection.execute(text(
            "SELECT rolcanlogin, rolinherit, rolsuper, rolcreatedb, "
            "rolcreaterole, rolreplication, rolbypassrls FROM pg_roles "
            "WHERE rolname='ap_employee_worker'"
        )).one() == (False, False, False, False, False, False, False)
        assert connection.scalar(text(
            "SELECT count(*) FROM pg_auth_members WHERE member="
            "(SELECT oid FROM pg_roles WHERE rolname='ap_employee_worker')"
        )) == 0
        assert connection.scalar(text(
            "SELECT has_schema_privilege('ap_employee_worker', 'public', 'USAGE')"
        ))
        assert not connection.scalar(text(
            "SELECT has_schema_privilege('ap_employee_worker', 'public', 'CREATE')"
        ))
        for role in ("ap_employee_worker", "ap_employee_worker_test_a",
                     "ap_employee_worker_test_b", "ap_employee_worker_test_unmapped"):
            assert not connection.scalar(text(
                "SELECT EXISTS (SELECT 1 FROM pg_database d WHERE "
                "d.datname=current_database() AND "
                "d.datdba=(SELECT oid FROM pg_roles WHERE rolname=:role))"
            ), {"role": role})
            assert not connection.scalar(text(
                "SELECT has_schema_privilege(:role, 'public', 'CREATE')"
            ), {"role": role})
        expected = {
            "service_identities": {"SELECT"},
            "employee_capability_assignments": {"SELECT"},
            "work_plan_revisions": {"SELECT"},
            "background_jobs": {"SELECT"},
            "background_job_runs": {"SELECT", "INSERT"},
            "employees": {"SELECT"},
            "ap_work_items": {"SELECT"},
            "ap_tasks": {"SELECT"},
            "employee_actions": {"SELECT"},
            "invoices": {"SELECT"},
            "invoice_versions": {"SELECT"},
            "invoice_validations": {"SELECT"},
        }
        actual_grants = {}
        for table, privilege in connection.execute(text(
            "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
            "WHERE grantee='ap_employee_worker' AND table_schema='public'"
        )):
            actual_grants.setdefault(table, set()).add(privilege)
        assert actual_grants == expected
        for key in ("TEST_WORKER_A_DATABASE_URL", "TEST_WORKER_B_DATABASE_URL",
                    "TEST_WORKER_UNMAPPED_DATABASE_URL"):
            login = EXPECTED_ROLES[key]
            assert connection.scalar(text(
                "SELECT count(*) FROM information_schema.role_table_grants "
                "WHERE grantee=:login AND table_schema='public'"
            ), {"login": login}) == 0
            assert connection.scalar(text(
                "SELECT has_table_privilege(:login, 'background_jobs', 'SELECT')"
            ), {"login": login})
            assert not connection.scalar(text(
                "SELECT has_table_privilege(:login, 'audit_events', 'INSERT')"
            ), {"login": login})
            assert not connection.scalar(text(
                "SELECT has_table_privilege(:login, 'service_identities', 'INSERT')"
            ), {"login": login})
        assert connection.scalar(text(
            "SELECT count(*) FROM pg_class c JOIN pg_namespace n "
            "ON n.oid=c.relnamespace, LATERAL aclexplode(c.relacl) a "
            "WHERE n.nspname='public' AND a.grantee=0"
        )) == 0
        api_new_grants = {}
        for table, privilege in connection.execute(text(
            "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
            "WHERE grantee='ap_employee_user' AND table_schema='public' "
            "AND table_name IN ('service_identities', "
            "'employee_capability_assignments', 'work_plan_revisions')"
        )):
            api_new_grants.setdefault(table, set()).add(privilege)
        assert api_new_grants == {
            "employee_capability_assignments": {"SELECT", "INSERT"},
            "work_plan_revisions": {"SELECT", "INSERT"},
        }
        for table, privileges in expected.items():
            actual = set(connection.scalars(text(
                "SELECT privilege_type FROM information_schema.role_table_grants "
                "WHERE grantee='ap_employee_worker' AND table_name=:table"
            ), {"table": table}))
            assert actual == privileges
        for table in ("service_identities", "employee_capability_assignments",
                      "work_plan_revisions"):
            assert not connection.scalar(text(
                "SELECT has_table_privilege('ap_employee_worker', :table, 'DELETE')"
            ), {"table": table})
        assert not connection.scalar(text(
            "SELECT has_table_privilege('ap_employee_user', 'service_identities', 'SELECT')"
        ))
        assert not connection.scalar(text(
            "SELECT has_table_privilege('ap_employee_worker', 'service_identities', 'INSERT')"
        ))
        for table, columns in {
            "background_jobs": {"status", "attempt_count", "lease_owner",
                                "lease_expires_at", "updated_at", "last_failure",
                                "run_after"},
            "background_job_runs": {"finished_at", "outcome", "failure"},
        }.items():
            actual = set(connection.scalars(text(
                "SELECT column_name FROM information_schema.column_privileges "
                "WHERE grantee='ap_employee_worker' AND table_name=:table "
                "AND privilege_type='UPDATE'"
            ), {"table": table}))
            assert actual == columns
        for table in ("employee_capability_assignments", "work_plan_revisions",
                      "background_jobs", "background_job_runs"):
            assert not connection.scalar(text(
                "SELECT has_table_privilege('ap_employee_worker', :table, 'DELETE')"
            ), {"table": table})
        for policy in ("runtime_open_job_run_insert", "runtime_close_job_run_once"):
            assert connection.scalar(text(
                "SELECT roles @> ARRAY['ap_employee_worker']::name[] FROM pg_policies "
                "WHERE tablename='background_job_runs' AND policyname=:policy"
            ), {"policy": policy})
        for table in (
            "employee_capability_assignments", "work_plan_revisions", "employees",
            "ap_work_items", "ap_tasks", "employee_actions", "invoices",
            "invoice_versions", "invoice_validations", "background_jobs",
            "background_job_runs",
        ):
            row = connection.execute(text(
                "SELECT permissive, roles, qual, with_check FROM pg_policies "
                "WHERE schemaname='public' AND tablename=:table "
                "AND policyname=:policy"
            ), {"table": table, "policy": f"worker_tenant_{table}"}).one()
            assert row.permissive == "RESTRICTIVE"
            assert row.roles == ["ap_employee_worker"]
            assert "session_user" in row.qual.lower()
            assert "service_identities" in row.qual.lower()
            assert "session_user" in row.with_check.lower()
            if table == "background_jobs":
                assert "AP_WORK_ITEM_STEP" in row.qual
            if table == "background_job_runs":
                assert "background_jobs" in row.qual
        own_row = connection.execute(text(
            "SELECT permissive, roles, qual FROM pg_policies WHERE "
            "tablename='service_identities' AND "
            "policyname='worker_own_service_identity'"
        )).one()
        assert own_row.permissive == "PERMISSIVE"
        assert own_row.roles == ["ap_employee_worker"]
        assert "database_role_name" in own_row.qual
        assert "session_user" in own_row.qual.lower()
        assert "ACTIVE" in own_row.qual
        assert "AP_WORK_ITEM_STEP" in own_row.qual
        assert {fk["name"] for fk in inspector.get_foreign_keys("work_plan_revisions")} >= {
            "fk_work_plan_revisions_work_item_invoice",
            "fk_work_plan_revisions_invoice_version",
            "fk_work_plan_revisions_initiating_membership",
            "fk_work_plan_revisions_authorization_audit",
        }


def test_worker_bootstrap_and_tenant_boundary(foundation, monkeypatch):
    migration_engine, api_engine, worker_engine, ids, urls = foundation
    with _configured_worker(monkeypatch, urls, ids):
        with Session(worker_engine) as db:
            assert db.scalar(text("SELECT count(*) FROM ap_work_items")) == 0
            assert bind_configured_worker_context(db) == ids["a"]
            assert validated_tenant_context(db) == ids["a"]
            assert db.scalar(text("SELECT count(*) FROM ap_work_items")) == 1
            db.commit()
            assert db.scalar(text("SELECT count(*) FROM ap_work_items")) == 1
            with pytest.raises(TenantContextBindingError):
                establish_validated_tenant_context(db, ids["b"])
    with Session(worker_engine) as db:
        with pytest.raises(TenantContextBindingError):
            establish_validated_tenant_context(db, ids["a"])
    with _configured_worker(monkeypatch, urls, ids):
        with Session(worker_engine) as db:
            with pytest.raises(TypeError):
                bind_configured_worker_context(db, object())
    with _configured_worker(monkeypatch, urls, ids):
        with monkeypatch.context() as override:
            override.setenv("WORKER_ORGANIZATION_ID", str(ids["b"]))
            get_settings.cache_clear()
            with Session(worker_engine) as db:
                with pytest.raises(TenantContextBindingError):
                    bind_configured_worker_context(db)
    with _configured_worker(monkeypatch, urls, ids):
        with Session(api_engine) as db:
            with pytest.raises(TenantContextBindingError):
                bind_configured_worker_context(db)
    with migration_engine.begin() as connection:
        connection.execute(text(
            "UPDATE service_identities SET status='INACTIVE' WHERE id=:id"
        ), {"id": ids["service_a"]})
    with _configured_worker(monkeypatch, urls, ids):
        with Session(worker_engine) as db:
            with pytest.raises(TenantContextBindingError):
                bind_configured_worker_context(db)
    with migration_engine.begin() as connection:
        connection.execute(text(
            "UPDATE service_identities SET status='ACTIVE' WHERE id=:id"
        ), {"id": ids["service_a"]})


def test_database_identity_is_unique_immutable_and_bootstrap_is_own_row(
    foundation, monkeypatch,
):
    migration_engine, _, worker_a, ids, urls = foundation
    worker_b = create_engine(urls["TEST_WORKER_B_DATABASE_URL"])
    unmapped = create_engine(urls["TEST_WORKER_UNMAPPED_DATABASE_URL"])
    try:
        with migration_engine.begin() as connection:
            for column, replacement in (
                ("organization_id", ids["b"]),
                ("database_role_name", EXPECTED_ROLES["TEST_WORKER_B_DATABASE_URL"]),
                ("purpose", "OTHER"),
                ("id", uuid4()),
            ):
                with pytest.raises(DBAPIError):
                    with connection.begin_nested():
                        connection.execute(text(
                            f"UPDATE service_identities SET {column}=:value WHERE id=:id"
                        ), {"value": replacement, "id": ids["service_a"]})
            with pytest.raises(DBAPIError):
                with connection.begin_nested():
                    connection.execute(text(
                        "INSERT INTO service_identities "
                        "(id, organization_id, database_role_name, purpose, status) "
                        "VALUES (:id, :org, :role, 'AP_WORK_ITEM_STEP', 'ACTIVE')"
                    ), {"id": uuid4(), "org": ids["b"],
                        "role": EXPECTED_ROLES["TEST_WORKER_A_DATABASE_URL"]})
        for engine, expected in ((worker_a, ids["service_a"]),
                                 (worker_b, ids["service_b"])):
            with engine.connect() as connection:
                assert connection.scalars(text(
                    "SELECT id FROM service_identities"
                )).all() == [expected]
                with pytest.raises(DBAPIError):
                    connection.execute(text(
                        "UPDATE service_identities SET status='INACTIVE'"
                    ))
        with unmapped.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM service_identities")) == 0
        with migration_engine.begin() as connection:
            connection.execute(text(
                "UPDATE service_identities SET status='INACTIVE' WHERE id=:id"
            ), {"id": ids["service_b"]})
        with worker_b.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM service_identities")) == 0
        with _configured_worker(monkeypatch, urls, ids, "b"):
            with Session(worker_b) as db:
                with pytest.raises(TenantContextBindingError):
                    bind_configured_worker_context(db)
        with migration_engine.begin() as connection:
            connection.execute(text(
                "UPDATE service_identities SET status='ACTIVE' WHERE id=:id"
            ), {"id": ids["service_b"]})
            connection.execute(text(
                "INSERT INTO service_identities "
                "(id, organization_id, database_role_name, purpose, status) "
                "VALUES (:id, :org, :role, 'OTHER', 'ACTIVE')"
            ), {"id": uuid4(), "org": ids["a"],
                "role": EXPECTED_ROLES["TEST_WORKER_UNMAPPED_DATABASE_URL"]})
        with unmapped.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM service_identities")) == 0
        with monkeypatch.context() as context:
            context.setenv("WORKER_DATABASE_URL",
                           urls["TEST_WORKER_UNMAPPED_DATABASE_URL"])
            context.setenv("WORKER_SERVICE_IDENTITY_ID", str(uuid4()))
            context.setenv("WORKER_ORGANIZATION_ID", str(ids["a"]))
            get_settings.cache_clear()
            with Session(unmapped) as db:
                with pytest.raises(TenantContextBindingError):
                    bind_configured_worker_context(db)
        get_settings.cache_clear()
        with migration_engine.begin() as connection:
            connection.execute(text(
                "DELETE FROM service_identities WHERE database_role_name=:role"
            ), {"role": EXPECTED_ROLES["TEST_WORKER_UNMAPPED_DATABASE_URL"]})
        with migration_engine.begin() as connection:
            connection.execute(text(
                "GRANT SELECT ON employees TO ap_employee_worker_test_unmapped"
            ))
        try:
            with migration_engine.begin() as connection:
                with pytest.raises(DBAPIError):
                    with connection.begin_nested():
                        connection.execute(text(
                            "INSERT INTO service_identities "
                            "(id, organization_id, database_role_name, purpose, status) "
                            "VALUES (:id, :org, :role, 'AP_WORK_ITEM_STEP', 'ACTIVE')"
                        ), {"id": uuid4(), "org": ids["a"],
                            "role": EXPECTED_ROLES["TEST_WORKER_UNMAPPED_DATABASE_URL"]})
        finally:
            with migration_engine.begin() as connection:
                connection.execute(text(
                    "REVOKE SELECT ON employees FROM ap_employee_worker_test_unmapped"
                ))
    finally:
        worker_b.dispose()
        unmapped.dispose()


def test_public_schema_create_contamination_rejects_service_identity_mapping(foundation):
    migration_engine, _, _, ids, _ = foundation
    with migration_engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("GRANT CREATE ON SCHEMA public TO PUBLIC"))
            assert connection.scalar(text(
                "SELECT has_schema_privilege('ap_employee_worker_test_unmapped', "
                "'public', 'CREATE')"
            ))
            with pytest.raises(DBAPIError, match="database principal is not restricted"):
                with connection.begin_nested():
                    connection.execute(text(
                        "INSERT INTO service_identities "
                        "(id, organization_id, database_role_name, purpose, status) "
                        "VALUES (:id, :organization_id, :role, 'AP_WORK_ITEM_STEP', 'ACTIVE')"
                    ), {"id": uuid4(), "organization_id": ids["a"],
                        "role": EXPECTED_ROLES["TEST_WORKER_UNMAPPED_DATABASE_URL"]})
        finally:
            transaction.rollback()
    with migration_engine.connect() as connection:
        assert not connection.scalar(text(
            "SELECT has_schema_privilege('ap_employee_worker_test_unmapped', "
            "'public', 'CREATE')"
        ))


def test_database_owner_contamination_rejects_service_identity_mapping(foundation):
    migration_engine, _, _, ids, urls = foundation
    admin_url = _safe_admin_url(urls)
    admin_engine = create_engine(admin_url)
    try:
        with admin_engine.connect() as connection:
            transaction = connection.begin()
            try:
                connection.execute(text(
                    "ALTER DATABASE ap_employee_test OWNER TO "
                    "ap_employee_worker_test_unmapped"
                ))
                assert connection.scalar(text(
                    "SELECT pg_get_userbyid(datdba) FROM pg_database "
                    "WHERE datname=current_database()"
                )) == "ap_employee_worker_test_unmapped"
                with pytest.raises(DBAPIError, match="database principal is not restricted"):
                    with connection.begin_nested():
                        connection.execute(text(
                            "INSERT INTO service_identities "
                            "(id, organization_id, database_role_name, purpose, status) "
                            "VALUES (:id, :organization_id, :role, "
                            "'AP_WORK_ITEM_STEP', 'ACTIVE')"
                        ), {"id": uuid4(), "organization_id": ids["a"],
                            "role": EXPECTED_ROLES["TEST_WORKER_UNMAPPED_DATABASE_URL"]})
            finally:
                transaction.rollback()
        _restore_disposable_database_owner(admin_engine)
        with migration_engine.connect() as connection:
            assert not connection.scalar(text(
                "SELECT EXISTS (SELECT 1 FROM service_identities "
                "WHERE database_role_name=:role)"
            ), {"role": EXPECTED_ROLES["TEST_WORKER_UNMAPPED_DATABASE_URL"]})
    finally:
        try:
            _restore_disposable_database_owner(admin_engine)
        finally:
            admin_engine.dispose()


def test_raw_worker_sql_cannot_select_another_tenant(foundation, monkeypatch):
    migration_engine, _, worker_a, ids, urls = foundation
    worker_b = create_engine(urls["TEST_WORKER_B_DATABASE_URL"])
    try:
        with worker_a.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM ap_work_items")) == 0
            for tenant in (ids["a"], ids["b"]):
                _tenant(connection, tenant)
                assert connection.scalars(text(
                    "SELECT id FROM ap_work_items ORDER BY id"
                )).all() == ([ids["work_a"]] if tenant == ids["a"] else [])
            connection.execute(text("SET LOCAL app.current_organization_id = ''"))
            assert connection.scalar(text("SELECT count(*) FROM ap_work_items")) == 0
            connection.execute(text(
                "SELECT set_config('app.current_organization_id', :other, true)"
            ), {"other": str(ids["b"])})
            assert connection.scalar(text("SELECT count(*) FROM ap_work_items")) == 0
            with pytest.raises(DBAPIError):
                with connection.begin_nested():
                    connection.execute(text(
                        "SELECT set_config('app.current_organization_id', "
                        "'not-a-uuid', true)"
                    ))
                    connection.scalar(text("SELECT count(*) FROM ap_work_items"))
            connection.execute(text("SET ROLE ap_employee_worker"))
            assert connection.scalar(text("SELECT session_user")) == (
                EXPECTED_ROLES["TEST_WORKER_A_DATABASE_URL"]
            )
            assert connection.scalar(text("SELECT count(*) FROM ap_work_items")) == 0
            with pytest.raises(DBAPIError):
                with connection.begin_nested():
                    connection.execute(text("SET ROLE ap_employee_migration"))
            with pytest.raises(DBAPIError):
                with connection.begin_nested():
                    connection.execute(text(
                        "SET SESSION AUTHORIZATION ap_employee_worker_test_b"
                    ))
            connection.execute(text("RESET ROLE"))
            with pytest.raises(DBAPIError):
                with connection.begin_nested():
                    connection.execute(text("SET LOCAL row_security = off"))
                    connection.scalar(text("SELECT count(*) FROM ap_work_items"))
            with pytest.raises(DBAPIError):
                with connection.begin_nested():
                    connection.execute(text("ALTER TABLE ap_work_items DISABLE ROW LEVEL SECURITY"))
            with pytest.raises(DBAPIError):
                with connection.begin_nested():
                    connection.execute(text("TRUNCATE ap_work_items"))
        with worker_b.connect() as connection:
            _tenant(connection, ids["a"])
            assert connection.scalar(text("SELECT count(*) FROM ap_work_items")) == 0
            _tenant(connection, ids["b"])
            assert connection.scalars(text(
                "SELECT id FROM ap_work_items"
            )).all() == [ids["work_b"]]
    finally:
        worker_b.dispose()


def test_worker_job_purpose_parent_and_cross_tenant_writes(foundation):
    migration_engine, _, worker_a, ids, _ = foundation
    jobs = {"a": uuid4(), "b": uuid4(), "other": uuid4()}
    with migration_engine.begin() as connection:
        for label, job_type in (("a", "AP_WORK_ITEM_STEP"),
                                ("b", "AP_WORK_ITEM_STEP"),
                                ("other", "OTHER_JOB")):
            organization = ids["b"] if label == "b" else ids["a"]
            _tenant(connection, organization)
            connection.execute(text(
                "INSERT INTO background_jobs "
                "(id, organization_id, job_type, payload_version, payload, "
                "correlation_id, idempotency_key, status, attempt_count, "
                "max_attempts, run_after, timeout_seconds, lease_owner, "
                "lease_expires_at) VALUES "
                "(:id, :org, :kind, 1, '{}', :correlation, :key, 'RUNNING', "
                "1, 3, clock_timestamp(), 300, 'test', "
                "clock_timestamp() + interval '330 seconds')"
            ), {"id": jobs[label], "org": organization, "kind": job_type,
                "correlation": uuid4(), "key": f"purpose:{jobs[label]}"})
    with worker_a.connect() as connection:
        _tenant(connection, ids["a"])
        assert connection.scalars(text(
            "SELECT id FROM background_jobs ORDER BY id"
        )).all() == [jobs["a"]]
        assert connection.execute(text(
            "UPDATE background_jobs SET updated_at=clock_timestamp() WHERE id=:id"
        ), {"id": jobs["other"]}).rowcount == 0
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(text(
                    "INSERT INTO background_job_runs "
                    "(id, organization_id, job_id, attempt_number, lease_owner, "
                    "started_at) VALUES (:id, :org, :job, 1, 'test', clock_timestamp())"
                ), {"id": uuid4(), "org": ids["a"], "job": jobs["other"]})
        _tenant(connection, ids["b"])
        assert connection.scalar(text("SELECT count(*) FROM background_jobs")) == 0
        assert connection.execute(text(
            "UPDATE background_jobs SET updated_at=clock_timestamp() WHERE id=:id"
        ), {"id": jobs["b"]}).rowcount == 0
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(text(
                    "INSERT INTO background_job_runs "
                    "(id, organization_id, job_id, attempt_number, lease_owner, "
                    "started_at) VALUES (:id, :org, :job, 1, 'test', clock_timestamp())"
                ), {"id": uuid4(), "org": ids["b"], "job": jobs["b"]})


def test_worker_startup_tenant_setting_cannot_cross_tenant(foundation):
    _, _, _, ids, urls = foundation
    startup = create_engine(
        urls["TEST_WORKER_A_DATABASE_URL"],
        connect_args={"options": f"-c app.current_organization_id={ids['b']}"},
    )
    try:
        with startup.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM ap_work_items")) == 0
    finally:
        startup.dispose()


def test_append_only_assignment_plan_integrity_and_rls(foundation, monkeypatch):
    migration_engine, api_engine, worker_engine, ids, urls = foundation
    assignment_id, plan_id = uuid4(), uuid4()
    with migration_engine.begin() as connection:
        _tenant(connection, ids["a"])
        connection.execute(text(
            "INSERT INTO employee_capability_assignments "
            "(id, organization_id, employee_id, revision_number, profile_key, "
            "profile_version, decision, changed_by_membership_id) VALUES "
            "(:id, :organization_id, :employee_id, 1, 'AP_DETERMINISTIC_CHECKS', "
            "1, 'ASSIGNED', :membership_id)"
        ), {"id": assignment_id, "organization_id": ids["a"],
            "employee_id": ids["employee_a"], "membership_id": ids["membership_a"]})
        connection.execute(text(
            "INSERT INTO work_plan_revisions "
            "(id, organization_id, work_item_id, invoice_id, source_invoice_version_id, "
            "revision_number, planner_key, planner_version, intended_action_type, "
            "intended_action_version, initiating_membership_id, authorization_audit_event_id, "
            "correlation_id) VALUES "
            "(:id, :organization_id, :work_item_id, :invoice_id, :version_id, 1, "
            "'DETERMINISTIC_AP_STEP', 1, 'CHECK_DUPLICATE', 1, :membership_id, "
            ":audit_id, :correlation_id)"
        ), {"id": plan_id, "organization_id": ids["a"],
            "work_item_id": ids["work_a"], "invoice_id": ids["invoice_a"],
            "version_id": ids["version_a"], "membership_id": ids["membership_a"],
            "audit_id": ids["audit_a"], "correlation_id": uuid4()})
    with Session(api_engine) as db:
        establish_validated_tenant_context(db, ids["a"])
        assert db.scalar(text("SELECT count(*) FROM employee_capability_assignments")) == 1
        assert db.scalar(text("SELECT count(*) FROM work_plan_revisions")) == 1
        db.execute(text(
            "INSERT INTO employee_capability_assignments "
            "(id, organization_id, employee_id, revision_number, profile_key, "
            "profile_version, decision, changed_by_membership_id) VALUES "
            "(:id, :org, :employee, 2, 'AP_DETERMINISTIC_CHECKS', 1, "
            "'REVOKED', :membership)"
        ), {"id": uuid4(), "org": ids["a"], "employee": ids["employee_a"],
            "membership": ids["membership_a"]})
        db.execute(text(
            "INSERT INTO work_plan_revisions "
            "(id, organization_id, work_item_id, invoice_id, source_invoice_version_id, "
            "revision_number, planner_key, planner_version, intended_action_type, "
            "intended_action_version, initiating_membership_id, authorization_audit_event_id, "
            "correlation_id) VALUES (:id, :org, :work_item, :invoice, :version, 2, "
            "'DETERMINISTIC_AP_STEP', 1, 'VALIDATE_INVOICE', 1, :membership, "
            ":audit, :correlation)"
        ), {"id": uuid4(), "org": ids["a"], "work_item": ids["work_a"],
            "invoice": ids["invoice_a"], "version": ids["version_a"],
            "membership": ids["membership_a"], "audit": ids["audit_a"],
            "correlation": uuid4()})
        assert db.scalar(text("SELECT count(*) FROM work_plan_revisions")) == 2
        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text(
                    "UPDATE employee_capability_assignments SET decision='REVOKED' WHERE id=:id"
                ), {"id": assignment_id})
        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text(
                    "DELETE FROM work_plan_revisions WHERE id=:id"
                ), {"id": plan_id})
        db.rollback()
    with _configured_worker(monkeypatch, urls, ids):
        with Session(worker_engine) as db:
            assert bind_configured_worker_context(db) == ids["a"]
            assert db.scalar(text("SELECT count(*) FROM work_plan_revisions")) == 1
    with Session(api_engine) as db:
        establish_validated_tenant_context(db, ids["b"])
        assert db.scalar(text("SELECT count(*) FROM work_plan_revisions")) == 0
        assert db.scalar(text("SELECT count(*) FROM employee_capability_assignments")) == 0
        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text(
                    "INSERT INTO employee_capability_assignments "
                    "(id, organization_id, employee_id, revision_number, profile_key, "
                    "profile_version, decision, changed_by_membership_id) VALUES "
                    "(:id, :org, :employee, 2, 'AP_DETERMINISTIC_CHECKS', 1, "
                    "'ASSIGNED', :membership)"
                ), {"id": uuid4(), "org": ids["a"], "employee": ids["employee_a"],
                    "membership": ids["membership_a"]})
    with migration_engine.begin() as connection:
        _tenant(connection, ids["b"])
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(text(
                    "INSERT INTO employee_capability_assignments "
                    "(id, organization_id, employee_id, revision_number, profile_key, "
                    "profile_version, decision, changed_by_membership_id) VALUES "
                    "(:id, :org, :employee, 2, 'AP_DETERMINISTIC_CHECKS', 1, "
                    "'ASSIGNED', :membership)"
                ), {"id": uuid4(), "org": ids["b"], "employee": ids["employee_a"],
                    "membership": ids["membership_a"]})
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(text(
                    "INSERT INTO work_plan_revisions "
                    "(id, organization_id, work_item_id, invoice_id, "
                    "source_invoice_version_id, revision_number, planner_key, "
                    "planner_version, intended_action_type, intended_action_version, "
                    "initiating_membership_id, authorization_audit_event_id, correlation_id) "
                    "VALUES (:id, :org, :work_item, :invoice, :version, 1, "
                    "'DETERMINISTIC_AP_STEP', 1, 'VALIDATE_INVOICE', 1, "
                    ":membership, :audit, :correlation)"
                ), {"id": uuid4(), "org": ids["b"], "work_item": ids["work_b"],
                    "invoice": ids["invoice_a"], "version": ids["version_a"],
                    "membership": ids["membership_a"], "audit": ids["audit_a"],
                    "correlation": uuid4()})


def test_worker_run_history_is_open_insert_and_one_close_only(foundation, monkeypatch):
    migration_engine, _, worker_engine, ids, urls = foundation
    job_id, run_id = uuid4(), uuid4()
    with migration_engine.begin() as connection:
        _tenant(connection, ids["a"])
        connection.execute(text(
            "INSERT INTO background_jobs "
            "(id, organization_id, job_type, payload_version, payload, correlation_id, "
            "idempotency_key, status, attempt_count, max_attempts, run_after, "
            "timeout_seconds, lease_owner, lease_expires_at) VALUES "
            "(:id, :org, 'AP_WORK_ITEM_STEP', 1, '{}', :correlation, :key, "
            "'RUNNING', 1, 3, clock_timestamp(), 300, 'worker-test', "
            "clock_timestamp() + interval '330 seconds')"
        ), {"id": job_id, "org": ids["a"], "correlation": uuid4(),
            "key": f"worker-history:{job_id}"})
    with _configured_worker(monkeypatch, urls, ids):
      with Session(worker_engine) as db:
        bind_configured_worker_context(db)
        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text(
                    "INSERT INTO background_job_runs "
                    "(id, organization_id, job_id, attempt_number, lease_owner, "
                    "started_at, finished_at, outcome) VALUES "
                    "(:id, :org, :job, 1, 'worker-test', clock_timestamp(), "
                    "clock_timestamp(), 'COMPLETED')"
                ), {"id": uuid4(), "org": ids["a"], "job": job_id})
        db.execute(text(
            "INSERT INTO background_job_runs "
            "(id, organization_id, job_id, attempt_number, lease_owner, started_at) "
            "VALUES (:id, :org, :job, 1, 'worker-test', clock_timestamp())"
        ), {"id": run_id, "org": ids["a"], "job": job_id})
        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text(
                    "UPDATE background_job_runs SET lease_owner='other' WHERE id=:id"
                ), {"id": run_id})
        assert db.execute(text(
            "UPDATE background_job_runs SET finished_at=clock_timestamp(), "
            "outcome='COMPLETED', failure=NULL WHERE id=:id"
        ), {"id": run_id}).rowcount == 1
        db.commit()
      with Session(worker_engine) as db:
        bind_configured_worker_context(db)
        assert db.execute(text(
            "UPDATE background_job_runs SET finished_at=clock_timestamp() "
            "WHERE id=:id"
        ), {"id": run_id}).rowcount == 0
        assert db.scalar(text(
            "SELECT outcome FROM background_job_runs WHERE id=:id"
        ), {"id": run_id}) == "COMPLETED"


def test_guarded_downgrade_and_empty_state_success(foundation):
    migration_engine, _, _, ids, _ = foundation
    config = Config("alembic.ini")
    with migration_engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM service_identities")) == 2
    with pytest.raises(RuntimeError, match="service identity history"):
        command.downgrade(config, PREVIOUS)
    with migration_engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
    with migration_engine.begin() as connection:
        connection.execute(text("DELETE FROM service_identities"))
        _tenant(connection, ids["a"])
        permission_id = connection.scalar(text(
            "SELECT id FROM permissions WHERE code='employee.capabilities.manage'"
        ))
        role_id = uuid4()
        connection.execute(text(
            "INSERT INTO roles (id, organization_id, key, name) "
            "VALUES (:id, :org, 'downgrade-guard', 'Downgrade guard')"
        ), {"id": role_id, "org": ids["a"]})
        connection.execute(text(
            "INSERT INTO role_permissions (role_id, permission_id) "
            "VALUES (:role, :permission)"
        ), {"role": role_id, "permission": permission_id})
    with pytest.raises(RuntimeError, match="capability-management grants"):
        command.downgrade(config, PREVIOUS)
    with migration_engine.begin() as connection:
        _tenant(connection, ids["a"])
        connection.execute(text("DELETE FROM role_permissions WHERE role_id=:id"),
                           {"id": role_id})
        connection.execute(text("DELETE FROM roles WHERE id=:id"), {"id": role_id})
        connection.execute(text(
            "UPDATE audit_events SET actor_employee_id=:employee WHERE id=:id"
        ), {"employee": ids["employee_a"], "id": ids["audit_a"]})
    with pytest.raises(RuntimeError, match="controlled-runtime audit history"):
        command.downgrade(config, PREVIOUS)
    with migration_engine.begin() as connection:
        _tenant(connection, ids["a"])
        connection.execute(text(
            "UPDATE audit_events SET actor_employee_id=NULL WHERE id=:id"
        ), {"id": ids["audit_a"]})
    with pytest.raises(RuntimeError, match="controlled-runtime history"):
        command.downgrade(config, PREVIOUS)
    with migration_engine.begin() as connection:
        _tenant(connection, ids["a"])
        connection.execute(text("DELETE FROM work_plan_revisions"))
        connection.execute(text("DELETE FROM employee_capability_assignments"))
        connection.execute(text(
            "UPDATE employee_actions SET gate_decision='DENIED', "
            "gate_checked_at=clock_timestamp() WHERE id=:id"
        ), {"id": ids["action_a"]})
    with pytest.raises(RuntimeError, match="controlled-runtime history"):
        command.downgrade(config, PREVIOUS)
    with migration_engine.begin() as connection:
        _tenant(connection, ids["a"])
        connection.execute(text(
            "UPDATE employee_actions SET gate_decision=NULL, gate_checked_at=NULL "
            "WHERE id=:id"
        ), {"id": ids["action_a"]})
        connection.execute(text(
            "UPDATE ap_work_items SET status='BLOCKED' WHERE id=:id"
        ), {"id": ids["work_a"]})
    with pytest.raises(RuntimeError, match="controlled-runtime history"):
        command.downgrade(config, PREVIOUS)
    with migration_engine.begin() as connection:
        _tenant(connection, ids["a"])
        connection.execute(text(
            "UPDATE ap_work_items SET status='NEW' WHERE id=:id"
        ), {"id": ids["work_a"]})
    command.downgrade(config, PREVIOUS)
    with migration_engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS
        _tenant(connection, ids["a"])
        assert connection.scalar(text(
            "SELECT count(*) FROM employee_actions WHERE id=:id"
        ), {"id": ids["action_a"]}) == 1
    command.upgrade(config, HEAD)
