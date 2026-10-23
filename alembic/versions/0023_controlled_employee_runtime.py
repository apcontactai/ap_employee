"""Tenant-safe authority and history foundation for controlled Employee work.

Revision ID: 0023_controlled_employee_runtime
Revises: 0022_background_job_retry_recovery
"""

from __future__ import annotations

from uuid import NAMESPACE_URL, uuid5

from alembic import op
import sqlalchemy as sa


revision = "0023_controlled_employee_runtime"
down_revision = "0022_background_job_retry_recovery"
branch_labels = None
depends_on = None

MIGRATION_ROLE = "ap_employee_migration"
API_ROLE = "ap_employee_user"
WORKER_ROLE = "ap_employee_worker"
TENANT_SETTING = "app.current_organization_id"
MANAGE_PERMISSION = "employee.capabilities.manage"
MANAGE_PERMISSION_ID = uuid5(NAMESPACE_URL, f"ap_employee.permission:{MANAGE_PERMISSION}")


def _require_postgresql() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError("0023_controlled_employee_runtime requires PostgreSQL.")


def _tenant_rls(table: str) -> None:
    expression = (
        "organization_id = "
        f"NULLIF(current_setting('{TENANT_SETTING}', true), '')::uuid"
    )
    op.execute(
        f'CREATE POLICY "tenant_isolation_{table}" ON "{table}" '
        f"USING ({expression}) WITH CHECK ({expression})"
    )
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')


WORKER_READ_TABLES = (
    "employee_capability_assignments", "work_plan_revisions", "employees",
    "ap_work_items", "ap_tasks", "employee_actions", "invoices",
    "invoice_versions", "invoice_validations", "background_jobs",
    "background_job_runs",
)


def _require_clean_worker_group() -> None:
    bind = op.get_bind()
    group_oid = bind.scalar(sa.text(
        "SELECT oid FROM pg_roles WHERE rolname = :name AND NOT rolcanlogin "
        "AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb "
        "AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls"
    ), {"name": WORKER_ROLE})
    if group_oid is None:
        raise RuntimeError("Provision restricted NOLOGIN ap_employee_worker before 0023.")
    checks = (
        "SELECT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = :oid)",
        "SELECT EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r "
        "ON r.oid=m.member WHERE m.roleid=:oid AND "
        "(NOT r.rolcanlogin OR NOT r.rolinherit OR r.rolsuper OR r.rolcreatedb "
        "OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls "
        "OR EXISTS (SELECT 1 FROM pg_database d WHERE d.datname=current_database() "
        "AND d.datdba=r.oid) OR has_schema_privilege(r.oid, 'public', 'CREATE') "
        "OR m.admin_option OR r.rolname IN ('ap_employee_user', "
        "'ap_employee_migration', 'postgres') OR "
        "(SELECT count(*) FROM pg_auth_members WHERE member=r.oid) <> 1))",
        "SELECT EXISTS (SELECT 1 FROM pg_database d WHERE d.datname=current_database() "
        "AND d.datdba=:oid)",
        "SELECT has_schema_privilege(CAST(:oid AS oid), 'public', 'CREATE')",
        "SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspowner = :oid "
        "AND nspname = 'public')",
        "SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n "
        "ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relowner=:oid)",
        "SELECT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n "
        "ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.proowner=:oid)",
        "SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n "
        "ON n.oid=c.relnamespace, LATERAL aclexplode(c.relacl) a "
        "WHERE n.nspname='public' AND a.grantee=:oid)",
        "SELECT EXISTS (SELECT 1 FROM pg_attribute col JOIN pg_class c "
        "ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace, "
        "LATERAL aclexplode(col.attacl) a WHERE n.nspname='public' "
        "AND a.grantee=:oid)",
        "SELECT EXISTS (SELECT 1 FROM pg_namespace n, "
        "LATERAL aclexplode(n.nspacl) a WHERE n.nspname='public' "
        "AND a.grantee=:oid)",
        "SELECT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n "
        "ON n.oid=p.pronamespace, LATERAL aclexplode(p.proacl) a "
        "WHERE n.nspname='public' AND a.grantee=:oid)",
        "SELECT EXISTS (SELECT 1 FROM pg_default_acl d, "
        "LATERAL aclexplode(d.defaclacl) a WHERE a.grantee=:oid)",
        "SELECT EXISTS (SELECT 1 FROM pg_database d, "
        "LATERAL aclexplode(d.datacl) a WHERE a.grantee=:oid)",
        "SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n "
        "ON n.oid=c.relnamespace, LATERAL aclexplode(c.relacl) a "
        "WHERE n.nspname='public' AND a.grantee=0)",
        "SELECT EXISTS (SELECT 1 FROM pg_attribute col JOIN pg_class c "
        "ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace, "
        "LATERAL aclexplode(col.attacl) a WHERE n.nspname='public' "
        "AND a.grantee=0)",
    )
    if any(bind.scalar(sa.text(query), {"oid": group_oid}) for query in checks):
        raise RuntimeError("Worker privilege group has pre-existing application authority.")


def _worker_tenant_policy(table: str) -> None:
    assignment = (
        "organization_id = (SELECT s.organization_id FROM service_identities s "
        "WHERE s.database_role_name = session_user AND s.status = 'ACTIVE' "
        "AND s.purpose = 'AP_WORK_ITEM_STEP')"
    )
    if table == "background_jobs":
        assignment += " AND job_type = 'AP_WORK_ITEM_STEP' AND payload_version = 1"
    if table == "background_job_runs":
        assignment += (
            " AND EXISTS (SELECT 1 FROM background_jobs j WHERE j.id = job_id "
            "AND j.organization_id = background_job_runs.organization_id "
            "AND j.job_type = 'AP_WORK_ITEM_STEP' AND j.payload_version = 1)"
        )
    op.execute(
        f'CREATE POLICY "worker_tenant_{table}" ON "{table}" '
        f"AS RESTRICTIVE FOR ALL TO {WORKER_ROLE} "
        f"USING ({assignment}) WITH CHECK ({assignment})"
    )


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    _require_postgresql()
    _require_clean_worker_group()

    # This metadata is read before tenant binding. It grants no business-table
    # access; deployment configuration fixes the identity and organization.
    op.create_table(
        "service_identities",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("database_role_name", sa.String(63), nullable=False, unique=True),
        sa.Column("purpose", sa.String(50), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"],
                                ondelete="RESTRICT"),
        sa.UniqueConstraint("id", "organization_id",
                            name="uq_service_identities_id_organization"),
        sa.CheckConstraint("length(trim(purpose)) > 0",
                           name="ck_service_identities_purpose"),
        sa.CheckConstraint("length(trim(database_role_name)) > 0",
                           name="ck_service_identities_database_role_name"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')",
                           name="ck_service_identities_status"),
    )
    op.execute("""
        CREATE FUNCTION guard_service_identity_assignment() RETURNS trigger
        LANGUAGE plpgsql AS $guard$
        DECLARE worker_oid oid;
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF (NEW.id, NEW.organization_id, NEW.database_role_name, NEW.purpose)
                   IS DISTINCT FROM
                   (OLD.id, OLD.organization_id, OLD.database_role_name, OLD.purpose)
                THEN
                    RAISE EXCEPTION 'Service identity assignment is immutable';
                END IF;
            END IF;
            IF TG_OP = 'INSERT' THEN
                SELECT oid INTO worker_oid FROM pg_roles
                WHERE rolname = NEW.database_role_name AND rolcanlogin AND rolinherit
                  AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole
                  AND NOT rolreplication AND NOT rolbypassrls;
                IF worker_oid IS NULL OR
                   (SELECT count(*) FROM pg_auth_members WHERE member = worker_oid) <> 1 OR
                   NOT EXISTS (
                       SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
                       WHERE m.member=worker_oid AND r.rolname='ap_employee_worker'
                         AND NOT m.admin_option
                   ) OR EXISTS (
                       SELECT 1 FROM pg_database d WHERE d.datname=current_database()
                         AND d.datdba=worker_oid
                   ) OR has_schema_privilege(worker_oid, 'public', 'CREATE') OR
                   EXISTS (
                       SELECT 1 FROM pg_database d WHERE d.datname=current_database()
                         AND d.datdba=(SELECT oid FROM pg_roles
                                       WHERE rolname='ap_employee_worker')
                   ) OR EXISTS (
                       SELECT 1 FROM pg_namespace n WHERE n.nspname='public'
                       AND n.nspowner=worker_oid
                   ) OR EXISTS (
                       SELECT 1 FROM pg_class c JOIN pg_namespace n
                       ON n.oid=c.relnamespace WHERE n.nspname='public'
                       AND c.relowner=worker_oid
                   ) OR EXISTS (
                       SELECT 1 FROM pg_proc p JOIN pg_namespace n
                       ON n.oid=p.pronamespace WHERE n.nspname='public'
                       AND p.proowner=worker_oid
                   ) OR EXISTS (
                       SELECT 1 FROM pg_class c JOIN pg_namespace n
                       ON n.oid=c.relnamespace, LATERAL aclexplode(c.relacl) a
                       WHERE n.nspname='public' AND a.grantee=worker_oid
                   ) OR EXISTS (
                       SELECT 1 FROM pg_attribute col JOIN pg_class c
                       ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,
                       LATERAL aclexplode(col.attacl) a
                       WHERE n.nspname='public' AND a.grantee=worker_oid
                   ) OR EXISTS (
                       SELECT 1 FROM pg_namespace n, LATERAL aclexplode(n.nspacl) a
                       WHERE n.nspname='public' AND a.grantee=worker_oid
                   ) OR EXISTS (
                       SELECT 1 FROM pg_proc p JOIN pg_namespace n
                       ON n.oid=p.pronamespace, LATERAL aclexplode(p.proacl) a
                       WHERE n.nspname='public' AND a.grantee=worker_oid
                   ) OR EXISTS (
                       SELECT 1 FROM pg_default_acl d,
                       LATERAL aclexplode(d.defaclacl) a WHERE a.grantee=worker_oid
                   ) OR EXISTS (
                       SELECT 1 FROM pg_database d,
                       LATERAL aclexplode(d.datacl) a
                       WHERE a.grantee=worker_oid AND d.datname<>current_database()
                   )
                THEN
                    RAISE EXCEPTION 'Service identity database principal is not restricted';
                END IF;
            END IF;
            RETURN NEW;
        END
        $guard$
    """)
    op.execute("""
        CREATE TRIGGER service_identity_assignment_immutable
        BEFORE INSERT OR UPDATE ON service_identities
        FOR EACH ROW EXECUTE FUNCTION guard_service_identity_assignment()
    """)
    op.execute("REVOKE ALL ON FUNCTION guard_service_identity_assignment() FROM PUBLIC")

    op.create_table(
        "employee_capability_assignments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("profile_key", sa.String(100), nullable=False),
        sa.Column("profile_version", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("changed_by_membership_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"],
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["employee_id", "organization_id"],
            ["employees.id", "employees.organization_id"],
            ondelete="RESTRICT", name="fk_capability_assignments_employee_organization",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_membership_id", "organization_id"],
            ["organization_memberships.id", "organization_memberships.organization_id"],
            ondelete="RESTRICT", name="fk_capability_assignments_membership_organization",
        ),
        sa.UniqueConstraint("id", "organization_id", "employee_id",
                            name="uq_capability_assignments_id_organization_employee"),
        sa.UniqueConstraint("employee_id", "revision_number",
                            name="uq_capability_assignments_employee_revision"),
        sa.CheckConstraint("revision_number >= 1", name="ck_capability_assignments_revision"),
        sa.CheckConstraint(
            "profile_key = 'AP_DETERMINISTIC_CHECKS' AND profile_version = 1",
            name="ck_capability_assignments_profile",
        ),
        sa.CheckConstraint("decision IN ('ASSIGNED', 'REVOKED')",
                           name="ck_capability_assignments_decision"),
    )
    op.create_index(
        "ix_capability_assignments_current", "employee_capability_assignments",
        ["organization_id", "employee_id", sa.text("revision_number DESC")],
    )

    op.create_unique_constraint(
        "uq_audit_events_id_organization", "audit_events", ["id", "organization_id"]
    )
    op.add_column("audit_events", sa.Column("actor_service_identity_id", sa.Uuid()))
    op.add_column("audit_events", sa.Column("actor_employee_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_audit_events_service_identity_organization", "audit_events",
        "service_identities", ["actor_service_identity_id", "organization_id"],
        ["id", "organization_id"], ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_audit_events_employee_organization", "audit_events", "employees",
        ["actor_employee_id", "organization_id"], ["id", "organization_id"],
        ondelete="RESTRICT",
    )

    op.create_unique_constraint(
        "uq_ap_work_items_id_organization_invoice", "ap_work_items",
        ["id", "organization_id", "invoice_id"],
    )
    op.create_table(
        "work_plan_revisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("work_item_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("source_invoice_version_id", sa.Uuid(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("planner_key", sa.String(100), nullable=False),
        sa.Column("planner_version", sa.Integer(), nullable=False),
        sa.Column("intended_action_type", sa.String(100), nullable=False),
        sa.Column("intended_action_version", sa.Integer(), nullable=False),
        sa.Column("initiating_membership_id", sa.Uuid(), nullable=False),
        sa.Column("authorization_audit_event_id", sa.Uuid(), nullable=False),
        sa.Column("correlation_id", sa.Uuid(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"],
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["work_item_id", "organization_id", "invoice_id"],
            ["ap_work_items.id", "ap_work_items.organization_id", "ap_work_items.invoice_id"],
            ondelete="RESTRICT", name="fk_work_plan_revisions_work_item_invoice",
        ),
        sa.ForeignKeyConstraint(
            ["source_invoice_version_id", "invoice_id", "organization_id"],
            ["invoice_versions.id", "invoice_versions.invoice_id", "invoice_versions.organization_id"],
            ondelete="RESTRICT", name="fk_work_plan_revisions_invoice_version",
        ),
        sa.ForeignKeyConstraint(
            ["initiating_membership_id", "organization_id"],
            ["organization_memberships.id", "organization_memberships.organization_id"],
            ondelete="RESTRICT", name="fk_work_plan_revisions_initiating_membership",
        ),
        sa.ForeignKeyConstraint(
            ["authorization_audit_event_id", "organization_id"],
            ["audit_events.id", "audit_events.organization_id"],
            ondelete="RESTRICT", name="fk_work_plan_revisions_authorization_audit",
        ),
        sa.UniqueConstraint("id", "organization_id", "work_item_id",
                            name="uq_work_plan_revisions_id_organization_work_item"),
        sa.UniqueConstraint("work_item_id", "revision_number",
                            name="uq_work_plan_revisions_work_item_revision"),
        sa.CheckConstraint("revision_number >= 1", name="ck_work_plan_revisions_revision"),
        sa.CheckConstraint(
            "planner_key = 'DETERMINISTIC_AP_STEP' AND planner_version = 1",
            name="ck_work_plan_revisions_planner",
        ),
        sa.CheckConstraint(
            "intended_action_type IN ('CHECK_DUPLICATE', 'VALIDATE_INVOICE') "
            "AND intended_action_version = 1",
            name="ck_work_plan_revisions_action",
        ),
    )
    op.create_index(
        "ix_work_plan_revisions_latest", "work_plan_revisions",
        ["organization_id", "work_item_id", sa.text("revision_number DESC")],
    )

    op.add_column("ap_tasks", sa.Column("plan_revision_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_ap_tasks_plan_revision_work_item", "ap_tasks", "work_plan_revisions",
        ["plan_revision_id", "organization_id", "work_item_id"],
        ["id", "organization_id", "work_item_id"], ondelete="RESTRICT",
    )
    for name, column in (
        ("plan_revision_id", sa.Uuid()),
        ("action_version", sa.Integer()),
        ("capability_assignment_id", sa.Uuid()),
        ("background_job_id", sa.Uuid()),
        ("gate_decision", sa.String(20)),
        ("gate_checked_at", sa.DateTime(timezone=True)),
        ("gate_service_identity_id", sa.Uuid()),
    ):
        op.add_column("employee_actions", sa.Column(name, column))
    op.create_check_constraint(
        "ck_employee_actions_action_version", "employee_actions",
        "action_version IS NULL OR action_version >= 1",
    )
    op.create_check_constraint(
        "ck_employee_actions_plan_version_pair", "employee_actions",
        "(plan_revision_id IS NULL AND action_version IS NULL) OR "
        "(plan_revision_id IS NOT NULL AND action_version IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_employee_actions_gate_decision", "employee_actions",
        "gate_decision IS NULL OR gate_decision IN ('ALLOWED', 'DENIED', 'STALE')",
    )
    op.create_check_constraint(
        "ck_employee_actions_gate_time", "employee_actions",
        "(gate_decision IS NULL AND gate_checked_at IS NULL) OR "
        "(gate_decision IS NOT NULL AND gate_checked_at IS NOT NULL)",
    )
    op.create_foreign_key(
        "fk_employee_actions_plan_revision_work_item", "employee_actions",
        "work_plan_revisions", ["plan_revision_id", "organization_id", "work_item_id"],
        ["id", "organization_id", "work_item_id"], ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_employee_actions_capability_assignment_employee", "employee_actions",
        "employee_capability_assignments",
        ["capability_assignment_id", "organization_id", "employee_id"],
        ["id", "organization_id", "employee_id"], ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_employee_actions_background_job_organization", "employee_actions",
        "background_jobs", ["background_job_id", "organization_id"],
        ["id", "organization_id"], ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_employee_actions_gate_service_organization", "employee_actions",
        "service_identities", ["gate_service_identity_id", "organization_id"],
        ["id", "organization_id"], ondelete="RESTRICT",
    )

    for table in ("service_identities", "employee_capability_assignments",
                  "work_plan_revisions"):
        op.execute(f'ALTER TABLE "{table}" OWNER TO {MIGRATION_ROLE}')
        op.execute(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM PUBLIC")
    op.execute(
        "CREATE POLICY migration_service_identity_maintenance ON service_identities "
        f"FOR ALL TO {MIGRATION_ROLE} USING (true) WITH CHECK (true)"
    )
    op.execute(
        "CREATE POLICY worker_own_service_identity ON service_identities "
        f"FOR SELECT TO {WORKER_ROLE} USING "
        "(database_role_name = session_user AND status = 'ACTIVE' "
        "AND purpose = 'AP_WORK_ITEM_STEP')"
    )
    op.execute("ALTER TABLE service_identities ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE service_identities FORCE ROW LEVEL SECURITY")
    for table in ("employee_capability_assignments", "work_plan_revisions"):
        _tenant_rls(table)
    for table in WORKER_READ_TABLES:
        _worker_tenant_policy(table)

    op.execute(f"GRANT USAGE ON SCHEMA public TO {WORKER_ROLE}")
    op.execute(f"GRANT SELECT ON TABLE service_identities TO {WORKER_ROLE}")
    for table in ("employee_capability_assignments", "work_plan_revisions"):
        op.execute(f"GRANT SELECT, INSERT ON TABLE {table} TO {API_ROLE}")
        op.execute(f"GRANT SELECT ON TABLE {table} TO {WORKER_ROLE}")
    op.execute(
        f"GRANT SELECT ON TABLE employees, ap_work_items, ap_tasks, "
        "employee_actions, invoices, invoice_versions, invoice_validations "
        f"TO {WORKER_ROLE}"
    )
    op.execute(f"GRANT SELECT ON TABLE background_jobs, background_job_runs TO {WORKER_ROLE}")
    op.execute(
        "GRANT UPDATE (status, attempt_count, lease_owner, lease_expires_at, "
        f"updated_at, last_failure, run_after) ON background_jobs TO {WORKER_ROLE}"
    )
    op.execute(f"GRANT INSERT ON TABLE background_job_runs TO {WORKER_ROLE}")
    op.execute(
        f"GRANT UPDATE (finished_at, outcome, failure) ON background_job_runs TO {WORKER_ROLE}"
    )
    for policy in ("runtime_open_job_run_insert", "runtime_close_job_run_once"):
        op.execute(
            f"ALTER POLICY {policy} ON background_job_runs TO {API_ROLE}, {WORKER_ROLE}"
        )

    op.execute(
        "INSERT INTO permissions (id, code) VALUES "
        f"('{MANAGE_PERMISSION_ID}', '{MANAGE_PERMISSION}')"
    )


def downgrade() -> None:
    _require_postgresql()
    bind = op.get_bind()
    if bind.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM service_identities)")):
        raise RuntimeError("Refusing 0023 downgrade with service identity history.")
    if bind.scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM role_permissions WHERE permission_id = :id)"
    ), {"id": MANAGE_PERMISSION_ID}):
        raise RuntimeError("Refusing 0023 downgrade with capability-management grants.")
    if bind.scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM audit_events "
        "WHERE actor_service_identity_id IS NOT NULL OR actor_employee_id IS NOT NULL)"
    )):
        raise RuntimeError("Refusing 0023 downgrade with controlled-runtime audit history.")
    try:
        for organization_id in bind.scalars(sa.text("SELECT id FROM organizations")):
            bind.execute(
                sa.text("SELECT set_config(:setting, :organization_id, true)"),
                {"setting": TENANT_SETTING, "organization_id": str(organization_id)},
            )
            checks = (
                "SELECT EXISTS (SELECT 1 FROM employee_capability_assignments)",
                "SELECT EXISTS (SELECT 1 FROM work_plan_revisions)",
                "SELECT EXISTS (SELECT 1 FROM ap_tasks WHERE plan_revision_id IS NOT NULL)",
                "SELECT EXISTS (SELECT 1 FROM employee_actions WHERE "
                "plan_revision_id IS NOT NULL OR action_version IS NOT NULL OR "
                "capability_assignment_id IS NOT NULL OR background_job_id IS NOT NULL OR "
                "gate_decision IS NOT NULL OR gate_checked_at IS NOT NULL OR "
                "gate_service_identity_id IS NOT NULL)",
                "SELECT EXISTS (SELECT 1 FROM ap_work_items "
                "WHERE status IN ('BLOCKED', 'FAILED_TECHNICAL'))",
            )
            if any(bind.scalar(sa.text(query)) for query in checks):
                raise RuntimeError("Refusing 0023 downgrade with controlled-runtime history.")
    finally:
        bind.execute(sa.text("SELECT set_config(:setting, '', true)"),
                     {"setting": TENANT_SETTING})

    bind.execute(sa.text("DELETE FROM permissions WHERE id = :id"),
                 {"id": MANAGE_PERMISSION_ID})
    for policy in ("runtime_open_job_run_insert", "runtime_close_job_run_once"):
        op.execute(f"ALTER POLICY {policy} ON background_job_runs TO {API_ROLE}")
    for table in reversed(WORKER_READ_TABLES):
        op.execute(f'DROP POLICY "worker_tenant_{table}" ON "{table}"')
    op.execute(
        f"REVOKE UPDATE (finished_at, outcome, failure) ON background_job_runs FROM {WORKER_ROLE}"
    )
    op.execute(f"REVOKE INSERT, SELECT ON background_job_runs FROM {WORKER_ROLE}")
    op.execute(
        "REVOKE UPDATE (status, attempt_count, lease_owner, lease_expires_at, "
        f"updated_at, last_failure, run_after) ON background_jobs FROM {WORKER_ROLE}"
    )
    op.execute(f"REVOKE SELECT ON background_jobs FROM {WORKER_ROLE}")
    op.execute(
        "REVOKE SELECT ON employees, ap_work_items, ap_tasks, employee_actions, "
        f"invoices, invoice_versions, invoice_validations FROM {WORKER_ROLE}"
    )
    for table in ("work_plan_revisions", "employee_capability_assignments"):
        op.execute(f"REVOKE SELECT ON {table} FROM {WORKER_ROLE}")
        op.execute(f"REVOKE SELECT, INSERT ON {table} FROM {API_ROLE}")
    op.execute(f"REVOKE SELECT ON service_identities FROM {WORKER_ROLE}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {WORKER_ROLE}")

    for name in (
        "fk_employee_actions_gate_service_organization",
        "fk_employee_actions_background_job_organization",
        "fk_employee_actions_capability_assignment_employee",
        "fk_employee_actions_plan_revision_work_item",
    ):
        op.drop_constraint(name, "employee_actions", type_="foreignkey")
    for name in (
        "ck_employee_actions_gate_time", "ck_employee_actions_gate_decision",
        "ck_employee_actions_plan_version_pair", "ck_employee_actions_action_version",
    ):
        op.drop_constraint(name, "employee_actions", type_="check")
    for name in (
        "gate_service_identity_id", "gate_checked_at", "gate_decision",
        "background_job_id", "capability_assignment_id", "action_version",
        "plan_revision_id",
    ):
        op.drop_column("employee_actions", name)
    op.drop_constraint("fk_ap_tasks_plan_revision_work_item", "ap_tasks", type_="foreignkey")
    op.drop_column("ap_tasks", "plan_revision_id")
    for table in ("work_plan_revisions", "employee_capability_assignments"):
        op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY "tenant_isolation_{table}" ON "{table}"')
        op.drop_table(table)
    op.drop_constraint("uq_ap_work_items_id_organization_invoice", "ap_work_items", type_="unique")
    op.drop_constraint("fk_audit_events_employee_organization", "audit_events", type_="foreignkey")
    op.drop_constraint("fk_audit_events_service_identity_organization", "audit_events", type_="foreignkey")
    op.drop_column("audit_events", "actor_employee_id")
    op.drop_column("audit_events", "actor_service_identity_id")
    op.drop_constraint("uq_audit_events_id_organization", "audit_events", type_="unique")
    op.execute("ALTER TABLE service_identities NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE service_identities DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY worker_own_service_identity ON service_identities")
    op.execute("DROP POLICY migration_service_identity_maintenance ON service_identities")
    op.drop_table("service_identities")
    op.execute("DROP FUNCTION guard_service_identity_assignment()")
