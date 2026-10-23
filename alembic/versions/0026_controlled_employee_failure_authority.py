"""Protected technical observations, fixed disposition and terminal projection."""
from pathlib import Path
import re
from alembic import op
import sqlalchemy as sa

revision = "0026_controlled_employee_failure_authority"
down_revision = "0025_controlled_employee_database_execution"
branch_labels = depends_on = None
OWNER = "ap_employee_execution_owner"
TABLES = ("controlled_failure_observations", "controlled_failure_dispositions", "controlled_worker_reports")
NEW_PUBLIC = ("report_claim(uuid,uuid,integer,text,text)", "dispose_controlled_failure(uuid,uuid)", "reconcile_step(uuid,uuid)")
NEW_INTERNAL = ("is_controlled_job(uuid)", "failure_target(uuid)", "failure_audit(text,uuid,text,jsonb,jsonb)", "guard_failure_history()", "guard_handled_failure_exclusion()", "observe_failure(uuid,uuid,text,text,text)")
REPLACED = ("execute_claimed_step", "fail_claimed_step", "dispose_failed_step", "recover_expired_step")


def _sql(name):
    return Path(__file__).with_name("sql").joinpath(name).read_text(encoding="utf-8")


def _preflight():
    b = op.get_bind()
    if b.dialect.name != "postgresql" or b.execute(sa.text("SELECT session_user,current_user")).one() != ("ap_employee_migration", "ap_employee_migration"):
        raise RuntimeError("0026 requires the migration principal on PostgreSQL.")
    if b.execute(sa.text("SELECT rolcanlogin,rolinherit,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=:r"), {"r": OWNER}).one() != (False,)*7:
        raise RuntimeError("0026 execution owner is contaminated.")
    if b.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(c.relacl) a WHERE n.nspname='public' AND a.grantee IN (0,(SELECT oid FROM pg_roles WHERE rolname='ap_employee_worker')) AND (a.grantee=0 OR a.privilege_type<>'SELECT'))")):
        raise RuntimeError("0026 requires accepted restricted worker DML authority.")
    if b.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(col.attacl) a WHERE n.nspname='public' AND a.grantee IN (0,(SELECT oid FROM pg_roles WHERE rolname='ap_employee_worker')) AND (a.grantee=0 OR a.privilege_type<>'SELECT'))")):
        raise RuntimeError("0026 requires accepted restricted worker column authority.")
    if b.scalar(sa.text("SELECT has_schema_privilege('ap_employee_worker','ap_execution','CREATE') OR has_schema_privilege(:o,'ap_execution','CREATE') OR has_schema_privilege(:o,'public','CREATE')"), {"o": OWNER}):
        raise RuntimeError("0026 schema CREATE authority is contaminated.")
    expected_tables = {(t, "SELECT", False) for t in (
        "service_identities", "employee_capability_assignments", "work_plan_revisions", "employees", "ap_work_items", "ap_tasks", "employee_actions",
        "invoices", "invoice_versions", "invoice_validations", "background_jobs", "background_job_runs", "controlled_step_executions")}
    expected_columns = {(t, c, "SELECT", False) for t, cols in {
        "vendors": ("id", "organization_id"),
        "ap_exceptions": ("id", "organization_id", "work_item_id", "invoice_id", "exception_type", "status", "detected_by", "evidence", "opened_at", "created_at", "updated_at"),
        "organization_memberships": ("id", "organization_id", "user_id", "status"),
        "legal_entities": ("id", "organization_id", "status"),
        "audit_events": ("id", "organization_id", "actor_user_id", "actor_service_identity_id", "actor_employee_id", "event_type", "entity_type", "entity_id", "metadata", "occurred_at"),
    }.items() for c in cols}
    group = b.scalar(sa.text("SELECT oid FROM pg_roles WHERE rolname='ap_employee_worker' AND NOT rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls"))
    if group is None:
        raise RuntimeError("0026 requires the restricted worker group.")
    members = b.execute(sa.text("SELECT r.oid,r.rolcanlogin,r.rolinherit,r.rolsuper,r.rolcreatedb,r.rolcreaterole,r.rolreplication,r.rolbypassrls,m.admin_option,m.inherit_option,m.set_option FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE m.roleid=:g"), {"g": group}).all()
    if any(tuple(r[1:]) != (True, True, False, False, False, False, False, False, True, True) for r in members):
        raise RuntimeError("0026 worker LOGIN attributes are contaminated.")
    for oid in (group, *[r.oid for r in members]):
        if b.scalar(sa.text("SELECT count(*) FROM pg_auth_members WHERE member=:o"), {"o": oid}) != (0 if oid == group else 1):
            raise RuntimeError("0026 worker memberships are contaminated.")
        tables = set(b.execute(sa.text("SELECT c.relname,a.privilege_type,a.is_grantable FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(c.relacl) a WHERE n.nspname='public' AND a.grantee=:o"), {"o": oid}))
        columns = set(b.execute(sa.text("SELECT c.relname,col.attname,a.privilege_type,a.is_grantable FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(col.attacl) a WHERE n.nspname='public' AND a.grantee=:o"), {"o": oid}))
        if tables != (expected_tables if oid == group else set()) or columns != (expected_columns if oid == group else set()):
            raise RuntimeError("0026 requires exact accepted 0025 worker ACLs.")
        for query in (
            "SELECT EXISTS(SELECT 1 FROM pg_class WHERE relowner=:o)",
            "SELECT EXISTS(SELECT 1 FROM pg_proc WHERE proowner=:o)",
            "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspowner=:o)",
            "SELECT EXISTS(SELECT 1 FROM pg_database WHERE datdba=:o)",
            "SELECT has_schema_privilege(CAST(:o AS oid),'public','CREATE') OR has_schema_privilege(CAST(:o AS oid),'ap_execution','CREATE')",
        ):
            if b.scalar(sa.text(query), {"o": oid}):
                raise RuntimeError("0026 worker ownership/CREATE authority is contaminated.")
    if b.execute(sa.text("SELECT r.rolname,m.admin_option,m.inherit_option,m.set_option FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE m.roleid=(SELECT oid FROM pg_roles WHERE rolname=:o)"), {"o": OWNER}).all() != [('ap_employee_migration', False, False, True)]:
        raise RuntimeError("0026 execution-owner membership is contaminated.")
    if b.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM pg_default_acl d,LATERAL aclexplode(d.defaclacl) a WHERE d.defaclobjtype IN ('f','n','r') AND d.defaclrole IN (SELECT oid FROM pg_roles WHERE rolname IN (session_user,:owner)) AND a.grantee NOT IN (0,d.defaclrole))"), {"owner": OWNER}):
        raise RuntimeError("0026 default authority is contaminated.")
    signatures = ("identity()", "strip(text)", "duplicate_result(uuid,uuid)", "validation_result(uuid,uuid)", "guard_claim()", "guard_history()", "guard_prerequisite()", "proof_state(uuid)",
                  "claim_next_step(integer)", "execute_claimed_step(uuid,uuid,integer,text,uuid)", "fail_claimed_step(uuid,uuid,integer,text,text)", "dispose_failed_step(uuid)", "recover_expired_step()")
    public = {"ap_execution."+signature for signature in signatures[-5:]}
    owner = b.scalar(sa.text("SELECT oid FROM pg_roles WHERE rolname=:o"), {"o": OWNER})
    for query in (
        "SELECT EXISTS(SELECT 1 FROM pg_auth_members WHERE member=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_database WHERE datdba=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspowner=:o)",
        "SELECT EXISTS(SELECT 1 FROM pg_class WHERE relowner=:o)",
    ):
        if b.scalar(sa.text(query), {"o": owner}):
            raise RuntimeError("0026 execution-owner ownership/membership is contaminated.")
    owner_tables = set(b.execute(sa.text("SELECT c.relname,a.privilege_type,a.is_grantable FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(c.relacl) a WHERE n.nspname='public' AND a.grantee=:o"), {"o": owner}))
    owner_columns = set(b.execute(sa.text("SELECT c.relname,col.attname,a.privilege_type,a.is_grantable FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(col.attacl) a WHERE n.nspname='public' AND a.grantee=:o"), {"o": owner}))
    owner_updates = {(t, c, "UPDATE", False) for t, cols in {
        "background_jobs": ("status", "attempt_count", "lease_owner", "lease_expires_at", "updated_at", "last_failure", "run_after"),
        "background_job_runs": ("finished_at", "outcome", "failure"),
        "ap_work_items": ("status", "assigned_at", "started_at", "updated_at"),
        "ap_tasks": ("status", "result_data", "started_at", "completed_at", "updated_at"),
        "employee_actions": ("status", "output_data", "error_message", "policy_evaluation", "permission_evaluation", "gate_decision", "gate_checked_at", "gate_service_identity_id", "started_at", "completed_at", "updated_at"),
        "invoices": ("updated_at",), "employees": ("updated_at",),
    }.items() for c in cols}
    if owner_tables != expected_tables | {(t, "INSERT", False) for t in ("background_job_runs", "invoice_validations", "ap_exceptions", "audit_events", "controlled_step_executions")} or owner_columns != expected_columns | owner_updates:
        raise RuntimeError("0026 requires exact accepted 0025 owner ACLs.")
    functions = b.execute(sa.text("SELECT p.oid,p.oid::regprocedure::text,pg_get_userbyid(p.proowner),p.provolatile,p.proparallel,p.proconfig FROM pg_proc p WHERE p.pronamespace='ap_execution'::regnamespace")).all()
    if {f[1] for f in functions} != {"ap_execution."+s for s in signatures}:
        raise RuntimeError("0026 requires exact accepted 0025 functions.")
    for function in functions:
        acl = set(b.execute(sa.text("SELECT grantee,privilege_type,is_grantable FROM aclexplode((SELECT proacl FROM pg_proc WHERE oid=:o))"), {"o": function[0]}))
        expected = {(owner, 'EXECUTE', False)} | ({(group, 'EXECUTE', False)} if function[1] in public else set())
        if acl != expected or tuple(function[2:]) != (OWNER, 'v', 'u', ['search_path=pg_catalog, ap_execution, pg_temp']):
            raise RuntimeError("0026 privileged function authority is contaminated.")


def upgrade():
    _preflight()
    op.execute(sa.text(_sql("0026_failure_schema.sql")))
    ceiling = "organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status='ACTIVE' AND s.purpose='AP_WORK_ITEM_STEP')"
    for table in TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY failure_history_read ON public.{table} FOR SELECT USING (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid)")
        op.execute(f"CREATE POLICY failure_worker_ceiling ON public.{table} AS RESTRICTIVE TO ap_employee_worker USING ({ceiling})")
        for suffix, kind in (("", "PERMISSIVE"), ("ceiling_", "RESTRICTIVE")):
            op.execute(f"CREATE POLICY failure_owner_{suffix}authority ON public.{table} AS {kind} TO {OWNER} USING ({ceiling}) WITH CHECK ({ceiling})")
        op.execute(f"REVOKE ALL ON public.{table} FROM PUBLIC,ap_employee_worker,ap_employee_user")
        op.execute(f"GRANT SELECT ON public.{table} TO ap_employee_worker,ap_employee_user")
        op.execute(f"GRANT SELECT,INSERT ON public.{table} TO {OWNER}")
    op.execute(f"GRANT CREATE ON SCHEMA ap_execution TO {OWNER}")
    op.execute(f"SET LOCAL ROLE {OWNER}")
    for file in ("0026_controlled_failure.sql", "0026_executor.sql", "0026_generic_failure.sql", "0026_recovery.sql"):
        op.execute(sa.text(_sql(file)))
    for signature in (*NEW_PUBLIC, *NEW_INTERNAL):
        op.execute(f"REVOKE ALL ON FUNCTION ap_execution.{signature} FROM PUBLIC,ap_employee_worker,ap_employee_user")
    for signature in NEW_PUBLIC:
        op.execute(f"GRANT EXECUTE ON FUNCTION ap_execution.{signature} TO ap_employee_worker")
    for signature in ("guard_failure_history()", "guard_handled_failure_exclusion()"):
        op.execute(f"GRANT EXECUTE ON FUNCTION ap_execution.{signature} TO ap_employee_migration")
    op.execute("RESET ROLE")
    op.execute(f"REVOKE CREATE ON SCHEMA ap_execution FROM {OWNER}")
    for table in TABLES:
        op.execute(f"CREATE TRIGGER failure_history_immutable BEFORE INSERT OR UPDATE OR DELETE ON public.{table} FOR EACH ROW EXECUTE FUNCTION ap_execution.guard_failure_history()")
    op.execute("CREATE TRIGGER handled_failure_exclusion BEFORE INSERT ON public.controlled_step_executions FOR EACH ROW EXECUTE FUNCTION ap_execution.guard_handled_failure_exclusion()")
    op.execute(f"SET LOCAL ROLE {OWNER}")
    for signature in ("guard_failure_history()", "guard_handled_failure_exclusion()"):
        op.execute(f"REVOKE EXECUTE ON FUNCTION ap_execution.{signature} FROM ap_employee_migration")
    op.execute("RESET ROLE")


def downgrade():
    b = op.get_bind()
    op.execute("LOCK TABLE public.background_jobs,public.background_job_runs,public.controlled_step_executions,public.controlled_failure_observations,public.controlled_failure_dispositions,public.controlled_worker_reports IN ACCESS EXCLUSIVE MODE")
    try:
        for org in list(b.scalars(sa.text("SELECT id FROM public.organizations"))):
            b.execute(sa.text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(org)})
            if any(b.scalar(sa.text(f"SELECT EXISTS(SELECT 1 FROM public.{table})")) for table in TABLES) or b.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM public.background_jobs WHERE status IN ('RUNNING','FAILED_TECHNICAL','RETRY'))")):
                raise RuntimeError("Refusing 0026 downgrade with protected failure evidence or live dependent state.")
    finally:
        b.execute(sa.text("SELECT set_config('app.current_organization_id','',true)"))
    op.execute("DROP TRIGGER handled_failure_exclusion ON public.controlled_step_executions")
    for table in TABLES:
        op.execute(f"DROP TRIGGER failure_history_immutable ON public.{table}")
    op.execute(f"GRANT CREATE ON SCHEMA ap_execution TO {OWNER}")
    op.execute(f"SET LOCAL ROLE {OWNER}")
    original = _sql("0025_database_execution.sql")
    for name in REPLACED:
        definition = re.search(r"CREATE FUNCTION ap_execution\."+name+r"\(.*?END \$\$;", original, re.S)[0]
        op.execute(sa.text(definition.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)))
    for signature in (*NEW_PUBLIC, *NEW_INTERNAL):
        op.execute(f"DROP FUNCTION ap_execution.{signature}")
    op.execute("RESET ROLE")
    op.execute(f"REVOKE CREATE ON SCHEMA ap_execution FROM {OWNER}")
    for table in reversed(TABLES):
        op.drop_table(table)
