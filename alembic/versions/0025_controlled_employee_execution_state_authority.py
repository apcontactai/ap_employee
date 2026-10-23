"""Database-authoritative controlled execution; accepted 0023/0024 unchanged.

The descriptive filename is retained so unpublished 0025 is replaced in place.
"""
from pathlib import Path
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from app.db.transaction_id import FullTransactionId

revision = "0025_controlled_employee_database_execution"
down_revision = "0024_controlled_employee_execution_authority"
branch_labels = depends_on = None
OWNER = "ap_employee_execution_owner"
WORKER = "ap_employee_worker"
API = "ap_employee_user"
MIGRATION = "ap_employee_migration"
UPDATES = {
    "background_jobs": ("status", "attempt_count", "lease_owner", "lease_expires_at", "updated_at", "last_failure", "run_after"),
    "background_job_runs": ("finished_at", "outcome", "failure"),
    "ap_work_items": ("status", "assigned_at", "started_at", "updated_at"),
    "ap_tasks": ("status", "result_data", "started_at", "completed_at", "updated_at"),
    "employee_actions": ("status", "output_data", "error_message", "policy_evaluation", "permission_evaluation", "gate_decision", "gate_checked_at", "gate_service_identity_id", "started_at", "completed_at", "updated_at"),
    "invoices": ("updated_at",), "employees": ("updated_at",),
}
INSERTS = ("background_job_runs", "invoice_validations", "ap_exceptions", "audit_events")
READS = ("employee_capability_assignments", "work_plan_revisions", "employees", "ap_work_items", "ap_tasks", "employee_actions", "invoices", "invoice_versions", "invoice_validations", "background_jobs", "background_job_runs", "organization_memberships", "legal_entities", "audit_events", "ap_exceptions", "vendors")
PUBLIC_SIGNATURES = ("claim_next_step(integer)", "execute_claimed_step(uuid,uuid,integer,text,uuid)", "fail_claimed_step(uuid,uuid,integer,text,text)", "dispose_failed_step(uuid)", "recover_expired_step()")
SELECT_COLUMNS = {
    "vendors": ("id", "organization_id"),
    "ap_exceptions": ("id", "organization_id", "work_item_id", "invoice_id", "exception_type", "status", "detected_by", "evidence", "opened_at", "created_at", "updated_at"),
    "organization_memberships": ("id", "organization_id", "user_id", "status"),
    "legal_entities": ("id", "organization_id", "status"),
    "audit_events": ("id", "organization_id", "actor_user_id", "actor_service_identity_id", "actor_employee_id", "event_type", "entity_type", "entity_id", "metadata", "occurred_at"),
}


def _worker_baseline(b):
    group = b.scalar(sa.text("SELECT oid FROM pg_roles WHERE rolname=:r AND NOT rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls"), {"r": WORKER})
    if group is None:
        raise RuntimeError("0025 requires the restricted worker group.")
    logins = b.execute(sa.text("SELECT r.oid,r.rolcanlogin,r.rolinherit,r.rolsuper,r.rolcreatedb,r.rolcreaterole,r.rolreplication,r.rolbypassrls,m.admin_option,m.inherit_option,m.set_option FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE m.roleid=:o"), {"o": group}).all()
    if any(tuple(r[1:]) != (True, True, False, False, False, False, False, False, True, True) for r in logins):
        raise RuntimeError("0025 worker LOGIN attributes/memberships are contaminated.")
    expected_tables = {(t, "SELECT", False) for t in ("service_identities", *[t for t in READS if t not in SELECT_COLUMNS])} | {(t, "INSERT", False) for t in INSERTS}
    expected_columns = {(t, c, "UPDATE", False) for t, cs in UPDATES.items() for c in cs} | {(t, c, "SELECT", False) for t, cs in SELECT_COLUMNS.items() for c in cs}
    for oid in [group, *[r.oid for r in logins]]:
        if b.scalar(sa.text("SELECT count(*) FROM pg_auth_members WHERE member=:o"), {"o": oid}) != (0 if oid == group else 1):
            raise RuntimeError("0025 worker role membership is contaminated.")
        actual_tables = set(b.execute(sa.text("SELECT c.relname,a.privilege_type,a.is_grantable FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(c.relacl) a WHERE n.nspname='public' AND a.grantee=:o"), {"o": oid}))
        actual_columns = set(b.execute(sa.text("SELECT c.relname,col.attname,a.privilege_type,a.is_grantable FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(col.attacl) a WHERE n.nspname='public' AND a.grantee=:o"), {"o": oid}))
        schema_acl = set(b.execute(sa.text("SELECT n.nspname,a.privilege_type,a.is_grantable FROM pg_namespace n,LATERAL aclexplode(n.nspacl) a WHERE a.grantee=:o"), {"o": oid}))
        if (actual_tables != (expected_tables if oid == group else set())
            or actual_columns != (expected_columns if oid == group else set())
            or schema_acl != ({("public", "USAGE", False)} if oid == group else set())):
            raise RuntimeError("0025 requires exact accepted 0024 worker ACLs.")
        for q in (
            "SELECT EXISTS(SELECT 1 FROM pg_database WHERE datdba=:o)",
            "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspowner=:o)",
            "SELECT EXISTS(SELECT 1 FROM pg_class WHERE relowner=:o)",
            "SELECT EXISTS(SELECT 1 FROM pg_proc WHERE proowner=:o)",
            "SELECT has_schema_privilege(CAST(:o AS oid),'public','CREATE')",
            "SELECT EXISTS(SELECT 1 FROM pg_default_acl d,LATERAL aclexplode(d.defaclacl) a WHERE a.grantee=:o)",
            "SELECT EXISTS(SELECT 1 FROM pg_proc p,LATERAL aclexplode(p.proacl) a WHERE a.grantee=:o)",
            "SELECT EXISTS(SELECT 1 FROM pg_database d,LATERAL aclexplode(d.datacl) a WHERE a.grantee=:o AND (a.is_grantable OR a.privilege_type<>'CONNECT' OR d.datname<>current_database()))",
        ):
            if b.scalar(sa.text(q), {"o": oid}):
                raise RuntimeError("0025 worker ownership/effective authority is contaminated.")
    for catalog in ("pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(c.relacl) a", "pg_attribute col JOIN pg_class c ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(col.attacl) a"):
        if b.scalar(sa.text(f"SELECT EXISTS(SELECT 1 FROM {catalog} WHERE n.nspname='public' AND a.grantee=0)")):
            raise RuntimeError("0025 PUBLIC application authority is contaminated.")
    if b.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM pg_database d,LATERAL aclexplode(d.datacl) a WHERE a.grantee=:o)"), {"o": group}):
        raise RuntimeError("0025 worker group has unexpected database authority.")


def _preflight():
    b = op.get_bind()
    if b.dialect.name != "postgresql" or int(b.scalar(sa.text("SHOW server_version_num"))) < 170000:
        raise RuntimeError("0025 requires PostgreSQL 17.")
    if b.scalar(sa.text("SELECT session_user")) != MIGRATION:
        raise RuntimeError("0025 requires the migration principal.")
    if not b.scalar(sa.text("SELECT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls FROM pg_roles WHERE rolname=session_user")):
        raise RuntimeError("0025 requires the restricted migration principal.")
    _worker_baseline(b)
    if b.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM pg_default_acl d,LATERAL aclexplode(d.defaclacl) a WHERE d.defaclobjtype IN ('f','n','r') AND d.defaclrole=(SELECT oid FROM pg_roles WHERE rolname=session_user) AND a.grantee NOT IN (0,d.defaclrole))")):
        raise RuntimeError("0025 function/schema/history default privileges are contaminated.")
    owner = b.execute(sa.text("SELECT oid,rolcanlogin,rolinherit,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=:r"), {"r": OWNER}).one_or_none()
    if owner is None or tuple(owner[1:]) != (False,) * 7:
        raise RuntimeError("Provision the restricted execution owner before 0025.")
    members = b.execute(sa.text("SELECT r.rolname,m.admin_option,m.inherit_option,m.set_option FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE m.roleid=:o"), {"o": owner.oid}).all()
    if members != [(MIGRATION, False, False, True)]:
        raise RuntimeError("Execution owner requires only migration SET-only membership.")
    for q in (
        "SELECT EXISTS(SELECT 1 FROM pg_auth_members WHERE member=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_database WHERE datdba=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspowner=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_class WHERE relowner=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_proc WHERE proowner=:o)",
        "SELECT has_schema_privilege(CAST(:o AS oid),'public','CREATE')",
        "SELECT EXISTS(SELECT 1 FROM pg_class c,LATERAL aclexplode(c.relacl) a WHERE a.grantee=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_attribute c,LATERAL aclexplode(c.attacl) a WHERE a.grantee=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_namespace n,LATERAL aclexplode(n.nspacl) a WHERE a.grantee=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_default_acl d,LATERAL aclexplode(d.defaclacl) a WHERE a.grantee=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_database d,LATERAL aclexplode(d.datacl) a WHERE a.grantee=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_proc p,LATERAL aclexplode(p.proacl) a WHERE a.grantee=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_proc WHERE prosecdef)",
        "SELECT to_regnamespace('ap_execution') IS NOT NULL",
    ):
        if b.scalar(sa.text(q), {"o": owner.oid}):
            raise RuntimeError("Execution-owner or privileged-function baseline is contaminated.")


def _fk(name, table, target, columns, targets):
    op.create_foreign_key(name, table, target, columns, targets, ondelete="RESTRICT")


def upgrade():
    _preflight()
    op.execute(f"CREATE SCHEMA ap_execution AUTHORIZATION {MIGRATION}")
    op.execute("REVOKE ALL ON SCHEMA ap_execution FROM PUBLIC")
    op.execute(f"GRANT USAGE ON SCHEMA public,ap_execution TO {OWNER}")
    op.execute(f"GRANT USAGE ON SCHEMA ap_execution TO {WORKER}")
    op.add_column("background_job_runs", sa.Column("claim_service_identity_id", sa.Uuid()))
    op.add_column("background_job_runs", sa.Column("claim_transaction_id", FullTransactionId()))
    op.create_check_constraint("ck_job_run_claim_pair", "background_job_runs", "(claim_service_identity_id IS NULL) = (claim_transaction_id IS NULL)")
    _fk("fk_job_run_claim_identity", "background_job_runs", "service_identities", ["claim_service_identity_id", "organization_id"], ["id", "organization_id"])
    op.create_unique_constraint("uq_job_run_id_organization", "background_job_runs", ["id", "organization_id"])
    op.create_unique_constraint("uq_employee_action_id_organization", "employee_actions", ["id", "organization_id"])
    op.create_table("controlled_step_executions",
        sa.Column("run_id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("action_id", sa.Uuid(), nullable=False, unique=True),
        *[sa.Column(c, sa.Uuid(), nullable=False) for c in ("plan_revision_id", "work_item_id", "invoice_id", "source_invoice_version_id", "service_identity_id")],
        sa.Column("expected_row_version", sa.BigInteger(), nullable=False),
        sa.Column("execution_transaction_id", FullTransactionId(), nullable=False),
        sa.Column("gate_decision", sa.String(20), nullable=False),
        sa.Column("gate_reason", sa.String(100), nullable=False),
        sa.Column("gate_version", sa.Integer(), nullable=False),
        sa.Column("gate_checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action_type", sa.String(100), nullable=False),
        sa.Column("action_version", sa.Integer(), nullable=False),
        sa.Column("handler_version", sa.Integer(), nullable=False),
        sa.Column("business_outcome", sa.String(50)), sa.Column("canonical_result", JSONB()),
        sa.Column("validation_id", sa.Uuid(), sa.ForeignKey("invoice_validations.id", ondelete="RESTRICT")),
        sa.Column("exception_id", sa.Uuid(), sa.ForeignKey("ap_exceptions.id", ondelete="RESTRICT")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "organization_id", "work_item_id", "invoice_id", name="uq_execution_prerequisite_reference"),
        sa.CheckConstraint("gate_decision IN ('ALLOWED','DENIED','STALE') AND gate_version=1 AND action_version=1 AND handler_version=1 AND expected_row_version>=1", name="ck_execution_versions_gate"),
        sa.CheckConstraint("action_type IN ('CHECK_DUPLICATE','VALIDATE_INVOICE')", name="ck_execution_action"),
        sa.CheckConstraint("((gate_decision IN ('DENIED','STALE') AND business_outcome IS NULL AND canonical_result IS NULL AND validation_id IS NULL AND exception_id IS NULL) OR (gate_decision='ALLOWED' AND business_outcome IS NOT NULL AND canonical_result IS NOT NULL AND ((action_type='CHECK_DUPLICATE' AND business_outcome IN ('DUPLICATE_CLEAR','DUPLICATE_FOUND','MISSING_INVOICE_NUMBER') AND validation_id IS NULL) OR (action_type='VALIDATE_INVOICE' AND business_outcome IN ('VALIDATION_PASSED','VALIDATION_FAILED') AND validation_id IS NOT NULL)))) IS TRUE", name="ck_execution_outcome"),
    )
    for name, target, cols, refs in (
        ("run", "background_job_runs", ["run_id", "organization_id"], ["id", "organization_id"]),
        ("action", "employee_actions", ["action_id", "organization_id"], ["id", "organization_id"]),
        ("plan", "work_plan_revisions", ["plan_revision_id", "organization_id", "work_item_id"], ["id", "organization_id", "work_item_id"]),
        ("work", "ap_work_items", ["work_item_id", "organization_id", "invoice_id"], ["id", "organization_id", "invoice_id"]),
        ("version", "invoice_versions", ["source_invoice_version_id", "invoice_id", "organization_id"], ["id", "invoice_id", "organization_id"]),
        ("identity", "service_identities", ["service_identity_id", "organization_id"], ["id", "organization_id"]),
    ):
        _fk("fk_execution_"+name, "controlled_step_executions", target, cols, refs)
    op.add_column("work_plan_revisions", sa.Column("prerequisite_execution_run_id", sa.Uuid()))
    _fk("fk_plan_trusted_prerequisite", "work_plan_revisions", "controlled_step_executions", ["prerequisite_execution_run_id", "organization_id", "work_item_id", "invoice_id"], ["run_id", "organization_id", "work_item_id", "invoice_id"])
    for table in (*READS, "service_identities", "controlled_step_executions"):
        expr = "database_role_name=session_user" if table == "service_identities" else "organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status='ACTIVE' AND s.purpose='AP_WORK_ITEM_STEP')"
        for suffix, kind in (("", "PERMISSIVE"), ("ceiling_", "RESTRICTIVE")):
            op.execute(f"CREATE POLICY execution_owner_{suffix}{table} ON public.{table} AS {kind} TO {OWNER} USING ({expr}) WITH CHECK ({expr})")
    op.execute("ALTER TABLE public.controlled_step_executions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.controlled_step_executions FORCE ROW LEVEL SECURITY")
    op.execute("CREATE POLICY execution_history_read ON public.controlled_step_executions FOR SELECT USING (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid)")
    op.execute(f"CREATE POLICY execution_history_worker_ceiling ON public.controlled_step_executions AS RESTRICTIVE TO {WORKER} USING (organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status='ACTIVE' AND s.purpose='AP_WORK_ITEM_STEP'))")
    op.execute(f"REVOKE ALL ON public.controlled_step_executions FROM PUBLIC,{API},{WORKER}")
    op.execute(f"GRANT SELECT ON public.controlled_step_executions TO {API},{WORKER}")
    op.execute(f"GRANT SELECT,INSERT ON public.controlled_step_executions TO {OWNER}")
    op.execute(f"GRANT SELECT ON public.service_identities,{','.join('public.'+t for t in READS if t not in SELECT_COLUMNS)} TO {OWNER}")
    for table, cols in SELECT_COLUMNS.items():
        op.execute(f"GRANT SELECT ({','.join(cols)}) ON public.{table} TO {OWNER}")
    for table, cols in UPDATES.items():
        op.execute(f"REVOKE UPDATE ({','.join(cols)}) ON public.{table} FROM {WORKER}")
        op.execute(f"GRANT UPDATE ({','.join(cols)}) ON public.{table} TO {OWNER}")
    for table in INSERTS:
        op.execute(f"REVOKE INSERT ON public.{table} FROM {WORKER}")
        op.execute(f"GRANT INSERT ON public.{table} TO {OWNER}")
    op.execute(sa.text(Path(__file__).with_name("sql").joinpath("0025_database_execution.sql").read_text(encoding="utf-8")))
    b = op.get_bind()
    functions = list(b.scalars(sa.text("SELECT p.oid::regprocedure::text FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='ap_execution'")))
    for signature in PUBLIC_SIGNATURES:
        op.execute(f"GRANT EXECUTE ON FUNCTION ap_execution.{signature} TO {WORKER}")
    op.execute(f"GRANT CREATE ON SCHEMA ap_execution TO {OWNER}")
    for signature in functions:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"ALTER FUNCTION {signature} OWNER TO {OWNER}")
    op.execute(f"REVOKE CREATE ON SCHEMA ap_execution FROM {OWNER}")


def downgrade():
    b = op.get_bind()
    if b.dialect.name != "postgresql":
        raise RuntimeError("0025 downgrade requires PostgreSQL.")
    op.execute("LOCK TABLE public.background_jobs,public.background_job_runs,public.controlled_step_executions,public.work_plan_revisions IN ACCESS EXCLUSIVE MODE")
    try:
        for org in b.scalars(sa.text("SELECT id FROM public.organizations")):
            b.execute(sa.text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(org)})
            if any(b.scalar(sa.text(q)) for q in (
                "SELECT EXISTS(SELECT 1 FROM public.controlled_step_executions)",
                "SELECT EXISTS(SELECT 1 FROM public.background_job_runs WHERE claim_service_identity_id IS NOT NULL OR claim_transaction_id IS NOT NULL)",
                "SELECT EXISTS(SELECT 1 FROM public.work_plan_revisions WHERE prerequisite_execution_run_id IS NOT NULL)",
                "SELECT EXISTS(SELECT 1 FROM public.background_jobs WHERE status='RUNNING')",
            )):
                raise RuntimeError("Refusing 0025 downgrade with protected provenance or active workers.")
    finally:
        b.execute(sa.text("SELECT set_config('app.current_organization_id','',true)"))
    for trigger, table in (("execution_history_immutable", "controlled_step_executions"), ("job_run_claim_immutable", "background_job_runs"), ("plan_trusted_prerequisite", "work_plan_revisions")):
        op.execute(f"DROP TRIGGER {trigger} ON public.{table}")
    for table in (*READS, "service_identities", "controlled_step_executions"):
        for suffix in ("", "ceiling_"):
            op.execute(f"DROP POLICY execution_owner_{suffix}{table} ON public.{table}")
    op.execute(f"SET LOCAL ROLE {OWNER}")
    for signature in (*PUBLIC_SIGNATURES, "guard_history()", "guard_claim()", "guard_prerequisite()", "proof_state(uuid)", "validation_result(uuid,uuid)", "duplicate_result(uuid,uuid)", "strip(text)", "identity()"):
        op.execute(f"DROP FUNCTION ap_execution.{signature}")
    op.execute("RESET ROLE")
    for table in (*READS, "service_identities"):
        op.execute(f"REVOKE ALL ON public.{table} FROM {OWNER}")
    for table, cols in SELECT_COLUMNS.items():
        op.execute(f"REVOKE SELECT ({','.join(cols)}) ON public.{table} FROM {OWNER}")
    for table, cols in UPDATES.items():
        op.execute(f"REVOKE UPDATE ({','.join(cols)}) ON public.{table} FROM {OWNER}")
    op.execute(f"REVOKE USAGE ON SCHEMA public,ap_execution FROM {OWNER}")
    op.drop_constraint("fk_plan_trusted_prerequisite", "work_plan_revisions", type_="foreignkey")
    op.drop_column("work_plan_revisions", "prerequisite_execution_run_id")
    op.drop_table("controlled_step_executions")
    op.drop_constraint("uq_employee_action_id_organization", "employee_actions", type_="unique")
    op.drop_constraint("uq_job_run_id_organization", "background_job_runs", type_="unique")
    op.drop_constraint("fk_job_run_claim_identity", "background_job_runs", type_="foreignkey")
    op.drop_constraint("ck_job_run_claim_pair", "background_job_runs", type_="check")
    op.drop_column("background_job_runs", "claim_transaction_id")
    op.drop_column("background_job_runs", "claim_service_identity_id")
    op.execute("DROP SCHEMA ap_execution")
    for table, cols in UPDATES.items():
        op.execute(f"GRANT UPDATE ({','.join(cols)}) ON public.{table} TO {WORKER}")
    for table in INSERTS:
        op.execute(f"GRANT INSERT ON public.{table} TO {WORKER}")
