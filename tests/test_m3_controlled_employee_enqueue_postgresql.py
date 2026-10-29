"""Chunk 1: real restricted PostgreSQL authority and atomic human enqueue."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from contextlib import contextmanager
import json
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4
import os

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import establish_validated_tenant_context, get_db, bind_configured_worker_context
from app.domain.models import (
    APException, APTask, APWorkItem, AuditEvent, BackgroundJob, Employee,
    EmployeeAction, EmployeeCapabilityAssignment, Invoice, InvoiceValidation, InvoiceVersion, WorkPlanRevision,
)
from app.domain.registered_employee_actions import ACTION_DEFINITIONS, registered_employee_action
from app.main import app
from app.services.authorization import AuthorizationDeniedError, TenantContext
from app.services.controlled_employee_enqueue import (
    ControlledStepConflict, enqueue_authorized_employee_step, revise_employee_capability,
)
from app.services.errors import StaleInvoiceVersionError
from tests.test_m3_controlled_employee_foundation_postgresql import _safe_urls, _tenant

PREVIOUS = "0023_controlled_employee_runtime"
HEAD = "0024_controlled_employee_execution_authority"

# Independent contract literals: changing a migration constant cannot silently
# widen the expected authority in these equality assertions.
CONTRACT_SELECT = {
    "vendors": {"id", "organization_id"},
    "ap_exceptions": {"id", "organization_id", "work_item_id", "invoice_id", "exception_type",
                      "status", "detected_by", "evidence", "opened_at", "created_at", "updated_at"},
    "organization_memberships": {"id", "organization_id", "user_id", "status"},
    "legal_entities": {"id", "organization_id", "status"},
    "audit_events": {"id", "organization_id", "actor_user_id", "actor_service_identity_id", "actor_employee_id",
                     "event_type", "entity_type", "entity_id", "metadata", "occurred_at"},
}
CONTRACT_UPDATE = {
    "ap_work_items": {"status", "assigned_at", "started_at", "updated_at"},
    "ap_tasks": {"status", "result_data", "started_at", "completed_at", "updated_at"},
    "employee_actions": {"status", "output_data", "error_message", "policy_evaluation", "permission_evaluation",
                         "gate_decision", "gate_checked_at", "gate_service_identity_id", "started_at", "completed_at", "updated_at"},
    "invoices": {"updated_at"}, "employees": {"updated_at"},
}
CONTRACT_INSERT = {"invoice_validations", "ap_exceptions", "audit_events"}
CONTRACT_RLS = {"organization_memberships", "legal_entities", "audit_events"}


def _catalog(connection):
    tables = set(connection.execute(text(
        "SELECT c.relname, a.privilege_type, a.is_grantable FROM pg_class c "
        "JOIN pg_namespace n ON n.oid=c.relnamespace, LATERAL aclexplode(c.relacl) a "
        "WHERE n.nspname='public' AND a.grantee=(SELECT oid FROM pg_roles WHERE rolname='ap_employee_worker')"
    )))
    columns = set(connection.execute(text(
        "SELECT c.relname, col.attname, a.privilege_type, a.is_grantable FROM pg_attribute col "
        "JOIN pg_class c ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace, "
        "LATERAL aclexplode(col.attacl) a WHERE n.nspname='public' "
        "AND a.grantee=(SELECT oid FROM pg_roles WHERE rolname='ap_employee_worker')"
    )))
    policies = set(connection.execute(text(
        "SELECT tablename, policyname, permissive, roles::text, cmd, qual, with_check "
        "FROM pg_policies WHERE schemaname='public'"
    )))
    rls = set(connection.execute(text(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
        "WHERE relnamespace='public'::regnamespace AND relkind='r'"
    )))
    return tables, columns, policies, rls


@pytest.fixture(scope="module")
def pg():
    # This validates all five explicit URL targets and actual restricted LOGINs
    # before any migration/fixture write. No admin credential or URL fallback.
    urls = _safe_urls()
    engines = {key: create_engine(url, pool_pre_ping=True) for key, url in urls.items()}
    migration = engines["TEST_DATABASE_URL"]
    assert inspect(migration).get_table_names(schema="public") == [], "Disposable database must be empty."
    prior = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = urls["TEST_DATABASE_URL"]
    get_settings.cache_clear()
    config = Config("alembic.ini")
    ids = {key: uuid4() for key in ("a", "b", "service_a", "service_b")}
    try:
        command.upgrade(config, PREVIOUS)
        with migration.begin() as c:
            for label in ("a", "b"):
                c.execute(text("INSERT INTO organizations (id,name) VALUES (:id,:name)"),
                          {"id": ids[label], "name": f"Chunk1 {uuid4()}"})
                c.execute(text("INSERT INTO service_identities (id,organization_id,database_role_name,purpose,status) "
                               "VALUES (:id,:org,:role,'AP_WORK_ITEM_STEP','ACTIVE')"),
                          {"id": ids[f"service_{label}"], "org": ids[label],
                           "role": f"ap_employee_worker_test_{label}"})
            # Mirror the approved existing human API grants in this disposable
            # fixture. The migration itself does not expand human privileges.
            c.execute(text("GRANT SELECT ON users, organization_memberships, legal_entities, "
                           "membership_legal_entity_scopes, permissions, roles, role_permissions, "
                           "membership_role_assignments, employees, ap_work_items, ap_tasks, employee_actions, "
                           "invoices, vendors, audit_events, ap_exceptions TO ap_employee_user"))
            c.execute(text("GRANT INSERT ON ap_tasks, employee_actions, audit_events TO ap_employee_user"))
            c.execute(text("GRANT UPDATE ON employees, ap_work_items, invoices TO ap_employee_user"))
        with migration.connect() as c:
            baseline = _catalog(c)
        command.upgrade(config, HEAD)
        yield SimpleNamespace(engines=engines, migration=migration, config=config, ids=ids,
                              baseline=baseline, urls=urls)
    finally:
        # Remove only fixture rows on the verified disposable target, preserving
        # actual FK ordering. No schema resets or primary-database fallback.
        if inspect(migration).has_table("organizations"):
            with migration.begin() as c:
                for org in (ids["a"], ids["b"]):
                    _tenant(c, org)
                    for table in ("employee_actions", "ap_tasks", "work_plan_revisions",
                                  "employee_capability_assignments", "ap_exceptions", "invoice_validations",
                                  "audit_events", "background_job_runs", "background_jobs", "ap_work_items"):
                        if inspect(c).has_table(table):
                            c.execute(text(f"DELETE FROM {table} WHERE organization_id=:org"), {"org": org})
                    c.execute(text("UPDATE invoices SET current_version_id=NULL WHERE organization_id=:org"), {"org": org})
                    for table in ("invoice_versions", "invoices", "vendors", "employees",
                                  "membership_legal_entity_scopes", "membership_role_assignments"):
                        c.execute(text(f"DELETE FROM {table} WHERE organization_id=:org"), {"org": org})
                    c.execute(text("DELETE FROM role_permissions WHERE role_id IN "
                                   "(SELECT id FROM roles WHERE organization_id=:org)"), {"org": org})
                    for table in ("roles", "organization_memberships", "users", "legal_entities"):
                        c.execute(text(f"DELETE FROM {table} WHERE organization_id=:org"), {"org": org})
                c.execute(text("DELETE FROM service_identities WHERE id IN (:a,:b)"),
                          {"a": ids["service_a"], "b": ids["service_b"]})
                c.execute(text("DELETE FROM organizations WHERE id IN (:a,:b)"),
                          {"a": ids["a"], "b": ids["b"]})
            command.downgrade(config, "base")
            with migration.begin() as c:
                c.execute(text("DROP TABLE alembic_version"))
        for engine in engines.values():
            engine.dispose()
        if prior is None:
            os.environ.pop("MIGRATION_DATABASE_URL", None)
        else:
            os.environ["MIGRATION_DATABASE_URL"] = prior
        get_settings.cache_clear()


@pytest.fixture
def work(pg):
    ids = {key: uuid4() for key in ("user", "membership", "role", "employee", "vendor",
                                   "invoice", "version", "work", "entity")}
    ids["org"] = pg.ids["a"]
    with pg.migration.begin() as c:
        _tenant(c, ids["org"])
        c.execute(text("INSERT INTO users (id,organization_id,email) VALUES (:user,:org,:email)"),
                  {**ids, "email": f"{ids['user']}@example.test"})
        c.execute(text("INSERT INTO organization_memberships (id,organization_id,user_id,status) "
                       "VALUES (:membership,:org,:user,'ACTIVE')"), ids)
        c.execute(text("INSERT INTO roles (id,organization_id,key,name) VALUES (:role,:org,:key,'Test')"),
                  {**ids, "key": str(uuid4())})
        c.execute(text("INSERT INTO membership_role_assignments (id,organization_id,membership_id,role_id) "
                       "VALUES (:id,:org,:membership,:role)"), {**ids, "id": uuid4()})
        c.execute(text("INSERT INTO role_permissions (role_id,permission_id) SELECT :role,id FROM permissions "
                       "WHERE code IN ('invoice.process','employee.capabilities.manage')"), ids)
        c.execute(text("INSERT INTO employees (id,organization_id,name,employee_type,status) "
                       "VALUES (:employee,:org,'Test Employee','ACCOUNTS_PAYABLE','ACTIVE')"), ids)
        c.execute(text("INSERT INTO vendors (id,organization_id,name) VALUES (:vendor,:org,:name)"),
                  {**ids, "name": str(uuid4())})
        c.execute(text("INSERT INTO invoices (id,organization_id,vendor_id,status) "
                       "VALUES (:invoice,:org,:vendor,'RECEIVED')"), ids)
        c.execute(text("INSERT INTO invoice_versions (id,organization_id,invoice_id,version_number,origin,"
                       "vendor_id,invoice_number,currency,total,created_by_actor_type,created_by_user_id) "
                       "VALUES (:version,:org,:invoice,1,'DIRECT_ENTRY',:vendor,:number,'INR',118,'HUMAN',:user)"),
                  {**ids, "number": str(uuid4())})
        c.execute(text("UPDATE invoices SET current_version_id=:version WHERE id=:invoice"), ids)
        c.execute(text("INSERT INTO ap_work_items (id,organization_id,employee_id,invoice_id,work_type,status,priority) "
                       "VALUES (:work,:org,:employee,:invoice,'INVOICE','NEW',100)"), ids)
    return SimpleNamespace(**ids, tenant=TenantContext(ids["org"], ids["user"]))


def _api(pg, work):
    db = Session(pg.engines["TEST_RUNTIME_DATABASE_URL"], expire_on_commit=False)
    establish_validated_tenant_context(db, work.org)
    return db


def _assign(pg, work):
    with _api(pg, work) as db:
        result = revise_employee_capability(db, tenant=work.tenant, employee_id=work.employee, decision="ASSIGNED")
        db.commit()
        return result.id


def _enqueue(db, work, **overrides):
    return enqueue_authorized_employee_step(db, tenant=work.tenant, work_item_id=work.work,
        expected_invoice_version_id=overrides.get("version", work.version),
        expected_row_version=overrides.get("row_version", 1))


def _durable_counts(db, work):
    # Include every audit in the tenant so neither authorization nor acceptance
    # writes can escape the rejection assertion through a different entity ID.
    return {model.__tablename__: db.scalar(select(func.count()).select_from(model).where(
        model.organization_id == work.org,
    )) for model in (WorkPlanRevision, APTask, EmployeeAction, BackgroundJob, AuditEvent)}


def _assert_enqueue_rejected_without_writes(db, work, *, match=None):
    before = _durable_counts(db, work)
    with pytest.raises(ControlledStepConflict, match=match):
        _enqueue(db, work)
    # Check before rollback as well: rollback alone could hide accidental writes.
    db.flush()
    assert _durable_counts(db, work) == before
    db.rollback()
    assert _durable_counts(db, work) == before


def test_registry_is_closed_immutable_and_has_typed_shapes():
    assert set(ACTION_DEFINITIONS) == {("CHECK_DUPLICATE", 1), ("VALIDATE_INVOICE", 1)}
    with pytest.raises(TypeError):
        ACTION_DEFINITIONS[("OTHER", 1)] = None
    definition = registered_employee_action("CHECK_DUPLICATE", 1)
    with pytest.raises(FrozenInstanceError):
        definition.version = 2
    for key, version in (("CHECK_DUPLICATE", 2), ("INITIAL_INVOICE_PROCESSING", 1),
                         ("INVESTIGATE_EXCEPTION", 1), ("CHECK_DUPLICATE", None), ("CHECK_DUPLICATE", True)):
        with pytest.raises(ValueError):
            registered_employee_action(key, version)
    with pytest.raises(ValueError):
        definition.input_model.model_validate({"authorization": True})
    with pytest.raises(ValueError):
        definition.result_model.model_validate({"executed": True})
    assert registered_employee_action("VALIDATE_INVOICE", 1).ordering_prerequisite == ("CHECK_DUPLICATE", 1)


def test_exact_migration_delta_and_roundtrip_with_history(pg, work):
    migration = ScriptDirectory.from_config(pg.config).get_revision(HEAD).module
    assert migration.down_revision == PREVIOUS
    assert ScriptDirectory.from_config(pg.config).get_heads() == ["0033_supported_email_machine_intake"]
    _assign(pg, work)
    with _api(pg, work) as db:
        step = _enqueue(db, work)
        db.add(EmployeeAction(
            organization_id=work.org, employee_id=work.employee, work_item_id=work.work,
            action_type="INITIAL_INVOICE_PROCESSING", status="COMPLETED",
            input_data={}, output_data={"historical": True},
        ))
        db.commit()
    with pg.migration.connect() as c:
        actual = _catalog(c)
        expected_tables = pg.baseline[0] | {(table, "INSERT", False) for table in CONTRACT_INSERT}
        expected_columns = pg.baseline[1] | {
            (table, column, privilege, False)
            for privilege, mapping in (("SELECT", CONTRACT_SELECT), ("UPDATE", CONTRACT_UPDATE))
            for table, columns in mapping.items() for column in columns
        }
        assert actual[0] == expected_tables
        assert actual[1] == expected_columns
        expected_policies = {
            (table, f"worker_tenant_{table}", "RESTRICTIVE", "{ap_employee_worker}", "ALL")
            for table in CONTRACT_SELECT
        }
        expected_policies |= {(table, f"worker_lock_only_{table}", "RESTRICTIVE", "{ap_employee_worker}", "UPDATE")
                              for table in ("invoices", "employees")}
        for table in CONTRACT_RLS:
            expected_policies |= {
                (table, f"api_select_{table}", "PERMISSIVE", "{ap_employee_user}", "SELECT"),
                (table, f"migration_maintenance_{table}", "PERMISSIVE", "{ap_employee_migration}", "ALL"),
                (table, f"worker_select_{table}", "PERMISSIVE", "{ap_employee_worker}", "SELECT"),
            }
        expected_policies |= {
            ("audit_events", "api_insert_audit_events", "PERMISSIVE", "{ap_employee_user}", "INSERT"),
            ("audit_events", "worker_insert_audit_events", "PERMISSIVE", "{ap_employee_worker}", "INSERT"),
            ("audit_events", "worker_audit_attribution", "RESTRICTIVE", "{ap_employee_worker}", "INSERT"),
            ("invoice_validations", "worker_validation_insert_scope", "RESTRICTIVE", "{ap_employee_worker}", "INSERT"),
            ("ap_exceptions", "worker_exception_insert_scope", "RESTRICTIVE", "{ap_employee_worker}", "INSERT"),
            ("ap_work_items", "worker_work_item_execution_update", "RESTRICTIVE", "{ap_employee_worker}", "UPDATE"),
            ("ap_tasks", "worker_task_execution_update", "RESTRICTIVE", "{ap_employee_worker}", "UPDATE"),
            ("employee_actions", "worker_action_execution_update", "RESTRICTIVE", "{ap_employee_worker}", "UPDATE"),
        }
        assert {tuple(row[:5]) for row in actual[2] - pg.baseline[2]} == expected_policies
        assert pg.baseline[2] <= actual[2]
        for table in CONTRACT_RLS:
            assert (table, True, True) in actual[3]
        _tenant(c, work.org)
        before = {table: c.execute(text(f"SELECT row_to_json(t)::text FROM {table} t "
                    "WHERE organization_id=:org ORDER BY id"), {"org": work.org}).all()
                  for table in ("employees", "invoices", "invoice_versions", "employee_capability_assignments",
                                "work_plan_revisions", "ap_tasks", "employee_actions", "background_jobs", "audit_events")}
    command.downgrade(pg.config, PREVIOUS)
    with pg.migration.connect() as c:
        assert _catalog(c) == pg.baseline
        _tenant(c, work.org)
        for table, rows in before.items():
            assert c.execute(text(f"SELECT row_to_json(t)::text FROM {table} t "
                            "WHERE organization_id=:org ORDER BY id"), {"org": work.org}).all() == rows
    command.upgrade(pg.config, HEAD)
    with pg.migration.connect() as c:
        assert _catalog(c) == actual
        _tenant(c, work.org)
        assert c.scalar(text("SELECT count(*) FROM employee_actions WHERE id=:id"), {"id": step.action.id}) == 1


@pytest.mark.parametrize("grant,revoke", [
    ("GRANT SELECT ON vendors TO ap_employee_worker", "REVOKE SELECT ON vendors FROM ap_employee_worker"),
    ("GRANT UPDATE (name) ON employees TO ap_employee_worker", "REVOKE UPDATE (name) ON employees FROM ap_employee_worker"),
    ("GRANT SELECT ON vendors TO ap_employee_worker_test_a", "REVOKE SELECT ON vendors FROM ap_employee_worker_test_a"),
    ("GRANT CREATE ON SCHEMA public TO PUBLIC", "REVOKE CREATE ON SCHEMA public FROM PUBLIC"),
])
def test_upgrade_rejects_baseline_contamination(pg, grant, revoke):
    command.downgrade(pg.config, PREVIOUS)
    try:
        with pg.migration.begin() as c:
            c.execute(text(grant))
        with pytest.raises(RuntimeError):
            command.upgrade(pg.config, HEAD)
        with pg.migration.connect() as c:
            assert c.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS
    finally:
        with pg.migration.begin() as c:
            c.execute(text(revoke))
        command.upgrade(pg.config, HEAD)


def test_capability_permission_revisions_and_atomic_audit(pg, work):
    with _api(pg, work) as db:
        assert db.scalar(select(EmployeeCapabilityAssignment.id).where(
            EmployeeCapabilityAssignment.employee_id == work.employee)) is None
    with pg.migration.begin() as c:
        c.execute(text("DELETE FROM role_permissions WHERE role_id=:role AND permission_id="
                       "(SELECT id FROM permissions WHERE code='employee.capabilities.manage')"), vars(work))
    with _api(pg, work) as db, pytest.raises(AuthorizationDeniedError):
        revise_employee_capability(db, tenant=work.tenant, employee_id=work.employee, decision="ASSIGNED")
    with pg.migration.begin() as c:
        c.execute(text("INSERT INTO role_permissions SELECT :role,id FROM permissions "
                       "WHERE code='employee.capabilities.manage'"), vars(work))
    with _api(pg, work) as db:
        revision = revise_employee_capability(db, tenant=work.tenant, employee_id=work.employee, decision="ASSIGNED")
        assert revision.revision_number == 1
        assert revision.changed_by_membership_id == work.membership
        db.rollback()
    with _api(pg, work) as db:
        assert db.scalar(select(EmployeeCapabilityAssignment.id).where(
            EmployeeCapabilityAssignment.employee_id == work.employee)) is None
        assert db.scalar(select(AuditEvent.id).where(AuditEvent.entity_id == revision.id)) is None
        first = revise_employee_capability(db, tenant=work.tenant, employee_id=work.employee, decision="ASSIGNED")
        second = revise_employee_capability(db, tenant=work.tenant, employee_id=work.employee, decision="REVOKED")
        assert (first.revision_number, second.revision_number) == (1, 2)
        db.commit()
        audit = db.scalar(select(AuditEvent).where(AuditEvent.entity_id == second.id))
        assert audit.actor_user_id == work.user and audit.event_metadata["actor_type"] == "HUMAN"
        assert audit.event_metadata["initiating_membership_id"] == str(work.membership)
        for sql in ("UPDATE employee_capability_assignments SET decision='ASSIGNED' WHERE id=:id",
                    "DELETE FROM employee_capability_assignments WHERE id=:id"):
            with pytest.raises(DBAPIError), db.begin_nested():
                db.execute(text(sql), {"id": second.id})


def test_capability_concurrent_revisions_are_serialized(pg, work):
    barrier = Barrier(2)
    def append():
        with _api(pg, work) as db:
            barrier.wait(timeout=10)
            revision = revise_employee_capability(db, tenant=work.tenant, employee_id=work.employee, decision="ASSIGNED")
            db.commit()
            return revision.revision_number
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(append) for _ in range(2)]
        assert sorted(f.result(timeout=20) for f in futures) == [1, 2]


def test_enqueue_atomic_provenance_bounded_job_and_repeat(pg, work):
    capability = _assign(pg, work)
    with _api(pg, work) as db:
        step = _enqueue(db, work)
        db.commit()
        assert step.action.action_type == "CHECK_DUPLICATE" and step.action.action_version == 1
        assert step.action.capability_assignment_id == capability
        assert step.action.gate_decision is None and step.action.started_at is None
        assert step.action.output_data == {} and step.job.status.value == "PENDING"
        assert step.task.plan_revision_id == step.action.plan_revision_id == step.plan.id
        assert step.plan.initiating_membership_id == work.membership
        assert step.job.payload == {"work_item_id": str(work.work)}
        assert step.job.idempotency_key == f"employee-step:{step.plan.id}"
        auth = db.get(AuditEvent, step.plan.authorization_audit_event_id)
        assert auth.actor_user_id == work.user and auth.event_metadata["actor_type"] == "HUMAN"
        assert auth.event_metadata["authorization"] == {"decision": "ALLOWED", "required_permissions": ["invoice.process"]}
        before_repeat = _durable_counts(db, work)
        repeated = _enqueue(db, work)
        assert repeated.reused and repeated.plan.id == step.plan.id
        assert repeated.task.id == step.task.id and repeated.action.id == step.action.id and repeated.job.id == step.job.id
        db.commit()
        assert _durable_counts(db, work) == before_repeat
        assert len(list(db.scalars(select(WorkPlanRevision).where(WorkPlanRevision.work_item_id == work.work)))) == 1


def test_enqueue_rollback_removes_entire_success_transaction(pg, work):
    _assign(pg, work)
    with _api(pg, work) as db:
        step = _enqueue(db, work)
        auth_id = step.plan.authorization_audit_event_id
        db.rollback()
    with _api(pg, work) as db:
        for model, id_ in ((WorkPlanRevision, step.plan.id), (APTask, step.task.id),
                           (EmployeeAction, step.action.id), (BackgroundJob, step.job.id), (AuditEvent, auth_id)):
            assert db.get(model, id_) is None
        assert db.scalar(select(AuditEvent.id).where(AuditEvent.entity_id == step.plan.id)) is None


@pytest.mark.parametrize("case", ["permission", "version", "row", "missing_capability", "revoked_capability",
                                  "scope", "exception", "unsupported", "disabled"])
def test_enqueue_denials_leave_no_plan(pg, work, case, monkeypatch):
    if case != "missing_capability":
        _assign(pg, work)
    kwargs = {}
    if case == "version":
        kwargs["version"] = uuid4()
    if case == "row":
        kwargs["row_version"] = 2
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        if case == "permission":
            c.execute(text("DELETE FROM role_permissions WHERE role_id=:role AND permission_id="
                           "(SELECT id FROM permissions WHERE code='invoice.process')"), vars(work))
        if case == "scope":
            c.execute(text("INSERT INTO legal_entities (id,organization_id,name,status) "
                           "VALUES (:entity,:org,:name,'ACTIVE')"), {**vars(work), "name": str(uuid4())})
            c.execute(text("UPDATE invoices SET legal_entity_id=:entity WHERE id=:invoice"), vars(work))
        if case == "exception":
            c.execute(text("INSERT INTO ap_exceptions (id,organization_id,work_item_id,invoice_id,exception_type,"
                           "severity,status,detected_by,description) VALUES "
                           "(:id,:org,:work,:invoice,'SYSTEM','MEDIUM','OPEN','test','Blocking')"),
                      {**vars(work), "id": uuid4()})
        if case == "disabled":
            c.execute(text("UPDATE employees SET status='DISABLED' WHERE id=:employee"), vars(work))
    if case == "revoked_capability":
        with _api(pg, work) as db:
            revise_employee_capability(db, tenant=work.tenant, employee_id=work.employee, decision="REVOKED")
            db.commit()
    if case == "unsupported":
        import app.services.controlled_employee_enqueue as service
        monkeypatch.setattr(service, "plan_next_action", lambda *a, **k:
                            SimpleNamespace(action_type="INVESTIGATE_EXCEPTION", task_type="X"))
    expected = AuthorizationDeniedError if case in ("permission", "scope") else (
        StaleInvoiceVersionError if case in ("version", "row") else ValueError)
    with _api(pg, work) as db:
        before = _durable_counts(db, work)
        with pytest.raises(expected):
            _enqueue(db, work, **kwargs)
        db.flush()
        assert _durable_counts(db, work) == before
        db.rollback()
        assert _durable_counts(db, work) == before
        assert db.scalar(select(WorkPlanRevision.id).where(WorkPlanRevision.work_item_id == work.work)) is None
        assert db.scalar(select(AuditEvent.id).where(AuditEvent.entity_id == work.work)) is None


def test_legal_entity_scope_allows_enqueue(pg, work):
    _assign(pg, work)
    with pg.migration.begin() as c:
        c.execute(text("INSERT INTO legal_entities (id,organization_id,name,status) "
                       "VALUES (:entity,:org,:name,'ACTIVE')"), {**vars(work), "name": str(uuid4())})
        c.execute(text("INSERT INTO membership_legal_entity_scopes (id,organization_id,membership_id,legal_entity_id) "
                       "VALUES (:id,:org,:membership,:entity)"), {**vars(work), "id": uuid4()})
        _tenant(c, work.org)
        c.execute(text("UPDATE invoices SET legal_entity_id=:entity WHERE id=:invoice"), vars(work))
    with _api(pg, work) as db:
        assert _enqueue(db, work).plan.invoice_id == work.invoice
        db.rollback()


def test_enqueue_concurrent_requests_reuse_one_step(pg, work):
    _assign(pg, work)
    barrier = Barrier(2)
    def enqueue():
        with _api(pg, work) as db:
            barrier.wait(timeout=10)
            step = _enqueue(db, work)
            db.commit()
            return step.plan.id, step.reused
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(enqueue) for _ in range(2)]
        results = [f.result(timeout=20) for f in futures]
    assert results[0][0] == results[1][0]
    assert sorted(reused for _, reused in results) == [False, True]


def test_ambiguous_active_step_fails_closed(pg, work):
    _assign(pg, work)
    with _api(pg, work) as db:
        step = _enqueue(db, work)
        db.commit()
        extra = APTask(organization_id=work.org, work_item_id=work.work, employee_id=work.employee,
                       plan_revision_id=step.plan.id, task_type=step.task.task_type, status=step.task.status)
        db.add(extra)
        db.commit()
        _assert_enqueue_rejected_without_writes(db, work)


def test_worker_least_privilege_and_lock_only_behavior(pg, work, monkeypatch):
    _assign(pg, work)
    for key, value in (("WORKER_DATABASE_URL", pg.urls["TEST_WORKER_A_DATABASE_URL"]),
                       ("WORKER_SERVICE_IDENTITY_ID", str(pg.ids["service_a"])),
                       ("WORKER_ORGANIZATION_ID", str(work.org))):
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    try:
        with Session(pg.engines["TEST_WORKER_A_DATABASE_URL"]) as db:
            bind_configured_worker_context(db)
            with pytest.raises(AuthorizationDeniedError):
                revise_employee_capability(db, tenant=work.tenant, employee_id=work.employee, decision="ASSIGNED")
            for table, id_ in (("invoices", work.invoice), ("employees", work.employee)):
                assert db.scalar(text(f"SELECT id FROM {table} WHERE id=:id FOR UPDATE"), {"id": id_}) == id_
                with pytest.raises(DBAPIError), db.begin_nested():
                    db.execute(text(f"UPDATE {table} SET updated_at=updated_at WHERE id=:id"), {"id": id_})
            for table in ("employee_capability_assignments", "work_plan_revisions", "ap_work_items",
                          "ap_tasks", "employee_actions", "invoices", "audit_events", "ap_exceptions",
                          "invoice_validations", "vendors"):
                for operation in (f"DELETE FROM {table}", f"TRUNCATE {table}"):
                    with pytest.raises(DBAPIError), db.begin_nested():
                        db.execute(text(operation))
            for operation in ("UPDATE employee_capability_assignments SET decision='REVOKED'",
                              "UPDATE work_plan_revisions SET revision_number=revision_number+1",
                              "SELECT name FROM vendors"):
                with pytest.raises(DBAPIError), db.begin_nested():
                    db.execute(text(operation))
            db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(pg.ids["b"])})
            assert db.scalar(text("SELECT count(*) FROM employees")) == 0
            with pytest.raises(DBAPIError) as error, db.begin_nested():
                # The Session hook restores tenant context at SAVEPOINT begin.
                # Forge only after that hook has run, then prove the active GUC.
                db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),
                           {"org": str(pg.ids["b"])})
                assert db.scalar(text("SELECT current_setting('app.current_organization_id')")) == str(pg.ids["b"])
                db.execute(text("INSERT INTO audit_events (id,organization_id,actor_user_id,event_type,entity_type,entity_id,metadata) "
                                "VALUES (:id,:org,:user,'employee.action_started','employee_action',:entity,'{\"actor_type\":\"HUMAN\"}')"),
                           {"id": uuid4(), "org": pg.ids["b"], "user": work.user, "entity": uuid4()})
            assert error.value.orig.sqlstate == "42501"
    finally:
        get_settings.cache_clear()


def test_api_routes_commit_only_human_enqueue_and_reject_extra_authority(pg, work):
    from app.core.config import Settings
    def dependency():
        with Session(pg.engines["TEST_RUNTIME_DATABASE_URL"], expire_on_commit=False) as db:
            yield db
    app.dependency_overrides[get_db] = dependency
    # Explicit test-only human-header authentication. The fresh sanitized
    # runner deliberately does not inherit development auth from local dotenv.
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, app_environment="testing", database_url="sqlite+pysqlite://",
        development_auth_enabled=True)
    try:
        headers = {"X-Organization-ID": str(work.org), "X-User-ID": str(work.user)}
        with TestClient(app) as client:
            cap_url = f"/api/v1/organizations/{work.org}/employees/{work.employee}/capability-revisions"
            assert client.post(cap_url, headers=headers, json={"decision":"ASSIGNED", "worker_identity":str(uuid4())}).status_code == 422
            response = client.post(cap_url, headers=headers, json={"decision":"ASSIGNED"})
            assert response.status_code == 200, response.text
            step_url = f"/api/v1/organizations/{work.org}/work-items/{work.work}/employee-steps"
            payload = {"expected_invoice_version_id":str(work.version), "expected_row_version":1}
            assert client.post(step_url, headers=headers, json={**payload, "action_type":"VALIDATE_INVOICE"}).status_code == 422
            response = client.post(step_url, headers=headers, json=payload)
            assert response.status_code == 200, response.text
            result = response.json()
            assert result["action_status"] == result["job_status"] == "PENDING"
            repeated = client.post(step_url, headers=headers, json=payload)
            assert repeated.status_code == 200 and repeated.json()["reused"]
            assert repeated.json()["plan_id"] == result["plan_id"]
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_settings, None)


def _prepared_step(pg, work):
    """Persist a policy fixture, not an execution implementation or handler."""
    _assign(pg, work)
    with _api(pg, work) as db:
        step = _enqueue(db, work)
        db.commit()
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        c.execute(text("UPDATE background_jobs SET status='RUNNING',attempt_count=1,lease_owner='policy-fixture',"
                       "lease_expires_at=clock_timestamp()+interval '1 hour' WHERE id=:id"), {"id": step.job.id})
        c.execute(text("INSERT INTO background_job_runs (id,organization_id,job_id,attempt_number,lease_owner,started_at) "
                       "VALUES (:id,:org,:job,1,'policy-fixture',clock_timestamp())"),
                  {"id": uuid4(), "org": work.org, "job": step.job.id})
        c.execute(text("UPDATE employee_actions SET status='RUNNING',gate_decision='ALLOWED',"
                       "gate_checked_at=clock_timestamp(),gate_service_identity_id=:service WHERE id=:id"),
                  {"id": step.action.id, "service": pg.ids["service_a"]})
    return step


@contextmanager
def _worker(pg, work, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setenv("WORKER_DATABASE_URL", pg.urls["TEST_WORKER_A_DATABASE_URL"])
        patch.setenv("WORKER_SERVICE_IDENTITY_ID", str(pg.ids["service_a"]))
        patch.setenv("WORKER_ORGANIZATION_ID", str(work.org))
        get_settings.cache_clear()
        try:
            with Session(pg.engines["TEST_WORKER_A_DATABASE_URL"]) as db:
                bind_configured_worker_context(db)
                yield db
        finally:
            get_settings.cache_clear()


def _unrelated_invoice(pg, work):
    invoice, version = uuid4(), uuid4()
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        c.execute(text("INSERT INTO invoices (id,organization_id,vendor_id,status) "
                       "VALUES (:id,:org,:vendor,'RECEIVED')"), {"id": invoice, "org": work.org, "vendor": work.vendor})
        c.execute(text("INSERT INTO invoice_versions (id,organization_id,invoice_id,version_number,origin,vendor_id,"
                       "created_by_actor_type,created_by_user_id) VALUES (:id,:org,:invoice,1,'DIRECT_ENTRY',:vendor,'HUMAN',:user)"),
                  {"id": version, "org": work.org, "invoice": invoice, "vendor": work.vendor, "user": work.user})
        c.execute(text("UPDATE invoices SET current_version_id=:version WHERE id=:invoice"),
                  {"version": version, "invoice": invoice})
    return invoice, version


@pytest.mark.parametrize("case", ["valid", "unrelated_invoice", "null_version", "wrong_action", "expired_run"])
def test_validation_insert_policy_foundation(pg, work, monkeypatch, case):
    step = _prepared_step(pg, work)
    # Change the fixture's registered intent consistently; no handler runs.
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        if case != "wrong_action":
            c.execute(text("UPDATE work_plan_revisions SET intended_action_type='VALIDATE_INVOICE' WHERE id=:id"), {"id": step.plan.id})
            c.execute(text("UPDATE employee_actions SET action_type='VALIDATE_INVOICE' WHERE id=:id"), {"id": step.action.id})
        if case == "expired_run":
            c.execute(text("UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id"), {"id": step.job.id})
    invoice, version = (work.invoice, work.version)
    if case == "unrelated_invoice":
        invoice, version = _unrelated_invoice(pg, work)
    if case == "null_version":
        version = None
    with _worker(pg, work, monkeypatch) as db:
        statement = text("INSERT INTO invoice_validations (id,organization_id,invoice_id,source_invoice_version_id,"
                         "passed_checks,failed_checks,warnings) VALUES (:id,:org,:invoice,:version,'[]','[]','[]')")
        parameters = {"id":uuid4(), "org":work.org, "invoice":invoice, "version":version}
        if case == "valid":
            db.execute(statement, parameters)
            assert db.scalar(select(InvoiceValidation.id).where(InvoiceValidation.id == parameters["id"])) == parameters["id"]
        else:
            with pytest.raises(DBAPIError) as error, db.begin_nested():
                db.execute(statement, parameters)
            assert error.value.orig.sqlstate == "42501"
        db.rollback()


@pytest.mark.parametrize("case", ["valid", "human", "other_service", "same_tenant_service", "wrong_employee", "missing_actor"])
def test_audit_insert_attribution_foundation(pg, work, monkeypatch, case):
    step = _prepared_step(pg, work)
    service, employee, user = pg.ids["service_a"], work.employee, None
    metadata = {"actor_type":"AI_EMPLOYEE"}
    extra_service = None
    if case == "human":
        user, metadata = work.user, {"actor_type":"HUMAN"}
    if case == "other_service":
        service = pg.ids["service_b"]
    if case == "missing_actor":
        metadata = {}
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        if case == "same_tenant_service":
            extra_service = service = uuid4()
            c.execute(text("INSERT INTO service_identities (id,organization_id,database_role_name,purpose,status) "
                           "VALUES (:id,:org,'ap_employee_worker_test_unmapped','AP_WORK_ITEM_STEP','ACTIVE')"),
                      {"id":service, "org":work.org})
        if case == "wrong_employee":
            employee = uuid4()
            c.execute(text("INSERT INTO employees (id,organization_id,name,employee_type,status) "
                           "VALUES (:id,:org,'Other','ACCOUNTS_PAYABLE','ACTIVE')"), {"id":employee, "org":work.org})
    try:
        with _worker(pg, work, monkeypatch) as db:
            statement = text("INSERT INTO audit_events (id,organization_id,actor_user_id,actor_service_identity_id,actor_employee_id,"
                             "event_type,entity_type,entity_id,metadata) VALUES (:id,:org,:user,:service,:employee,"
                             "'employee.action_started','employee_action',:action,CAST(:metadata AS json))")
            parameters = {"id":uuid4(), "org":work.org, "user":user, "service":service, "employee":employee,
                          "action":step.action.id, "metadata":json.dumps(metadata)}
            if case == "valid":
                db.execute(statement, parameters)
            else:
                with pytest.raises(DBAPIError) as error, db.begin_nested():
                    db.execute(statement, parameters)
                assert error.value.orig.sqlstate == "42501"
            db.rollback()
    finally:
        if extra_service:
            with pg.migration.begin() as c:
                c.execute(text("DELETE FROM service_identities WHERE id=:id"), {"id":extra_service})


@pytest.mark.parametrize("case", ["valid", "unrelated_invoice", "wrong_action", "resolved"])
def test_exception_insert_policy_foundation(pg, work, monkeypatch, case):
    step = _prepared_step(pg, work)
    output = {"invoice_id":str(work.invoice), "source_invoice_version_id":str(work.version), "duplicate_found":True}
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        c.execute(text("UPDATE employee_actions SET status='COMPLETED',output_data=CAST(:output AS json) WHERE id=:id"),
                  {"id":step.action.id, "output":json.dumps(output)})
    invoice = work.invoice
    if case == "unrelated_invoice":
        invoice, _ = _unrelated_invoice(pg, work)
    evidence = {"action_id":str(step.action.id if case != "wrong_action" else uuid4()), "invoice_id":str(invoice)}
    with _worker(pg, work, monkeypatch) as db:
        statement = text("INSERT INTO ap_exceptions (id,organization_id,work_item_id,invoice_id,exception_type,severity,status,"
                         "detected_by,description,evidence) VALUES (:id,:org,:work,:invoice,'DUPLICATE','HIGH',:status,"
                         "'employee_action:CHECK_DUPLICATE','Fixture evidence',CAST(:evidence AS json))")
        parameters = {"id":uuid4(), "org":work.org, "work":work.work, "invoice":invoice,
                      "status":"RESOLVED" if case == "resolved" else "OPEN", "evidence":json.dumps(evidence)}
        if case == "valid":
            from app.services.employee_decisioning import _get_existing_open_exception
            from app.domain.enums import ExceptionSeverity, ExceptionStatus, ExceptionType
            exception = APException(
                organization_id=work.org, work_item_id=work.work, invoice_id=invoice,
                exception_type=ExceptionType.DUPLICATE, severity=ExceptionSeverity.HIGH,
                status=ExceptionStatus.OPEN, detected_by="employee_action:CHECK_DUPLICATE",
                description="Fixture evidence", evidence=evidence,
            )
            db.add(exception)
            db.flush()
            assert exception.id is not None and exception.opened_at is not None
            found = _get_existing_open_exception(db, organization_id=work.org,
                work_item_id=work.work, exception_type=ExceptionType.DUPLICATE)
            assert found.id == exception.id and found.exception_type == ExceptionType.DUPLICATE
        else:
            with pytest.raises(DBAPIError) as error, db.begin_nested():
                db.execute(statement, parameters)
            assert error.value.orig.sqlstate == "42501"
        db.rollback()


def test_mutable_columns_immutable_columns_and_terminal_history(pg, work, monkeypatch):
    step = _prepared_step(pg, work)
    with _worker(pg, work, monkeypatch) as db:
        for table, id_, assignments in (
            ("ap_work_items", work.work, "status='WORKING',assigned_at=clock_timestamp(),started_at=clock_timestamp(),updated_at=clock_timestamp()"),
            ("ap_tasks", step.task.id, "status='WORKING',result_data='{}',started_at=clock_timestamp(),completed_at=NULL,updated_at=clock_timestamp()"),
            ("employee_actions", step.action.id, "status='RUNNING',output_data='{}',error_message=NULL,policy_evaluation='{}',permission_evaluation='{}',"
             "gate_decision='ALLOWED',gate_checked_at=clock_timestamp(),gate_service_identity_id=:service,started_at=clock_timestamp(),completed_at=NULL,updated_at=clock_timestamp()"),
        ):
            assert db.execute(text(f"UPDATE {table} SET {assignments} WHERE id=:id"),
                              {"id":id_, "service":pg.ids["service_a"]}).rowcount == 1
            # Every mapped column outside the exact UPDATE contract is denied,
            # even a no-op assignment to the same immutable value.
            for column in {entry["name"] for entry in inspect(pg.migration).get_columns(table)} - CONTRACT_UPDATE[table]:
                with pytest.raises(DBAPIError) as error, db.begin_nested():
                    db.execute(text(f"UPDATE {table} SET {column}={column} WHERE id=:id"), {"id":id_})
                assert error.value.orig.sqlstate == "42501"
        with pytest.raises(DBAPIError), db.begin_nested():
            db.execute(text("UPDATE ap_work_items SET status='READY_FOR_PAYMENT' WHERE id=:id"), {"id":work.work})
        assert db.execute(text("UPDATE ap_tasks SET status='COMPLETED' WHERE id=:id"), {"id":step.task.id}).rowcount == 1
        assert db.execute(text("UPDATE ap_tasks SET result_data='{}' WHERE id=:id"), {"id":step.task.id}).rowcount == 0
        assert db.execute(text("UPDATE employee_actions SET status='COMPLETED' WHERE id=:id"), {"id":step.action.id}).rowcount == 1
        assert db.execute(text("UPDATE employee_actions SET output_data='{}' WHERE id=:id"), {"id":step.action.id}).rowcount == 0
        db.rollback()


def test_legacy_unversioned_output_is_not_controlled_ordering_proof(pg, work):
    _assign(pg, work)
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        c.execute(text("INSERT INTO employee_actions (id,organization_id,employee_id,work_item_id,action_type,status,output_data) "
                       "VALUES (:id,:org,:employee,:work,'CHECK_DUPLICATE','COMPLETED',CAST(:output AS json))"),
                  {**vars(work), "id":uuid4(), "output":json.dumps({"invoice_id":str(work.invoice),
                   "source_invoice_version_id":str(work.version), "duplicate_found":False})})
    with _api(pg, work) as db:
        assert _enqueue(db, work).action.action_type == "CHECK_DUPLICATE"
        db.rollback()


def test_mutable_duplicate_output_cannot_certify_controlled_validation(pg, work):
    step = _prepared_step(pg, work)
    output = {
        "executed": True, "action_type": "CHECK_DUPLICATE", "invoice_id": str(work.invoice),
        "source_invoice_version_id": str(work.version), "invoice_number": None,
        "vendor_id": str(work.vendor), "outcome": "passed", "duplicate_found": False,
        "check": {"code": "duplicate_invoice", "outcome": "passed", "message": "Fixture proof"},
    }
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        c.execute(text("UPDATE employee_actions SET status='COMPLETED',output_data=CAST(:output AS json) WHERE id=:id"),
                  {"id": step.action.id, "output": json.dumps(output)})
        c.execute(text("UPDATE ap_tasks SET status='COMPLETED' WHERE id=:id"), {"id": step.task.id})
        c.execute(text("UPDATE background_job_runs SET finished_at=clock_timestamp(),outcome='COMPLETED' WHERE job_id=:id"),
                  {"id": step.job.id})
        c.execute(text("UPDATE background_jobs SET status='COMPLETED',lease_owner=NULL,lease_expires_at=NULL WHERE id=:id"),
                  {"id": step.job.id})
    with _api(pg, work) as db:
        before = _durable_counts(db, work)
        next_step = _enqueue(db, work)
        # Corrected head requires protected execution. Even a versioned,
        # completed legacy projection is not a certified duplicate clearance.
        # The positive ordering case now uses actual Worker A execution in the
        # corrected execution suite, and verifies the exact prerequisite Run.
        assert next_step.action.action_type == "CHECK_DUPLICATE"
        assert next_step.plan.revision_number == 2
        assert next_step.action.capability_assignment_id == step.action.capability_assignment_id
        db.commit()
        after = _durable_counts(db, work)
        assert {table: after[table] - count for table, count in before.items()} == {
            "work_plan_revisions": 1, "ap_tasks": 1, "employee_actions": 1,
            "background_jobs": 1, "audit_events": 2,
        }
        repeated = _enqueue(db, work)
        assert repeated.reused and repeated.plan.id == next_step.plan.id
        db.commit()
        assert _durable_counts(db, work) == after
    malformed = {**output, "outcome": "failed"}
    with pytest.raises(ValueError):
        registered_employee_action("CHECK_DUPLICATE", 1).result_model.model_validate(malformed)


@pytest.mark.parametrize("missing", ["action", "task", "job"])
def test_incomplete_active_relationship_fails_closed_without_new_plan(pg, work, missing):
    _assign(pg, work)
    with _api(pg, work) as db:
        step = _enqueue(db, work)
        db.commit()
    table, id_, status = {
        "action": ("employee_actions", step.action.id, "COMPLETED"),
        "task": ("ap_tasks", step.task.id, "COMPLETED"),
        "job": ("background_jobs", step.job.id, "CANCELLED"),
    }[missing]
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        c.execute(text(f"UPDATE {table} SET status=:status WHERE id=:id"), {"status": status, "id": id_})
    with _api(pg, work) as db:
        _assert_enqueue_rejected_without_writes(db, work)
        assert list(db.scalars(select(WorkPlanRevision.id).where(WorkPlanRevision.work_item_id == work.work))) == [step.plan.id]


def test_narrow_worker_validation_queries_and_inserted_orm_rows(pg, work, monkeypatch):
    from app.validation.invoice import validate_invoice, persist_validation_result
    step = _prepared_step(pg, work)
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        c.execute(text("UPDATE work_plan_revisions SET intended_action_type='VALIDATE_INVOICE' WHERE id=:id"), {"id": step.plan.id})
        c.execute(text("UPDATE employee_actions SET action_type='VALIDATE_INVOICE' WHERE id=:id"), {"id": step.action.id})
    with _worker(pg, work, monkeypatch) as db:
        invoice, version = db.get(Invoice, work.invoice), db.get(InvoiceVersion, work.version)
        result = validate_invoice(db, invoice, version)
        assert any(check.code == "vendor_organization" for check in result.passed_checks)
        validation = persist_validation_result(db, invoice=invoice, current_version=version, result=result)
        assert validation.id is not None and validation.performed_at is not None
        db.rollback()


def test_worker_tenant_ceiling_blocks_every_new_insert_authority(pg, work, monkeypatch):
    with _worker(pg, work, monkeypatch) as db:
        for statement in (
            "INSERT INTO invoice_validations (id,organization_id,invoice_id) VALUES (:id,:org,:invoice)",
            "INSERT INTO ap_exceptions (id,organization_id,work_item_id,invoice_id,exception_type,severity,description) "
            "VALUES (:id,:org,:work,:invoice,'DUPLICATE','HIGH','Fixture')",
            "INSERT INTO audit_events (id,organization_id,event_type,entity_type,entity_id) "
            "VALUES (:id,:org,'employee.action_started','employee_action',:work)",
        ):
            with pytest.raises(DBAPIError) as error, db.begin_nested():
                db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(pg.ids["b"])})
                assert db.scalar(text("SELECT current_setting('app.current_organization_id')")) == str(pg.ids["b"])
                db.execute(text(statement), {"id": uuid4(), "org": pg.ids["b"], "invoice": work.invoice, "work": work.work})
            assert error.value.orig.sqlstate == "42501"
        db.rollback()


@pytest.mark.parametrize("action_status,task_status,job_status", [
    ("FAILED", "FAILED", "DEAD_LETTER"),
    ("FAILED", "FAILED", "FAILED_TECHNICAL"),
    ("BLOCKED", "CANCELLED", "CANCELLED"),
    ("FAILED", "FAILED", "COMPLETED"),
    ("COMPLETED", "CANCELLED", "COMPLETED"),
    ("COMPLETED", "COMPLETED", "DEAD_LETTER"),
    ("COMPLETED", "COMPLETED", "CANCELLED"),
])
def test_terminal_failure_cannot_manufacture_new_retry_budget(pg, work, action_status, task_status, job_status):
    step = _prepared_step(pg, work)
    failure = {"kind": "TECHNICAL", "code": "EXECUTION_ERROR"}
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        c.execute(text("UPDATE employee_actions SET status=:status WHERE id=:id"),
                  {"id": step.action.id, "status": action_status})
        c.execute(text("UPDATE ap_tasks SET status=:status WHERE id=:id"),
                  {"id": step.task.id, "status": task_status})
        # Fixture state, not execution orchestration: close the existing attempt
        # and preserve its original job ID/key/budget. Leave WorkItem NEW to
        # reproduce the pre-projection failure reported by independent review.
        c.execute(text("UPDATE background_job_runs SET finished_at=clock_timestamp(),outcome=:outcome,"
                       "failure=CAST(:failure AS jsonb) WHERE job_id=:id"),
                  {"id": step.job.id, "outcome": "COMPLETED" if job_status == "COMPLETED" else "FAILED_TECHNICAL",
                   "failure": None if job_status == "COMPLETED" else json.dumps(failure)})
        c.execute(text("UPDATE background_jobs SET status=:status,lease_owner=NULL,lease_expires_at=NULL,"
                       "last_failure=CAST(:failure AS jsonb) WHERE id=:id"),
                  {"id": step.job.id, "status": job_status,
                   "failure": None if job_status == "COMPLETED" else json.dumps(failure)})
    with _api(pg, work) as db:
        job = db.get(BackgroundJob, step.job.id)
        original_budget = (job.id, job.idempotency_key, job.max_attempts, job.attempt_count)
        for _ in range(2):
            _assert_enqueue_rejected_without_writes(db, work, match="requires explicit recovery")
        db.refresh(job)
        assert (job.id, job.idempotency_key, job.max_attempts, job.attempt_count) == original_budget


@pytest.mark.parametrize("extra_kind,extra_status", [
    ("task", "COMPLETED"), ("task", "FAILED"), ("task", "CANCELLED"),
    ("action", "COMPLETED"), ("action", "FAILED"), ("action", "BLOCKED"),
])
def test_active_plan_with_extra_terminal_row_fails_complete_cardinality(pg, work, extra_kind, extra_status):
    _assign(pg, work)
    with _api(pg, work) as db:
        step = _enqueue(db, work)
        db.commit()
        if extra_kind == "task":
            extra = APTask(
                organization_id=work.org, work_item_id=work.work, employee_id=work.employee,
                plan_revision_id=step.plan.id, task_type=step.task.task_type, status=extra_status,
                input_data=step.task.input_data,
            )
        else:
            extra = EmployeeAction(
                organization_id=work.org, work_item_id=work.work, employee_id=work.employee,
                plan_revision_id=step.plan.id, task_id=step.task.id, action_type=step.action.action_type,
                action_version=1, status=extra_status, background_job_id=step.job.id,
                capability_assignment_id=step.action.capability_assignment_id, input_data=step.action.input_data,
            )
        db.add(extra)
        db.commit()
        _assert_enqueue_rejected_without_writes(db, work, match="ambiguous accepted plan")


@pytest.mark.parametrize("malformation", ["zero_step", "zero_action", "zero_task", "zero_job", "wrong_task_link",
                                        "wrong_employee", "wrong_job_payload", "wrong_job_correlation"])
def test_malformed_complete_plan_relationship_fails_without_writes(pg, work, malformation):
    _assign(pg, work)
    with _api(pg, work) as db:
        step = _enqueue(db, work)
        db.commit()
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        if malformation == "zero_step":
            c.execute(text("DELETE FROM employee_actions WHERE id=:id"), {"id": step.action.id})
            c.execute(text("DELETE FROM ap_tasks WHERE id=:id"), {"id": step.task.id})
            c.execute(text("DELETE FROM background_jobs WHERE id=:id"), {"id": step.job.id})
        elif malformation == "zero_action":
            c.execute(text("DELETE FROM employee_actions WHERE id=:id"), {"id": step.action.id})
        elif malformation == "zero_task":
            c.execute(text("UPDATE employee_actions SET task_id=NULL WHERE id=:id"), {"id": step.action.id})
            c.execute(text("DELETE FROM ap_tasks WHERE id=:id"), {"id": step.task.id})
        elif malformation == "zero_job":
            c.execute(text("UPDATE employee_actions SET background_job_id=NULL WHERE id=:id"), {"id": step.action.id})
            c.execute(text("DELETE FROM background_jobs WHERE id=:id"), {"id": step.job.id})
        elif malformation == "wrong_task_link":
            task_id = uuid4()
            c.execute(APTask.__table__.insert().values(
                id=task_id, organization_id=work.org, work_item_id=work.work,
                employee_id=work.employee, task_type="DUPLICATE_CHECK", status="COMPLETED",
            ))
            c.execute(text("UPDATE employee_actions SET task_id=:task WHERE id=:id"),
                      {"id": step.action.id, "task": task_id})
        elif malformation == "wrong_employee":
            employee_id = uuid4()
            c.execute(text("INSERT INTO employees (id,organization_id,name,employee_type,status) "
                           "VALUES (:id,:org,'Other fixture','ACCOUNTS_PAYABLE','ACTIVE')"),
                      {"id": employee_id, "org": work.org})
            c.execute(text("UPDATE ap_tasks SET employee_id=:employee WHERE id=:id"),
                      {"id": step.task.id, "employee": employee_id})
        elif malformation == "wrong_job_payload":
            c.execute(text("UPDATE background_jobs SET payload='{}' WHERE id=:id"), {"id": step.job.id})
        elif malformation == "wrong_job_correlation":
            c.execute(text("UPDATE background_jobs SET correlation_id=:correlation WHERE id=:id"),
                      {"id": step.job.id, "correlation": uuid4()})
    with _api(pg, work) as db:
        _assert_enqueue_rejected_without_writes(db, work)
