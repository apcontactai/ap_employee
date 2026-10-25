"""Real isolated PostgreSQL intake authority, storage failures and concurrent writers."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO
import os
from threading import Barrier
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, event, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domain.enums import MembershipStatus
from app.domain.intake import DocumentContentIdentity, IntakeAttachment, IntakeStoredObject, IntakeSubmission
from app.domain.models import AuditEvent, Document, MembershipRoleAssignment, Organization, OrganizationMembership, Permission, Role, RolePermission, User
from app.domain.enums import DocumentSource, DocumentSecurityStatus
from app.services.authorization import TenantContext
from app.services import intake
from app.storage.local import LocalFilesystemDocumentStorage
from tests.test_m4_intake import PDF, settings

HEAD = "0028_canonical_quarantined_intake"
PREVIOUS = "0027_controlled_internal_outbox"
TABLES = ("intake_submissions", "intake_attachments", "intake_stored_objects", "document_content_identities")
ROLES = {"TEST_DATABASE_URL":"ap_employee_migration", "TEST_RUNTIME_DATABASE_URL":"ap_employee_user",
    "TEST_WORKER_A_DATABASE_URL":"ap_employee_worker_test_a", "TEST_WORKER_A2_DATABASE_URL":"ap_employee_worker_test_a2",
    "TEST_WORKER_B_DATABASE_URL":"ap_employee_worker_test_b", "TEST_WORKER_UNMAPPED_DATABASE_URL":"ap_employee_worker_test_unmapped",
    "TEST_ADMIN_DATABASE_URL":"postgres"}


def safe_urls():
    urls = {}
    for key, role in ROLES.items():
        raw = os.environ.get(key)
        assert raw, key + " is required"
        url = make_url(raw)
        assert (url.database, url.port, url.username)==("ap_employee_test",5433,role)
        assert url.host in ("localhost", "127.0.0.1", "::1")
        urls[key] = raw
    for key, role in ROLES.items():
        engine = create_engine(urls[key], hide_parameters=True, connect_args={"options":"-c default_transaction_read_only=on"})
        try:
            with engine.connect() as c:
                assert tuple(c.execute(text("SELECT current_database(),session_user,current_user,inet_server_port(),current_setting('server_version_num'),current_setting('server_encoding')")).one()) == ("ap_employee_test",role,role,5433,"170011","UTF8")
        finally:engine.dispose()
    return urls


@pytest.fixture(scope="module")
def pg():
    urls = safe_urls()
    migration = create_engine(urls["TEST_DATABASE_URL"], hide_parameters=True)
    assert inspect(migration).get_table_names(schema="public") == []
    previous = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = urls["TEST_DATABASE_URL"]
    get_settings.cache_clear()
    config = Config("alembic.ini")
    runtime = create_engine(urls["TEST_RUNTIME_DATABASE_URL"], hide_parameters=True)
    try:
        command.upgrade(config, PREVIOUS)
        with migration.connect() as c:
            accepted_functions=c.execute(text("SELECT proname,pg_get_function_identity_arguments(oid),pg_get_functiondef(oid),proacl::text FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace ORDER BY 1,2")).all()
        command.upgrade(config, HEAD)
        with migration.connect() as c:
            assert c.execute(text("SELECT proname,pg_get_function_identity_arguments(oid),pg_get_functiondef(oid),proacl::text FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace ORDER BY 1,2")).all()==accepted_functions
        # Fresh databases do not inherit the manual M1 current-table grants.
        # Reproduce the established runtime baseline, not elevated test access.
        with migration.begin() as c:
            c.execute(text("GRANT SELECT ON users, organization_memberships, roles, role_permissions, membership_role_assignments, permissions, audit_events TO ap_employee_user"))
            c.execute(text("GRANT INSERT ON audit_events TO ap_employee_user"))
        yield SimpleNamespace(migration=migration, runtime=runtime, config=config, urls=urls)
    finally:
        command.downgrade(config, "base")
        with migration.begin() as c:c.execute(text("DROP TABLE alembic_version"))
        runtime.dispose()
        migration.dispose()
        if previous is None:os.environ.pop("MIGRATION_DATABASE_URL",None)
        else:os.environ["MIGRATION_DATABASE_URL"] = previous
        get_settings.cache_clear()


@pytest.fixture
def work(pg, tmp_path):
    tenants = []
    with Session(pg.migration) as db:
        for label in ("a", "b"):
            org = Organization(name="M4 " + str(uuid4()))
            db.add(org);db.flush()
            user = User(organization_id=org.id, email=str(uuid4())+"@example.test")
            db.add(user);db.flush()
            membership = OrganizationMembership(organization_id=org.id, user_id=user.id, status=MembershipStatus.ACTIVE)
            role = Role(organization_id=org.id, key=str(uuid4()), name="Intake test")
            db.add_all([membership,role]);db.flush()
            for code in ("document.read", "document.upload"):
                permission = db.scalar(select(Permission).where(Permission.code==code))
                db.add(RolePermission(role_id=role.id, permission_id=permission.id))
            db.add(MembershipRoleAssignment(organization_id=org.id, membership_id=membership.id, role_id=role.id))
            tenants.append(TenantContext(org.id,user.id))
        db.commit()
    w = SimpleNamespace(a=tenants[0], b=tenants[1], storage=LocalFilesystemDocumentStorage(tmp_path,20*1024*1024))
    try:yield w
    finally:
        # Owner cleanup of only fixture tenants after assertions. Protected
        # history is never deletable by the runtime or downgrade itself.
        with pg.migration.begin() as c:
            for t in TABLES:c.execute(text(f"ALTER TABLE {t} DISABLE TRIGGER intake_history"))
            for tenant in tenants:
                c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org":str(tenant.organization_id)})
                for t in ("intake_stored_objects", "intake_attachments", "document_content_identities", "intake_submissions", "document_links", "documents", "invoices", "vendors", "audit_events", "membership_role_assignments"):
                    c.execute(text(f"DELETE FROM {t} WHERE organization_id=:org"), {"org":tenant.organization_id})
                c.execute(text("DELETE FROM role_permissions WHERE role_id IN (SELECT id FROM roles WHERE organization_id=:org)"), {"org":tenant.organization_id})
                for t in ("roles", "organization_memberships", "users"):
                    c.execute(text(f"DELETE FROM {t} WHERE organization_id=:org"), {"org":tenant.organization_id})
                c.execute(text("DELETE FROM organizations WHERE id=:org"), {"org":tenant.organization_id})
            for t in TABLES:c.execute(text(f"ALTER TABLE {t} ENABLE TRIGGER intake_history"))


def submit(pg, work, key="key", tenant=None, content=PDF, count=1, channel="WEB", db=None):
    def call(session):
        return intake.submit_intake(session, storage=work.storage, tenant=tenant or work.a,
            idempotency_key=key, inputs=[intake.UploadInput("a.pdf","application/pdf",BytesIO(content)) for _ in range(count)], settings=settings(), channel=channel)
    if db is not None:return call(db)
    with Session(pg.runtime) as session:return call(session)


def state(pg, tenant):
    with pg.migration.connect() as c:
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org":str(tenant.organization_id)})
        return {t:c.scalar(text(f"SELECT count(*) FROM {t} WHERE organization_id=:org"), {"org":tenant.organization_id}) for t in (*TABLES,"documents","document_links","background_jobs","background_job_runs","ap_work_items","invoices","audit_events")}


def reconcile(pg, work, identity):
    with Session(pg.runtime) as db:return intake.reconcile_intake(db, storage=work.storage, tenant=work.a, submission_id=UUID(identity))


def expire(pg, tenant):
    with pg.migration.begin() as c:
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org":str(tenant.organization_id)})
        c.execute(text("ALTER TABLE intake_stored_objects DISABLE TRIGGER intake_history"))
        c.execute(text("UPDATE intake_stored_objects SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE state='UPLOADING'"))
        c.execute(text("ALTER TABLE intake_stored_objects ENABLE TRIGGER intake_history"))


def test_real_replay_and_singleton_audit(pg, work):
    first = submit(pg,work,count=2)
    before = state(pg,work.a)
    assert submit(pg,work,count=2)==first
    assert state(pg,work.a)==before
    assert first["status"]=="QUARANTINED"
    assert before["documents"]==before["document_content_identities"]==1
    assert before["intake_attachments"]==2
    assert all(before[t]==0 for t in ("invoices","ap_work_items","background_jobs","background_job_runs","document_links"))


def test_real_conflict(pg, work):
    submit(pg,work)
    before=state(pg,work.a)
    with pytest.raises(intake.IntakeConflict):submit(pg,work,content=PDF+b" ")
    assert state(pg,work.a)==before


def test_cross_tenant_identical_bytes_are_independent(pg, work):
    a=submit(pg,work)
    b=submit(pg,work,tenant=work.b)
    assert a["attachments"][0]["document_id"]!=b["attachments"][0]["document_id"]
    assert state(pg,work.a)["documents"]==state(pg,work.b)["documents"]==1


@pytest.mark.parametrize("same_key",[False,True])
def test_simultaneous_transport_and_content_arbitration(pg, work, same_key):
    barrier=Barrier(2)
    acquired,release=Event(),Event()
    pids,winner=[],[]
    def target(statement):
        return statement.startswith("INSERT INTO intake_submissions") if same_key else statement.startswith("SELECT pg_advisory_xact_lock(")
    def before(c,cursor,statement,parameters,context,executemany):
        if target(statement):
            pids.append(c.connection.driver_connection.info.backend_pid)
            barrier.wait(10)  # Both are immediately before actual arbitration.
    def after(c,cursor,statement,parameters,context,executemany):
        if target(statement) and not winner:
            winner.append(c.connection.driver_connection.info.backend_pid)
            acquired.set()
            assert release.wait(10)
    event.listen(pg.runtime,"before_cursor_execute",before)
    event.listen(pg.runtime,"after_cursor_execute",after)
    def run(i):
        return submit(pg,work,key="same" if same_key else str(i))
    try:
        with ThreadPoolExecutor(2) as pool:
            futures=[pool.submit(run,i) for i in range(2)]
            assert acquired.wait(10)
            assert len(set(pids))==2
            loser=next(pid for pid in pids if pid!=winner[0])
            deadline=monotonic()+5
            contended=False
            while monotonic()<deadline:
                with pg.migration.connect() as c:
                    contended=c.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE pid=:pid AND NOT granted AND locktype IN ('transactionid','spectoken','advisory'))"),{"pid":loser})
                if contended:break
                sleep(0.01)
            release.set()
            assert contended,"Expected actual PostgreSQL arbitration contention"
            results=[future.result(10) for future in futures]
    finally:
        release.set()
        event.remove(pg.runtime,"before_cursor_execute",before)
        event.remove(pg.runtime,"after_cursor_execute",after)
    # An in-flight replay may initially observe INCOMPLETE; durable replay
    # returns the exact original result after the winning request completes.
    if same_key:
        results=[submit(pg,work,key="same"),submit(pg,work,key="same")]
        assert results[0]==results[1]
    snapshot=state(pg,work.a)
    assert snapshot["documents"]==snapshot["document_content_identities"]==1
    assert snapshot["intake_submissions"]==snapshot["intake_attachments"]==(1 if same_key else 2)
    assert len({r["attachments"][0]["document_id"] for r in results})==1


def test_same_key_different_content_race(pg,work):
    barrier=Barrier(2)
    def run(i):
        barrier.wait(10)
        try:return submit(pg,work,content=PDF+(b" "*i))["id"]
        except intake.IntakeConflict:return "CONFLICT"
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(run,range(2)))
    assert results.count("CONFLICT")==1
    assert state(pg,work.a)["intake_submissions"]==1


def test_lost_final_commit_ack_does_not_delete_or_duplicate(pg,work,monkeypatch):
    with Session(pg.runtime) as db:
        original=db.commit
        lost=False
        def commit():
            nonlocal lost
            finalized=bool(db.scalar(select(func.count()).select_from(IntakeStoredObject).where(IntakeStoredObject.state=="REFERENCED")))
            original()
            if finalized and not lost:
                lost=True
                raise OSError("simulated lost response")
        monkeypatch.setattr(db,"commit",commit)
        result=submit(pg,work,db=db)
        assert lost and result["status"]=="QUARANTINED"
    before=state(pg,work.a)
    assert submit(pg,work)==result
    assert state(pg,work.a)==before
    assert len([p for p in work.storage.root.rglob("*") if p.is_file()])==1


def test_db_finalization_rollback_preserves_recoverable_staging(pg,work,monkeypatch):
    original=intake._finalize
    def fail(*a,**kw):
        original(*a,**kw)
        raise RuntimeError("rollback after all finalization writes")
    with monkeypatch.context() as m:
        m.setattr(intake,"_finalize",fail)
        result=submit(pg,work)
    assert result["status"]=="INCOMPLETE"
    snapshot=state(pg,work.a)
    assert snapshot["intake_submissions"]==1 and snapshot["documents"]==snapshot["document_content_identities"]==0
    assert reconcile(pg,work,result["id"])["cleaned"]==1
    assert submit(pg,work)["status"]=="QUARANTINED"


@pytest.mark.parametrize("after_write",[False,True])
def test_storage_failure_is_truthful_and_retryable(pg,work,monkeypatch,after_write):
    original=work.storage.store
    def broken(**kw):
        if after_write:original(**kw)
        raise OSError("synthetic storage failure")
    with monkeypatch.context() as m:
        m.setattr(work.storage,"store",broken)
        result=submit(pg,work)
    assert result["status"]=="INCOMPLETE" and result["attachments"][0]["document_id"] is None
    assert state(pg,work.a)["documents"]==0
    assert submit(pg,work)["status"]=="QUARANTINED"


def test_corrupt_written_object_is_not_finalized(pg,work,monkeypatch):
    original=work.storage.store
    def corrupt(**kw):
        stored=original(**kw)
        (work.storage.root/stored.storage_reference).write_bytes(b"corrupted")
        return stored
    monkeypatch.setattr(work.storage,"store",corrupt)
    assert submit(pg,work)["status"]=="INCOMPLETE"
    assert state(pg,work.a)["documents"]==0


def test_expired_writer_fenced_and_reconciled(pg,work):
    tenant=work.a
    prepared=intake.prepare_uploads([intake.UploadInput("a.pdf","application/pdf",BytesIO(PDF))],settings())
    try:
        with Session(pg.runtime) as db:
            sid=intake._reserve(db,tenant,"key","WEB",prepared)
            aid=db.scalar(select(IntakeAttachment.id).where(IntakeAttachment.submission_id==sid))
            object_id,token=intake._lease(db,tenant,aid)
        stored=work.storage.store(organization_id=tenant.organization_id,document_id=object_id,source=BytesIO(PDF))
        expire(pg,tenant)
        with Session(pg.runtime) as db:
            with pytest.raises(intake.IntakeError,match="FENCED"):
                intake._finalize(db,work.storage,tenant,aid,object_id,token,stored)
        assert reconcile(pg,work,str(sid))["cleaned"]==1
        assert not (work.storage.root/stored.storage_reference).exists()
        assert submit(pg,work)["status"]=="QUARANTINED"
    finally:
        for p in prepared:p.source.close()


def test_live_upload_cannot_be_cleaned(pg,work):
    prepared=intake.prepare_uploads([intake.UploadInput("a.pdf","application/pdf",BytesIO(PDF))],settings())
    try:
        with Session(pg.runtime) as db:
            sid=intake._reserve(db,work.a,"key","WEB",prepared)
            aid=db.scalar(select(IntakeAttachment.id).where(IntakeAttachment.submission_id==sid))
            intake._lease(db,work.a,aid)
        assert reconcile(pg,work,str(sid))["cleaned"]==0
    finally:
        for p in prepared:p.source.close()


def test_duplicate_losing_object_cleaned_without_touching_evidence(pg,work):
    first=submit(pg,work)
    second=submit(pg,work,key="second")
    assert first["attachments"][0]["document_id"]==second["attachments"][0]["document_id"]
    assert second["attachments"][0]["staging_status"]=="ORPHAN"
    assert reconcile(pg,work,second["id"])["cleaned"]==1
    assert reconcile(pg,work,first["id"])["cleaned"]==0
    assert len([p for p in work.storage.root.rglob("*") if p.is_file()])==1


@pytest.mark.parametrize("table",TABLES)
def test_rls_owner_and_force_state(pg,work,table):
    submit(pg,work)
    with pg.migration.connect() as c:
        assert c.execute(text("SELECT pg_get_userbyid(relowner),relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=CAST(:t AS regclass)"),{"t":table}).one()==("ap_employee_migration",True,True)
    with pg.runtime.connect() as c:
        assert c.scalar(text(f"SELECT count(*) FROM {table}"))==0
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{"org":str(work.b.organization_id)})
        assert c.scalar(text(f"SELECT count(*) FROM {table}"))==0


@pytest.mark.parametrize("role_key",[k for k in ROLES if k.startswith("TEST_WORKER_")])
def test_workers_have_no_intake_dml_or_hash_oracle(pg,work,role_key):
    submit(pg,work)
    engine=create_engine(pg.urls[role_key],hide_parameters=True)
    try:
        for table in TABLES:
            with engine.connect() as c:
                c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{"org":str(work.a.organization_id)})
                for privilege in ("SELECT","INSERT","UPDATE","DELETE"):
                    assert not c.scalar(text("SELECT has_table_privilege(session_user,:t,:p)"),{"t":table,"p":privilege})
                with pytest.raises(DBAPIError):c.execute(text(f"SELECT * FROM {table}"))
    finally:engine.dispose()


@pytest.mark.parametrize("table",TABLES)
def test_runtime_cannot_delete_or_rewrite_identity(pg,work,table):
    submit(pg,work)
    with Session(pg.runtime) as db:
        intake._authorize(db,work.a)
        with pytest.raises(DBAPIError):db.execute(text(f"DELETE FROM {table}"))
    with Session(pg.runtime) as db:
        intake._authorize(db,work.a)
        with pytest.raises(DBAPIError):db.execute(text(f"UPDATE {table} SET organization_id=:other"),{"other":work.b.organization_id})


def test_quarantine_cannot_be_linked_to_invoice(pg,work):
    result=submit(pg,work)
    with Session(pg.runtime) as db:
        intake._authorize(db,work.a)
        # BEFORE trigger rejects quarantine before even a guessed invoice FK.
        with pytest.raises(DBAPIError,match="INTAKE_QUARANTINED"):
            db.execute(text("INSERT INTO document_links(id,organization_id,document_id,invoice_id,created_by_actor_type,created_by_user_id) VALUES (:id,:org,:doc,:invoice,'HUMAN',:usr)"),
                {"id":uuid4(),"org":work.a.organization_id,"doc":UUID(result["attachments"][0]["document_id"]),"invoice":uuid4(),"usr":work.a.user_id})


def test_no_new_public_function_execute_or_definer(pg):
    with pg.migration.connect() as c:
        assert c.execute(text("SELECT prosecdef,provolatile,proparallel,proconfig,has_function_privilege('public','public.guard_intake_history()','EXECUTE') FROM pg_proc WHERE oid='public.guard_intake_history()'::regprocedure")).one()==(False,'v','u',['search_path=pg_catalog, public, pg_temp'],False)


def test_downgrade_refuses_evidence_atomically(pg,work):
    submit(pg,work)
    with pytest.raises(RuntimeError,match="protected M4 intake evidence"):
        command.downgrade(pg.config,PREVIOUS)
    with pg.migration.connect() as c:
        assert c.scalar(text("SELECT version_num FROM alembic_version"))==HEAD
        assert c.scalar(text("SELECT bool_and(relforcerowsecurity) FROM pg_class WHERE relname IN ('intake_submissions','intake_attachments','intake_stored_objects','document_content_identities')"))


def test_empty_downgrade_reupgrade_restores_catalog(pg):
    with pg.migration.connect() as c:
        before=c.execute(text("SELECT proname,pg_get_functiondef(oid) FROM pg_proc WHERE oid='public.guard_intake_history()'::regprocedure")).all()
    command.downgrade(pg.config,PREVIOUS)
    assert not inspect(pg.migration).has_table("intake_submissions")
    command.upgrade(pg.config,HEAD)
    with pg.migration.connect() as c:
        assert c.execute(text("SELECT proname,pg_get_functiondef(oid) FROM pg_proc WHERE oid='public.guard_intake_history()'::regprocedure")).all()==before


def seed_historical(pg, work, *, proven=True):
    from hashlib import sha256
    identity=uuid4()
    stored=work.storage.store(organization_id=work.a.organization_id,document_id=identity,source=BytesIO(PDF))
    with Session(pg.migration) as db:
        intake._authorize(db,work.a)
        document=Document(id=identity,organization_id=work.a.organization_id,original_filename="legacy.pdf",
            size_bytes=len(PDF),content_sha256=sha256(PDF).hexdigest() if proven else None,
            content_type="application/pdf",storage_reference=stored.storage_reference,
            source=DocumentSource.MANUAL_UPLOAD if proven else DocumentSource.LEGACY_UNKNOWN,
            security_status=DocumentSecurityStatus.UNASSESSED,
            created_by_actor_type="HUMAN",created_by_user_id=work.a.user_id)
        db.add(document);db.commit()
    return identity


def test_unique_verified_historical_document_is_reused_without_rewriting(pg,work):
    identity=seed_historical(pg,work)
    with Session(pg.migration) as db:
        intake._authorize(db,work.a)
        before=dict(db.execute(text("SELECT * FROM documents WHERE id=:id"),{"id":identity}).mappings().one())
    result=submit(pg,work)
    assert result["attachments"][0]["document_id"]==str(identity)
    assert state(pg,work.a)["documents"]==1
    with Session(pg.migration) as db:
        intake._authorize(db,work.a)
        assert dict(db.execute(text("SELECT * FROM documents WHERE id=:id"),{"id":identity}).mappings().one())==before


def test_unproven_legacy_hash_is_not_certified(pg,work):
    identity=seed_historical(pg,work,proven=False)
    result=submit(pg,work)
    assert result["attachments"][0]["document_id"]!=str(identity)
    with Session(pg.migration) as db:
        intake._authorize(db,work.a)
        assert db.get(Document,identity).content_sha256 is None


def test_ambiguous_historical_hash_requires_review_without_guessing(pg,work):
    seed_historical(pg,work);seed_historical(pg,work)
    result=submit(pg,work)
    assert result["status"]=="REVIEW_REQUIRED"
    assert result["attachments"][0]["document_id"] is None
    assert result["attachments"][0]["failure_code"]=="HISTORICAL_REVIEW"
    before=state(pg,work.a)
    assert before["documents"]==2 and before["document_content_identities"]==0
    assert submit(pg,work)==result and state(pg,work.a)==before


def test_missing_historical_bytes_cannot_be_certified(pg,work):
    identity=seed_historical(pg,work)
    work.storage.delete(f"{work.a.organization_id}/{identity}")
    result=submit(pg,work)
    assert result["status"]=="INCOMPLETE"
    assert state(pg,work.a)["document_content_identities"]==0


def test_two_cleaners_do_not_duplicate_cleanup(pg,work):
    submit(pg,work)
    result=submit(pg,work,key="second")
    barrier=Barrier(2)
    def run(_):
        barrier.wait(10)
        return reconcile(pg,work,result["id"])["cleaned"]
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(run,range(2)))
    assert sum(results)==1
    with Session(pg.migration) as db:
        intake._authorize(db,work.a)
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.event_type=="intake.orphan_cleaned",AuditEvent.organization_id==work.a.organization_id))==1


def test_cleanup_competing_with_live_finalizer_preserves_object(pg,work,monkeypatch):
    finalizing,release,cleaner=Event(),Event(),Event()
    original=intake._audit
    def audit(db,tenant,code,identity,**metadata):
        original(db,tenant,code,identity,**metadata)
        if code=="attachment_finalized":
            finalizing.set()
            assert release.wait(10)
    monkeypatch.setattr(intake,"_audit",audit)
    with ThreadPoolExecutor(2) as pool:
        producer=pool.submit(submit,pg,work)
        assert finalizing.wait(10)
        with Session(pg.migration) as db:
            intake._authorize(db,work.a)
            sid=str(db.scalar(select(IntakeSubmission.id)))
        def clean():
            cleaner.set()
            return reconcile(pg,work,sid)
        consumer=pool.submit(clean)
        assert cleaner.wait(10)
        release.set()
        assert producer.result(10)["status"]=="QUARANTINED"
        assert consumer.result(10)["cleaned"]==0
    assert len([p for p in work.storage.root.rglob("*") if p.is_file()])==1


def test_cross_tenant_attachment_fk_is_rejected(pg,work):
    result=submit(pg,work)
    with Session(pg.migration) as db:
        intake._authorize(db,work.b)
        with pytest.raises(DBAPIError):
            db.add(IntakeAttachment(organization_id=work.b.organization_id,submission_id=UUID(result["id"]),ordinal=1,
                filename="a.pdf",detected_content_type="application/pdf",size_bytes=1,content_sha256="0"*64))
            db.flush()


@pytest.mark.parametrize("patch",["state=NULL", "state='SAFE'", "lease_token=NULL", "lease_expires_at=NULL"])
def test_invalid_storage_state_and_lease_shapes_rejected(pg,work,patch):
    prepared=intake.prepare_uploads([intake.UploadInput("a.pdf","application/pdf",BytesIO(PDF))],settings())
    try:
        with Session(pg.runtime) as db:
            sid=intake._reserve(db,work.a,"key","WEB",prepared)
            aid=db.scalar(select(IntakeAttachment.id).where(IntakeAttachment.submission_id==sid))
            intake._lease(db,work.a,aid)
        with Session(pg.runtime) as db:
            intake._authorize(db,work.a)
            with pytest.raises(DBAPIError):db.execute(text("UPDATE intake_stored_objects SET "+patch))
    finally:
        for p in prepared:p.source.close()


def test_upgrade_with_legacy_documents_does_not_backfill_certificates(pg):
    command.downgrade(pg.config,PREVIOUS)
    org,doc=uuid4(),uuid4()
    try:
        with pg.migration.begin() as c:
            c.execute(text("INSERT INTO organizations(id,name) VALUES (:org,'M4 migration history')"),{"org":org})
            c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{"org":str(org)})
            c.execute(text("INSERT INTO documents(id,organization_id,original_filename,size_bytes,storage_reference,source,security_status) VALUES (:doc,:org,'unknown',1,:ref,'LEGACY_UNKNOWN','UNASSESSED')"),{"doc":doc,"org":org,"ref":str(uuid4())})
        command.upgrade(pg.config,HEAD)
        with pg.migration.begin() as c:
            c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{"org":str(org)})
            assert c.execute(text("SELECT content_sha256,source,security_status FROM documents WHERE id=:doc"),{"doc":doc}).one()==(None,'LEGACY_UNKNOWN','UNASSESSED')
            assert c.scalar(text("SELECT count(*) FROM document_content_identities"))==0
    finally:
        with pg.migration.begin() as c:
            c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{"org":str(org)})
            c.execute(text("DELETE FROM documents WHERE id=:doc"),{"doc":doc})
            c.execute(text("DELETE FROM organizations WHERE id=:org"),{"org":org})


def test_final_live_time_fence_rolls_back_all_finalization(pg,work,monkeypatch):
    prepared=intake.prepare_uploads([intake.UploadInput("a.pdf","application/pdf",BytesIO(PDF))],settings())
    try:
        with Session(pg.runtime) as db:
            sid=intake._reserve(db,work.a,"key","WEB",prepared)
            aid=db.scalar(select(IntakeAttachment.id).where(IntakeAttachment.submission_id==sid))
            oid,token=intake._lease(db,work.a,aid)
        stored=work.storage.store(organization_id=work.a.organization_id,document_id=oid,source=BytesIO(PDF))
        with pg.migration.begin() as c:
            c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{"org":str(work.a.organization_id)})
            c.execute(text("ALTER TABLE intake_stored_objects DISABLE TRIGGER intake_history"))
            c.execute(text("UPDATE intake_stored_objects SET lease_expires_at=clock_timestamp()+interval '500 milliseconds' WHERE id=:id"),{"id":oid})
            c.execute(text("ALTER TABLE intake_stored_objects ENABLE TRIGGER intake_history"))
        original=intake._now
        calls=0
        def now(db):
            nonlocal calls
            calls+=1
            if calls==3:db.execute(text("SELECT pg_sleep(0.6)"))
            return original(db)
        monkeypatch.setattr(intake,"_now",now)
        with Session(pg.runtime) as db:
            with pytest.raises(intake.IntakeError,match="FENCED"):
                intake._finalize(db,work.storage,work.a,aid,oid,token,stored)
        assert calls==3
        assert state(pg,work.a)["documents"]==state(pg,work.a)["document_content_identities"]==0
        with Session(pg.migration) as db:
            intake._authorize(db,work.a)
            assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.event_type=="intake.attachment_finalized",AuditEvent.organization_id==work.a.organization_id))==0
    finally:
        for p in prepared:p.source.close()


def test_all_accepted_migration_sql_sources_match_m3_commit():
    import subprocess
    from pathlib import Path
    accepted="7554a419f923def8e43c569dd3c31e3198bcfd9d"
    paths=[p for p in Path("alembic/versions").rglob("*") if p.suffix in (".py",".sql") and p.name[:4] in {"0023","0024","0025","0026","0027"}]
    assert len(paths)==13
    for p in paths:
        actual=subprocess.check_output(["git","hash-object","--path",p.as_posix(),p.as_posix()],text=True).strip()
        baseline=subprocess.check_output(["git","rev-parse",accepted+":"+p.as_posix()],text=True).strip()
        assert actual==baseline,p.as_posix()


def test_byte_io_runs_outside_database_transactions(pg,work,monkeypatch):
    with Session(pg.runtime) as db:
        class Source(BytesIO):
            def read(self,n):
                assert not db.in_transaction()
                return super().read(n)
        original=work.storage.store
        def store(**kw):
            assert not db.in_transaction()
            # The short reservation/lease are committed and visible from an
            # independent connection before any persistent quarantine write.
            assert state(pg,work.a)["intake_submissions"]==1
            return original(**kw)
        monkeypatch.setattr(work.storage,"store",store)
        result=intake.submit_intake(db,storage=work.storage,tenant=work.a,idempotency_key="key",
            inputs=[intake.UploadInput("a.pdf","application/pdf",Source(PDF))],settings=settings())
        assert result["status"]=="QUARANTINED"


def seed_invoice_for_legacy_link(pg,work):
    vendor,invoice=uuid4(),uuid4()
    with pg.migration.begin() as c:
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{"org":str(work.a.organization_id)})
        c.execute(text("INSERT INTO vendors(id,organization_id,name) VALUES (:id,:org,'M4 historical fixture')"),{"id":vendor,"org":work.a.organization_id})
        c.execute(text("INSERT INTO invoices(id,organization_id,vendor_id,status) VALUES (:id,:org,:vendor,'RECEIVED')"),{"id":invoice,"org":work.a.organization_id,"vendor":vendor})
    return invoice


def insert_link(db,work,doc,invoice):
    intake._authorize(db,work.a)
    db.execute(text("INSERT INTO document_links(id,organization_id,document_id,invoice_id,created_by_actor_type,created_by_user_id) VALUES (:id,:org,:doc,:invoice,'HUMAN',:usr)"),
        {"id":uuid4(),"org":work.a.organization_id,"doc":doc,"invoice":invoice,"usr":work.a.user_id})


def wait_for_advisory_wait(pg,pid):
    deadline=monotonic()+5
    while monotonic()<deadline:
        with pg.migration.connect() as c:
            if c.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND NOT granted AND pid=:pid)"),{"pid":pid}):return
        sleep(0.01)
    raise AssertionError("Expected a real PostgreSQL advisory lock contender")


@pytest.mark.parametrize("link_wins",[True,False])
def test_quarantine_identity_and_legacy_link_race_is_serialized(pg,work,monkeypatch,link_wins):
    doc=seed_historical(pg,work)
    invoice=seed_invoice_for_legacy_link(pg,work)
    ready,release=Event(),Event()
    pid=[]
    original_audit=intake._audit
    def audit(db,tenant,code,identity,**metadata):
        original_audit(db,tenant,code,identity,**metadata)
        if code=="attachment_finalized" and not link_wins:
            ready.set()
            assert release.wait(10)
    monkeypatch.setattr(intake,"_audit",audit)
    def before(c,cursor,statement,parameters,context,executemany):
        target="INSERT INTO document_content_identities" if link_wins else "INSERT INTO document_links"
        if statement.startswith(target):
            pid.append(c.connection.driver_connection.info.backend_pid)
            ready.set()
    event.listen(pg.runtime,"before_cursor_execute",before)
    try:
        with ThreadPoolExecutor(2) as pool:
            if link_wins:
                with Session(pg.runtime) as link_db:
                    insert_link(link_db,work,doc,invoice)
                    future=pool.submit(submit,pg,work)
                    assert ready.wait(10)
                    wait_for_advisory_wait(pg,pid[-1])
                    link_db.commit()
                    result=future.result(10)
                assert result["status"]=="REVIEW_REQUIRED"
                assert state(pg,work.a)["document_content_identities"]==0
            else:
                producer=pool.submit(submit,pg,work)
                assert ready.wait(10)
                ready.clear()
                def link():
                    with Session(pg.runtime) as db:
                        with pytest.raises(DBAPIError,match="INTAKE_QUARANTINED"):
                            insert_link(db,work,doc,invoice)
                consumer=pool.submit(link)
                assert ready.wait(10)
                wait_for_advisory_wait(pg,pid[-1])
                release.set()
                assert producer.result(10)["status"]=="QUARANTINED"
                consumer.result(10)
                assert state(pg,work.a)["document_links"]==0
    finally:
        release.set()
        event.remove(pg.runtime,"before_cursor_execute",before)


def test_retired_staging_key_cannot_gain_a_document_reference(pg,work,monkeypatch):
    def broken(**kw):raise OSError("bounded test fault")
    monkeypatch.setattr(work.storage,"store",broken)
    result=submit(pg,work)
    assert result["status"]=="INCOMPLETE"
    with Session(pg.migration) as db:
        intake._authorize(db,work.a)
        upload=db.scalar(select(IntakeStoredObject))
        oid=upload.id
    with Session(pg.runtime) as db:
        intake._authorize(db,work.a)
        with pytest.raises(DBAPIError,match="INTAKE_STORAGE_FENCED"):
            db.add(Document(organization_id=work.a.organization_id,original_filename="forged.pdf",content_type="application/pdf",
                size_bytes=len(PDF),content_sha256="0"*64,storage_reference=f"{work.a.organization_id}/{oid}",
                source=DocumentSource.MANUAL_UPLOAD,security_status=DocumentSecurityStatus.UNASSESSED,
                created_by_actor_type="HUMAN",created_by_user_id=work.a.user_id))
            db.flush()


def test_another_tenant_cannot_reference_a_reserved_local_object_key(pg,work):
    from hashlib import sha256
    with Session(pg.runtime) as db:
        intake._authorize(db,work.b)
        with pytest.raises(DBAPIError,match="INTAKE_STORAGE_TENANT_MISMATCH"):
            db.add(Document(organization_id=work.b.organization_id,original_filename="a.pdf",content_type="application/pdf",
                size_bytes=len(PDF),content_sha256=sha256(PDF).hexdigest(),storage_reference=f"{work.a.organization_id}/{uuid4()}",
                source=DocumentSource.MANUAL_UPLOAD,security_status=DocumentSecurityStatus.UNASSESSED,
                created_by_actor_type="HUMAN",created_by_user_id=work.b.user_id))
            db.flush()


@pytest.mark.parametrize("crash_before_failure_record",[False,True])
def test_late_writer_after_committed_cleanup_is_discoverable(pg,work,monkeypatch,crash_before_failure_record):
    # Independent live PostgreSQL connections, pinned across short transactions
    # so this cannot accidentally run on a recycled single backend connection.
    submit(pg,work,key="other-tenant",tenant=work.b)
    other_before=state(pg,work.b)
    ready,resume,cleanup_committed=Event(),Event(),Event()
    writer_pid=[]
    original_store=work.storage.store
    class Crashed(BaseException):pass
    def store(**kw):
        ready.set()  # Lease is committed; physical publication has not started.
        assert resume.wait(10)
        assert cleanup_committed.is_set()
        return original_store(**kw)
    monkeypatch.setattr(work.storage,"store",store)
    if crash_before_failure_record:
        monkeypatch.setattr(intake,"_record_failed_write",lambda *a,**kw:(_ for _ in ()).throw(Crashed()))
    def writer():
        with pg.runtime.connect() as connection,Session(connection) as db:
            writer_pid.append(db.scalar(text("SELECT pg_backend_pid()")))
            db.commit()
            return submit(pg,work,key="late",db=db)
    with ThreadPoolExecutor(1) as pool:
        future=pool.submit(writer)
        try:
            assert ready.wait(10)
            with Session(pg.migration) as db:
                intake._authorize(db,work.a)
                upload=db.scalar(select(IntakeStoredObject))
                oid=upload.id
                sid=str(db.scalar(select(IntakeSubmission.id)))
            expire(pg,work.a)
            with pg.runtime.connect() as connection,Session(connection) as cleaner:
                cleaner_pid=cleaner.scalar(text("SELECT pg_backend_pid()"));cleaner.commit()
                assert cleaner_pid!=writer_pid[0]
                result=intake.reconcile_intake(cleaner,storage=work.storage,tenant=work.a,submission_id=UUID(sid))
                assert result["cleaned"]==1
            # Third-connection read proves CLEANED committed before resuming A.
            with Session(pg.migration) as db:
                intake._authorize(db,work.a)
                assert db.get(IntakeStoredObject,oid).state=="CLEANED"
            cleanup_committed.set();resume.set()
            if crash_before_failure_record:
                with pytest.raises(Crashed):future.result(10)
            else:
                assert future.result(10)["status"]=="INCOMPLETE"
        finally:resume.set()
    reference=f"{work.a.organization_id}/{oid}"
    assert (work.storage.root/reference).exists()  # Actual late publication.
    with Session(pg.migration) as db:
        intake._authorize(db,work.a)
        upload=db.get(IntakeStoredObject,oid)
        assert upload.state==("CLEANED" if crash_before_failure_record else "ORPHAN")
        assert upload.lease_token is upload.lease_expires_at is None
        assert db.scalar(select(IntakeAttachment.document_id)) is None
    assert state(pg,work.a)["documents"]==state(pg,work.a)["document_content_identities"]==0
    assert reconcile(pg,work,sid)["cleaned"]==1
    assert not (work.storage.root/reference).exists()
    assert reconcile(pg,work,sid)["cleaned"]==0
    with Session(pg.migration) as db:
        intake._authorize(db,work.a)
        assert db.get(IntakeStoredObject,oid).state=="CLEANED"
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.event_type=="intake.orphan_cleaned",AuditEvent.organization_id==work.a.organization_id))==2
        event_type="intake.late_publication_observed" if crash_before_failure_record else "intake.cleanup_required"
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.event_type==event_type,AuditEvent.organization_id==work.a.organization_id))==1
    assert state(pg,work.b)==other_before


def test_retired_keys_remain_fairly_watchable_and_never_reused(pg,work):
    prepared=intake.prepare_uploads([intake.UploadInput("a.pdf","application/pdf",BytesIO(PDF))],settings())
    objects=[]
    try:
        with Session(pg.runtime) as db:
            sid=intake._reserve(db,work.a,"watch","WEB",prepared)
            aid=db.scalar(select(IntakeAttachment.id).where(IntakeAttachment.submission_id==sid))
            db.commit()
        for _ in range(12):
            with Session(pg.runtime) as db:
                oid,token=intake._lease(db,work.a,aid)
                objects.append(oid)
                intake._record_failed_write(db,work.a,oid,token,"STORAGE_FAILED",work.storage)
            cleaned=sum(reconcile(pg,work,str(sid))["cleaned"] for _ in range(2))
            assert cleaned==1  # Fair rotation can spend the first pass on watches.
        assert len(set(objects))==12
        # No failure-recording callback follows this publication (crashed writer).
        old=objects[-1]
        work.storage.store(organization_id=work.a.organization_id,document_id=old,source=BytesIO(PDF))
        cleaned=0
        for _ in range(4):
            with Session(pg.runtime) as db:
                result=intake.reconcile_intake(db,storage=work.storage,tenant=work.a,submission_id=sid,limit=3)
            assert result["checked"]<=3
            cleaned+=result["cleaned"]
        assert cleaned==1 and not (work.storage.root/f"{work.a.organization_id}/{old}").exists()
        with Session(pg.runtime) as db:
            new,_=intake._lease(db,work.a,aid)
            assert new not in objects
    finally:
        for item in prepared:item.source.close()


def test_cleaned_watch_without_publication_adds_no_audit(pg,work):
    original=work.storage.store
    def fail(**kw):raise OSError("bounded test fault")
    work.storage.store=fail
    result=submit(pg,work)
    work.storage.store=original
    assert reconcile(pg,work,result["id"])["cleaned"]==1
    before=state(pg,work.a)
    for _ in range(3):
        result=reconcile(pg,work,result["submission"]["id"] if "submission" in result else result["id"])
        assert result["cleaned"]==0 and result["checked"]==1
    assert state(pg,work.a)==before


def test_retired_late_copy_cannot_resurrect_lease_or_delete_new_canonical(pg,work):
    prepared=intake.prepare_uploads([intake.UploadInput("a.pdf","application/pdf",BytesIO(PDF))],settings())
    try:
        with Session(pg.runtime) as db:
            sid=intake._reserve(db,work.a,"key","WEB",prepared)
            aid=db.scalar(select(IntakeAttachment.id).where(IntakeAttachment.submission_id==sid))
            old,token=intake._lease(db,work.a,aid)
        expire(pg,work.a)
        assert reconcile(pg,work,str(sid))["cleaned"]==1
        result=submit(pg,work)
        assert result["status"]=="QUARANTINED"
        with Session(pg.migration) as db:
            intake._authorize(db,work.a)
            document=db.get(Document,UUID(result["attachments"][0]["document_id"]))
            canonical=document.storage_reference
        old_reference=f"{work.a.organization_id}/{old}"
        assert canonical!=old_reference
        stored=work.storage.store(organization_id=work.a.organization_id,document_id=old,source=BytesIO(PDF))
        with Session(pg.runtime) as db:
            with pytest.raises(intake.IntakeError,match="FENCED"):
                intake._finalize(db,work.storage,work.a,aid,old,token,stored)
        assert reconcile(pg,work,str(sid))["cleaned"]==1
        assert not (work.storage.root/old_reference).exists()
        assert work.storage.inspect(canonical).size_bytes==len(PDF)
        assert state(pg,work.a)["documents"]==1
        with Session(pg.runtime) as db:
            intake._authorize(db,work.a)
            with pytest.raises(DBAPIError):
                db.execute(text("UPDATE intake_stored_objects SET state='UPLOADING',lease_token=:token,lease_expires_at=clock_timestamp()+interval '1 minute',finished_at=NULL,cleanup_checked_at=NULL WHERE id=:id"),{"id":old,"token":uuid4()})
    finally:
        for item in prepared:item.source.close()
