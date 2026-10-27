"""Real restricted runtime, both owner profiles, disposable PostgreSQL only."""
from contextlib import contextmanager
import copy
from hashlib import sha256
import json
from uuid import UUID

from alembic import command
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.session import establish_validated_tenant_context
from app.services import document_review as review
from app.schemas.document_review import ReopenReview
from tests import test_m4_document_review_postgresql as accepted
from tests.test_m4_document_security_postgresql import security_catalog

HEAD = "0032_review_runtime_authority"
PREVIOUS = "0031_trusted_review_promotion"


@pytest.fixture(scope="module")
def pg():
    original = accepted.pg.__wrapped__()
    p = next(original)
    try:
        command.upgrade(p.config, HEAD)
        yield p
    finally:
        command.downgrade(p.config, PREVIOUS)
        with pytest.raises(StopIteration):
            next(original)


@pytest.fixture
def work(pg, tmp_path):
    original = accepted.work.__wrapped__(pg, tmp_path)
    value = next(original)
    try:
        yield value
    finally:
        with pytest.raises(StopIteration):
            next(original)


def _admin_identity(connection):
    row = connection.execute(text("SELECT current_database(),inet_server_port(),session_user,current_user,current_setting('server_version_num'),current_setting('server_encoding'),host(inet_server_addr())")).one()
    assert tuple(row[:6]) == (
        "ap_employee_test", 5433, "postgres", "postgres", "170011", "UTF8")
    assert row[6] in {"127.0.0.1", "::1"}


def _acl(connection, schema=False):
    query = ("SELECT pg_get_userbyid(a.grantor),CASE WHEN a.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END,a.privilege_type,a.is_grantable FROM pg_namespace n,LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE n.nspname='public'" if schema else
        "SELECT pg_get_userbyid(a.grantor),CASE WHEN a.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END,a.privilege_type,a.is_grantable FROM pg_database d,LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.datname=current_database()")
    return sorted(tuple(r) for r in connection.execute(text(query)).all())


def _restore_acl(connection, snapshot, *, schema=False):
    target = "SCHEMA public" if schema else "DATABASE ap_employee_test"
    quote = connection.dialect.identifier_preparer.quote_identifier
    for grantee in {r[1] for r in _acl(connection, schema)}:
        connection.execute(text("REVOKE ALL ON " + target + " FROM " + ("PUBLIC" if grantee == "PUBLIC" else quote(grantee))))
    for grantor, grantee, privilege, grantable in snapshot:
        connection.execute(text("SET LOCAL ROLE " + quote(grantor)))
        connection.execute(text("GRANT " + privilege + " ON " + target + " TO " + ("PUBLIC" if grantee == "PUBLIC" else quote(grantee)) + (" WITH GRANT OPTION" if grantable else "")))
        connection.execute(text("RESET ROLE"))
    assert _acl(connection, schema) == snapshot


@contextmanager
def topology(pg, owner):
    assert owner in {"postgres", "ap_employee_migration", "ap_employee_user", "ap_employee_worker", "ap_employee_execution_owner", "ap_employee_worker_test_unmapped"}
    engine = create_engine(pg.urls["TEST_ADMIN_DATABASE_URL"], hide_parameters=True)
    try:
        with engine.connect() as c:
            with c.begin():
                c.execute(text("SET TRANSACTION READ ONLY"))
                _admin_identity(c)
                before_owner = c.scalar(text("SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"))
                db_acl, schema_acl = _acl(c), _acl(c, True)
            try:
                with c.begin():
                    _admin_identity(c)
                    c.execute(text("ALTER DATABASE ap_employee_test OWNER TO " + c.dialect.identifier_preparer.quote_identifier(owner)))
                    if owner == "postgres":
                        c.execute(text("GRANT CONNECT ON DATABASE ap_employee_test TO ap_employee_migration"))
                        c.execute(text("GRANT USAGE ON SCHEMA public TO ap_employee_migration WITH GRANT OPTION"))
                        c.execute(text("GRANT CREATE ON SCHEMA public TO ap_employee_migration"))
                        c.execute(text("REVOKE CREATE ON DATABASE ap_employee_test FROM ap_employee_migration"))
                        assert c.scalar(text("SELECT has_schema_privilege('ap_employee_migration','public','CREATE') AND has_schema_privilege('ap_employee_migration','public','USAGE WITH GRANT OPTION') AND NOT has_database_privilege('ap_employee_migration',current_database(),'CREATE')"))
                yield c
            finally:
                c.rollback()
                with c.begin():
                    _admin_identity(c)
                    c.execute(text("ALTER DATABASE ap_employee_test OWNER TO " + c.dialect.identifier_preparer.quote_identifier(before_owner)))
                    _restore_acl(c, db_acl)
                    _restore_acl(c, schema_acl, schema=True)
                    assert c.scalar(text("SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()")) == before_owner
    finally:
        engine.dispose()


@pytest.fixture(params=["ap_employee_migration", "postgres"])
def profile(pg, work, request):
    with topology(pg, request.param):
        yield request.param


@pytest.fixture
def source(pg, work, profile):
    return accepted.source.__wrapped__(pg, work)


def _runtime_guard(pg):
    with Session(pg.runtime) as db:
        db.execute(text("SELECT public.review_runtime()"))


def test_both_profiles_review_save_promote_and_existing_invoice_n_plus_one(pg, work, source, profile):
    _runtime_guard(pg)
    doc = source[0]
    opened = accepted.initialize(pg, work, source)
    with Session(pg.runtime) as db:
        assert review.read_review(db, tenant=work.a, document_id=doc) == opened
    saved = accepted.save(pg, work, source, opened)
    first = accepted.promote(pg, work, source, saved)
    assert accepted.promote(pg, work, source, saved) == first
    with Session(pg.runtime) as db:
        state = review.read_review(db, tenant=work.a, document_id=doc)
        reopened = review.reopen_review(db, tenant=work.a, document_id=doc,
            payload=ReopenReview(expected_invoice_row_version=1), expected=state["row_version"], key="repair-reopen")
    changed = copy.deepcopy(reopened["revision"]["snapshot"])
    changed["headers"]["invoice_number"] = accepted.assertion("SYNTHETIC-REPAIR-N2")
    saved_again = accepted.save(pg, work, source, reopened, snapshot=changed, key="repair-save-n2")
    second = accepted.promote(pg, work, source, saved_again, key="repair-promote-n2", expected_invoice=1)
    assert second["invoice_id"] == first["invoice_id"] and second["invoice_version_id"] != first["invoice_version_id"]
    assert accepted.counts(pg, work.a)["invoice_versions"] == 2


def _data_fingerprint(pg, tenant):
    with pg.migration.connect() as c:
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(tenant.organization_id)})
        rows = {table: c.execute(text("SELECT to_jsonb(t) FROM public." + table + " t WHERE organization_id=:org ORDER BY to_jsonb(t)::text"), {"org": tenant.organization_id}).scalars().all()
            for table in (*accepted.TABLES, "invoices", "invoice_versions", "invoice_line_versions", "document_links", "audit_events")}
    return sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def test_populated_history_downgrade_reupgrade_preserves_every_row(pg, work, source, profile):
    opened = accepted.initialize(pg, work, source)
    accepted.promote(pg, work, source, accepted.save(pg, work, source, opened))
    before = _data_fingerprint(pg, work.a)
    command.downgrade(pg.config, PREVIOUS)
    try:
        assert _data_fingerprint(pg, work.a) == before
        if profile == "postgres":
            with pytest.raises(DBAPIError, match="REVIEW_RUNTIME_AUTHORITY"):
                _runtime_guard(pg)
        else:
            _runtime_guard(pg)
    finally:
        command.upgrade(pg.config, HEAD)
    assert _data_fingerprint(pg, work.a) == before
    _runtime_guard(pg)


@pytest.mark.parametrize("owner", ["ap_employee_user", "ap_employee_worker", "ap_employee_execution_owner", "ap_employee_worker_test_unmapped"])
def test_unsafe_owner_profiles_fail_closed(pg, owner):
    with topology(pg, owner):
        with pytest.raises(DBAPIError, match="REVIEW_RUNTIME_AUTHORITY"):
            _runtime_guard(pg)
    _runtime_guard(pg)


@pytest.mark.parametrize("change,restore", [
    ("ALTER ROLE ap_employee_user SUPERUSER", "ALTER ROLE ap_employee_user NOSUPERUSER"),
    ("ALTER ROLE ap_employee_user BYPASSRLS", "ALTER ROLE ap_employee_user NOBYPASSRLS"),
    ("ALTER ROLE ap_employee_user CREATEDB", "ALTER ROLE ap_employee_user NOCREATEDB"),
    ("ALTER ROLE ap_employee_user CREATEROLE", "ALTER ROLE ap_employee_user NOCREATEROLE"),
    ("ALTER ROLE ap_employee_user REPLICATION", "ALTER ROLE ap_employee_user NOREPLICATION"),
    ("GRANT ap_employee_migration TO ap_employee_user", "REVOKE ap_employee_migration FROM ap_employee_user"),
    ("GRANT ap_employee_execution_owner TO ap_employee_user", "REVOKE ap_employee_execution_owner FROM ap_employee_user"),
    ("GRANT ap_employee_worker TO ap_employee_user", "REVOKE ap_employee_worker FROM ap_employee_user"),
    ("GRANT postgres TO ap_employee_user", "REVOKE postgres FROM ap_employee_user"),
    ("GRANT ap_employee_user TO ap_employee_worker_test_a", "REVOKE ap_employee_user FROM ap_employee_worker_test_a"),
    ("GRANT CREATE ON DATABASE ap_employee_test TO ap_employee_user", "REVOKE CREATE ON DATABASE ap_employee_test FROM ap_employee_user"),
    ("GRANT CREATE ON SCHEMA public TO ap_employee_user", "REVOKE CREATE ON SCHEMA public FROM ap_employee_user"),
    ("GRANT CREATE ON SCHEMA ap_execution TO ap_employee_user", "REVOKE CREATE ON SCHEMA ap_execution FROM ap_employee_user"),
    ("ALTER TABLE document_reviews OWNER TO postgres", "ALTER TABLE document_reviews OWNER TO ap_employee_migration"),
    ("ALTER TABLE document_reviews DISABLE ROW LEVEL SECURITY", "ALTER TABLE document_reviews ENABLE ROW LEVEL SECURITY"),
    ("ALTER TABLE document_reviews NO FORCE ROW LEVEL SECURITY", "ALTER TABLE document_reviews FORCE ROW LEVEL SECURITY"),
    ("CREATE POLICY unexpected_repair_policy ON document_reviews USING(true)", "DROP POLICY unexpected_repair_policy ON document_reviews"),
    ("GRANT SELECT ON document_reviews TO ap_employee_worker", "REVOKE SELECT ON document_reviews FROM ap_employee_worker"),
    ("GRANT SELECT ON document_reviews TO ap_employee_execution_owner", "REVOKE SELECT ON document_reviews FROM ap_employee_execution_owner"),
    ("GRANT SELECT ON document_reviews TO ap_employee_worker_test_a", "REVOKE SELECT ON document_reviews FROM ap_employee_worker_test_a"),
    ("GRANT UPDATE(document_id) ON document_reviews TO ap_employee_user", "REVOKE UPDATE(document_id) ON document_reviews FROM ap_employee_user"),
    ("ALTER SCHEMA public OWNER TO ap_employee_user", "ALTER SCHEMA public OWNER TO pg_database_owner"),
    ("ALTER SCHEMA ap_execution OWNER TO ap_employee_user", "ALTER SCHEMA ap_execution OWNER TO ap_employee_migration"),
    ("GRANT EXECUTE ON FUNCTION public.review_runtime() TO PUBLIC", "REVOKE EXECUTE ON FUNCTION public.review_runtime() FROM PUBLIC"),
    ("GRANT EXECUTE ON FUNCTION public.review_runtime() TO ap_employee_worker", "REVOKE EXECUTE ON FUNCTION public.review_runtime() FROM ap_employee_worker"),
    ("ALTER FUNCTION public.review_runtime() OWNER TO postgres", "ALTER FUNCTION public.review_runtime() OWNER TO ap_employee_migration"),
    ("ALTER FUNCTION public.review_runtime() PARALLEL SAFE", "ALTER FUNCTION public.review_runtime() PARALLEL UNSAFE"),
])
def test_runtime_contamination_fails_closed(pg, profile, change, restore):
    engine = create_engine(pg.urls["TEST_ADMIN_DATABASE_URL"], hide_parameters=True)
    try:
        with engine.begin() as c:
            _admin_identity(c)
            c.execute(text(change))
        with pytest.raises(DBAPIError, match="REVIEW_"):
            _runtime_guard(pg)
    finally:
        with engine.begin() as c:
            _admin_identity(c)
            c.execute(text(restore))
        engine.dispose()
    _runtime_guard(pg)


def test_empty_lifecycle_and_exact_catalog_restore(pg):
    command.downgrade(pg.config, PREVIOUS)
    with pg.migration.connect() as c:
        before = security_catalog(c)
    command.upgrade(pg.config, HEAD)
    command.downgrade(pg.config, PREVIOUS)
    with pg.migration.connect() as c:
        assert security_catalog(c) == before
    command.upgrade(pg.config, HEAD)


@pytest.mark.parametrize("change,restore", [
    ("ALTER FUNCTION public.review_runtime() SECURITY DEFINER", "ALTER FUNCTION public.review_runtime() SECURITY INVOKER"),
    ("ALTER FUNCTION public.review_runtime() STRICT", "ALTER FUNCTION public.review_runtime() CALLED ON NULL INPUT"),
    ("ALTER FUNCTION public.review_runtime() COST 101", "ALTER FUNCTION public.review_runtime() COST 100"),
    ("ALTER FUNCTION public.review_runtime() STABLE", "ALTER FUNCTION public.review_runtime() VOLATILE"),
    ("ALTER FUNCTION public.review_runtime() SET search_path=public", "ALTER FUNCTION public.review_runtime() SET search_path=pg_catalog,public,pg_temp"),
    ("GRANT EXECUTE ON FUNCTION public.review_runtime() TO PUBLIC", "REVOKE EXECUTE ON FUNCTION public.review_runtime() FROM PUBLIC"),
    ("GRANT EXECUTE ON FUNCTION public.review_runtime() TO ap_employee_worker", "REVOKE EXECUTE ON FUNCTION public.review_runtime() FROM ap_employee_worker"),
    ("CREATE OR REPLACE FUNCTION public.review_runtime() RETURNS void LANGUAGE plpgsql AS $$ BEGIN NULL; END $$", None),
    ("ALTER ROLE ap_employee_user SUPERUSER", "ALTER ROLE ap_employee_user NOSUPERUSER"),
    ("ALTER TABLE document_reviews OWNER TO postgres", "ALTER TABLE document_reviews OWNER TO ap_employee_migration"),
    ("ALTER TABLE document_reviews DISABLE ROW LEVEL SECURITY", "ALTER TABLE document_reviews ENABLE ROW LEVEL SECURITY"),
    ("ALTER TABLE document_reviews NO FORCE ROW LEVEL SECURITY", "ALTER TABLE document_reviews FORCE ROW LEVEL SECURITY"),
    ("CREATE POLICY unexpected_repair_policy ON document_reviews USING(true)", "DROP POLICY unexpected_repair_policy ON document_reviews"),
    ("GRANT SELECT ON document_reviews TO ap_employee_worker", "REVOKE SELECT ON document_reviews FROM ap_employee_worker"),
    ("GRANT UPDATE ON invoice_versions TO ap_employee_user", "REVOKE UPDATE ON invoice_versions FROM ap_employee_user"),
])
def test_upgrade_refuses_modified_original_function_or_topology_before_replacement(pg, change, restore):
    command.downgrade(pg.config, PREVIOUS)
    engine = create_engine(pg.urls["TEST_ADMIN_DATABASE_URL"], hide_parameters=True)
    try:
        with engine.begin() as c:
            _admin_identity(c)
            original = c.scalar(text("SELECT pg_get_functiondef('public.review_runtime()'::regprocedure)"))
            c.execute(text(change))
            contaminated = c.scalar(text("SELECT pg_get_functiondef('public.review_runtime()'::regprocedure)"))
        with pytest.raises(RuntimeError, match="0032 authority precondition failed"):
            command.upgrade(pg.config, HEAD)
        with pg.migration.connect() as c:
            assert c.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS
            assert c.scalar(text("SELECT pg_get_functiondef('public.review_runtime()'::regprocedure)")) == contaminated
    finally:
        with engine.begin() as c:
            _admin_identity(c)
            if restore:
                c.execute(text(restore))
            c.execute(text(original))
        engine.dispose()
        command.upgrade(pg.config, HEAD)
