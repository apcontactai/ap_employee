"""Real isolated PostgreSQL security-purpose, exact-source, fencing and lifecycle."""
from contextlib import contextmanager
from datetime import datetime,timezone,timedelta
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

from alembic import command
import pytest
from sqlalchemy import create_engine,event,select,text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.domain.models import ServiceIdentity
from app.scanning.base import ScanOutcome,ScanResult
from app.services.document_security import claim_scan,finish_scan,reconcile_scan,recover_scan,scan_context
from tests.test_m4_intake_postgresql import pg as intake_pg,work as intake_work,submit

HEAD='0029_document_security'
PREVIOUS='0028_canonical_quarantined_intake'
NEW_TABLES=('document_security_state','document_security_assessments','document_scan_requests')


def security_catalog(connection):
    """Semantic catalog comparison avoids OID/ACL-array ordering artifacts."""
    queries=(
        "SELECT n.nspname,c.relname,pg_get_userbyid(c.relowner),c.relrowsecurity,c.relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('public','ap_execution') AND c.relkind='r' ORDER BY 1,2",
        "SELECT n.nspname,c.relname,a.grantor,a.grantee,a.privilege_type,a.is_grantable FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(c.relacl) a WHERE n.nspname IN ('public','ap_execution') ORDER BY 1,2,3,4,5,6",
        "SELECT n.nspname,c.relname,col.attname,a.grantor,a.grantee,a.privilege_type,a.is_grantable FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(col.attacl) a WHERE n.nspname IN ('public','ap_execution') ORDER BY 1,2,3,4,5,6,7",
        "SELECT schemaname,tablename,policyname,permissive,roles::text,cmd,qual,with_check FROM pg_policies WHERE schemaname IN ('public','ap_execution') ORDER BY 1,2,3",
        "SELECT n.nspname,p.oid::regprocedure::text,pg_get_userbyid(p.proowner),pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname IN ('public','ap_execution') ORDER BY 1,2",
        "SELECT n.nspname,p.oid::regprocedure::text,a.grantor,a.grantee,a.privilege_type,a.is_grantable FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace,LATERAL aclexplode(p.proacl) a WHERE n.nspname IN ('public','ap_execution') ORDER BY 1,2,3,4,5,6",
        "SELECT n.nspname,pg_get_userbyid(n.nspowner),a.grantor,a.grantee,a.privilege_type,a.is_grantable FROM pg_namespace n,LATERAL aclexplode(n.nspacl) a WHERE n.nspname IN ('public','ap_execution') ORDER BY 1,2,3,4,5,6",
    )
    return tuple(tuple(connection.execute(text(query)).all()) for query in queries)


@pytest.fixture(scope='module')
def pg():
    original=intake_pg.__wrapped__()
    p=next(original)
    try:
        # Established M1 human scope reads used by linked-document retrieval;
        # migrations do not bootstrap the existing API role's baseline grants.
        with p.migration.begin() as c:
            c.execute(text('GRANT SELECT ON invoices,legal_entities,membership_legal_entity_scopes TO ap_employee_user'))
        with p.migration.connect() as c:p.before_security_catalog=security_catalog(c)
        command.upgrade(p.config,HEAD)
        yield p
    finally:
        with p.migration.connect() as c:revision=c.scalar(text('SELECT version_num FROM alembic_version'))
        if revision==HEAD:command.downgrade(p.config,PREVIOUS)
        with pytest.raises(StopIteration):next(original)


@pytest.fixture
def work(pg,tmp_path):
    original=intake_work.__wrapped__(pg,tmp_path)
    w=next(original)
    try:
        with Session(pg.migration) as db:
            for tenant,key in ((w.a,'TEST_WORKER_A_DATABASE_URL'),(w.a,'TEST_WORKER_A2_DATABASE_URL'),(w.b,'TEST_WORKER_B_DATABASE_URL')):
                from sqlalchemy.engine import make_url
                db.add(ServiceIdentity(id=uuid4(),organization_id=tenant.organization_id,
                    database_role_name=make_url(pg.urls[key]).username,purpose='DOCUMENT_SECURITY_SCAN',status='ACTIVE'))
            db.commit()
        yield w
    finally:
        with pg.migration.begin() as c:
            for table in (*NEW_TABLES,'background_job_runs','background_jobs'):
                c.execute(text(f'ALTER TABLE public.{table} DISABLE TRIGGER USER'))
            for tenant in (w.a,w.b):
                c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(tenant.organization_id)})
                for table in (*NEW_TABLES,'background_job_runs','background_jobs','audit_events','service_identities'):
                    c.execute(text(f'DELETE FROM public.{table} WHERE organization_id=:org'),{'org':tenant.organization_id})
            for table in (*NEW_TABLES,'background_job_runs','background_jobs'):
                c.execute(text(f'ALTER TABLE public.{table} ENABLE TRIGGER USER'))
        with pytest.raises(StopIteration):next(original)


@contextmanager
def worker(pg,key='TEST_WORKER_A_DATABASE_URL'):
    engine=create_engine(pg.urls[key],isolation_level='READ COMMITTED',hide_parameters=True)
    try:
        with Session(engine) as db:yield db
    finally:engine.dispose()


def snapshot(pg,tenant):
    with pg.migration.connect() as c:
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(tenant.organization_id)})
        return {table:c.execute(text(f'SELECT to_jsonb(t) FROM public.{table} t WHERE organization_id=:org ORDER BY to_jsonb(t)::text'),{'org':tenant.organization_id}).scalars().all()
            for table in (*NEW_TABLES,'background_jobs','background_job_runs','audit_events')}


def claim(pg):
    with worker(pg) as db:
        result=claim_scan(db);db.commit();return result


def finish(pg,claimed,outcome=ScanOutcome.CLEAN,code='POLICY_ACCEPTED',**changes):
    result=ScanResult(outcome,code,engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc))
    with worker(pg) as db:
        value=finish_scan(db,claim=claimed,result=result,verified_hash=changes.get('hash',claimed.content_sha256),verified_size=changes.get('size',claimed.size_bytes))
        db.commit();return value


def test_fresh_upgrade_empty_downgrade_and_reupgrade(pg):
    with pg.migration.connect() as c:
        before=c.execute(text("SELECT proname,pg_get_functiondef(oid),proacl::text FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace ORDER BY 1")).all()
    command.downgrade(pg.config,PREVIOUS)
    with pg.migration.connect() as c:assert security_catalog(c)==pg.before_security_catalog
    command.upgrade(pg.config,HEAD)
    with pg.migration.connect() as c:
        assert c.scalar(text('SELECT version_num FROM alembic_version'))==HEAD
        assert c.execute(text("SELECT proname,pg_get_functiondef(oid),proacl::text FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace ORDER BY 1")).all()==before


def test_intake_atomic_scan_intent_and_clean_release(pg,work):
    failures=[]
    def observe(context):
        failures.append(getattr(getattr(context.original_exception,'diag',None),'message_primary','DATABASE_ERROR'))
    event.listen(pg.runtime,'handle_error',observe)
    try:submitted=submit(pg,work)
    finally:event.remove(pg.runtime,'handle_error',observe)
    assert not failures,failures
    assert submitted['status']=='QUARANTINED'
    state=snapshot(pg,work.a)
    assert len(state['document_scan_requests'])==len(state['background_jobs'])==1
    assert not state['document_security_assessments'] and not state['document_security_state']
    claimed=claim(pg)
    assert claimed and claimed.organization_id==work.a.organization_id
    with worker(pg) as db:
        result=finish_scan(db,claim=claimed,result=ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc)),verified_hash=claimed.content_sha256,verified_size=claimed.size_bytes)
        db.commit()
    assert result['outcome']=='CLEAN'
    state=snapshot(pg,work.a)
    assert state['document_security_state'][0]['status']=='RELEASED'
    assert state['background_jobs'][0]['status']=='COMPLETED'
    assert state['background_job_runs'][0]['outcome']=='COMPLETED'
    assert state['document_security_assessments'][0]['service_identity_id']==str(claimed.service_identity_id)
    before=state
    assert finish(pg,claimed)['outcome']=='CLEAN'
    assert snapshot(pg,work.a)==before


def test_wrong_scanned_hash_cannot_release(pg,work):
    submit(pg,work);claimed=claim(pg)
    before=snapshot(pg,work.a)
    with pytest.raises(DBAPIError,match='SCAN_FENCE'):finish(pg,claimed,hash='0'*64)
    assert snapshot(pg,work.a)==before


@pytest.mark.parametrize('value',['mismatched','malformed','empty','equal'])
def test_guc_narrowing_on_reused_session_savepoint(pg,work,value):
    submit(pg,work)
    before=snapshot(pg,work.a)
    with worker(pg) as db:
        scan_context(db)
        restriction={'mismatched':str(work.b.organization_id),'malformed':'not-an-organization','empty':'','equal':str(work.a.organization_id)}[value]
        db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':restriction})
        if value in ('mismatched','malformed'):
            with pytest.raises(DBAPIError,match='SCAN_TENANT_RESTRICTION'):
                with db.begin_nested():claim_scan(db)
            db.commit()
            assert snapshot(pg,work.a)==before
        else:
            with db.begin_nested():assert claim_scan(db) is not None
            db.rollback()


def test_protected_downgrade_refuses_intent(pg,work):
    submit(pg,work)
    before=snapshot(pg,work.a)
    with pytest.raises(RuntimeError,match='Refusing 0029'):command.downgrade(pg.config,PREVIOUS)
    assert snapshot(pg,work.a)==before
    with pg.migration.connect() as c:assert c.scalar(text('SELECT version_num FROM alembic_version'))==HEAD


@pytest.mark.parametrize('outcome,code,projection,job_status',[
    (ScanOutcome.PROHIBITED,'PROHIBITED_CONTENT','REJECTED','COMPLETED'),
    (ScanOutcome.INCONCLUSIVE,'SCANNER_RESPONSE_INVALID','REVIEW_REQUIRED','COMPLETED'),
    (ScanOutcome.TECHNICAL_ERROR,'SCANNER_TIMEOUT','SECURITY_ERROR','RETRY'),
    (ScanOutcome.TECHNICAL_ERROR,'STORAGE_INTEGRITY','SECURITY_ERROR','RETRY'),
])
def test_security_and_technical_outcomes_are_distinct(pg,work,outcome,code,projection,job_status):
    submit(pg,work);claimed=claim(pg)
    finish(pg,claimed,outcome,code)
    state=snapshot(pg,work.a)
    assert state['document_security_state'][0]['status']==projection
    assert state['background_jobs'][0]['status']==job_status
    assert state['document_security_assessments'][0]['outcome']==outcome.value
    with pg.migration.connect() as c:
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(work.a.organization_id)})
        for table in ('invoices','ap_work_items','ap_tasks','employee_actions','ap_exceptions','invoice_validations'):
            assert c.scalar(text(f'SELECT count(*) FROM {table} WHERE organization_id=:org'),{'org':work.a.organization_id})==0
        assert c.scalar(text('SELECT security_status FROM documents WHERE id=:doc'),{'doc':claimed.document_id})=='UNASSESSED'


def edit_job_time(pg,tenant,job_id,*,expired=False):
    with pg.migration.begin() as c:
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(tenant.organization_id)})
        c.execute(text('SET LOCAL ROLE ap_employee_execution_owner'))
        column='lease_expires_at' if expired else 'run_after'
        c.execute(text(f"UPDATE background_jobs SET {column}=clock_timestamp()-interval '1 second' WHERE id=:job"),{'job':job_id})


def test_three_attempt_retry_budget_and_backoff_preserve_work(pg,work):
    submit(pg,work)
    runs=[];job=None;document=None
    for attempt in range(1,4):
        claimed=claim(pg);assert claimed.attempt_number==attempt
        runs.append(claimed.run_id)
        if job is None:job,document=claimed.job_id,claimed.document_id
        assert (claimed.job_id,claimed.document_id)==(job,document)
        finish(pg,claimed,ScanOutcome.TECHNICAL_ERROR,'SCANNER_UNAVAILABLE')
        state=snapshot(pg,work.a);row=state['background_jobs'][0]
        assert row['attempt_count']==attempt
        if attempt<3:
            assert row['status']=='RETRY'
            with pg.migration.connect() as c:
                c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(work.a.organization_id)})
                delay=c.scalar(text('SELECT extract(epoch FROM run_after-updated_at) FROM background_jobs WHERE id=:job'),{'job':job})
                assert delay==30*attempt
            assert claim(pg) is None
            edit_job_time(pg,work.a,job)
        else:assert row['status']=='DEAD_LETTER'
    assert len(set(runs))==3 and claim(pg) is None
    state=snapshot(pg,work.a)
    assert len(state['document_security_assessments'])==3
    assert len(state['document_security_state'])==1
    assert state['document_security_state'][0]['status']=='SECURITY_ERROR'


def test_expiry_recovery_same_tenant_a2_and_stale_a_fence(pg,work):
    submit(pg,work);claimed=claim(pg)
    with worker(pg,'TEST_WORKER_A2_DATABASE_URL') as db:
        assert recover_scan(db) is None;db.commit()
    edit_job_time(pg,work.a,claimed.job_id,expired=True)
    with worker(pg,'TEST_WORKER_A2_DATABASE_URL') as db:
        result=recover_scan(db);db.commit()
    assert result['run_id']==str(claimed.run_id)
    before=snapshot(pg,work.a)
    assert before['document_security_assessments'][0]['outcome']=='LEASE_EXPIRED'
    assert before['document_security_assessments'][0]['service_identity_id']!=before['document_security_assessments'][0]['observer_service_identity_id']
    with pytest.raises(DBAPIError,match='SCAN_FENCE'):finish(pg,claimed)
    assert snapshot(pg,work.a)==before
    edit_job_time(pg,work.a,claimed.job_id)
    fresh=claim(pg);assert fresh.run_id!=claimed.run_id and fresh.job_id==claimed.job_id
    finish(pg,fresh)
    assert snapshot(pg,work.a)['document_security_state'][0]['status']=='RELEASED'


def test_fresh_observation_rollback_and_lost_ack_reuse(pg,work):
    submit(pg,work);claimed=claim(pg)
    result=ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc))
    before=snapshot(pg,work.a)
    with worker(pg) as db:
        finish_scan(db,claim=claimed,result=result,verified_hash=claimed.content_sha256,verified_size=claimed.size_bytes)
        db.rollback()
    assert snapshot(pg,work.a)==before
    finish(pg,claimed)
    committed=snapshot(pg,work.a)
    with worker(pg) as fresh:
        actual=reconcile_scan(fresh,claim=claimed);fresh.commit()
    assert actual=={'result_kind':'RECORDED','run_id':str(claimed.run_id),'outcome':'CLEAN'}
    assert finish(pg,claimed)['outcome']=='CLEAN'
    assert snapshot(pg,work.a)==committed


@pytest.mark.parametrize('age',[None,8,-2])
def test_database_security_policy_never_releases_stale_or_missing_definitions(pg,work,age):
    submit(pg,work);claimed=claim(pg)
    stamp=None if age is None else datetime.now(timezone.utc)-timedelta(days=age)
    with worker(pg) as db:
        result=finish_scan(db,claim=claimed,result=ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=stamp),verified_hash=claimed.content_sha256,verified_size=claimed.size_bytes)
        db.commit()
    assert result['outcome']=='INCONCLUSIVE'
    assert snapshot(pg,work.a)['document_security_state'][0]['status']=='REVIEW_REQUIRED'


@pytest.mark.parametrize('key',['TEST_WORKER_B_DATABASE_URL','TEST_WORKER_UNMAPPED_DATABASE_URL'])
def test_cross_tenant_and_unmapped_scan_denial(pg,work,key):
    submit(pg,work);before=snapshot(pg,work.a)
    with worker(pg,key) as db:
        if key=='TEST_WORKER_B_DATABASE_URL':assert claim_scan(db) is None
        else:
            with pytest.raises(DBAPIError,match='SCAN_IDENTITY'):claim_scan(db)
        db.rollback()
    assert snapshot(pg,work.a)==before


def test_ordinary_ap_purpose_cannot_scan(pg,work):
    submit(pg,work)
    with Session(pg.migration) as db:
        db.add(ServiceIdentity(id=uuid4(),organization_id=work.a.organization_id,database_role_name='ap_employee_worker_test_unmapped',purpose='AP_WORK_ITEM_STEP',status='ACTIVE'))
        db.commit()
    with worker(pg,'TEST_WORKER_UNMAPPED_DATABASE_URL') as db:
        with pytest.raises(DBAPIError,match='SCAN_IDENTITY'):claim_scan(db)


@pytest.mark.parametrize('key',['TEST_RUNTIME_DATABASE_URL','TEST_WORKER_A_DATABASE_URL','TEST_WORKER_A2_DATABASE_URL','TEST_WORKER_B_DATABASE_URL','TEST_WORKER_UNMAPPED_DATABASE_URL'])
def test_no_direct_release_dml_or_private_function_access(pg,work,key):
    submit(pg,work)
    with worker(pg,key) as db:
        db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(work.a.organization_id)})
        for statement in ("UPDATE document_security_state SET status='RELEASED'",'DELETE FROM document_security_assessments',
                          'DELETE FROM document_scan_requests',"SELECT ap_execution.enqueue_document_scan(NULL)"):
            with pytest.raises(DBAPIError):
                with db.begin_nested():db.execute(text(statement))
        db.rollback()


def test_claim_is_not_executable_in_uncommitted_claim_transaction(pg,work):
    submit(pg,work)
    before=snapshot(pg,work.a)
    with worker(pg) as db:
        claimed=claim_scan(db)
        with pytest.raises(DBAPIError,match='SCAN_FENCE'):
            finish_scan(db,claim=claimed,result=ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc)),verified_hash=claimed.content_sha256,verified_size=claimed.size_bytes)
        db.rollback()
    assert snapshot(pg,work.a)==before


@pytest.mark.parametrize('second_key',['TEST_WORKER_A_DATABASE_URL','TEST_WORKER_A2_DATABASE_URL'])
def test_real_first_claim_competition_uses_distinct_backends(pg,work,second_key):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier,Event
    submit(pg,work)
    ready=Barrier(2);claimed_event=Event();release=Event()
    def run(key):
        with worker(pg,key) as db:
            pid=db.scalar(text('SELECT pg_backend_pid()'))
            ready.wait(5)
            result=claim_scan(db)
            if result is not None:
                claimed_event.set();assert release.wait(5)
            else:
                assert claimed_event.wait(5);release.set()
            db.commit()
            return pid,result
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(run,key) for key in ('TEST_WORKER_A_DATABASE_URL',second_key)]
        try:results=[f.result(10) for f in futures]
        finally:release.set()
    assert len({pid for pid,_ in results})==2
    assert sum(value is not None for _,value in results)==1
    state=snapshot(pg,work.a)
    assert len(state['background_job_runs'])==1 and state['background_jobs'][0]['attempt_count']==1


def configured_worker(pg,work,monkeypatch):
    from app.core.config import get_settings
    from app.scan_worker import ScanWorker
    with worker(pg) as db:identity=scan_context(db)['service_identity_id']
    monkeypatch.setenv('WORKER_DATABASE_URL',pg.urls['TEST_WORKER_A_DATABASE_URL'])
    monkeypatch.setenv('WORKER_SERVICE_IDENTITY_ID',identity)
    monkeypatch.setenv('WORKER_ORGANIZATION_ID',str(work.a.organization_id))
    monkeypatch.setenv('DOCUMENT_STORE_BACKEND','local')
    get_settings.cache_clear()
    instance=ScanWorker();instance.storage=work.storage
    return instance


def test_worker_fresh_transactions_and_io_have_no_database_transaction(pg,work,monkeypatch):
    submit(pg,work)
    instance=configured_worker(pg,work,monkeypatch)
    calls=[]
    class Scanner:
        def scan(self,source):
            assert instance.engine.pool.checkedout()==0
            state=snapshot(pg,work.a)
            assert state['background_jobs'][0]['status']=='RUNNING'
            assert not state['document_security_assessments']
            calls.append(source.read())
            return ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc))
    instance.scanner=Scanner()
    try:
        assert instance.run_once()=='RECORDED'
        assert instance.run_once()=='NO_WORK'
        assert calls
        state=snapshot(pg,work.a)
        assert state['document_security_state'][0]['status']=='RELEASED'
        assert len(state['background_job_runs'])==len(state['document_security_assessments'])==1
    finally:instance.close()


def test_wrong_bytes_never_reach_scanner_or_release(pg,work,monkeypatch):
    submit(pg,work)
    instance=configured_worker(pg,work,monkeypatch)
    def wrong(reference):return BytesIO(b'corrupt object')
    monkeypatch.setattr(work.storage,'open_document',wrong)
    class Scanner:
        def scan(self,source):pytest.fail('wrong bytes reached scanner')
    instance.scanner=Scanner()
    try:assert instance.run_once()=='RECORDED'
    finally:instance.close()
    state=snapshot(pg,work.a)
    assert state['document_security_state'][0]['status']=='SECURITY_ERROR'
    assert state['document_security_assessments'][0]['code']=='STORAGE_INTEGRITY'


def test_stop_during_bootstrap_cannot_claim(pg,work,monkeypatch):
    submit(pg,work)
    instance=configured_worker(pg,work,monkeypatch)
    startup=instance.startup
    def stopping_startup():
        startup();instance.request_stop()
    monkeypatch.setattr(instance,'startup',stopping_startup)
    before=snapshot(pg,work.a)
    try:assert instance.run_once()=='STOPPING'
    finally:instance.close()
    assert snapshot(pg,work.a)==before


def test_process_disappears_after_claim_then_a2_recovers(pg,work,monkeypatch):
    submit(pg,work)
    instance=configured_worker(pg,work,monkeypatch)
    class ProcessDeath(BaseException):pass
    def disappear(claim):raise ProcessDeath
    monkeypatch.setattr(instance,'_execute',disappear)
    try:
        with pytest.raises(ProcessDeath):instance.run_once()
        claimed=instance._pending
    finally:instance.close()
    state=snapshot(pg,work.a)
    assert state['background_jobs'][0]['status']=='RUNNING' and not state['document_security_assessments']
    edit_job_time(pg,work.a,claimed.job_id,expired=True)
    with worker(pg,'TEST_WORKER_A2_DATABASE_URL') as db:
        assert recover_scan(db)['result_kind']=='RECOVERED';db.commit()
    assert snapshot(pg,work.a)['background_jobs'][0]['status']=='RETRY'


def test_authorized_retrieval_released_only_and_no_io_transaction(pg,work):
    from app.services.document_retrieval import DocumentNotReleasedError,prepare_document_retrieval
    submitted=submit(pg,work)
    document_id=__import__('uuid').UUID(submitted['attachments'][0]['document_id'])
    with Session(pg.runtime) as db:
        with pytest.raises(DocumentNotReleasedError):prepare_document_retrieval(db,tenant=work.a,document_id=document_id,storage=work.storage)
    claimed=claim(pg);finish(pg,claimed)
    with Session(pg.runtime) as db:
        document=prepare_document_retrieval(db,tenant=work.a,document_id=document_id,storage=work.storage)
        assert not db.in_transaction()
        data=b''.join(document.chunks())
        assert data and document.closed
    with Session(pg.runtime) as db:
        from app.services.errors import ResourceNotFoundError
        with pytest.raises(ResourceNotFoundError):prepare_document_retrieval(db,tenant=work.b,document_id=document_id,storage=work.storage)


def test_existing_unassessed_canonical_rows_get_intent_not_scan_evidence(pg,work):
    command.downgrade(pg.config,PREVIOUS)
    submitted=submit(pg,work)
    command.upgrade(pg.config,HEAD)
    state=snapshot(pg,work.a)
    assert len(state['document_scan_requests'])==1
    assert not state['document_security_assessments'] and not state['document_security_state']
    assert state['background_jobs'][0]['status']=='PENDING'
    assert submitted['status']=='QUARANTINED'


@pytest.mark.parametrize('stage', ['assessment','projection','run','job','audit'])
def test_terminal_write_failure_rolls_back_entire_assessment(pg,work,stage):
    submit(pg,work);claimed=claim(pg);before=snapshot(pg,work.a)
    table,operation={'assessment':('document_security_assessments','INSERT'),
        'projection':('document_security_state','INSERT'),'run':('background_job_runs','UPDATE'),
        'job':('background_jobs','UPDATE'),'audit':('audit_events','INSERT')}[stage]
    with pg.migration.begin() as c:
        c.execute(text("CREATE FUNCTION public.slice2_test_fault() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'TEST_TERMINAL_FAULT'; END $$"))
        c.execute(text(f'CREATE TRIGGER slice2_test_fault BEFORE {operation} ON public.{table} FOR EACH ROW EXECUTE FUNCTION public.slice2_test_fault()'))
    try:
        with pytest.raises(DBAPIError,match='TEST_TERMINAL_FAULT'):finish(pg,claimed)
        assert snapshot(pg,work.a)==before
    finally:
        with pg.migration.begin() as c:
            c.execute(text(f'DROP TRIGGER slice2_test_fault ON public.{table}'))
            c.execute(text('DROP FUNCTION public.slice2_test_fault()'))
    assert finish(pg,claimed)['outcome']=='CLEAN'


def test_final_live_time_fence_rolls_back_after_projection(pg,work):
    submit(pg,work);claimed=claim(pg)
    with pg.migration.begin() as c:
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(work.a.organization_id)})
        c.execute(text('SET LOCAL ROLE ap_employee_execution_owner'))
        c.execute(text("UPDATE background_jobs SET lease_expires_at=clock_timestamp()+interval '200 milliseconds' WHERE id=:id"),{'id':claimed.job_id})
    with pg.migration.begin() as c:
        c.execute(text("CREATE FUNCTION public.slice2_test_delay() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN PERFORM pg_sleep(0.25); RETURN NEW; END $$"))
        c.execute(text('CREATE TRIGGER slice2_test_delay BEFORE INSERT ON public.document_security_state FOR EACH ROW EXECUTE FUNCTION public.slice2_test_delay()'))
    before=snapshot(pg,work.a)
    try:
        with pytest.raises(DBAPIError,match='SCAN_FENCE'):finish(pg,claimed)
        assert snapshot(pg,work.a)==before
    finally:
        with pg.migration.begin() as c:
            c.execute(text('DROP TRIGGER slice2_test_delay ON public.document_security_state'))
            c.execute(text('DROP FUNCTION public.slice2_test_delay()'))


def test_competing_finalizers_wait_on_job_and_reuse_single_result(pg,work):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from time import monotonic,sleep
    submit(pg,work);claimed=claim(pg)
    blocked_pid=[];ready=Event()
    result=ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc))
    def competing():
        with worker(pg) as second:
            blocked_pid.append(second.scalar(text('SELECT pg_backend_pid()')));ready.set()
            value=finish_scan(second,claim=claimed,result=result,verified_hash=claimed.content_sha256,verified_size=claimed.size_bytes)
            second.commit();return value
    with worker(pg) as first:
        pid=first.scalar(text('SELECT pg_backend_pid()'))
        one=finish_scan(first,claim=claimed,result=result,verified_hash=claimed.content_sha256,verified_size=claimed.size_bytes)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(competing)
            try:
                assert ready.wait(5) and blocked_pid[0]!=pid
                deadline=monotonic()+5;observed=False
                while monotonic()<deadline:
                    with pg.migration.connect() as observer:
                        observed=observer.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE pid=:pid AND NOT granted)"),{'pid':blocked_pid[0]})
                    if observed:break
                    sleep(0.01)
                assert observed,'second finalizer did not reach database lock arbitration'
            finally:first.commit()
            assert future.result(10)==one
    state=snapshot(pg,work.a)
    assert len(state['document_security_assessments'])==len(state['document_security_state'])==1
    assert [r['event_type'] for r in state['audit_events']].count('document.security_assessed')==1
    assert [r['event_type'] for r in state['audit_events']].count('document.released')==1


@pytest.mark.parametrize('restriction',['wrong','malformed','empty','equal'])
def test_direct_history_reads_obey_optional_tenant_narrowing(pg,work,restriction):
    submit(pg,work);finish(pg,claim(pg))
    value={'wrong':str(work.b.organization_id),'malformed':'invalid-org','empty':'','equal':str(work.a.organization_id)}[restriction]
    with worker(pg) as db:
        db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':value})
        for table in NEW_TABLES:
            count=db.scalar(text(f'SELECT count(*) FROM public.{table}'))
            assert count==(0 if restriction in ('wrong','malformed') else 1)


def test_exact_security_function_acl_owner_rls_inventory(pg):
    public={'scan_context','scan_claim','scan_finish','scan_reconcile','scan_recover'}
    private={'scan_identity','scan_audit','enqueue_document_scan','schedule_document_scan','guard_scan_history','guard_scan_job'}
    with pg.migration.connect() as c:
        rows=c.execute(text("SELECT proname,prosecdef,provolatile,proparallel,proconfig,pg_get_userbyid(proowner),has_function_privilege('ap_employee_worker',oid,'EXECUTE'),EXISTS(SELECT 1 FROM aclexplode(coalesce(proacl,acldefault('f',proowner))) a WHERE a.grantee=0) FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace AND (proname LIKE 'scan_%' OR proname IN ('enqueue_document_scan','schedule_document_scan','guard_scan_history','guard_scan_job'))")).all()
        assert {r[0] for r in rows}==public|private and len(rows)==11
        for name,definer,volatility,parallel,config,owner,worker_exec,public_exec in rows:
            assert definer==(name not in ('scan_audit','guard_scan_history','guard_scan_job'))
            assert (volatility,parallel,config,owner)==('v','u',['search_path=pg_catalog, ap_execution, pg_temp'],'ap_employee_execution_owner')
            assert worker_exec==(name in public) and not public_exec
        for table in NEW_TABLES:
            assert c.execute(text("SELECT relrowsecurity,relforcerowsecurity,pg_get_userbyid(relowner) FROM pg_class WHERE oid=to_regclass(:t)"),{'t':'public.'+table}).one()==(True,True,'ap_employee_migration')
            policies=c.execute(text('SELECT policyname,permissive,roles,cmd FROM pg_policies WHERE schemaname=\'public\' AND tablename=:t'),{'t':table}).all()
            assert {(r[0],r[1],tuple(r[2]),r[3]) for r in policies}=={
                ('scan_migration','PERMISSIVE',('ap_employee_migration',),'ALL'),
                ('scan_tenant','PERMISSIVE',('ap_employee_user',),'SELECT'),
                ('scan_worker','PERMISSIVE',('ap_employee_worker',),'SELECT'),
                ('scan_worker_ceiling','RESTRICTIVE',('ap_employee_worker',),'ALL'),
                ('scan_owner','PERMISSIVE',('ap_employee_execution_owner',),'ALL'),
                ('scan_owner_ceiling','RESTRICTIVE',('ap_employee_execution_owner',),'ALL')}
            for role in ('ap_employee_user','ap_employee_worker'):
                assert not c.scalar(text("SELECT has_table_privilege(:r,:t,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')"),{'r':role,'t':table})
        assert not c.scalar(text("SELECT has_schema_privilege('ap_employee_execution_owner','ap_execution','CREATE')"))


@contextmanager
def http_client(pg,work):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.config import get_settings,Settings
    from app.db.session import get_db,get_audit_db
    from app.storage.dependencies import get_document_storage
    previous=dict(app.dependency_overrides)
    def session():
        with Session(pg.runtime) as db:yield db
    app.dependency_overrides[get_db]=session
    app.dependency_overrides[get_audit_db]=session
    app.dependency_overrides[get_settings]=lambda:Settings(_env_file=None,app_environment='testing',database_url='sqlite+pysqlite://',development_auth_enabled=True)
    app.dependency_overrides[get_document_storage]=lambda:work.storage
    try:
        with TestClient(app) as client:yield client
    finally:app.dependency_overrides.clear();app.dependency_overrides.update(previous)


@pytest.mark.parametrize('state',['quarantined','released','rejected','review','error'])
def test_retrieval_http_security_and_safe_stream(pg,work,state):
    from tests.intake_documents import PDF
    submitted=submit(pg,work);doc=submitted['attachments'][0]['document_id']
    if state!='quarantined':
        outcome,code={'released':(ScanOutcome.CLEAN,'POLICY_ACCEPTED'),'rejected':(ScanOutcome.PROHIBITED,'PROHIBITED_CONTENT'),
            'review':(ScanOutcome.INCONCLUSIVE,'SCANNER_RESOURCE_LIMIT'),'error':(ScanOutcome.TECHNICAL_ERROR,'SCANNER_TIMEOUT')}[state]
        finish(pg,claim(pg),outcome,code)
    path=f'/api/v1/organizations/{work.a.organization_id}/documents/{doc}/content'
    headers={'X-Organization-ID':str(work.a.organization_id),'X-User-ID':str(work.a.user_id)}
    with http_client(pg,work) as client:
        response=client.get(path,headers=headers)
        assert response.status_code==(200 if state=='released' else 409),response.text
        if state=='released':
            assert response.content==PDF
            assert response.headers['content-type']=='application/pdf'
            assert response.headers['x-content-type-options']=='nosniff'
            assert response.headers['cache-control']=='private, no-store'
            assert response.headers['content-disposition'].startswith('attachment;')
            assert response.headers['content-security-policy']=="default-src 'none'; sandbox"
            assert 'http' not in response.headers['content-disposition']
        assert client.get(path).status_code==401
        wrong=f'/api/v1/organizations/{work.b.organization_id}/documents/{doc}/content'
        b_headers={'X-Organization-ID':str(work.b.organization_id),'X-User-ID':str(work.b.user_id)}
        assert client.get(wrong,headers=b_headers).status_code==404


@pytest.mark.parametrize('missing',[True,False])
def test_retrieval_integrity_failure_returns_no_bytes_or_provider_detail(pg,work,monkeypatch,missing):
    submitted=submit(pg,work);finish(pg,claim(pg));doc=submitted['attachments'][0]['document_id']
    def bad(reference):
        if missing:raise FileNotFoundError('private storage diagnostics')
        return BytesIO(b'wrong content')
    monkeypatch.setattr(work.storage,'open_document',bad)
    with http_client(pg,work) as client:
        response=client.get(f'/api/v1/organizations/{work.a.organization_id}/documents/{doc}/content',headers={'X-Organization-ID':str(work.a.organization_id),'X-User-ID':str(work.a.user_id)})
        assert response.status_code==503
        assert response.json()=={'detail':'DOCUMENT_CONTENT_UNAVAILABLE'}
        assert 'private' not in response.text
    audits=snapshot(pg,work.a)['audit_events']
    failed=[r for r in audits if r['event_type']=='document.retrieval_failed']
    assert len(failed)==1 and failed[0]['metadata']=={'actor_type':'HUMAN','code':'STORAGE_INTEGRITY'}


def test_response_disconnect_closes_verified_spool_without_database_session():
    import asyncio
    from app.api.routers.documents import DocumentResponse
    class Document:
        filename='unsafe\r\nname.pdf';content_type='application/pdf';size_bytes=3;closed=False
        def chunks(self):yield b'pdf'
        def close(self):self.closed=True
    document=Document();response=DocumentResponse(document)
    assert '\r' not in response.headers['content-disposition'] and '\n' not in response.headers['content-disposition']
    async def send(message):raise RuntimeError('client disconnected')
    async def receive():return {'type':'http.disconnect'}
    with pytest.raises(RuntimeError):asyncio.run(response({'type':'http','asgi':{'spec_version':'2.4'}},receive,send))
    assert document.closed


@pytest.mark.parametrize('boundary',['before_claim_commit','after_claim_commit','before_result_commit','after_result_commit'])
def test_real_process_termination_preserves_durable_truth(pg,work,boundary):
    import os,subprocess,sys
    submit(pg,work)
    with worker(pg) as db:identity=scan_context(db)['service_identity_id']
    environment=dict(os.environ)
    environment.update(APP_ENVIRONMENT='testing',DATABASE_URL='sqlite+pysqlite://',
        WORKER_DATABASE_URL=pg.urls['TEST_WORKER_A_DATABASE_URL'],
        WORKER_SERVICE_IDENTITY_ID=identity,WORKER_ORGANIZATION_ID=str(work.a.organization_id),
        DOCUMENT_STORE_BACKEND='local',DOCUMENT_STORAGE_ROOT=str(work.storage.root),SCAN_TEST_CRASH=boundary)
    script=r"""
import os
from datetime import datetime,timezone
from app.scan_worker import ScanWorker
from app.scanning.base import ScanOutcome,ScanResult
w=ScanWorker()
class Scanner:
 def scan(self,source):
  assert source.read()
  return ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc))
w.scanner=Scanner()
boundary=os.environ['SCAN_TEST_CRASH']
if boundary=='after_claim_commit':w._execute=lambda claim:os._exit(73)
original=w.sessions.class_.commit
calls=0
def commit(session):
 global calls
 calls+=1
 # startup rolls back; then recovery commit, claim commit, result commit.
 if calls==2 and boundary=='before_claim_commit':os._exit(73)
 if calls==3 and boundary=='before_result_commit':os._exit(73)
 original(session)
 if calls==3 and boundary=='after_result_commit':os._exit(73)
w.sessions.class_.commit=commit
w.run_once()
raise SystemExit(74)
"""
    child=subprocess.run([sys.executable,'-c',script],env=environment,capture_output=True,text=True,timeout=25)
    assert child.returncode==73,(child.returncode,child.stdout[-200:])
    assert 'Traceback' not in child.stderr
    state=snapshot(pg,work.a)
    if boundary=='before_claim_commit':
        assert state['background_jobs'][0]['status']=='PENDING'
        assert not state['background_job_runs'] and not state['document_security_assessments']
        assert state['background_jobs'][0]['attempt_count']==0
    elif boundary in ('after_claim_commit','before_result_commit'):
        assert state['background_jobs'][0]['status']=='RUNNING'
        assert len(state['background_job_runs'])==1 and not state['document_security_assessments']
        job=__import__('uuid').UUID(state['background_jobs'][0]['id'])
        edit_job_time(pg,work.a,job,expired=True)
        with worker(pg,'TEST_WORKER_A2_DATABASE_URL') as db:
            assert recover_scan(db)['result_kind']=='RECOVERED';db.commit()
        assert snapshot(pg,work.a)['document_security_state'][0]['status']=='SECURITY_ERROR'
    else:
        assert state['background_jobs'][0]['status']=='COMPLETED'
        assert state['document_security_state'][0]['status']=='RELEASED'
        assert len(state['document_security_assessments'])==1
        with worker(pg) as db:
            assert claim_scan(db) is None;db.commit()
        assert snapshot(pg,work.a)==state


def test_worker_commit_ack_loss_reconciles_without_rescan(pg,work,monkeypatch):
    from sqlalchemy.exc import OperationalError
    submit(pg,work);instance=configured_worker(pg,work,monkeypatch)
    original=instance.sessions.class_.commit;commits=[];scans=[]
    class Scanner:
        def scan(self,source):
            scans.append(source.read())
            return ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc))
    instance.scanner=Scanner()
    def commit(session):
        original(session);commits.append(1)
        if len(commits)==3:raise OperationalError(None,None,ConnectionError(),connection_invalidated=True)
    monkeypatch.setattr(instance.sessions.class_,'commit',commit)
    try:
        with pytest.raises(OperationalError):instance.run_once()
        committed=snapshot(pg,work.a)
        assert committed['document_security_state'][0]['status']=='RELEASED'
        assert instance.run_once()=='RECORDED'
        assert instance.run_once()=='NO_WORK'
        assert len(scans)==1 and snapshot(pg,work.a)==committed
    finally:instance.close()


@pytest.mark.parametrize('owner',['ap_employee_worker','ap_employee_worker_test_a'])
def test_scan_rejects_owner_contamination_with_real_test_admin(pg,work,owner):
    submit(pg,work);before=snapshot(pg,work.a)
    admin=create_engine(pg.urls['TEST_ADMIN_DATABASE_URL'],hide_parameters=True)
    acl_sql="SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_database d,LATERAL aclexplode(d.datacl) a WHERE d.datname=current_database()"
    with admin.connect() as c:original_acl=set(c.execute(text(acl_sql)).all())
    try:
        with admin.begin() as c:
            assert c.execute(text('SELECT current_database(),inet_server_port(),session_user,current_user')).one()==('ap_employee_test',5433,'postgres','postgres')
            c.execute(text(f'ALTER DATABASE ap_employee_test OWNER TO {owner}'))
        with worker(pg) as db:
            with pytest.raises(DBAPIError,match='SCAN_IDENTITY'):scan_context(db)
        assert snapshot(pg,work.a)==before
    finally:
        with admin.begin() as c:
            c.execute(text('ALTER DATABASE ap_employee_test OWNER TO ap_employee_migration'))
            # PostgreSQL rewrites the new owner's preexisting ACL entry during
            # owner changes. Restore exactly the test LOGIN's original CONNECT,
            # never add a privilege that was absent before contamination.
            if (owner,'CONNECT',False) in original_acl:
                c.execute(text(f'GRANT CONNECT ON DATABASE ap_employee_test TO {owner}'))
            assert set(c.execute(text(acl_sql)).all())==original_acl
        admin.dispose()
    with worker(pg) as db:assert scan_context(db)['organization_id']==str(work.a.organization_id)


def test_scan_purpose_cannot_claim_ap_or_outbox_work(pg,work):
    from app.services.controlled_outbox import outbox_status
    with worker(pg) as db:
        for statement in ('SELECT ap_execution.claim_next_step(300)','SELECT ap_execution.outbox_status()'):
            with pytest.raises(DBAPIError):
                with db.begin_nested():db.execute(text(statement))
        db.rollback()


def test_stop_during_scanner_io_finishes_only_durable_inflight_claim(pg,work,monkeypatch):
    submit(pg,work)
    instance=configured_worker(pg,work,monkeypatch)
    calls=[]
    class Scanner:
        def scan(self,source):
            calls.append(source.read());instance.request_stop()
            assert instance.engine.pool.checkedout()==0
            return ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc))
    instance.scanner=Scanner()
    try:
        assert instance.run_once()=='RECORDED'
        assert instance.run_once()=='STOPPING'
        state=snapshot(pg,work.a)
        assert len(calls)==len(state['background_job_runs'])==1
        assert state['document_security_state'][0]['status']=='RELEASED'
    finally:instance.close()


def test_lost_result_before_commit_reuses_observation_after_fresh_revalidation(pg,work,monkeypatch):
    from sqlalchemy.exc import OperationalError
    submit(pg,work);instance=configured_worker(pg,work,monkeypatch)
    original=instance.sessions.class_.commit;commits=[];scans=[]
    class Scanner:
        def scan(self,source):
            scans.append(source.read())
            return ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc))
    instance.scanner=Scanner()
    def commit(session):
        commits.append(1)
        if len(commits)==3:raise OperationalError(None,None,ConnectionError(),connection_invalidated=True)
        original(session)
    monkeypatch.setattr(instance.sessions.class_,'commit',commit)
    try:
        with pytest.raises(OperationalError):instance.run_once()
        assert not snapshot(pg,work.a)['document_security_assessments']
        instance._started=False
        assert instance.run_once()=='RECORDED'
        assert len(scans)==1
        assert len(snapshot(pg,work.a)['document_security_assessments'])==1
    finally:instance.close()


def test_released_retrieval_obeys_linked_invoice_legal_entity_scope(pg,work):
    from app.services.document_retrieval import prepare_document_retrieval
    from app.services.authorization import AuthorizationDeniedError
    from app.domain.models import LegalEntity,Invoice,Vendor,DocumentLink,OrganizationMembership,MembershipLegalEntityScope
    from app.db.session import establish_validated_tenant_context
    from uuid import UUID
    submitted=submit(pg,work);claimed=claim(pg);finish(pg,claimed)
    entity=uuid4();invoice=uuid4();vendor=uuid4();link=uuid4()
    with Session(pg.migration) as db:
        establish_validated_tenant_context(db,work.a.organization_id)
        db.add(LegalEntity(id=entity,organization_id=work.a.organization_id,name='Synthetic document scope',status='ACTIVE'))
        db.add(Vendor(id=vendor,organization_id=work.a.organization_id,name='Synthetic scope vendor'))
        db.flush()
        db.add(Invoice(id=invoice,organization_id=work.a.organization_id,vendor_id=vendor,legal_entity_id=entity,status='RECEIVED'))
        db.flush()
        db.add(DocumentLink(id=link,organization_id=work.a.organization_id,document_id=claimed.document_id,invoice_id=invoice,created_by_actor_type='HUMAN',created_by_user_id=work.a.user_id))
        db.commit()
    try:
        with Session(pg.runtime) as db:
            with pytest.raises(AuthorizationDeniedError):prepare_document_retrieval(db,tenant=work.a,document_id=claimed.document_id,storage=work.storage)
        with Session(pg.migration) as db:
            establish_validated_tenant_context(db,work.a.organization_id)
            membership=db.scalar(select(OrganizationMembership.id).where(OrganizationMembership.organization_id==work.a.organization_id,OrganizationMembership.user_id==work.a.user_id))
            db.add(MembershipLegalEntityScope(organization_id=work.a.organization_id,membership_id=membership,legal_entity_id=entity));db.commit()
        with Session(pg.runtime) as db:
            result=prepare_document_retrieval(db,tenant=work.a,document_id=claimed.document_id,storage=work.storage)
            assert b''.join(result.chunks())
    finally:
        with pg.migration.begin() as c:
            c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(work.a.organization_id)})
            c.execute(text('DELETE FROM document_links WHERE id=:id'),{'id':link})
            c.execute(text('DELETE FROM invoices WHERE id=:id'),{'id':invoice})
            c.execute(text('DELETE FROM vendors WHERE id=:id'),{'id':vendor})
            c.execute(text('DELETE FROM membership_legal_entity_scopes WHERE legal_entity_id=:id'),{'id':entity})
            c.execute(text('DELETE FROM legal_entities WHERE id=:id'),{'id':entity})



def test_shutdown_grace_cancels_blocked_finalization_without_security_fact(pg,work,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from time import monotonic,sleep
    submit(pg,work)
    monkeypatch.setenv('WORKER_SHUTDOWN_GRACE_SECONDS','0.05')
    instance=configured_worker(pg,work,monkeypatch)
    entered,proceed=Event(),Event()
    class Scanner:
        def scan(self,source):
            assert source.read();entered.set();assert proceed.wait(10)
            return ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc))
    instance.scanner=Scanner()
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(instance.run_once)
            assert entered.wait(10)
            with pg.migration.connect() as blocker:
                blocker.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(work.a.organization_id)})
                blocker.execute(text('SELECT id FROM background_jobs WHERE id=:id FOR UPDATE'),{'id':instance._pending.job_id})
                proceed.set()
                deadline=monotonic()+10;waiting=False
                while monotonic()<deadline:
                    with instance._active_lock:active=instance._active_connection
                    if active is not None:
                        with pg.migration.connect() as observer:
                            waiting=observer.scalar(text('SELECT EXISTS(SELECT 1 FROM pg_locks WHERE pid=:pid AND NOT granted)'),{'pid':active.info.backend_pid})
                    if waiting:break
                    sleep(.01)
                assert waiting,'finalizer never reached its Job lock'
                instance.request_stop()
                assert future.result(10)=='STOPPING'
                blocker.rollback()
        state=snapshot(pg,work.a)
        assert state['background_jobs'][0]['status']=='RUNNING'
        assert not state['document_security_assessments'] and not state['document_security_state']
        assert 'SCAN_SHUTDOWN_QUERY_CANCELLED' in instance.health.counts
    finally:proceed.set();instance.close()
