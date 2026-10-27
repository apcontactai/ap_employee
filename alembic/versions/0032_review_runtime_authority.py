"""Correct the review-runtime owner proxy without transferring authority."""
from hashlib import sha256
from pathlib import Path

from alembic import op
import sqlalchemy as sa

revision = "0032_review_runtime_authority"
down_revision = "0031_trusted_review_promotion"
branch_labels = depends_on = None

ORIGINAL_BODY_SHA256 = "3fe7f32987cc017a9550cc2c98681ef5e7d7cfb1fcc51eeb3d67be138e3da671"
# Set to the frozen upgrade body, not a live application implementation.
REPAIRED_BODY_SHA256 = "32ced695f52c699acbf338fced75dd4a8a06c55fc0b861d85a03270eb88936dd"


def _sql(name):
    return Path(__file__).with_name("sql").joinpath(name).read_text(encoding="utf-8")


def _require(condition, reason):
    if not condition:
        raise RuntimeError("0032 authority precondition failed: " + reason)


def _function(bind, expected):
    row = bind.execute(sa.text("""SELECT p.oid,pg_get_userbyid(p.proowner),p.prosecdef,p.provolatile,p.proparallel,p.proconfig,
        p.pronargs,p.prorettype='void'::regtype,p.prosrc,
        p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql'),p.prokind,p.proretset,
        p.proisstrict,p.proleakproof,p.procost,p.prorows,p.prosupport=0,
        p.proargnames,p.proargmodes,p.proallargtypes,p.probin,p.pronargdefaults
        FROM pg_proc p WHERE p.oid=to_regprocedure('public.review_runtime()')""")).one_or_none()
    _require(row is not None, "function missing")
    _require(tuple(row[1:8]) == ("ap_employee_migration", False, "v", "u",
        ["search_path=pg_catalog, public, pg_temp"], 0, True), "function metadata")
    _require(tuple(row[9:]) == (True, "f", False, False, False, 100.0, 0.0,
        True, None, None, None, None, 0), "function language/kind/options")
    _require(sha256(row[8].replace("\r\n", "\n").encode()).hexdigest() == expected, "function definition")
    acl = bind.execute(sa.text("""SELECT CASE WHEN a.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END,
        a.privilege_type,a.is_grantable FROM pg_proc p,
        LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
        WHERE p.oid=to_regprocedure('public.review_runtime()') ORDER BY 1,2,3""")).all()
    _require(acl == [("ap_employee_migration", "EXECUTE", False), ("ap_employee_user", "EXECUTE", False)], "function ACL")
    return row[0]


def _surrounding_authority(bind):
    _require(bind.dialect.name == "postgresql", "PostgreSQL required")
    _require(bind.execute(sa.text("SELECT session_user,current_user")).one() ==
             ("ap_employee_migration", "ap_employee_migration"), "migration identity")
    for name, flags in (("ap_employee_migration", (True, True, False, False, False, False, False)),
                        ("ap_employee_user", (True, True, False, False, False, False, False)),
                        ("ap_employee_worker", (False,) * 7), ("ap_employee_execution_owner", (False,) * 7)):
        actual = bind.execute(sa.text("SELECT rolcanlogin,rolinherit,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=:role"), {"role": name}).one_or_none()
        _require(actual is not None and tuple(actual) == flags, "role attributes")
    owner = bind.execute(sa.text("SELECT r.rolname,r.rolcanlogin,r.rolsuper FROM pg_database d JOIN pg_roles r ON r.oid=d.datdba WHERE d.datname=current_database()")).one()
    _require(owner[0] == "ap_employee_migration" or tuple(owner) == ("postgres", True, True), "database owner profile")
    if owner[0] == "postgres":
        _require(not bind.scalar(sa.text("SELECT has_database_privilege('ap_employee_migration',current_database(),'CREATE')")), "migration database CREATE")
    memberships = bind.execute(sa.text("""SELECT pg_get_userbyid(member),pg_get_userbyid(roleid),admin_option,inherit_option,set_option
        FROM pg_auth_members WHERE member IN (SELECT oid FROM pg_roles WHERE rolname IN ('ap_employee_migration','ap_employee_user','ap_employee_worker','ap_employee_execution_owner'))
        OR roleid IN (SELECT oid FROM pg_roles WHERE rolname IN ('ap_employee_user','ap_employee_execution_owner')) ORDER BY 1,2""")).all()
    _require(memberships == [("ap_employee_migration", "ap_employee_execution_owner", False, False, True)], "role memberships")
    schemas = bind.execute(sa.text("SELECT nspname,pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname IN ('public','ap_execution') ORDER BY 1")).all()
    _require(schemas == [("ap_execution", "ap_employee_migration"), ("public", "pg_database_owner")], "schema owners")
    _require(bind.scalar(sa.text("SELECT has_schema_privilege('ap_employee_migration','public','USAGE WITH GRANT OPTION') AND has_schema_privilege('ap_employee_migration','public','CREATE')")), "migration schema privileges")
    _require(not bind.scalar(sa.text("""SELECT has_schema_privilege('ap_employee_user','public','CREATE')
        OR has_schema_privilege('ap_employee_user','ap_execution','CREATE') OR has_database_privilege('ap_employee_user',current_database(),'CREATE')
        OR has_schema_privilege('ap_employee_worker','public','CREATE') OR has_schema_privilege('ap_employee_worker','ap_execution','CREATE')
        OR has_schema_privilege('ap_employee_execution_owner','public','CREATE') OR has_schema_privilege('ap_employee_execution_owner','ap_execution','CREATE')""")), "unexpected CREATE authority")
    tables = bind.execute(sa.text("""SELECT relname,pg_get_userbyid(relowner),relrowsecurity,relforcerowsecurity FROM pg_class
        WHERE relnamespace='public'::regnamespace AND relname IN ('documents','invoice_versions','invoice_line_versions','document_reviews','document_review_revisions','document_promotions') ORDER BY 1""")).all()
    _require(tables == [(name, "ap_employee_migration", True, True) for name in sorted(("documents", "invoice_versions", "invoice_line_versions", "document_reviews", "document_review_revisions", "document_promotions"))], "protected table authority")
    _require(not bind.scalar(sa.text("""SELECT has_table_privilege('ap_employee_user','public.invoice_versions','UPDATE,DELETE')
        OR has_table_privilege('ap_employee_user','public.invoice_line_versions','UPDATE,DELETE')""")), "runtime history grants")
    for table in ("document_reviews", "document_review_revisions", "document_promotions"):
        _require(not bind.scalar(sa.text("""SELECT EXISTS(SELECT 1 FROM pg_class c,LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
            WHERE c.oid=to_regclass(:table) AND (a.grantee NOT IN (c.relowner,'ap_employee_user'::regrole) OR a.is_grantable))"""), {"table": "public." + table}), "review grants")
        policies = bind.execute(sa.text("SELECT policyname,permissive,roles,cmd,qual,with_check FROM pg_policies WHERE schemaname='public' AND tablename=:table"), {"table": table}).all()
        expression = "(organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid)"
        _require(policies == [("review_tenant", "PERMISSIVE", ["public"], "ALL", expression, expression)], "review RLS policy")
        runtime_grants = bind.execute(sa.text("""SELECT a.privilege_type FROM pg_class c,LATERAL aclexplode(c.relacl) a
            WHERE c.oid=to_regclass(:table) AND a.grantee='ap_employee_user'::regrole ORDER BY 1"""), {"table": "public." + table}).scalars().all()
        _require(runtime_grants == ["INSERT", "SELECT"], "runtime table grants")
        column_grants = bind.execute(sa.text("""SELECT col.attname,pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable
            FROM pg_attribute col,LATERAL aclexplode(col.attacl) a WHERE col.attrelid=to_regclass(:table) ORDER BY 1,2,3"""), {"table": "public." + table}).all()
        wanted = [(name, "ap_employee_user", "UPDATE", False) for name in ("current_revision_id", "invoice_id", "row_version", "updated_at")] if table == "document_reviews" else []
        _require(column_grants == wanted, "review column grants")
    _require(not bind.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM pg_class WHERE relnamespace='public'::regnamespace AND relname IN ('email_intake_routes','inbound_messages','inbound_message_parts'))")), "unexpected Slice 5 schema")


def _catalog(bind):
    """Exact surrounding metadata snapshot; only target body may change."""
    queries = (
        "SELECT n.nspname,c.relname,c.relkind,c.relowner,c.relacl::text,c.relrowsecurity,c.relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('public','ap_execution') ORDER BY 1,2",
        "SELECT n.nspname,c.relname,a.attname,a.atttypid,a.atttypmod,a.attnotnull,a.attacl::text FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('public','ap_execution') AND a.attnum>0 AND NOT a.attisdropped ORDER BY 1,2,3",
        "SELECT schemaname,tablename,policyname,permissive,roles::text,cmd,qual,with_check FROM pg_policies WHERE schemaname IN ('public','ap_execution') ORDER BY 1,2,3",
        "SELECT n.nspname,p.oid,p.proname,pg_get_function_identity_arguments(p.oid),p.proowner,p.proacl::text,p.prosecdef,p.provolatile,p.proparallel,p.proconfig,CASE WHEN p.oid=to_regprocedure('public.review_runtime()') THEN NULL ELSE pg_get_functiondef(p.oid) END FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname IN ('public','ap_execution') ORDER BY 1,2",
        "SELECT nspname,nspowner,nspacl::text FROM pg_namespace WHERE nspname IN ('public','ap_execution') ORDER BY 1",
        "SELECT datdba,datacl::text FROM pg_database WHERE datname=current_database()",
        "SELECT roleid,member,admin_option,inherit_option,set_option FROM pg_auth_members ORDER BY 1,2",
        "SELECT con.oid,con.conname,con.contype,con.convalidated,pg_get_constraintdef(con.oid) FROM pg_constraint con WHERE con.connamespace IN ('public'::regnamespace,'ap_execution'::regnamespace) ORDER BY 1",
        "SELECT t.oid,t.tgrelid,t.tgfoid,t.tgenabled,pg_get_triggerdef(t.oid) FROM pg_trigger t WHERE t.tgrelid IN (SELECT oid FROM pg_class WHERE relnamespace='public'::regnamespace) ORDER BY 1",
    )
    return tuple(tuple(bind.execute(sa.text(query)).all()) for query in queries)


def _replace(expected_before, expected_after, filename):
    bind = op.get_bind()
    _surrounding_authority(bind)
    identity = _function(bind, expected_before)
    before = _catalog(bind)
    op.execute(_sql(filename))
    _require(_function(bind, expected_after) == identity, "function identity changed")
    _require(_catalog(bind) == before, "surrounding catalog changed")


def upgrade():
    _replace(ORIGINAL_BODY_SHA256, REPAIRED_BODY_SHA256, "0032_review_runtime_authority.sql")


def downgrade():
    # History is retained. On postgres-owned deployments this deliberately
    # restores 0031's fail-closed review outage; separate approval is required.
    _replace(REPAIRED_BODY_SHA256, ORIGINAL_BODY_SHA256, "0032_review_runtime_authority_down.sql")
