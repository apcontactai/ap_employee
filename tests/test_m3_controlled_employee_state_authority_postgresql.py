"""Corrected 0025 real PostgreSQL authority and guarded migration lifecycle."""
from contextlib import contextmanager
from uuid import uuid4
import pytest
from alembic import command
from sqlalchemy import inspect,select,text
from sqlalchemy.exc import DBAPIError
from tests.test_m3_controlled_employee_enqueue_postgresql import pg as accepted_pg, work as accepted_work, _api, _assign, _enqueue, _catalog
from tests.test_m3_controlled_employee_foundation_postgresql import _tenant

HEAD='0025_controlled_employee_database_execution'
PREVIOUS='0024_controlled_employee_execution_authority'


@pytest.fixture(scope='module')
def pg():
    original=accepted_pg.__wrapped__()
    p=next(original)
    p.ids['a2']=p.ids['a'];p.ids['service_a2']=uuid4()
    with p.migration.begin() as c:
        c.execute(text("INSERT INTO service_identities(id,organization_id,database_role_name,purpose,status) VALUES(:id,:org,'ap_employee_worker_test_a2','AP_WORK_ITEM_STEP','ACTIVE')"),{'id':p.ids['service_a2'],'org':p.ids['a']})
        # Existing human read from m1_6_database_roles.sql, omitted by the
        # smaller enqueue-only fixture. This is not new 0025 application ACL.
        c.execute(text('GRANT SELECT ON public.invoice_validations TO ap_employee_user'))
    with p.migration.connect() as c:p.accepted_catalog=_catalog(c)
    command.upgrade(p.config,HEAD)
    try:yield p
    finally:
        # Scoped disposable fixture cleanup; migration downgrade itself must
        # never erase trusted history. All worker connections have closed first.
        with p.migration.begin() as c:c.execute(text('DELETE FROM service_identities WHERE id=:id'),{'id':p.ids['service_a2']})
        command.downgrade(p.config,PREVIOUS)
        original.close()


def _cleanup_fixture(p):
    with p.migration.begin() as c:
        assert c.scalar(text('select current_database()'))=='ap_employee_test'
        _tenant(c,p.ids['a'])
        # Only this module's newly-created disposable organization. Corruption
        # tests likewise use migration authority, never to simulate attacks.
        c.execute(text('CREATE POLICY fixture_history_maintenance ON controlled_step_executions TO ap_employee_migration USING(true) WITH CHECK(true)'))
        c.execute(text('ALTER TABLE controlled_step_executions DISABLE TRIGGER execution_history_immutable'))
        c.execute(text('UPDATE work_plan_revisions SET prerequisite_execution_run_id=NULL WHERE organization_id=:org'),{'org':p.ids['a']})
        c.execute(text('DELETE FROM controlled_step_executions WHERE organization_id=:org'),{'org':p.ids['a']})
        c.execute(text('ALTER TABLE controlled_step_executions ENABLE TRIGGER execution_history_immutable'))
        c.execute(text('DROP POLICY fixture_history_maintenance ON controlled_step_executions'))
        for table in ('employee_actions','ap_tasks','work_plan_revisions','employee_capability_assignments','ap_exceptions','invoice_validations','audit_events','background_job_runs','background_jobs','ap_work_items'):
            c.execute(text(f'DELETE FROM {table} WHERE organization_id=:org'),{'org':p.ids['a']})
        c.execute(text('UPDATE invoices SET current_version_id=NULL WHERE organization_id=:org'),{'org':p.ids['a']})
        for table in ('invoice_versions','invoices','vendors','employees','membership_legal_entity_scopes','membership_role_assignments'):
            c.execute(text(f'DELETE FROM {table} WHERE organization_id=:org'),{'org':p.ids['a']})
        c.execute(text('DELETE FROM role_permissions WHERE role_id IN (SELECT id FROM roles WHERE organization_id=:org)'),{'org':p.ids['a']})
        for table in ('roles','organization_memberships','users','legal_entities'):
            c.execute(text(f'DELETE FROM {table} WHERE organization_id=:org'),{'org':p.ids['a']})


@pytest.fixture
def work(pg):
    w=accepted_work.__wrapped__(pg)
    try:yield w
    finally:_cleanup_fixture(pg)


def _write(pg,work,sql,**kw):
    with pg.migration.begin() as c:
        _tenant(c,work.org);c.execute(text(sql),{'org':work.org,**kw})


def test_migration_exact_authority_function_and_schema_delta(pg):
    with pg.migration.connect() as c:
        tables,columns,policies,rls=_catalog(c)
        assert {r for r in tables if r[1]!='SELECT'}==set()
        assert {r for r in columns if r[2]!='SELECT'}==set()
        assert tables=={r for r in pg.accepted_catalog[0] if r[1]=='SELECT'}|{('controlled_step_executions','SELECT',False)}
        assert columns=={r for r in pg.accepted_catalog[1] if r[2]=='SELECT'}
        original={r for r in policies if not r[1].startswith(('execution_owner_','execution_history_'))}
        assert original==pg.accepted_catalog[2]
        assert c.execute(text("SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='ap_execution'")).scalar_one()=='ap_employee_migration'
        roles=['ap_employee_worker','ap_employee_worker_test_a','ap_employee_worker_test_a2','ap_employee_worker_test_b','ap_employee_worker_test_unmapped','ap_employee_user','ap_employee_execution_owner']
        for role in roles:
            assert not c.scalar(text("SELECT has_schema_privilege(:r,'ap_execution','CREATE')"),{'r':role})
        funcs=c.execute(text("SELECT p.proname,p.prosecdef,p.provolatile,p.proparallel,p.proconfig,pg_get_userbyid(p.proowner),p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='ap_execution' ORDER BY p.proname")).all()
        expected={'identity','strip','duplicate_result','validation_result','guard_claim','guard_history','guard_prerequisite','claim_next_step','execute_claimed_step','proof_state','fail_claimed_step','dispose_failed_step','recover_expired_step'}
        assert {f.proname for f in funcs}==expected
        assert len(funcs)==len(expected)
        public={'claim_next_step','execute_claimed_step','fail_claimed_step','dispose_failed_step','recover_expired_step'}
        for f in funcs:
            assert f[2:6]==('v','u',['search_path=pg_catalog, ap_execution, pg_temp'],'ap_employee_execution_owner')
            assert f.prosecdef is (not f.proname.startswith('guard_'))
            acl=set(c.execute(text('SELECT grantee,privilege_type,is_grantable FROM aclexplode((SELECT proacl FROM pg_proc WHERE oid=:oid))'),{'oid':f.oid}))
            owner=c.scalar(text("SELECT oid FROM pg_roles WHERE rolname='ap_employee_execution_owner'"))
            worker=c.scalar(text("SELECT oid FROM pg_roles WHERE rolname='ap_employee_worker'"))
            assert acl=={(owner,'EXECUTE',False)}|({(worker,'EXECUTE',False)} if f.proname in public else set())
            assert c.scalar(text("SELECT has_function_privilege('ap_employee_worker',CAST(:oid AS oid),'EXECUTE')"),{'oid':f.oid}) is (f.proname in public)
            assert not c.scalar(text("SELECT has_function_privilege('ap_employee_user',CAST(:oid AS oid),'EXECUTE')"),{'oid':f.oid})
        assert c.execute(text("SELECT format_type(atttypid,atttypmod) FROM pg_attribute WHERE attrelid='background_job_runs'::regclass AND attname='claim_transaction_id'")).scalar_one()=='xid8'
        assert c.execute(text("SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='controlled_step_executions'::regclass")).one()==(True,True)
        signatures={row[0] for row in c.execute(text("SELECT p.oid::regprocedure::text FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='ap_execution' AND has_function_privilege('ap_employee_worker',p.oid,'EXECUTE')"))}
        assert signatures=={'ap_execution.claim_next_step(integer)','ap_execution.execute_claimed_step(uuid,uuid,integer,text,uuid)','ap_execution.fail_claimed_step(uuid,uuid,integer,text,text)','ap_execution.dispose_failed_step(uuid)','ap_execution.recover_expired_step()'}
        owner_tables=set(c.execute(text("SELECT c.relname,a.privilege_type,a.is_grantable FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(c.relacl) a WHERE n.nspname='public' AND a.grantee=(SELECT oid FROM pg_roles WHERE rolname='ap_employee_execution_owner')")))
        owner_columns=set(c.execute(text("SELECT c.relname,col.attname,a.privilege_type,a.is_grantable FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(col.attacl) a WHERE n.nspname='public' AND a.grantee=(SELECT oid FROM pg_roles WHERE rolname='ap_employee_execution_owner')")))
        assert owner_tables==pg.accepted_catalog[0]|{('controlled_step_executions','SELECT',False),('controlled_step_executions','INSERT',False)}
        assert owner_columns==pg.accepted_catalog[1]
        owner_policies=c.execute(text("SELECT tablename,permissive,roles,cmd,qual,with_check FROM pg_policies WHERE policyname LIKE 'execution_owner_%' ORDER BY tablename,permissive")).all()
        expected_tables={r[0] for r in pg.accepted_catalog[0]}|{r[0] for r in pg.accepted_catalog[1]}|{'controlled_step_executions'}
        assert {p.tablename for p in owner_policies}==expected_tables
        assert len(owner_policies)==2*len(expected_tables)
        for p in owner_policies:
            assert p.roles==['ap_employee_execution_owner'] and p.cmd=='ALL' and p.qual==p.with_check
            expected="((database_role_name)::text = SESSION_USER)" if p.tablename=='service_identities' else "(organization_id = ( SELECT s.organization_id FROM service_identities s WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = 'AP_WORK_ITEM_STEP'::text))))"
            assert ' '.join(p.qual.split())==expected
            assert {q.permissive for q in owner_policies if q.tablename==p.tablename}=={'PERMISSIVE','RESTRICTIVE'}
        members=c.execute(text("SELECT r.rolname,m.admin_option,m.inherit_option,m.set_option FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE m.roleid=(SELECT oid FROM pg_roles WHERE rolname='ap_employee_execution_owner')")).all()
        assert members==[('ap_employee_migration',False,False,True)]
        inspector=inspect(c)
        fks={f['name']:(tuple(f['constrained_columns']),f['referred_table'],tuple(f['referred_columns'])) for f in inspector.get_foreign_keys('controlled_step_executions')}
        assert fks=={
            'fk_execution_run':(('run_id','organization_id'),'background_job_runs',('id','organization_id')),
            'fk_execution_action':(('action_id','organization_id'),'employee_actions',('id','organization_id')),
            'fk_execution_plan':(('plan_revision_id','organization_id','work_item_id'),'work_plan_revisions',('id','organization_id','work_item_id')),
            'fk_execution_work':(('work_item_id','organization_id','invoice_id'),'ap_work_items',('id','organization_id','invoice_id')),
            'fk_execution_version':(('source_invoice_version_id','invoice_id','organization_id'),'invoice_versions',('id','invoice_id','organization_id')),
            'fk_execution_identity':(('service_identity_id','organization_id'),'service_identities',('id','organization_id')),
            'controlled_step_executions_validation_id_fkey':(('validation_id',),'invoice_validations',('id',)),
            'controlled_step_executions_exception_id_fkey':(('exception_id',),'ap_exceptions',('id',)),
        }
        assert {tuple(u['column_names']) for u in inspector.get_unique_constraints('controlled_step_executions')}=={('action_id',),('run_id','organization_id','work_item_id','invoice_id')}


def test_full_transaction_id_preserves_unsigned_xid8(pg):
    from sqlalchemy import cast,literal
    from app.db.transaction_id import FullTransactionId
    with pg.migration.connect() as c:
        for value in ('4294967297','9223372036854775808','18446744073709551615'):
            assert c.scalar(select(cast(literal(value),FullTransactionId())))==value


def test_empty_downgrade_exact_0024_and_reupgrade(pg):
    command.downgrade(pg.config,PREVIOUS)
    try:
        with pg.migration.connect() as c:
            assert _catalog(c)==pg.accepted_catalog
            assert c.scalar(text("SELECT to_regnamespace('ap_execution')")) is None
            assert c.scalar(text("SELECT to_regclass('controlled_step_executions')")) is None
        command.upgrade(pg.config,HEAD)
    finally:
        command.upgrade(pg.config,HEAD)


@pytest.mark.parametrize('contamination',['worker_column','owner_column','function_defaults','schema_defaults','history_defaults'])
def test_0025_contaminated_authority_baseline_fails_closed(pg,contamination):
    command.downgrade(pg.config,PREVIOUS)
    sql,undo={
        'worker_column':('GRANT UPDATE(invoice_number) ON public.invoices TO ap_employee_worker','REVOKE UPDATE(invoice_number) ON public.invoices FROM ap_employee_worker'),
        'owner_column':('GRANT SELECT(invoice_number) ON public.invoices TO ap_employee_execution_owner','REVOKE SELECT(invoice_number) ON public.invoices FROM ap_employee_execution_owner'),
        'function_defaults':('ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO ap_employee_user','ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM ap_employee_user'),
        'schema_defaults':('ALTER DEFAULT PRIVILEGES GRANT CREATE ON SCHEMAS TO ap_employee_user','ALTER DEFAULT PRIVILEGES REVOKE CREATE ON SCHEMAS FROM ap_employee_user'),
        'history_defaults':('ALTER DEFAULT PRIVILEGES GRANT TRUNCATE ON TABLES TO ap_employee_user','ALTER DEFAULT PRIVILEGES REVOKE TRUNCATE ON TABLES FROM ap_employee_user'),
    }[contamination]
    with pg.migration.begin() as c:c.execute(text(sql))
    try:
        with pytest.raises(RuntimeError,match='contaminated|exact accepted'):command.upgrade(pg.config,HEAD)
        with pg.migration.connect() as c:
            assert c.scalar(text('SELECT version_num FROM alembic_version'))==PREVIOUS
            assert c.scalar(text("SELECT to_regclass('controlled_step_executions')")) is None
    finally:
        with pg.migration.begin() as c:c.execute(text(undo))
        command.upgrade(pg.config,HEAD)


def test_legacy_0024_rows_remain_uncertified_and_survive_upgrade(pg,work):
    from app.domain.models import BackgroundJobRun,WorkPlanRevision
    from app.services.controlled_execution_proof import current_clean_duplicate_execution
    _assign(pg,work)
    with _api(pg,work) as db:step=_enqueue(db,work);db.commit()
    command.downgrade(pg.config,PREVIOUS)
    run=uuid4()
    try:
        with pg.migration.begin() as c:
            _tenant(c,work.org)
            c.execute(text("UPDATE background_jobs SET status='COMPLETED',attempt_count=1 WHERE id=:id"),{'id':step.job.id})
            c.execute(text("INSERT INTO background_job_runs(id,organization_id,job_id,attempt_number,lease_owner,started_at,finished_at,outcome) VALUES(:id,:org,:job,1,'api-legacy',clock_timestamp(),clock_timestamp(),'COMPLETED')"),{'id':run,'org':work.org,'job':step.job.id})
            c.execute(text("UPDATE work_plan_revisions SET intended_action_type='VALIDATE_INVOICE' WHERE id=:id"),{'id':step.plan.id})
        command.upgrade(pg.config,HEAD)
        with _api(pg,work) as db:
            historical=db.get(BackgroundJobRun,run)
            assert historical.claim_service_identity_id is None and historical.claim_transaction_id is None
            assert db.get(WorkPlanRevision,step.plan.id).prerequisite_execution_run_id is None
            assert current_clean_duplicate_execution(db,organization_id=work.org,work_item_id=work.work) is None
            assert db.scalar(text('SELECT count(*) FROM controlled_step_executions'))==0
        command.downgrade(pg.config,PREVIOUS)
        with pg.migration.connect() as c:
            _tenant(c,work.org)
            assert c.scalar(text('SELECT lease_owner FROM background_job_runs WHERE id=:id'),{'id':run})=='api-legacy'
    finally:command.upgrade(pg.config,HEAD)
