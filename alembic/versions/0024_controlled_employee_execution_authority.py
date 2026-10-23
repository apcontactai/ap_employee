"""Minimum authority for controlled deterministic Employee execution.

Revision ID: 0024_controlled_employee_execution_authority
Revises: 0023_controlled_employee_runtime

No records, columns, or relationship cardinalities are changed.
"""
from alembic import op
import sqlalchemy as sa

revision = "0024_controlled_employee_execution_authority"
down_revision = "0023_controlled_employee_runtime"
branch_labels = None
depends_on = None

WORKER = "ap_employee_worker"
API = "ap_employee_user"
MIGRATION = "ap_employee_migration"
BASE_SELECT = (
    "service_identities", "employee_capability_assignments", "work_plan_revisions",
    "employees", "ap_work_items", "ap_tasks", "employee_actions", "invoices",
    "invoice_versions", "invoice_validations", "background_jobs", "background_job_runs",
)
BASE_UPDATE = {
    "background_jobs": ("status", "attempt_count", "lease_owner", "lease_expires_at",
                        "updated_at", "last_failure", "run_after"),
    "background_job_runs": ("finished_at", "outcome", "failure"),
}
NEW_SELECT = {
    "vendors": ("id", "organization_id"),
    "ap_exceptions": ("id", "organization_id", "work_item_id", "invoice_id",
                      "exception_type", "status", "detected_by", "evidence",
                      "opened_at", "created_at", "updated_at"),
    "organization_memberships": ("id", "organization_id", "user_id", "status"),
    "legal_entities": ("id", "organization_id", "status"),
    "audit_events": ("id", "organization_id", "actor_user_id", "actor_service_identity_id",
                     "actor_employee_id", "event_type", "entity_type", "entity_id",
                     "metadata", "occurred_at"),
}
NEW_INSERT = ("invoice_validations", "ap_exceptions", "audit_events")
NEW_UPDATE = {
    "ap_work_items": ("status", "assigned_at", "started_at", "updated_at"),
    "ap_tasks": ("status", "result_data", "started_at", "completed_at", "updated_at"),
    "employee_actions": ("status", "output_data", "error_message", "policy_evaluation",
                         "permission_evaluation", "gate_decision", "gate_checked_at",
                         "gate_service_identity_id", "started_at", "completed_at", "updated_at"),
    "invoices": ("updated_at",),
    "employees": ("updated_at",),
}
NEW_RLS = ("organization_memberships", "legal_entities", "audit_events")


def _postgresql():
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError("0024 controlled execution authority requires PostgreSQL.")


def _baseline():
    """Compare actual ACLs, including individual LOGIN ACLs, to accepted 0023."""
    bind = op.get_bind()
    roles = bind.execute(sa.text(
        "SELECT oid, rolname, rolcanlogin, rolinherit, rolsuper, rolcreatedb, "
        "rolcreaterole, rolreplication, rolbypassrls FROM pg_roles "
        "WHERE rolname=:role"
    ), {"role": WORKER}).one_or_none()
    if roles is None or tuple(roles[2:]) != (False, False, False, False, False, False, False):
        raise RuntimeError("0024 requires the accepted restricted NOLOGIN worker group.")
    members = bind.execute(sa.text(
        "SELECT r.oid, r.rolname, r.rolcanlogin, r.rolinherit, r.rolsuper, r.rolcreatedb, "
        "r.rolcreaterole, r.rolreplication, r.rolbypassrls, m.admin_option "
        "FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE m.roleid=:oid"
    ), {"oid": roles.oid}).all()
    for member in members:
        if tuple(member[2:]) != (True, True, False, False, False, False, False, False):
            raise RuntimeError("0024 worker LOGIN authority is contaminated.")
    for principal in [roles, *members]:
        oid = principal.oid
        memberships = bind.scalar(sa.text(
            "SELECT count(*) FROM pg_auth_members WHERE member=:oid"
        ), {"oid": oid})
        if memberships != (0 if oid == roles.oid else 1):
            raise RuntimeError("0024 worker memberships differ from accepted 0023.")
        unsafe_queries = (
            "SELECT EXISTS (SELECT 1 FROM pg_database WHERE datdba=:oid)",
            "SELECT has_schema_privilege(CAST(:oid AS oid), 'public', 'CREATE')",
            "SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspowner=:oid)",
            "SELECT EXISTS (SELECT 1 FROM pg_class WHERE relowner=:oid)",
            "SELECT EXISTS (SELECT 1 FROM pg_proc WHERE proowner=:oid)",
            "SELECT EXISTS (SELECT 1 FROM pg_default_acl d, LATERAL aclexplode(d.defaclacl) a "
            "WHERE a.grantee=:oid)",
            "SELECT EXISTS (SELECT 1 FROM pg_proc p, LATERAL aclexplode(p.proacl) a "
            "WHERE a.grantee=:oid)",
            "SELECT EXISTS (SELECT 1 FROM pg_database d, LATERAL aclexplode(d.datacl) a "
            "WHERE a.grantee=:oid AND (a.is_grantable OR a.privilege_type<>'CONNECT' "
            "OR d.datname<>current_database()))",
        )
        if any(bind.scalar(sa.text(q), {"oid": oid}) for q in unsafe_queries):
            raise RuntimeError("0024 worker has unexpected ownership or administration authority.")
        table_acl = set(bind.execute(sa.text(
            "SELECT n.nspname, c.relname, a.privilege_type, a.is_grantable "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace, "
            "LATERAL aclexplode(c.relacl) a WHERE a.grantee=:oid"
        ), {"oid": oid}).all())
        expected = {( "public", table, "SELECT", False) for table in BASE_SELECT}
        expected.add(("public", "background_job_runs", "INSERT", False))
        if table_acl != (expected if oid == roles.oid else set()):
            raise RuntimeError("0024 table grants differ from accepted 0023.")
        column_acl = set(bind.execute(sa.text(
            "SELECT n.nspname, c.relname, col.attname, a.privilege_type, a.is_grantable "
            "FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid "
            "JOIN pg_namespace n ON n.oid=c.relnamespace, LATERAL aclexplode(col.attacl) a "
            "WHERE a.grantee=:oid"
        ), {"oid": oid}).all())
        expected_columns = {("public", table, column, "UPDATE", False)
                            for table, columns in BASE_UPDATE.items() for column in columns}
        if column_acl != (expected_columns if oid == roles.oid else set()):
            raise RuntimeError("0024 column grants differ from accepted 0023.")
        schema_acl = set(bind.execute(sa.text(
            "SELECT n.nspname, a.privilege_type, a.is_grantable FROM pg_namespace n, "
            "LATERAL aclexplode(n.nspacl) a WHERE a.grantee=:oid"
        ), {"oid": oid}).all())
        if schema_acl != ({("public", "USAGE", False)} if oid == roles.oid else set()):
            raise RuntimeError("0024 schema grants differ from accepted 0023.")
        if oid == roles.oid and bind.scalar(sa.text(
            "SELECT EXISTS (SELECT 1 FROM pg_database d, LATERAL aclexplode(d.datacl) a "
            "WHERE a.grantee=:oid)"
        ), {"oid": oid}):
            raise RuntimeError("0024 NOLOGIN worker group has unexpected database grants.")
    for acl in ("c.relacl", "col.attacl"):
        relations = ("pg_class c" if acl == "c.relacl" else
                     "pg_attribute col JOIN pg_class c ON c.oid=col.attrelid")
        if bind.scalar(sa.text(
            f"SELECT EXISTS (SELECT 1 FROM {relations} JOIN pg_namespace n "
            f"ON n.oid=c.relnamespace, LATERAL aclexplode({acl}) a "
            "WHERE n.nspname='public' AND a.grantee=0)"
        )):
            raise RuntimeError("0024 PUBLIC application grants are contaminated.")


def _tenant(table):
    return (f"{table}.organization_id = "
            "NULLIF(current_setting('app.current_organization_id', true), '')::uuid")


def _identity(table):
    return (f"{table}.organization_id = (SELECT s.organization_id FROM service_identities s "
            "WHERE s.database_role_name=session_user AND s.status='ACTIVE' "
            "AND s.purpose='AP_WORK_ITEM_STEP')")


def _service_id():
    return ("(SELECT s.id FROM service_identities s WHERE s.database_role_name=session_user "
            "AND s.status='ACTIVE' AND s.purpose='AP_WORK_ITEM_STEP')")


def _policy(table, name, command, *, using=None, check=None, restrictive=True, role=WORKER):
    sql = (f'CREATE POLICY "{name}" ON public."{table}" AS '
           f'{"RESTRICTIVE" if restrictive else "PERMISSIVE"} FOR {command} TO {role}')
    if using is not None:
        sql += f" USING ({using})"
    if check is not None:
        sql += f" WITH CHECK ({check})"
    op.execute(sql)


# SELECT subqueries here use only SELECT policies; UPDATE policies never make
# another table's SELECT depend on its execution UPDATE policy.
EXECUTION_FROM = """
    FROM employee_actions a
    JOIN ap_work_items w ON w.id=a.work_item_id AND w.organization_id=a.organization_id
      AND w.employee_id=a.employee_id
    JOIN work_plan_revisions p ON p.id=a.plan_revision_id AND p.organization_id=a.organization_id
      AND p.work_item_id=w.id AND p.invoice_id=w.invoice_id
    JOIN ap_tasks t ON t.id=a.task_id AND t.organization_id=a.organization_id
      AND t.work_item_id=w.id AND t.employee_id=a.employee_id AND t.plan_revision_id=p.id
    JOIN invoices i ON i.id=p.invoice_id AND i.organization_id=p.organization_id
    JOIN background_jobs j ON j.id=a.background_job_id AND j.organization_id=a.organization_id
      AND j.job_type='AP_WORK_ITEM_STEP' AND j.payload_version=1
      AND j.payload->>'work_item_id'=w.id::text AND j.correlation_id=p.correlation_id
    JOIN background_job_runs r ON r.job_id=j.id AND r.organization_id=j.organization_id
      AND r.attempt_number=j.attempt_count AND r.lease_owner=j.lease_owner
"""
EXECUTION_WHERE = f"""
    a.action_type=p.intended_action_type AND a.action_version=p.intended_action_version
    AND a.action_type IN ('CHECK_DUPLICATE', 'VALIDATE_INVOICE') AND a.action_version=1
    AND a.gate_service_identity_id={_service_id()} AND a.gate_checked_at IS NOT NULL
    AND j.status='RUNNING' AND j.lease_expires_at>clock_timestamp()
    AND r.finished_at IS NULL AND r.outcome IS NULL AND r.failure IS NULL
"""


def upgrade():
    _postgresql()
    _baseline()
    for table in NEW_RLS:
        # These tables previously had no RLS. Preserve existing API pre-tenant
        # discovery/auditing, while confining the new worker access separately.
        _policy(table, f"api_select_{table}", "SELECT", using="true",
                restrictive=False, role=API)
        if table == "audit_events":
            _policy(table, "api_insert_audit_events", "INSERT", check="true",
                    restrictive=False, role=API)
        _policy(table, f"migration_maintenance_{table}", "ALL", using="true", check="true",
                restrictive=False, role=MIGRATION)
        _policy(table, f"worker_select_{table}", "SELECT", using=_tenant(table), restrictive=False)
        if table == "audit_events":
            _policy(table, "worker_insert_audit_events", "INSERT",
                    check=_tenant(table), restrictive=False)
        op.execute(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE public."{table}" FORCE ROW LEVEL SECURITY')
    for table in NEW_SELECT:
        _policy(table, f"worker_tenant_{table}", "ALL", using=_identity(table), check=_identity(table))
    for table in ("invoices", "employees"):
        _policy(table, f"worker_lock_only_{table}", "UPDATE", using=_identity(table), check="false")

    own = _service_id()
    action_scope = """
        plan_revision_id IS NOT NULL AND action_version=1
        AND action_type IN ('CHECK_DUPLICATE', 'VALIDATE_INVOICE')
        AND task_id IS NOT NULL AND background_job_id IS NOT NULL
        AND capability_assignment_id IS NOT NULL
        AND EXISTS (
          SELECT 1 FROM ap_work_items w
          JOIN work_plan_revisions p ON p.work_item_id=w.id AND p.organization_id=w.organization_id
            AND p.invoice_id=w.invoice_id
          JOIN ap_tasks t ON t.plan_revision_id=p.id AND t.work_item_id=w.id
            AND t.organization_id=w.organization_id AND t.employee_id=w.employee_id
          JOIN background_jobs j ON j.organization_id=w.organization_id
            AND j.job_type='AP_WORK_ITEM_STEP' AND j.payload_version=1
            AND j.payload->>'work_item_id'=w.id::text AND j.correlation_id=p.correlation_id
          WHERE w.id=employee_actions.work_item_id
            AND w.organization_id=employee_actions.organization_id
            AND w.employee_id=employee_actions.employee_id
            AND p.id=employee_actions.plan_revision_id AND t.id=employee_actions.task_id
            AND j.id=employee_actions.background_job_id
            AND p.intended_action_type=employee_actions.action_type
            AND p.intended_action_version=employee_actions.action_version)
    """
    _policy("employee_actions", "worker_action_execution_update", "UPDATE",
            using=f"{action_scope} AND status IN ('PENDING', 'RUNNING') "
                  f"AND (gate_service_identity_id IS NULL OR gate_service_identity_id={own})",
            check=f"{action_scope} AND gate_service_identity_id={own} "
                  "AND gate_checked_at IS NOT NULL AND gate_decision IS NOT NULL "
                  "AND status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'BLOCKED')")
    for table, relation, states, old_states in (
        ("ap_work_items", "a.work_item_id=ap_work_items.id AND a.employee_id=ap_work_items.employee_id",
         "'WORKING', 'BLOCKED', 'FAILED_TECHNICAL'", "'NEW', 'WORKING', 'BLOCKED', 'FAILED_TECHNICAL'"),
        ("ap_tasks", "a.task_id=ap_tasks.id AND a.work_item_id=ap_tasks.work_item_id "
         "AND a.employee_id=ap_tasks.employee_id AND a.plan_revision_id=ap_tasks.plan_revision_id",
         "'WORKING', 'COMPLETED', 'FAILED', 'CANCELLED'", "'PENDING', 'WORKING'"),
    ):
        # A target-table subquery in an UPDATE policy recursively expands that
        # table's RLS. For Task updates, use the already-visible target fields.
        task_join = (" JOIN ap_tasks t ON t.plan_revision_id=p.id "
                     "AND t.organization_id=p.organization_id AND t.work_item_id=p.work_item_id "
                     if table == "ap_work_items" else " ")
        task_match = ("t.id=a.task_id AND t.employee_id=a.employee_id"
                      if table == "ap_work_items" else
                      "ap_tasks.plan_revision_id=p.id AND ap_tasks.work_item_id=p.work_item_id "
                      "AND ap_tasks.organization_id=p.organization_id")
        scope = (f"EXISTS (SELECT 1 FROM employee_actions a WHERE {relation} "
                 f"AND a.organization_id={table}.organization_id "
                 "AND a.plan_revision_id IS NOT NULL AND a.background_job_id IS NOT NULL "
                 "AND a.action_version=1 AND a.action_type IN ('CHECK_DUPLICATE','VALIDATE_INVOICE') "
                 f"AND EXISTS (SELECT 1 FROM work_plan_revisions p{task_join}"
                 "JOIN background_jobs j ON j.id=a.background_job_id AND j.organization_id=a.organization_id "
                 "AND j.job_type='AP_WORK_ITEM_STEP' AND j.payload_version=1 "
                 "AND j.payload->>'work_item_id'=a.work_item_id::text AND j.correlation_id=p.correlation_id "
                 "WHERE p.id=a.plan_revision_id AND p.organization_id=a.organization_id AND p.work_item_id=a.work_item_id "
                 "AND p.intended_action_type=a.action_type AND p.intended_action_version=a.action_version "
                 f"AND {task_match}) ")
        _policy(table, f"worker_{'work_item' if table == 'ap_work_items' else 'task'}_execution_update",
                "UPDATE", using=f"status IN ({old_states}) AND {scope} "
                f"AND (a.gate_service_identity_id IS NULL OR a.gate_service_identity_id={own}))",
                check=f"status IN ({states}) AND {scope} AND a.gate_service_identity_id={own})")

    validation_scope = f"""EXISTS (SELECT 1 {EXECUTION_FROM} WHERE {EXECUTION_WHERE}
        AND a.status='RUNNING' AND a.gate_decision='ALLOWED' AND a.action_type='VALIDATE_INVOICE'
        AND a.organization_id=invoice_validations.organization_id
        AND p.invoice_id=invoice_validations.invoice_id
        AND invoice_validations.source_invoice_version_id=p.source_invoice_version_id
        AND i.current_version_id=p.source_invoice_version_id)"""
    _policy("invoice_validations", "worker_validation_insert_scope", "INSERT", check=validation_scope)
    exception_scope = f"""status='OPEN' AND assigned_to_user_id IS NULL
        AND resolved_at IS NULL AND resolution IS NULL AND invoice_id IS NOT NULL
        AND EXISTS (SELECT 1 {EXECUTION_FROM} WHERE {EXECUTION_WHERE}
          AND a.status='COMPLETED' AND a.gate_decision='ALLOWED'
          AND a.organization_id=ap_exceptions.organization_id
          AND w.id=ap_exceptions.work_item_id AND p.invoice_id=ap_exceptions.invoice_id
          AND i.current_version_id=p.source_invoice_version_id
          AND a.output_data->>'source_invoice_version_id'=p.source_invoice_version_id::text
          AND a.output_data->>'invoice_id'=p.invoice_id::text
          AND ap_exceptions.evidence->>'action_id'=a.id::text
          AND ap_exceptions.evidence->>'invoice_id'=p.invoice_id::text
          AND ((a.action_type='CHECK_DUPLICATE'
            AND a.output_data::jsonb->'duplicate_found'='true'::jsonb
            AND ap_exceptions.exception_type='DUPLICATE'
            AND ap_exceptions.detected_by='employee_action:CHECK_DUPLICATE')
          OR (a.action_type='VALIDATE_INVOICE' AND a.output_data::jsonb->'is_valid'='false'::jsonb
            AND ap_exceptions.exception_type='SYSTEM'
            AND ap_exceptions.detected_by='employee_action:VALIDATE_INVOICE'
            AND ap_exceptions.evidence->>'validation_id'=a.output_data->>'validation_id'
            AND EXISTS (SELECT 1 FROM invoice_validations v WHERE v.id::text=a.output_data->>'validation_id'
              AND v.organization_id=a.organization_id AND v.invoice_id=p.invoice_id
              AND v.source_invoice_version_id=p.source_invoice_version_id))))"""
    _policy("ap_exceptions", "worker_exception_insert_scope", "INSERT", check=exception_scope)
    # Each event type is paired with its actual entity kind and Employee.
    audit_scope = f"""actor_user_id IS NULL AND actor_service_identity_id={own}
        AND actor_employee_id IS NOT NULL AND metadata->>'actor_type'='AI_EMPLOYEE'
        AND EXISTS (SELECT 1 {EXECUTION_FROM} WHERE {EXECUTION_WHERE}
          AND a.organization_id=audit_events.organization_id AND a.employee_id=audit_events.actor_employee_id
          AND ((audit_events.entity_type='employee_action' AND audit_events.entity_id=a.id
            AND audit_events.event_type IN ('employee.action_started','employee.action_completed',
              'employee.action_failed','employee.action_blocked'))
          OR (audit_events.entity_type='ap_task' AND audit_events.entity_id=t.id
            AND audit_events.event_type IN ('employee.task_started','employee.task_completed'))
          OR (audit_events.entity_type='ap_work_item' AND audit_events.entity_id=w.id
            AND audit_events.event_type='employee.work_item_started')
          OR (audit_events.entity_type='ap_exception' AND audit_events.event_type='employee.exception_created'
            AND EXISTS (SELECT 1 FROM ap_exceptions e WHERE e.id=audit_events.entity_id
              AND e.organization_id=a.organization_id AND e.work_item_id=w.id
              AND e.invoice_id=p.invoice_id AND e.evidence->>'action_id'=a.id::text))))"""
    _policy("audit_events", "worker_audit_attribution", "INSERT", check=audit_scope)
    for table, columns in NEW_SELECT.items():
        op.execute(f"GRANT SELECT ({', '.join(columns)}) ON public.{table} TO {WORKER}")
    for table in NEW_INSERT:
        op.execute(f"GRANT INSERT ON TABLE public.{table} TO {WORKER}")
    for table, columns in NEW_UPDATE.items():
        op.execute(f"GRANT UPDATE ({', '.join(columns)}) ON public.{table} TO {WORKER}")


def downgrade():
    _postgresql()
    # Revoke authority before removing its guards. History is never rewritten.
    for table, columns in NEW_UPDATE.items():
        op.execute(f"REVOKE UPDATE ({', '.join(columns)}) ON public.{table} FROM {WORKER}")
    for table in NEW_INSERT:
        op.execute(f"REVOKE INSERT ON TABLE public.{table} FROM {WORKER}")
    for table, columns in NEW_SELECT.items():
        op.execute(f"REVOKE SELECT ({', '.join(columns)}) ON public.{table} FROM {WORKER}")
    for table, name in (
        ("audit_events", "worker_audit_attribution"),
        ("ap_exceptions", "worker_exception_insert_scope"),
        ("invoice_validations", "worker_validation_insert_scope"),
        ("employee_actions", "worker_action_execution_update"),
        ("ap_tasks", "worker_task_execution_update"),
        ("ap_work_items", "worker_work_item_execution_update"),
        ("invoices", "worker_lock_only_invoices"),
        ("employees", "worker_lock_only_employees"),
    ):
        op.execute(f'DROP POLICY "{name}" ON public."{table}"')
    for table in NEW_SELECT:
        op.execute(f'DROP POLICY "worker_tenant_{table}" ON public."{table}"')
    for table in NEW_RLS:
        for name in (f"worker_select_{table}", f"api_select_{table}", f"migration_maintenance_{table}"):
            op.execute(f'DROP POLICY "{name}" ON public."{table}"')
        if table == "audit_events":
            op.execute("DROP POLICY worker_insert_audit_events ON public.audit_events")
            op.execute("DROP POLICY api_insert_audit_events ON public.audit_events")
        op.execute(f'ALTER TABLE public."{table}" NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE public."{table}" DISABLE ROW LEVEL SECURITY')
