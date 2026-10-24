"""Protected internal disposition intent and fenced delivery, without new AP authority."""
from pathlib import Path

from alembic import op
import sqlalchemy as sa

revision = "0027_controlled_internal_outbox"
down_revision = "0026_controlled_employee_failure_authority"
branch_labels = depends_on = None
OWNER = "ap_employee_execution_owner"
PUBLIC = ("claim_outbox(integer)", "consume_outbox(uuid,integer,uuid)", "recover_outbox()", "outbox_status(uuid)")
INTERNAL = ("outbox_source(uuid,boolean)", "outbox_audit(text,uuid)", "create_outbox_intent(uuid,boolean)", "produce_failure_outbox()", "guard_outbox()")


def _sql(name):
    return Path(__file__).with_name("sql").joinpath(name).read_text(encoding="utf-8")


def _preflight():
    b = op.get_bind()
    if b.dialect.name != "postgresql" or b.execute(sa.text("SELECT session_user,current_user")).one() != ("ap_employee_migration",) * 2:
        raise RuntimeError("0027 requires the PostgreSQL migration principal.")
    if b.execute(sa.text("SELECT rolcanlogin,rolinherit,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=:r"), {"r": OWNER}).one() != (False,) * 7:
        raise RuntimeError("0027 execution owner is contaminated.")
    if b.execute(sa.text("SELECT r.rolname,m.admin_option,m.inherit_option,m.set_option FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE m.roleid=(SELECT oid FROM pg_roles WHERE rolname=:r)"), {"r": OWNER}).all() != [("ap_employee_migration", False, False, True)]:
        raise RuntimeError("0027 execution-owner membership is contaminated.")
    expected = {"identity", "execute_claimed_step", "strip", "duplicate_result", "validation_result", "guard_claim", "guard_history", "guard_prerequisite", "claim_next_step", "proof_state", "fail_claimed_step", "dispose_failed_step", "recover_expired_step", "is_controlled_job", "failure_target", "failure_audit", "guard_failure_history", "guard_handled_failure_exclusion", "observe_failure", "report_claim", "dispose_controlled_failure", "reconcile_step"}
    functions = b.execute(sa.text("SELECT proname,proowner,provolatile,proparallel,proconfig,proacl,prosecdef FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace")).all()
    if len(functions) != 22 or {f.proname for f in functions} != expected:
        raise RuntimeError("0027 requires the exact accepted 0026 function inventory.")
    public = {"claim_next_step", "execute_claimed_step", "fail_claimed_step", "dispose_failed_step", "recover_expired_step", "report_claim", "dispose_controlled_failure", "reconcile_step"}
    owner = b.scalar(sa.text("SELECT oid FROM pg_roles WHERE rolname=:r"), {"r": OWNER})
    worker = b.scalar(sa.text("SELECT oid FROM pg_roles WHERE rolname='ap_employee_worker' AND NOT rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls"))
    if worker is None:
        raise RuntimeError("0027 requires the restricted worker group.")
    for f in functions:
        acl = set(b.execute(sa.text("SELECT grantee,privilege_type,is_grantable FROM aclexplode(CAST(:acl AS aclitem[]))"), {"acl": f.proacl}))
        if tuple(f[1:5]) != (owner, 'v', 'u', ['search_path=pg_catalog, ap_execution, pg_temp']) or f.prosecdef != (not f.proname.startswith('guard_')) or acl != {(owner, 'EXECUTE', False)} | ({(worker, 'EXECUTE', False)} if f.proname in public else set()):
            raise RuntimeError("0027 function authority is contaminated.")
    # Do not accept direct worker DML, PUBLIC application access or individual
    # LOGIN authority hidden behind otherwise correct function grants.
    members = list(b.scalars(sa.text("SELECT member FROM pg_auth_members WHERE roleid=:w"), {"w": worker}))
    for oid in members:
        if b.execute(sa.text("SELECT r.rolcanlogin,r.rolinherit,r.rolsuper,r.rolcreatedb,r.rolcreaterole,r.rolreplication,r.rolbypassrls,m.admin_option,m.inherit_option,m.set_option FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid WHERE r.oid=:o AND m.roleid=:w"), {"o": oid, "w": worker}).one() != (True, True, False, False, False, False, False, False, True, True):
            raise RuntimeError("0027 worker LOGIN attributes are contaminated.")
    expected_tables = {(t, 'SELECT', False) for t in (
        'service_identities', 'employee_capability_assignments', 'work_plan_revisions', 'employees', 'ap_work_items', 'ap_tasks', 'employee_actions',
        'invoices', 'invoice_versions', 'invoice_validations', 'background_jobs', 'background_job_runs', 'controlled_step_executions',
        'controlled_failure_observations', 'controlled_failure_dispositions', 'controlled_worker_reports')}
    expected_columns = {(t, c, 'SELECT', False) for t, columns in {
        'vendors': ('id', 'organization_id'),
        'ap_exceptions': ('id', 'organization_id', 'work_item_id', 'invoice_id', 'exception_type', 'status', 'detected_by', 'evidence', 'opened_at', 'created_at', 'updated_at'),
        'organization_memberships': ('id', 'organization_id', 'user_id', 'status'),
        'legal_entities': ('id', 'organization_id', 'status'),
        'audit_events': ('id', 'organization_id', 'actor_user_id', 'actor_service_identity_id', 'actor_employee_id', 'event_type', 'entity_type', 'entity_id', 'metadata', 'occurred_at'),
    }.items() for c in columns}
    actual_tables = set(b.execute(sa.text("SELECT c.relname,a.privilege_type,a.is_grantable FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(c.relacl) a WHERE n.nspname='public' AND a.grantee=:w"), {'w': worker}))
    actual_columns = set(b.execute(sa.text("SELECT c.relname,col.attname,a.privilege_type,a.is_grantable FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(col.attacl) a WHERE n.nspname='public' AND a.grantee=:w"), {'w': worker}))
    if actual_tables != expected_tables or actual_columns != expected_columns:
        raise RuntimeError("0027 requires exact accepted 0026 worker ACLs.")
    for oid in (worker, *members):
        if b.scalar(sa.text("SELECT count(*) FROM pg_auth_members WHERE member=:o"), {"o": oid}) != (0 if oid == worker else 1):
            raise RuntimeError("0027 worker memberships are contaminated.")
        for query in (
            "SELECT EXISTS(SELECT 1 FROM pg_class WHERE relowner=:o)",
            "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspowner=:o)",
            "SELECT EXISTS(SELECT 1 FROM pg_proc WHERE proowner=:o)",
            "SELECT EXISTS(SELECT 1 FROM pg_database WHERE datdba=:o)",
            "SELECT has_schema_privilege(CAST(:o AS oid),'public','CREATE') OR has_schema_privilege(CAST(:o AS oid),'ap_execution','CREATE')",
        ):
            if b.scalar(sa.text(query), {"o": oid}):
                raise RuntimeError("0027 worker ownership/CREATE is contaminated.")
        for query in (
            "SELECT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(c.relacl) a WHERE n.nspname='public' AND (a.grantee=0 OR (a.grantee=:o AND (:o<>:w OR a.privilege_type<>'SELECT'))))",
            "SELECT EXISTS(SELECT 1 FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(col.attacl) a WHERE n.nspname='public' AND (a.grantee=0 OR (a.grantee=:o AND (:o<>:w OR a.privilege_type<>'SELECT'))))",
        ):
            if b.scalar(sa.text(query), {"o": oid, "w": worker}):
                raise RuntimeError("0027 worker/PUBLIC DML is contaminated.")
    if b.scalar(sa.text("SELECT has_schema_privilege(:o,'public','CREATE') OR has_schema_privilege(:o,'ap_execution','CREATE') OR EXISTS(SELECT 1 FROM pg_class WHERE relowner=(SELECT oid FROM pg_roles WHERE rolname=:o))"), {"o": OWNER}):
        raise RuntimeError("0027 owner privileges are contaminated.")
    if b.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM pg_auth_members WHERE member=:o) OR EXISTS(SELECT 1 FROM pg_database WHERE datdba=:o) OR EXISTS(SELECT 1 FROM pg_namespace WHERE nspowner=:o)"), {"o": owner}):
        raise RuntimeError("0027 owner ownership/membership is contaminated.")
    if b.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM pg_default_acl d,LATERAL aclexplode(d.defaclacl) a WHERE d.defaclrole IN (:o,(SELECT oid FROM pg_roles WHERE rolname=session_user)) AND d.defaclobjtype IN ('f','r','n') AND (a.grantee NOT IN (0,d.defaclrole) OR (a.grantee=0 AND d.defaclobjtype<>'f')))"), {"o": owner}):
        raise RuntimeError("0027 default privileges are contaminated.")


def upgrade():
    _preflight()
    op.execute(sa.text(_sql("0027_outbox_schema.sql")))
    ceiling = "organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status='ACTIVE' AND s.purpose='AP_WORK_ITEM_STEP')"
    tenant = "organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid"
    op.execute("ALTER TABLE public.controlled_outbox ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.controlled_outbox FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY outbox_read ON public.controlled_outbox FOR SELECT USING ({tenant})")
    op.execute(f"CREATE POLICY outbox_worker_ceiling ON public.controlled_outbox AS RESTRICTIVE TO ap_employee_worker USING ({ceiling})")
    for kind, suffix in (("PERMISSIVE", ""), ("RESTRICTIVE", "ceiling_")):
        op.execute(f"CREATE POLICY outbox_owner_{suffix}authority ON public.controlled_outbox AS {kind} TO {OWNER} USING ({ceiling}) WITH CHECK ({ceiling})")
    op.execute(f"CREATE POLICY outbox_migration_maintenance ON public.controlled_outbox TO ap_employee_migration USING ({tenant}) WITH CHECK ({tenant})")
    op.execute("REVOKE ALL ON public.controlled_outbox FROM PUBLIC,ap_employee_worker,ap_employee_user")
    op.execute("GRANT SELECT ON public.controlled_outbox TO ap_employee_worker,ap_employee_user")
    op.execute(f"GRANT SELECT,INSERT ON public.controlled_outbox TO {OWNER}")
    op.execute(f"GRANT UPDATE(status,next_attempt_at,delivery_attempts,claim_service_identity_id,claim_transaction_id,lease_token,lease_expires_at,acknowledged_run_id,acknowledged_at,failure_code,updated_at) ON public.controlled_outbox TO {OWNER}")
    op.execute(f"GRANT CREATE ON SCHEMA ap_execution TO {OWNER}")
    op.execute(f"SET LOCAL ROLE {OWNER}")
    op.execute(sa.text(_sql("0027_internal_outbox.sql")))
    for sig in (*PUBLIC, *INTERNAL):
        op.execute(f"REVOKE ALL ON FUNCTION ap_execution.{sig} FROM PUBLIC,ap_employee_worker,ap_employee_user")
    for sig in PUBLIC:
        op.execute(f"GRANT EXECUTE ON FUNCTION ap_execution.{sig} TO ap_employee_worker")
    for sig in INTERNAL:
        op.execute(f"GRANT EXECUTE ON FUNCTION ap_execution.{sig} TO ap_employee_migration")
    op.execute("RESET ROLE")
    op.execute(f"REVOKE CREATE ON SCHEMA ap_execution FROM {OWNER}")
    op.execute("CREATE TRIGGER controlled_outbox_immutable BEFORE INSERT OR UPDATE OR DELETE ON public.controlled_outbox FOR EACH ROW EXECUTE FUNCTION ap_execution.guard_outbox()")
    op.execute("CREATE TRIGGER controlled_failure_outbox AFTER INSERT ON public.controlled_failure_observations FOR EACH ROW EXECUTE FUNCTION ap_execution.produce_failure_outbox()")
    # Existing certified facts only. The verifier locks Job -> Run and refuses
    # contradictory state; no AP state is changed or historical fact certified.
    b = op.get_bind()
    for org in list(b.scalars(sa.text("SELECT id FROM public.organizations"))):
        b.execute(sa.text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(org)})
        for run in list(b.scalars(sa.text("SELECT o.run_id FROM public.controlled_failure_observations o WHERE o.origin='DATABASE_OBSERVED' AND NOT EXISTS(SELECT 1 FROM public.controlled_failure_dispositions d WHERE d.run_id=o.run_id) ORDER BY o.job_id,o.run_id"))):
            b.execute(sa.text("SELECT ap_execution.create_outbox_intent(:run,false)"), {"run": run})
    op.execute(f"SET LOCAL ROLE {OWNER}")
    for sig in INTERNAL:
        op.execute(f"REVOKE EXECUTE ON FUNCTION ap_execution.{sig} FROM ap_employee_migration")
    op.execute("RESET ROLE")


def downgrade():
    op.execute("LOCK TABLE public.background_jobs,public.background_job_runs,public.controlled_failure_observations,public.controlled_outbox IN ACCESS EXCLUSIVE MODE")
    b = op.get_bind()
    for org in list(b.scalars(sa.text("SELECT id FROM public.organizations"))):
        b.execute(sa.text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(org)})
        if b.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM public.controlled_outbox) OR EXISTS(SELECT 1 FROM public.audit_events WHERE event_type LIKE 'runtime.outbox_%' OR event_type LIKE 'runtime.delivery_%')")):
            raise RuntimeError("0027 downgrade refuses loss of protected outbox evidence.")
    op.execute("DROP TRIGGER controlled_failure_outbox ON public.controlled_failure_observations")
    op.execute("DROP TRIGGER controlled_outbox_immutable ON public.controlled_outbox")
    op.execute(f"SET LOCAL ROLE {OWNER}")
    for sig in (*PUBLIC, *reversed(INTERNAL)):
        op.execute(f"DROP FUNCTION ap_execution.{sig}")
    op.execute("RESET ROLE")
    op.drop_table("controlled_outbox")
