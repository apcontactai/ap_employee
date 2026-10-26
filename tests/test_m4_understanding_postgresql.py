"""Real restricted LOGINS, current security release and durable candidate fences."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime,timezone
from io import BytesIO
from threading import Barrier
from uuid import uuid4
import pytest
from alembic import command
from sqlalchemy import text,select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from app.domain.models import ServiceIdentity
from app.services.document_security import claim_scan,finish_scan
from app.services.document_understanding import claim_understanding,finish_understanding,reconcile_understanding,recover_understanding,understanding_context
from app.scanning.base import ScanOutcome,ScanResult
from app.understanding.contract import Page,failure
from app.understanding.extraction import extract,TextLine
from tests.understanding_documents import TEXT
from tests.test_m4_document_security_postgresql import pg as security_pg,work as security_work,worker,security_catalog,submit
from tests.test_m4_intake_postgresql import work as intake_work

HEAD='0030_document_understanding'
PREVIOUS='0029_document_security'
TABLES=('document_understanding_state','document_understanding_attempts','document_understanding_requests')


@pytest.fixture(scope='module')
def pg():
    original=security_pg.__wrapped__();p=next(original)
    with p.migration.connect() as c:p.before_understanding=security_catalog(c)
    try:
        command.upgrade(p.config,HEAD)
        yield p
    finally:
        with p.migration.connect() as c:revision=c.scalar(text('SELECT version_num FROM alembic_version'))
        if revision==HEAD:command.downgrade(p.config,PREVIOUS)
        with pytest.raises(StopIteration):next(original)


@pytest.fixture
def work(pg,tmp_path):
    original=intake_work.__wrapped__(pg,tmp_path);w=next(original)
    try:
        with Session(pg.migration) as db:
            for tenant,role,purpose in ((w.a,'ap_employee_worker_test_a','DOCUMENT_UNDERSTANDING'),
                (w.a,'ap_employee_worker_test_a2','DOCUMENT_SECURITY_SCAN'),(w.b,'ap_employee_worker_test_b','DOCUMENT_UNDERSTANDING')):
                db.add(ServiceIdentity(id=uuid4(),organization_id=tenant.organization_id,database_role_name=role,purpose=purpose,status='ACTIVE'))
            db.commit()
        yield w
    finally:
        with pg.migration.begin() as c:
            guarded=(*TABLES,'document_security_state','document_security_assessments','document_scan_requests','background_jobs','background_job_runs','extraction_fields','evidence_anchors')
            for t in guarded:c.execute(text('ALTER TABLE public.'+t+' DISABLE TRIGGER USER'))
            for tenant in (w.a,w.b):
                c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),dict(org=str(tenant.organization_id)))
                c.execute(text('DELETE FROM evidence_anchors WHERE extraction_field_id IN (SELECT id FROM extraction_fields WHERE organization_id=:org AND understanding_run_id IS NOT NULL)'),dict(org=tenant.organization_id))
                c.execute(text('DELETE FROM extraction_fields WHERE organization_id=:org AND understanding_run_id IS NOT NULL'),dict(org=tenant.organization_id))
                for t in (*TABLES,'document_security_state','document_security_assessments','document_scan_requests','background_job_runs','background_jobs','audit_events','service_identities'):
                    c.execute(text('DELETE FROM public.'+t+' WHERE organization_id=:org'),dict(org=tenant.organization_id))
            for t in guarded:c.execute(text('ALTER TABLE public.'+t+' ENABLE TRIGGER USER'))
        with pytest.raises(StopIteration):next(original)


def release(pg,work,key='one',content=None):
    from tests.understanding_documents import pdf
    result=submit(pg,work,key=key,content=content or pdf(((*TEXT,'Reference: '+key),)))
    with worker(pg,'TEST_WORKER_A2_DATABASE_URL') as db:
        claim=claim_scan(db);db.commit()
    with worker(pg,'TEST_WORKER_A2_DATABASE_URL') as db:
        finish_scan(db,claim=claim,result=ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc)),verified_hash=claim.content_sha256,verified_size=claim.size_bytes)
        db.commit()
    return result


def claim(pg,key='TEST_WORKER_A_DATABASE_URL'):
    with worker(pg,key) as db:r=claim_understanding(db);db.commit();return r


def candidate():
    return extract([TextLine(1,t,(.05,.01+i*.05,.95,.05+i*.05)) for i,t in enumerate(TEXT)],
        [Page(number=1,method='DIGITAL_TEXT')],provider='TEST-1')


def snapshot(pg,tenant):
    with pg.migration.connect() as c:
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),dict(org=str(tenant.organization_id)))
        return {t:c.execute(text('SELECT to_jsonb(t) FROM public.'+t+' t WHERE organization_id=:org ORDER BY to_jsonb(t)::text'),dict(org=tenant.organization_id)).scalars().all()
            for t in (*TABLES,'extraction_fields','evidence_anchors','background_jobs','background_job_runs','audit_events')}


def finish(pg,c,result=None):
    with worker(pg) as db:r=finish_understanding(db,claim=c,result=result or candidate());db.commit();return r


def test_empty_downgrade_catalog_and_reupgrade(pg):
    command.downgrade(pg.config,PREVIOUS)
    with pg.migration.connect() as c:assert security_catalog(c)==pg.before_understanding
    command.upgrade(pg.config,HEAD)


def test_atomic_release_producer_and_candidate_evidence(pg,work):
    submit(pg,work)
    assert claim(pg) is None
    with worker(pg,'TEST_WORKER_A2_DATABASE_URL') as db:c=claim_scan(db);db.commit()
    with worker(pg,'TEST_WORKER_A2_DATABASE_URL') as db:
        finish_scan(db,claim=c,result=ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc)),verified_hash=c.content_sha256,verified_size=c.size_bytes)
        db.commit()
    before=snapshot(pg,work.a)
    assert len(before['document_understanding_requests'])==1
    c=claim(pg);assert c and c.document_id
    r=finish(pg,c);assert r['outcome'] in ('CANDIDATES','NEEDS_REVIEW')
    after=snapshot(pg,work.a)
    assert len(after['document_understanding_attempts'])==1
    assert len(after['extraction_fields'])>=27 and after['evidence_anchors']
    assert all(f['extraction_id'] is None and f['understanding_run_id']==str(c.run_id) for f in after['extraction_fields'])
    assert finish(pg,c)==r and snapshot(pg,work.a)==after
    with worker(pg) as db:assert reconcile_understanding(db,claim=c)==r
    with pg.migration.connect() as db:
        db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),dict(org=str(work.a.organization_id)))
        for t in ('invoices','invoice_versions','invoice_line_versions','invoice_extractions'):
            assert db.scalar(text('SELECT count(*) FROM '+t+' WHERE organization_id=:org'),dict(org=work.a.organization_id))==0


@pytest.mark.parametrize('restriction',['mismatch','malformed','empty','equal'])
def test_reused_session_savepoint_restriction(pg,work,restriction):
    release(pg,work);before=snapshot(pg,work.a)
    with worker(pg) as db:
        understanding_context(db)
        value={'mismatch':str(work.b.organization_id),'malformed':'not-a-tenant','empty':'','equal':str(work.a.organization_id)}[restriction]
        db.execute(text("SELECT set_config('app.current_organization_id',:value,true)"),dict(value=value))
        if restriction in ('mismatch','malformed'):
            with pytest.raises(DBAPIError,match='UNDERSTANDING_TENANT_RESTRICTION'):
                with db.begin_nested():claim_understanding(db)
            db.rollback();assert snapshot(pg,work.a)==before
        else:assert claim_understanding(db) is not None


@pytest.mark.parametrize('key',['TEST_WORKER_B_DATABASE_URL','TEST_WORKER_UNMAPPED_DATABASE_URL','TEST_WORKER_A2_DATABASE_URL','TEST_RUNTIME_DATABASE_URL'])
def test_cross_tenant_unmapped_scan_and_runtime_denial(pg,work,key):
    release(pg,work);before=snapshot(pg,work.a)
    with worker(pg,key) as db:
        if key=='TEST_WORKER_B_DATABASE_URL':assert claim_understanding(db) is None
        else:
            with pytest.raises(DBAPIError):claim_understanding(db)
    assert snapshot(pg,work.a)==before


@pytest.mark.parametrize('sql',[
 'INSERT INTO document_understanding_requests(job_id) VALUES(gen_random_uuid())',
 'UPDATE document_understanding_state SET outcome=\'CANDIDATES\'',
 'DELETE FROM document_understanding_attempts',
 'SELECT ap_execution.enqueue_document_understanding(gen_random_uuid())',
 'SELECT ap_execution.understanding_identity()',
 'SELECT ap_execution.scan_context()',
 'SELECT ap_execution.claim_next_step(300)',
 'SELECT ap_execution.outbox_status()',
 'UPDATE extraction_fields SET normalized_value_json=\'"fabricated"\'',
 'DELETE FROM evidence_anchors'])
def test_worker_direct_dml_and_other_authority_denied(pg,work,sql):
    release(pg,work);before=snapshot(pg,work.a)
    with worker(pg) as db:
        with pytest.raises(DBAPIError):db.execute(text(sql))
    assert snapshot(pg,work.a)==before


def test_claim_rollback_and_fresh_transaction_required(pg,work):
    release(pg,work);before=snapshot(pg,work.a)
    with worker(pg) as db:
        c=claim_understanding(db)
        with pytest.raises(DBAPIError,match='UNDERSTANDING_FENCE'):finish_understanding(db,claim=c,result=candidate())
        db.rollback()
    assert snapshot(pg,work.a)==before
    assert claim(pg)


def edit_time(pg,tenant,job,*,expired=False):
    with pg.migration.begin() as db:
        db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),dict(org=str(tenant.organization_id)))
        db.execute(text('SET LOCAL ROLE ap_employee_execution_owner'))
        db.execute(text('UPDATE background_jobs SET '+("lease_expires_at=clock_timestamp()-interval '1 second'" if expired else "run_after=clock_timestamp()-interval '1 second'")+' WHERE id=:job'),dict(job=job))


def test_three_technical_attempts_preserve_history_no_business_projection(pg,work):
    release(pg,work)
    for attempt in range(1,4):
        c=claim(pg);assert c.attempt_number==attempt
        finish(pg,c,failure('PROVIDER_TIMEOUT'))
        state=snapshot(pg,work.a)
        job=next(j for j in state['background_jobs'] if j['job_type']=='DOCUMENT_UNDERSTANDING')
        assert job['status']==('RETRY' if attempt<3 else 'DEAD_LETTER')
        assert len(state['document_understanding_attempts'])==attempt
        assert not state['extraction_fields'] and not state['evidence_anchors']
        edit_time(pg,work.a,c.job_id)
    assert claim(pg) is None


def test_expiry_recovery_and_stale_response(pg,work):
    release(pg,work);c=claim(pg);edit_time(pg,work.a,c.job_id,expired=True)
    with worker(pg) as db:r=recover_understanding(db);db.commit()
    assert r['result_kind']=='RECOVERED'
    before=snapshot(pg,work.a)
    with pytest.raises(DBAPIError,match='UNDERSTANDING_FENCE'):finish(pg,c)
    assert snapshot(pg,work.a)==before
    edit_time(pg,work.a,c.job_id);new=claim(pg)
    assert new.run_id!=c.run_id and new.attempt_number==2
    assert finish(pg,new)['outcome'] in ('CANDIDATES','NEEDS_REVIEW')


def test_competing_claims_distinct_backends_and_skip_locked(pg,work):
    release(pg,work,'one');release(pg,work,'two')
    barrier=Barrier(2)
    def compete():
        with worker(pg) as db:
            pid=db.scalar(text('SELECT pg_backend_pid()'));barrier.wait(timeout=10)
            c=claim_understanding(db);barrier.wait(timeout=10);db.commit();return pid,c
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda _:compete(),range(2)))
    assert len({pid for pid,c in results})==2
    assert len({c.job_id for pid,c in results})==2
    assert len({c.run_id for pid,c in results})==2


def test_competing_finalization_singleton_and_lost_ack(pg,work):
    release(pg,work);c=claim(pg);barrier=Barrier(2)
    def consume():
        with worker(pg) as db:
            pid=db.scalar(text('SELECT pg_backend_pid()'));barrier.wait(timeout=10)
            r=finish_understanding(db,claim=c,result=candidate());db.commit();return pid,r
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda _:consume(),range(2)))
    assert len({pid for pid,r in results})==2 and results[0][1]==results[1][1]
    before=snapshot(pg,work.a)
    assert len(before['document_understanding_attempts'])==1
    with worker(pg) as db:assert reconcile_understanding(db,claim=c)==results[0][1]
    assert snapshot(pg,work.a)==before


@pytest.mark.parametrize('point',['attempt','field','anchor','projection','run','job','audit'])
def test_finalization_fault_rolls_back_all_candidate_state(pg,work,point):
    release(pg,work);c=claim(pg);before=snapshot(pg,work.a)
    table,operation={'attempt':('document_understanding_attempts','INSERT'),'field':('extraction_fields','INSERT'),
        'anchor':('evidence_anchors','INSERT'),'projection':('document_understanding_state','INSERT'),
        'run':('background_job_runs','UPDATE'),'job':('background_jobs','UPDATE'),'audit':('audit_events','INSERT')}[point]
    with pg.migration.begin() as db:
        db.execute(text("CREATE FUNCTION public.slice3_fault() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'TEST_FINALIZE_FAULT'; END $$"))
        db.execute(text(f'CREATE TRIGGER slice3_fault BEFORE {operation} ON public.{table} FOR EACH ROW EXECUTE FUNCTION public.slice3_fault()'))
    try:
        with pytest.raises(DBAPIError,match='TEST_FINALIZE_FAULT'):finish(pg,c)
        assert snapshot(pg,work.a)==before
    finally:
        with pg.migration.begin() as db:
            db.execute(text(f'DROP TRIGGER slice3_fault ON public.{table}'));db.execute(text('DROP FUNCTION public.slice3_fault()'))
    assert finish(pg,c)['result_kind']=='RECORDED'


def test_release_producer_fault_rolls_back_clean_assessment(pg,work):
    submit(pg,work)
    with worker(pg,'TEST_WORKER_A2_DATABASE_URL') as db:c=claim_scan(db);db.commit()
    before=snapshot(pg,work.a)
    with pg.migration.begin() as db:
        db.execute(text("CREATE FUNCTION public.slice3_producer_fault() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'TEST_PRODUCER_FAULT'; END $$"))
        db.execute(text('CREATE TRIGGER slice3_producer_fault BEFORE INSERT ON public.document_understanding_requests FOR EACH ROW EXECUTE FUNCTION public.slice3_producer_fault()'))
    try:
        with pytest.raises(DBAPIError,match='TEST_PRODUCER_FAULT'):
            with worker(pg,'TEST_WORKER_A2_DATABASE_URL') as db:
                finish_scan(db,claim=c,result=ScanResult(ScanOutcome.CLEAN,'POLICY_ACCEPTED',engine_version='1.5.4',definition_version='28000',definition_time=datetime.now(timezone.utc)),verified_hash=c.content_sha256,verified_size=c.size_bytes)
                db.commit()
        assert snapshot(pg,work.a)==before
    finally:
        with pg.migration.begin() as db:
            db.execute(text('DROP TRIGGER slice3_producer_fault ON public.document_understanding_requests'));db.execute(text('DROP FUNCTION public.slice3_producer_fault()'))


def test_historical_released_document_gets_intent_not_candidates(pg,work):
    command.downgrade(pg.config,PREVIOUS)
    release(pg,work)
    command.upgrade(pg.config,HEAD)
    state=snapshot(pg,work.a)
    assert len(state['document_understanding_requests'])==1 and not state['document_understanding_attempts'] and not state['extraction_fields']


@pytest.mark.parametrize('owner',['ap_employee_worker','ap_employee_worker_test_a'])
def test_real_admin_owner_contamination_rejected(pg,work,owner):
    from sqlalchemy import create_engine
    admin=create_engine(pg.urls['TEST_ADMIN_DATABASE_URL'],hide_parameters=True)
    acl="SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_database d,LATERAL aclexplode(d.datacl) a WHERE d.datname=current_database()"
    with admin.connect() as db:before=set(db.execute(text(acl)).all())
    try:
        with admin.begin() as db:
            assert db.execute(text('SELECT current_database(),inet_server_port(),session_user,current_user')).one()==('ap_employee_test',5433,'postgres','postgres')
            db.execute(text('ALTER DATABASE ap_employee_test OWNER TO '+owner))
        with worker(pg) as db:
            with pytest.raises(DBAPIError,match='UNDERSTANDING_IDENTITY'):understanding_context(db)
    finally:
        with admin.begin() as db:
            db.execute(text('ALTER DATABASE ap_employee_test OWNER TO ap_employee_migration'))
            if (owner,'CONNECT',False) in before:db.execute(text('GRANT CONNECT ON DATABASE ap_employee_test TO '+owner))
            assert set(db.execute(text(acl)).all())==before
        admin.dispose()
    with worker(pg) as db:assert understanding_context(db)['organization_id']==str(work.a.organization_id)


def test_catalog_rls_exact_worker_api_and_no_broad_grants(pg):
    with pg.migration.connect() as db:
        for t in TABLES:
            assert db.execute(text("SELECT relrowsecurity,relforcerowsecurity,pg_get_userbyid(relowner) FROM pg_class WHERE oid=CAST(:table AS regclass)"),dict(table=t)).one()==(True,True,'ap_employee_migration')
            assert not db.scalar(text("SELECT has_table_privilege('ap_employee_worker',CAST(:table AS regclass),'INSERT,UPDATE,DELETE,TRUNCATE')"),dict(table=t))
        functions=db.execute(text("SELECT proname,prosecdef,provolatile,proparallel,proconfig,pg_get_userbyid(proowner),has_function_privilege('ap_employee_worker',oid,'EXECUTE'),EXISTS(SELECT 1 FROM aclexplode(coalesce(proacl,acldefault('f',proowner))) a WHERE a.grantee=0) FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace AND (proname LIKE 'understanding_%' OR proname='enqueue_document_understanding')")).all()
        assert {f[0] for f in functions if f[6]}=={'understanding_context','understanding_claim','understanding_finish','understanding_reconcile','understanding_recover'}
        assert all(f[2:6]==('v','u',['search_path=pg_catalog, ap_execution, pg_temp'],'ap_employee_execution_owner') and not f[7] for f in functions)


@pytest.mark.parametrize('bad',['pipeline','document','tenant','page','null_page','box','source','field','kind','oversize'])
def test_raw_sql_cannot_attach_invalid_candidate_evidence(pg,work,bad):
    import json
    release(pg,work);c=claim(pg);before=snapshot(pg,work.a);value=candidate().model_dump(mode='json')
    if bad=='pipeline':value['pipeline_version']=2
    elif bad in ('document','tenant'):value[bad+'_id']=str(uuid4())
    elif bad=='page':value['fields'][0]['evidence'][0]['page']=2
    elif bad=='null_page':value['fields'][0]['evidence'][0]['page']=None
    elif bad=='box':value['fields'][0]['evidence'][0]['box']=[0,0,10,10]
    elif bad=='source':value['fields'][0]['evidence'][0]['element']='https://caller.invalid'
    elif bad=='field':value['fields'][0]['name']='approved_payment'
    elif bad=='kind':value['classification']='OTHER'
    elif bad=='oversize':value['fields'][0]['raw']='x'*524289
    with worker(pg) as db:
        with pytest.raises(DBAPIError):
            db.scalar(text('SELECT ap_execution.understanding_finish(:job,:run,:attempt,:hash,:size,CAST(:result AS jsonb))'),
                dict(job=c.job_id,run=c.run_id,attempt=c.attempt_number,hash=c.content_sha256,size=c.size_bytes,result=json.dumps(value)))
    assert snapshot(pg,work.a)==before


def test_lost_release_blocks_candidate_recording_and_authorized_read(pg,work):
    from app.services.document_understanding_read import read_understanding
    from app.services.document_retrieval import DocumentNotReleasedError
    release(pg,work);c=claim(pg)
    with pg.migration.begin() as db:
        db.execute(text('ALTER TABLE document_security_state DISABLE TRIGGER USER'))
        db.execute(text("UPDATE document_security_state SET status='REJECTED' WHERE document_id=:doc"),dict(doc=c.document_id))
        db.execute(text('ALTER TABLE document_security_state ENABLE TRIGGER USER'))
    result=finish(pg,c)
    assert result['outcome']=='BLOCKED'
    state=snapshot(pg,work.a);assert not state['extraction_fields']
    with Session(pg.runtime) as db:
        with pytest.raises(DocumentNotReleasedError):read_understanding(db,tenant=work.a,document_id=c.document_id)


def test_authorized_candidate_read_excludes_confidence_storage_and_other_tenant(pg,work):
    from app.services.document_understanding_read import read_understanding
    from app.services.errors import ResourceNotFoundError
    release(pg,work);c=claim(pg);finish(pg,c)
    with Session(pg.runtime) as db:
        result=read_understanding(db,tenant=work.a,document_id=c.document_id)
    assert result['classification']=='INVOICE' and result['candidate_only']
    assert result['headers'] and result['lines']
    assert all('confidence' not in f and 'storage_reference' not in f for f in result['headers'])
    with Session(pg.runtime) as db:
        with pytest.raises(ResourceNotFoundError):read_understanding(db,tenant=work.b,document_id=c.document_id)


@pytest.mark.parametrize('ambiguous',[False,True])
def test_spatial_candidates_persist_evidence_and_review_without_promotion(pg,work,ambiguous):
    from app.services.document_understanding_read import read_understanding
    from tests.understanding_layout_documents import document,heading,header,item,token
    row=([token('Office paper',40,578),token('2',310,578),
        token('1,000.00',410,578,'right'),token('2,000.00',425,578,'right')]
        if ambiguous else item())
    rows=heading('TAX INVOICE - ORIGINAL',('Purchase Order: PO-73',))+[header(),row]
    if not ambiguous:rows.append([token('A4 80gsm office stock',45,556)])
    rows.extend([[token('Discount',40,530),token('10.00',580,530,'right')],
        [token('Grand Total: 2,000.00',40,500)]])
    content,source=document([rows])
    result=extract(source,[Page(number=1,method='DIGITAL_TEXT')],provider='LAYOUT-TEST')
    release(pg,work,content=content);c=claim(pg)
    finish(pg,c,result)
    with Session(pg.runtime) as db:value=read_understanding(db,tenant=work.a,document_id=c.document_id)
    assert value['classification']=='INVOICE' and value['candidate_only']
    assert len(value['lines'])==1
    fields={f['name']:f for f in value['lines'][0]['fields']}
    if ambiguous:
        assert value['processing_state']=='NEEDS_REVIEW'
        for name in ('unit_price','total'):
            assert fields[name]['value'] is None
            assert fields[name]['status']=='AMBIGUOUS' and fields[name]['evidence']
    else:
        assert fields['unit_price']['value']=='1000.00' and fields['total']['value']=='2000.00'
        assert fields['description']['value']=='Office paper A4 80gsm office stock'
        assert len(fields['description']['evidence'])==2
    assert all('confidence' not in f for f in (*value['headers'],*fields.values()))
    with pg.migration.connect() as db:
        db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),dict(org=str(work.a.organization_id)))
        for table in ('invoices','invoice_versions','invoice_line_versions','invoice_extractions'):
            assert db.scalar(text('SELECT count(*) FROM '+table+' WHERE organization_id=:org'),dict(org=work.a.organization_id))==0


def configured_worker(pg,work,monkeypatch,*,real=False):
    from app.core.config import get_settings
    from app.understanding_worker import UnderstandingWorker
    from app.understanding.local import LocalProvider
    with Session(pg.migration) as db:
        identity=db.scalar(select(ServiceIdentity).where(ServiceIdentity.database_role_name=='ap_employee_worker_test_a'))
        identity_id=identity.id
    config=dict(WORKER_DATABASE_URL=pg.urls['TEST_WORKER_A_DATABASE_URL'],
        WORKER_SERVICE_IDENTITY_ID=str(identity_id),WORKER_ORGANIZATION_ID=str(work.a.organization_id))
    if not real:
        config.update(DOCUMENT_UNDERSTANDING_TESSERACT='/explicit/test/tesseract',DOCUMENT_UNDERSTANDING_TESSDATA='/explicit/test/tessdata',DOCUMENT_UNDERSTANDING_WSL_DISTRIBUTION='test-only')
        monkeypatch.setattr(LocalProvider,'understand',lambda self,source,**kw:candidate())
    for key,value in config.items():monkeypatch.setenv(key,value)
    get_settings.cache_clear()
    instance=UnderstandingWorker();instance.storage=work.storage
    return instance


@pytest.mark.parametrize('case',['missing_rate','after_complete_row'])
def test_real_worker_sparse_rate_remains_missing_through_authorized_read(pg,work,monkeypatch,case):
    from uuid import UUID
    from tests.understanding_layout_documents import sparse_invoice
    from app.services.document_understanding_read import read_understanding
    content,_,expected=sparse_invoice(case)
    release(pg,work,content=content)
    instance=configured_worker(pg,work,monkeypatch,real=True)
    try:
        assert instance.run_once()=='RECORDED'
        assert instance.run_once()=='NO_WORK'
    finally:instance.close()
    state=snapshot(pg,work.a)
    assert len(state['document_understanding_attempts'])==1
    attempt=state['document_understanding_attempts'][0]
    assert attempt['outcome']=='NEEDS_REVIEW'
    with Session(pg.runtime) as db:
        value=read_understanding(db,tenant=work.a,document_id=UUID(attempt['document_id']))
    assert value['candidate_only'] and value['processing_state']=='NEEDS_REVIEW'
    fields={f['name']:f for f in value['lines'][expected['line']-1]['fields']}
    assert fields['description']['value']=='Paper 75' and fields['description']['evidence']
    assert fields['quantity']['value']=='2' and fields['total']['value']=='2000.00'
    assert fields['unit_price']['value'] is None and fields['unit_price']['status'] in ('MISSING','NEEDS_REVIEW','AMBIGUOUS')
    assert all('confidence' not in f for f in (*value['headers'],*fields.values()))
    with pg.migration.connect() as db:
        db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),dict(org=str(work.a.organization_id)))
        for table in ('invoices','invoice_versions','invoice_line_versions','invoice_extractions'):
            assert db.scalar(text('SELECT count(*) FROM '+table+' WHERE organization_id=:org'),dict(org=work.a.organization_id))==0


@pytest.mark.parametrize('label',['Qty','Quantity'])
def test_real_worker_model_200_boundary_never_persists_as_quantity(pg,work,monkeypatch,label):
    from uuid import UUID
    from tests.understanding_layout_documents import boundary_invoice
    from app.services.document_understanding_read import read_understanding
    content,_=boundary_invoice(label=label)
    release(pg,work,content=content)
    instance=configured_worker(pg,work,monkeypatch,real=True)
    try:
        assert instance.run_once()=='RECORDED'
        assert instance.run_once()=='NO_WORK'
    finally:instance.close()
    state=snapshot(pg,work.a);assert len(state['document_understanding_attempts'])==1
    attempt=state['document_understanding_attempts'][0]
    assert attempt['outcome']=='NEEDS_REVIEW' and attempt['pages'][0]['method']=='DIGITAL_TEXT'
    with Session(pg.runtime) as db:
        value=read_understanding(db,tenant=work.a,document_id=UUID(attempt['document_id']))
    assert value['candidate_only'] and value['processing_state']=='NEEDS_REVIEW'
    fields={f['name']:f for f in value['lines'][0]['fields']}
    assert fields['description']['value']=='Model 200' and fields['description']['evidence']
    assert fields['quantity']['value'] is None and fields['quantity']['status'] in ('MISSING','AMBIGUOUS','NEEDS_REVIEW')
    assert fields['unit_price']['value']=='1000.00' and fields['total']['value']=='2000.00'
    assert all('confidence' not in f for f in (*value['headers'],*fields.values()))
    with pg.migration.connect() as db:
        db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),dict(org=str(work.a.organization_id)))
        for table in ('invoices','invoice_versions','invoice_line_versions','invoice_extractions'):
            assert db.scalar(text('SELECT count(*) FROM '+table+' WHERE organization_id=:org'),dict(org=work.a.organization_id))==0


def test_process_claim_commit_io_outside_transaction_fresh_finalization(pg,work,monkeypatch):
    release(pg,work);instance=configured_worker(pg,work,monkeypatch);seen=[]
    def provider(source,**kw):
        with worker(pg) as db:
            rows=db.execute(text("SELECT state FROM pg_stat_activity WHERE application_name=:app"),dict(app=instance._application_name_prefix+str(instance.instance_id))).scalars().all()
            assert rows and all(state=='idle' for state in rows)
        state=snapshot(pg,work.a);assert any(j['status']=='RUNNING' for j in state['background_jobs'])
        seen.append(True);return candidate()
    monkeypatch.setattr(instance.provider,'understand',provider)
    try:
        assert instance.run_once()=='RECORDED';assert seen
        assert instance.run_once()=='NO_WORK'
    finally:instance.close()
    state=snapshot(pg,work.a);assert len(state['document_understanding_attempts'])==1


@pytest.mark.parametrize('fault',[TimeoutError,ConnectionError,ValueError,RuntimeError,'RATE_LIMIT','UNSUPPORTED'])
def test_provider_faults_are_bounded_durable_attempts(pg,work,monkeypatch,fault):
    release(pg,work);instance=configured_worker(pg,work,monkeypatch)
    def failed(*a,**k):
        if fault=='RATE_LIMIT':return failure('PROVIDER_RATE_LIMIT')
        if fault=='UNSUPPORTED':return failure('UNSUPPORTED_DOCUMENT',outcome='NEEDS_REVIEW')
        raise fault('private parser text must not persist')
    monkeypatch.setattr(instance.provider,'understand',failed)
    try:assert instance.run_once()=='RECORDED'
    finally:instance.close()
    state=snapshot(pg,work.a)
    assert state['document_understanding_attempts'][0]['outcome']==('NEEDS_REVIEW' if fault=='UNSUPPORTED' else 'TECHNICAL_ERROR')
    assert not state['extraction_fields']
    assert 'private parser text' not in str(state)


@pytest.mark.parametrize('fault',['tamper','unavailable'])
def test_understanding_never_sends_wrong_or_unavailable_bytes_to_provider(pg,work,monkeypatch,fault):
    from app.storage.s3 import StorageUnavailableError
    release(pg,work);instance=configured_worker(pg,work,monkeypatch);called=[]
    def unavailable(reference):raise StorageUnavailableError('bounded storage fault')
    monkeypatch.setattr(work.storage,'open_document',unavailable if fault=='unavailable' else lambda reference:BytesIO(b'wrong source bytes'))
    monkeypatch.setattr(instance.provider,'understand',lambda *a,**k:called.append(True))
    try:assert instance.run_once()=='RECORDED'
    finally:instance.close()
    assert not called
    state=snapshot(pg,work.a)
    assert state['document_understanding_attempts'][0]['code']==('STORAGE_INTEGRITY' if fault=='tamper' else 'STORAGE_UNAVAILABLE')
    assert not state['extraction_fields']


def test_process_crash_after_claim_and_restart_objective_recovery(pg,work,monkeypatch):
    release(pg,work);instance=configured_worker(pg,work,monkeypatch)
    class Crash(BaseException):pass
    def crash(c):raise Crash
    monkeypatch.setattr(instance,'_execute',crash)
    try:
        with pytest.raises(Crash):instance.run_once()
        c=instance._pending
    finally:instance.close()
    assert not snapshot(pg,work.a)['document_understanding_attempts']
    edit_time(pg,work.a,c.job_id,expired=True)
    instance=configured_worker(pg,work,monkeypatch)
    try:assert instance.run_once()=='NO_WORK'
    finally:instance.close()
    assert snapshot(pg,work.a)['document_understanding_attempts'][0]['outcome']=='LEASE_EXPIRED'
    edit_time(pg,work.a,c.job_id)
    instance=configured_worker(pg,work,monkeypatch)
    try:assert instance.run_once()=='RECORDED'
    finally:instance.close()
    assert len(snapshot(pg,work.a)['document_understanding_attempts'])==2


def test_process_lost_finalization_ack_reuses_durable_truth(pg,work,monkeypatch):
    release(pg,work);instance=configured_worker(pg,work,monkeypatch)
    original=instance._finalize
    def lose_ack(c):
        pending=instance._pending;result=instance._pending_result
        original(c)
        instance._pending=pending;instance._pending_result=result
        raise ConnectionError('synthetic lost acknowledgement')
    monkeypatch.setattr(instance,'_finalize',lose_ack)
    try:
        with pytest.raises(ConnectionError):instance.run_once()
        before=snapshot(pg,work.a)
        assert instance.run_once()=='RECORDED'
        assert snapshot(pg,work.a)==before
    finally:instance.close()


def test_stop_during_startup_never_claims(pg,work,monkeypatch):
    release(pg,work);instance=configured_worker(pg,work,monkeypatch);startup=instance.startup
    def stop():startup();instance.request_stop()
    monkeypatch.setattr(instance,'startup',stop);before=snapshot(pg,work.a)
    try:assert instance.run_once()=='STOPPING'
    finally:instance.close()
    assert snapshot(pg,work.a)==before


def test_downgrade_refuses_protected_intent_without_destroying_rows(pg,work):
    release(pg,work);before=snapshot(pg,work.a)
    with pytest.raises(RuntimeError,match='Refusing 0030 downgrade'):
        command.downgrade(pg.config,PREVIOUS)
    assert snapshot(pg,work.a)==before
    with pg.migration.connect() as db:assert db.scalar(text('SELECT version_num FROM alembic_version'))==HEAD


def test_same_tenant_other_identity_can_recover_but_not_finish_claim(pg,work):
    release(pg,work);c=claim(pg)
    with Session(pg.migration) as db:
        db.add(ServiceIdentity(id=uuid4(),organization_id=work.a.organization_id,database_role_name='ap_employee_worker_test_unmapped',purpose='DOCUMENT_UNDERSTANDING',status='ACTIVE'));db.commit()
    with worker(pg,'TEST_WORKER_UNMAPPED_DATABASE_URL') as db:
        with pytest.raises(DBAPIError,match='UNDERSTANDING_FENCE'):finish_understanding(db,claim=c,result=candidate())
    edit_time(pg,work.a,c.job_id,expired=True)
    with worker(pg,'TEST_WORKER_UNMAPPED_DATABASE_URL') as db:assert recover_understanding(db)['result_kind']=='RECOVERED';db.commit()
    attempt=snapshot(pg,work.a)['document_understanding_attempts'][0]
    assert attempt['service_identity_id']==str(c.service_identity_id)
    assert attempt['observer_service_identity_id']!=str(c.service_identity_id)


def test_shutdown_grace_cancels_provider_without_minting_failure(pg,work,monkeypatch):
    from threading import Event
    from app.understanding.local import ProviderCancelled
    monkeypatch.setenv('WORKER_SHUTDOWN_GRACE_SECONDS','0.05')
    release(pg,work);instance=configured_worker(pg,work,monkeypatch);cancelled=Event()
    monkeypatch.setattr(instance.provider,'cancel',cancelled.set)
    def provider(*a,**kw):
        instance.request_stop();assert cancelled.wait(3);raise ProviderCancelled
    monkeypatch.setattr(instance.provider,'understand',provider)
    try:assert instance.run_once()=='STOPPING'
    finally:instance.close()
    state=snapshot(pg,work.a)
    assert not state['document_understanding_attempts'] and not state['extraction_fields']
    assert any(j['status']=='RUNNING' for j in state['background_jobs'])


@pytest.mark.parametrize('scanned',[False,True])
def test_real_provider_through_durable_worker_and_authorized_api(pg,work,monkeypatch,scanned):
    from tests.understanding_documents import pdf
    from app.api.routers.documents import document_understanding
    from fastapi import Response
    release(pg,work,content=pdf(scanned=scanned));instance=configured_worker(pg,work,monkeypatch,real=True)
    try:assert instance.run_once()=='RECORDED'
    finally:instance.close()
    state=snapshot(pg,work.a);attempt=state['document_understanding_attempts'][0]
    assert attempt['classification']=='INVOICE' and attempt['provider'].startswith('PDFIUM5.14.0-TESS5.')
    assert attempt['pages'][0]['method']==('OCR' if scanned else 'DIGITAL_TEXT')
    from uuid import UUID
    with Session(pg.runtime) as db:
        response=Response()
        result=document_understanding(work.a.organization_id,UUID(attempt['document_id']),response,tenant=work.a,db=db)
        assert result['candidate_only'] and result['headers'] and result['lines']
        assert response.headers['cache-control']=='private, no-store'


def test_final_live_time_fence_rolls_back_after_projection_point(pg,work):
    release(pg,work);c=claim(pg)
    with pg.migration.begin() as db:
        db.execute(text('CREATE SEQUENCE public.slice3_fence_reached'))
        db.execute(text('GRANT USAGE ON SEQUENCE public.slice3_fence_reached TO ap_employee_execution_owner'))
        # Reach the projection with a live lease, then wait for its actual
        # database deadline. A fixed 300ms client-side setup race can expire
        # before this trigger and does not test the final fence at all.
        db.execute(text("""CREATE FUNCTION public.slice3_delay() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE deadline timestamptz;
        BEGIN
          PERFORM nextval('public.slice3_fence_reached');
          SELECT lease_expires_at INTO STRICT deadline FROM public.background_jobs WHERE id=NEW.job_id;
          PERFORM pg_sleep(LEAST(6.0,GREATEST(0.0,extract(epoch FROM deadline-clock_timestamp()))+0.05));
          RETURN NEW;
        END $$"""))
        db.execute(text('CREATE TRIGGER zz_slice3_delay BEFORE INSERT ON public.document_understanding_state FOR EACH ROW EXECUTE FUNCTION public.slice3_delay()'))
    try:
        with pg.migration.begin() as db:
            db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),dict(org=str(work.a.organization_id)))
            db.execute(text('SET LOCAL ROLE ap_employee_execution_owner'))
            db.execute(text("UPDATE background_jobs SET lease_expires_at=clock_timestamp()+interval '5 seconds' WHERE id=:job"),dict(job=c.job_id))
        before=snapshot(pg,work.a)
        with pytest.raises(DBAPIError,match='UNDERSTANDING_FENCE'):finish(pg,c)
        # Sequence state intentionally survives rollback, proving this reached
        # the projection point rather than merely failing the initial fence.
        with pg.migration.connect() as db:assert db.scalar(text('SELECT is_called FROM public.slice3_fence_reached'))
        assert snapshot(pg,work.a)==before
    finally:
        with pg.migration.begin() as db:
            db.execute(text('DROP TRIGGER zz_slice3_delay ON public.document_understanding_state'))
            db.execute(text('DROP FUNCTION public.slice3_delay()'))
            db.execute(text('DROP SEQUENCE public.slice3_fence_reached'))
