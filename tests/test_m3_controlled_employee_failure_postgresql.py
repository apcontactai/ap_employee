"""0026: real restricted worker failure authority, transactions and recovery."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier, Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError

from app.db.session import TenantContextBindingError
from app.services.controlled_employee_execution import (
    execute_claimed_employee_step, ObservedEmployeeFailure, disposition_observed_failure,
    report_worker_diagnostic, reconcile_employee_step, ControlledExecutionError,
)
from app.services.background_job_finalization import fail_claimed_job, TechnicalFailure, TechnicalFailureCode
from app.services.background_job_recovery import recover_next_expired_job
from tests.test_m3_controlled_employee_state_authority_postgresql import (
    pg as accepted_pg, work as accepted_work, _write,
)
from tests.test_m3_controlled_employee_execution_postgresql import (
    _accepted, _claim, _run, _session, _state, _validation_step,
)
from tests.test_m3_controlled_employee_foundation_postgresql import _tenant
from app.services.controlled_employee_enqueue import ControlledStepConflict
from app.services.controlled_execution_proof import ControlledProofIntegrityError
from app.services.employee_planner import plan_next_action
from tests.test_m3_controlled_employee_enqueue_postgresql import _api, _enqueue, _durable_counts, _catalog

HEAD = '0026_controlled_employee_failure_authority'
PREVIOUS = '0025_controlled_employee_database_execution'
TABLES = ('controlled_failure_dispositions','controlled_worker_reports','controlled_failure_observations')


@pytest.fixture(scope='module')
def pg():
    original = accepted_pg.__wrapped__()
    p = next(original)
    with p.migration.connect() as c:
        p.chunk2_catalog = _catalog(c)
        p.chunk2_functions = dict(c.execute(text("SELECT proname,pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='ap_execution'")).all())
    command.upgrade(p.config, HEAD)
    try:
        yield p
    finally:
        command.downgrade(p.config, PREVIOUS)
        original.close()


@pytest.fixture
def work(pg):
    original = accepted_work.__wrapped__(pg)
    w = next(original)
    try:
        yield w
    finally:
        with pg.migration.begin() as c:
            _tenant(c,w.org)
            for table in TABLES:
                c.execute(text(f'CREATE POLICY fixture_c3_cleanup ON {table} TO ap_employee_migration USING(true) WITH CHECK(true)'))
                c.execute(text(f'ALTER TABLE {table} DISABLE TRIGGER failure_history_immutable'))
                c.execute(text(f'DELETE FROM {table} WHERE organization_id=:org'),{'org':w.org})
                c.execute(text(f'ALTER TABLE {table} ENABLE TRIGGER failure_history_immutable'))
                c.execute(text(f'DROP POLICY fixture_c3_cleanup ON {table}'))
        original.close()


def counts(pg,work):
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        return {t:c.scalar(text(f'SELECT count(*) FROM {t} WHERE organization_id=:org'),{'org':work.org}) for t in TABLES}


def complete_snapshot(pg,work):
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        return {t:c.scalars(text(f'SELECT to_jsonb(r) FROM public.{t} r WHERE organization_id=:org ORDER BY to_jsonb(r)::text'),{'org':work.org}).all()
                for t in ('background_jobs','background_job_runs','employee_actions','ap_tasks','ap_work_items','work_plan_revisions','audit_events',*TABLES)}


def calculation_failure(pg,work,monkeypatch,*,commit=True,with_report=False):
    _write(pg,work,"UPDATE invoice_versions SET total='NaN' WHERE id=:id",id=work.version)
    step = _validation_step(pg,work,monkeypatch)
    claim = _claim(pg,work,monkeypatch)
    if with_report:
        with _session(pg,monkeypatch) as db:
            report_worker_diagnostic(db,claim=claim,code='CONNECTION_UNCERTAIN');db.commit()
    with _session(pg,monkeypatch) as db:
        result = execute_claimed_employee_step(db,claim=claim)
        assert isinstance(result,ObservedEmployeeFailure) and result.classification=='COMPUTATION'
        db.commit() if commit else db.rollback()
    return step,claim,result


def dispose(pg,monkeypatch,result,label='a',*,commit=True):
    with _session(pg,monkeypatch,label) as db:
        decision=disposition_observed_failure(db,observation=result)
        db.commit() if commit else db.rollback()
        return decision


def expire(pg,work,claim):
    _write(pg,work,"UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id",id=claim.job_id)


def test_0026_exact_authority_and_empty_lifecycle(pg):
    with pg.migration.connect() as c:
        tables,columns,policies,rls=_catalog(c)
        assert tables==pg.chunk2_catalog[0]|{(t,'SELECT',False) for t in TABLES}
        assert columns==pg.chunk2_catalog[1]
        assert {r for r in policies if r[0] not in TABLES}==pg.chunk2_catalog[2]
        assert {r for r in rls if r[0] not in TABLES}==pg.chunk2_catalog[3]
        assert {r for r in rls if r[0] in TABLES}=={(t,True,True) for t in TABLES}
        functions=c.execute(text("SELECT proname,prosecdef,provolatile,proparallel,proconfig,pg_get_userbyid(proowner),oid FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace")).all()
        public={'claim_next_step','execute_claimed_step','fail_claimed_step','dispose_failed_step','recover_expired_step','report_claim','dispose_controlled_failure','reconcile_step'}
        owner=c.scalar(text("SELECT oid FROM pg_roles WHERE rolname='ap_employee_execution_owner'"))
        worker=c.scalar(text("SELECT oid FROM pg_roles WHERE rolname='ap_employee_worker'"))
        for f in functions:
            assert f[2:6]==('v','u',['search_path=pg_catalog, ap_execution, pg_temp'],'ap_employee_execution_owner')
            acl=set(c.execute(text('SELECT grantee,privilege_type,is_grantable FROM aclexplode((SELECT proacl FROM pg_proc WHERE oid=:oid))'),{'oid':f.oid}))
            assert acl=={(owner,'EXECUTE',False)}|({(worker,'EXECUTE',False)} if f.proname in public else set())
        assert len(functions)==22
        for table in TABLES:
            acl=set(c.execute(text("SELECT grantee,privilege_type,is_grantable FROM aclexplode((SELECT relacl FROM pg_class WHERE oid=CAST(:table AS regclass)))"),{'table':'public.'+table}))
            migration=c.scalar(text("SELECT oid FROM pg_roles WHERE rolname='ap_employee_migration'"))
            api=c.scalar(text("SELECT oid FROM pg_roles WHERE rolname='ap_employee_user'"))
            assert {r for r in acl if r[0]!=migration}=={(owner,'SELECT',False),(owner,'INSERT',False),(worker,'SELECT',False),(api,'SELECT',False)}
        assert {f.proname for f in functions if c.scalar(text("SELECT has_function_privilege('ap_employee_worker',CAST(:o AS oid),'EXECUTE')"),{'o':f.oid})}==public
        inspector=inspect(c)
        observed_fks={fk['name']:(tuple(fk['constrained_columns']),fk['referred_table'],tuple(fk['referred_columns'])) for fk in inspector.get_foreign_keys('controlled_failure_observations')}
        assert {name:value for name,value in observed_fks.items() if name.startswith('fk_failure_observation_')}=={
            'fk_failure_observation_action':(('action_id','organization_id'),'employee_actions',('id','organization_id')),
            'fk_failure_observation_task':(('task_id','organization_id'),'ap_tasks',('id','organization_id')),
            'fk_failure_observation_plan':(('plan_revision_id','organization_id','work_item_id'),'work_plan_revisions',('id','organization_id','work_item_id')),
            'fk_failure_observation_work':(('work_item_id','organization_id','invoice_id'),'ap_work_items',('id','organization_id','invoice_id')),
            'fk_failure_observation_version':(('source_invoice_version_id','invoice_id','organization_id'),'invoice_versions',('id','invoice_id','organization_id')),
        }
    command.downgrade(pg.config,PREVIOUS)
    with pg.migration.connect() as c:
        assert _catalog(c)==pg.chunk2_catalog
        assert dict(c.execute(text("SELECT proname,pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='ap_execution'")).all())==pg.chunk2_functions
    command.upgrade(pg.config,HEAD)


@pytest.mark.parametrize('commit',[False,True])
def test_database_calculation_failure_rolls_back_inner_and_caller_owns_observation(pg,work,monkeypatch,commit):
    step,claim,result=calculation_failure(pg,work,monkeypatch,commit=commit)
    state=_state(pg,work,step)
    assert state['action'][0]=='PENDING' and state['task'][0]=='PENDING' and state['work']=='WORKING'
    assert state['counts']['invoice_validations']==0 and state['counts']['ap_exceptions']==0
    assert counts(pg,work)['controlled_failure_observations']==int(commit)
    assert state['job'][0]==('FAILED_TECHNICAL' if commit else 'RUNNING')
    with _session(pg,monkeypatch) as db:
        assert reconcile_employee_step(db,claim=claim)['result_kind']==('FAILURE_OBSERVED' if commit else 'LIVE_CLAIM')
    if commit:
        decision=dispose(pg,monkeypatch,result)
        assert decision['decision']=='DEAD_LETTER' and decision['projection_status']=='APPLIED'
        state=_state(pg,work,step)
        assert (state['action'][0],state['task'][0],state['work'],state['job'][0])==('FAILED','FAILED','FAILED_TECHNICAL','DEAD_LETTER')
        assert state['action'][1] is None and state['action'][2]=={}


def test_report_without_executor_has_no_failure_authority_or_retry_budget(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with _session(pg,monkeypatch) as db:
        db.info['failure_authority']=True
        report=report_worker_diagnostic(db,claim=claim,code='TRANSIENT_PRE_EXECUTION_FAILURE')
        assert report['origin']=='WORKER_REPORTED';db.commit()
    after=_state(pg,work,step)
    for key in before:
        if key!='counts':assert after[key]==before[key]
    assert counts(pg,work)=={'controlled_failure_dispositions':0,'controlled_worker_reports':1,'controlled_failure_observations':0}
    for sql in ('SELECT ap_execution.dispose_failed_step(:job)','SELECT ap_execution.dispose_controlled_failure(:job)'):
        with _session(pg,monkeypatch) as db:
            with pytest.raises(DBAPIError):db.execute(text(sql),{'job':claim.job_id})
    with _session(pg,monkeypatch) as db:
        with pytest.raises(DBAPIError):fail_claimed_job(db,claim=claim,failure=TechnicalFailure(TechnicalFailureCode.EXECUTION_ERROR))
    with _session(pg,monkeypatch) as db:
        assert report_worker_diagnostic(db,claim=claim,code='EXECUTION_ERROR')==report;db.commit()
    assert counts(pg,work)['controlled_worker_reports']==1


@pytest.mark.parametrize('label',['a2','b','unmapped'])
def test_report_and_live_execution_cannot_substitute_principal(pg,work,monkeypatch,label):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with _session(pg,monkeypatch,label) as db:
        with pytest.raises((DBAPIError,TenantContextBindingError)):report_worker_diagnostic(db,claim=claim,code='EXECUTION_ERROR')
    with _session(pg,monkeypatch,label) as db:
        with pytest.raises(ControlledExecutionError):execute_claimed_employee_step(db,claim=claim,action_id=step.action.id)
    assert _state(pg,work,step)==before and not any(counts(pg,work).values())


def real_preparation_deadlock(pg,work,claim,action_id):
    """A real lock-manager 40P01, never a synthetic SQLSTATE or handler mock.

    The worker starts waiting first, so its deadlock timer discovers the cycle.
    Its inner rollback releases Invoice, but its outer Job/Run locks survive.
    """
    for trial in range(8):
        ready=Event(); identity={}
        def execute():
            with pg.engines['TEST_WORKER_A_DATABASE_URL'].connect() as c:
                c.execute(text("SET LOCAL statement_timeout='15s'"))
                identity['pid']=c.scalar(text('SELECT pg_backend_pid()'));ready.set()
                try:
                    raw=c.scalar(text('SELECT ap_execution.execute_claimed_step(:job,:run,:attempt,:owner,:action)'),
                        {'job':claim.job_id,'run':claim.run_id,'attempt':claim.attempt_number,'owner':claim.lease_owner,'action':action_id})
                    if raw.get('result_kind')=='FAILURE_OBSERVED':c.commit()
                    else:c.rollback()  # Other victim: preserve the original claim.
                    return raw
                except DBAPIError as error:
                    c.rollback()
                    assert error.orig.sqlstate=='40P01'
                    return None  # Reacquisition deadlock: original claim survives.
        with ThreadPoolExecutor(max_workers=1) as pool, pg.migration.connect() as blocker:
            _tenant(blocker,work.org)
            blocker.execute(text('SELECT id FROM ap_work_items WHERE id=:id FOR UPDATE'),{'id':work.work})
            future=pool.submit(execute);assert ready.wait(5)
            deadline=monotonic()+5
            try:
                with pg.migration.connect() as watcher:
                    while monotonic()<deadline:
                        if watcher.scalar(text('SELECT EXISTS(SELECT 1 FROM pg_locks WHERE pid=:pid AND NOT granted)'),identity):break
                        sleep(.01)
                    else:raise AssertionError('Worker did not reach real preparation lock wait')
                sleep(.1)
                blocker.execute(text('SELECT id FROM invoices WHERE id=:id FOR UPDATE'),{'id':work.invoice})
                blocker.commit()
            except DBAPIError as error:
                blocker.rollback();assert error.orig.sqlstate=='40P01'
            finally:blocker.rollback()
            raw=future.result(timeout=15)
        if raw and raw.get('result_kind')=='FAILURE_OBSERVED':
            result=ObservedEmployeeFailure.model_validate(raw)
            assert result.classification=='PREPARATION_DEADLOCK'
            return result
    raise AssertionError('No caught worker deadlock after real lock-manager trials')



def test_real_deadlock_exact_backoff_same_intent_and_budget_exhaustion(pg,work,monkeypatch):
    step=_accepted(pg,work)
    original=(step.plan.id,step.task.id,step.action.id,step.job.id)
    runs=[]
    for attempt in (1,2,3):
        claim=_claim(pg,work,monkeypatch);runs.append(claim.run_id)
        assert claim.attempt_number==attempt
        result=real_preparation_deadlock(pg,work,claim,step.action.id)
        decision=dispose(pg,monkeypatch,result)
        assert decision['decision']==('RETRY' if attempt<3 else 'DEAD_LETTER')
        if attempt<3:
            with pg.migration.connect() as c:
                _tenant(c,work.org)
                assert c.scalar(text('SELECT extract(epoch FROM retry_at-decided_at) FROM controlled_failure_dispositions WHERE run_id=:run'),{'run':claim.run_id})==30*attempt
            _write(pg,work,"UPDATE background_jobs SET run_after=clock_timestamp()-interval '1 second' WHERE id=:id",id=claim.job_id)
    assert len(set(runs))==3
    state=_state(pg,work,step)
    assert state['job'][0]=='DEAD_LETTER' and state['counts']['employee_actions']==1 and state['counts']['work_plan_revisions']==1 and state['counts']['ap_tasks']==1 and state['counts']['background_jobs']==1
    assert original==(step.plan.id,step.task.id,step.action.id,step.job.id)
    assert counts(pg,work)['controlled_failure_observations']==3 and counts(pg,work)['controlled_failure_dispositions']==3
    assert state['counts']['controlled_step_executions']==0


@pytest.mark.parametrize('later',['success','denied','stale'])
def test_retry_reenters_current_gate_without_fresh_intent(pg,work,monkeypatch,later):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    result=real_preparation_deadlock(pg,work,claim,step.action.id)
    assert dispose(pg,monkeypatch,result)['decision']=='RETRY'
    _write(pg,work,"UPDATE background_jobs SET run_after=clock_timestamp()-interval '1 second' WHERE id=:id",id=claim.job_id)
    if later=='denied':_write(pg,work,"UPDATE employees SET status='DISABLED' WHERE id=:id",id=work.employee)
    if later=='stale':_write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
    second=_claim(pg,work,monkeypatch)
    assert second.job_id==claim.job_id and second.run_id!=claim.run_id and second.attempt_number==2
    before=_state(pg,work,step)
    with pytest.raises(ControlledExecutionError):_run(pg,work,monkeypatch,claim)
    assert _state(pg,work,step)==before
    handled=_run(pg,work,monkeypatch,second)
    assert handled.action_id==step.action.id and handled.gate_decision.value=={'success':'ALLOWED','denied':'DENIED','stale':'STALE'}[later]
    assert _state(pg,work,step)['job'][0]=='COMPLETED'


@pytest.mark.parametrize('malformation',['coherent','extra_action','extra_task','authorization','wrong_plan','wrong_action_version','missing_action','missing_task'])
def test_expiry_recovery_projects_only_independently_verified_target(pg,work,monkeypatch,malformation):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    if malformation=='extra_action':
        _write(pg,work,"INSERT INTO employee_actions(id,organization_id,employee_id,work_item_id,task_id,plan_revision_id,action_type,action_version,capability_assignment_id,background_job_id,status,input_data,output_data,policy_evaluation,permission_evaluation) SELECT :new,organization_id,employee_id,work_item_id,task_id,plan_revision_id,action_type,action_version,capability_assignment_id,background_job_id,status,input_data,output_data,policy_evaluation,permission_evaluation FROM employee_actions WHERE id=:id",id=step.action.id,new=uuid4())
    if malformation=='extra_task':
        _write(pg,work,"INSERT INTO ap_tasks(id,organization_id,work_item_id,employee_id,plan_revision_id,task_type,status,priority,input_data,result_data) SELECT :new,organization_id,work_item_id,employee_id,plan_revision_id,task_type,status,priority,input_data,result_data FROM ap_tasks WHERE id=:id",id=step.task.id,new=uuid4())
    if malformation=='authorization':_write(pg,work,"UPDATE audit_events SET metadata='{}' WHERE id=:id",id=step.plan.authorization_audit_event_id)
    if malformation=='wrong_plan':_write(pg,work,"UPDATE work_plan_revisions SET intended_action_type='VALIDATE_INVOICE' WHERE id=:id",id=step.plan.id)
    if malformation=='wrong_action_version':_write(pg,work,'UPDATE employee_actions SET action_version=2 WHERE id=:id',id=step.action.id)
    if malformation in ('missing_action','missing_task'):
        _write(pg,work,'DELETE FROM employee_actions WHERE id=:id',id=step.action.id)
        if malformation=='missing_task':_write(pg,work,'DELETE FROM ap_tasks WHERE id=:id',id=step.task.id)
    expire(pg,work,claim)
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        prior={t:c.execute(text(f'SELECT id,status FROM {t} WHERE organization_id=:org ORDER BY id'),{'org':work.org}).all() for t in ('employee_actions','ap_tasks','ap_work_items')}
    with _session(pg,monkeypatch,'a2') as db:
        recovered=recover_next_expired_job(db,organization_id=work.org);assert recovered.job_id==claim.job_id;db.commit()
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        observation=c.execute(text('SELECT claim_service_identity_id,observer_service_identity_id,origin,target_binding FROM controlled_failure_observations')).one()
        assert observation[:3]==(pg.ids['service_a'],pg.ids['service_a2'],'RECOVERY_OBSERVED')
        decision=c.execute(text('SELECT decision,projection_status FROM controlled_failure_dispositions')).one()
        assert decision==('DEAD_LETTER','APPLIED' if malformation=='coherent' else 'WITHHELD_INTEGRITY')
        if malformation!='coherent':
            for t in prior:assert c.execute(text(f'SELECT id,status FROM {t} WHERE organization_id=:org ORDER BY id'),{'org':work.org}).all()==prior[t]
    with _api(pg,work) as db:
        before=_durable_counts(db,work)
        with pytest.raises(ControlledStepConflict):_enqueue(db,work)
        db.flush();assert _durable_counts(db,work)==before
        if malformation!='coherent':
            for controlled in (False,True):
                with pytest.raises(ControlledProofIntegrityError):plan_next_action(db,organization_id=work.org,work_item_id=work.work,controlled_only=controlled)
            assert _durable_counts(db,work)==before
    with _session(pg,monkeypatch) as db:
        with pytest.raises(ControlledExecutionError):execute_claimed_employee_step(db,claim=claim,action_id=step.action.id)


@pytest.mark.parametrize('label',['b','unmapped'])
def test_expired_cross_tenant_or_unmapped_recovery_cannot_touch_a(pg,work,monkeypatch,label):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);expire(pg,work,claim);before=_state(pg,work,step)
    with pg.engines['TEST_WORKER_'+label.upper()+'_DATABASE_URL'].begin() as c:
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(work.org)})
        assert c.scalar(text("SELECT current_setting('app.current_organization_id')"))==str(work.org)
        if label=='unmapped':
            with pytest.raises(DBAPIError):c.scalar(text('SELECT ap_execution.recover_expired_step()'))
        else:assert c.scalar(text('SELECT ap_execution.recover_expired_step()')) is None
    assert _state(pg,work,step)==before and not any(counts(pg,work).values())


@contextmanager
def write_fault(pg,table,condition,*,sleep_only=False,sqlstate='23514'):
    """Fixture-only trigger; production authority/ACLs are never widened."""
    with pg.migration.begin() as c:
        body="PERFORM pg_sleep(1)" if sleep_only else f"RAISE EXCEPTION USING ERRCODE='{sqlstate}',MESSAGE='fixture failure'"
        c.execute(text(f"CREATE FUNCTION public.fixture_c3_fault() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF {condition} THEN {body}; END IF; RETURN NEW; END $$"))
        c.execute(text(f'CREATE TRIGGER fixture_c3_fault BEFORE INSERT OR UPDATE ON public.{table} FOR EACH ROW EXECUTE FUNCTION public.fixture_c3_fault()'))
    try:yield
    finally:
        with pg.migration.begin() as c:
            c.execute(text(f'DROP TRIGGER fixture_c3_fault ON public.{table}'))
            c.execute(text('DROP FUNCTION public.fixture_c3_fault()'))


@pytest.mark.parametrize('table,condition',[
    ('controlled_failure_observations','true'),
    ('audit_events',"NEW.event_type='employee.failure_observed'"),
    ('background_job_runs',"NEW.outcome='FAILED_TECHNICAL'"),
    ('background_jobs',"NEW.status='FAILED_TECHNICAL'"),
])
def test_observation_outer_write_failure_rolls_back_all_but_committed_claim(pg,work,monkeypatch,table,condition):
    _write(pg,work,"UPDATE invoice_versions SET total='NaN' WHERE id=:id",id=work.version)
    step=_validation_step(pg,work,monkeypatch);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with write_fault(pg,table,condition):
        with pytest.raises(ControlledExecutionError):_run(pg,work,monkeypatch,claim)
    assert _state(pg,work,step)==before and not any(counts(pg,work).values())
    expire(pg,work,claim)
    with _session(pg,monkeypatch,'a2') as db:
        assert recover_next_expired_job(db,organization_id=work.org).status.value=='DEAD_LETTER';db.commit()


@pytest.mark.parametrize('table,condition',[
    ('employee_actions',"NEW.status='FAILED'"),('ap_tasks',"NEW.status='FAILED'"),
    ('ap_work_items',"NEW.status='FAILED_TECHNICAL'"),('background_jobs',"NEW.status='DEAD_LETTER'"),
    ('controlled_failure_dispositions','true'),
    ('audit_events',"NEW.event_type='employee.dead_letter_disposition'"),
    ('audit_events',"NEW.event_type='employee.technical_projection'"),
])
def test_terminal_projection_and_audits_are_one_atomic_transaction(pg,work,monkeypatch,table,condition):
    step,claim,result=calculation_failure(pg,work,monkeypatch)
    before=_state(pg,work,step);history=counts(pg,work)
    with write_fault(pg,table,condition):
        with pytest.raises(DBAPIError):dispose(pg,monkeypatch,result)
    assert _state(pg,work,step)==before and counts(pg,work)==history
    assert dispose(pg,monkeypatch,result)['projection_status']=='APPLIED'


@pytest.mark.parametrize('table,condition',[
    ('employee_actions',"NEW.status='RUNNING'"),('ap_tasks',"NEW.status='WORKING'"),
    ('ap_work_items',"NEW.status='WORKING'"),('invoice_validations','true'),
    ('audit_events',"NEW.event_type='employee.action_started'"),('controlled_step_executions','true'),
    ('background_job_runs',"NEW.outcome='COMPLETED'"),('background_jobs',"NEW.status='COMPLETED'"),
])
def test_inner_write_boundary_failure_leaves_no_partial_handled_result(pg,work,monkeypatch,table,condition):
    step=_validation_step(pg,work,monkeypatch) if table=='invoice_validations' else _accepted(pg,work)
    claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with write_fault(pg,table,condition):
        with _session(pg,monkeypatch) as db:
            result=execute_claimed_employee_step(db,claim=claim)
            assert isinstance(result,ObservedEmployeeFailure) and result.classification=='CONSTRAINT_VIOLATION';db.commit()
    after=_state(pg,work,step)
    for key in ('action','task','work','work_timestamps'):assert after[key]==before[key]
    for key in ('invoice_validations','ap_exceptions','controlled_step_executions'):assert after['counts'][key]==before['counts'][key]
    assert after['counts']['audit_events']==before['counts']['audit_events']+1


def test_observation_requires_outer_commit_and_disposition_is_idempotent(pg,work,monkeypatch):
    _write(pg,work,"UPDATE invoice_versions SET total='NaN' WHERE id=:id",id=work.version)
    step=_validation_step(pg,work,monkeypatch);claim=_claim(pg,work,monkeypatch)
    with _session(pg,monkeypatch) as db:
        result=execute_claimed_employee_step(db,claim=claim)
        with pytest.raises(DBAPIError):disposition_observed_failure(db,observation=result)
        db.rollback()
    assert counts(pg,work)['controlled_failure_observations']==0 and _state(pg,work,step)['job'][0]=='RUNNING'
    with _session(pg,monkeypatch) as db:result=execute_claimed_employee_step(db,claim=claim);db.commit()
    first=dispose(pg,monkeypatch,result,label='a2');before=_state(pg,work,step)
    assert dispose(pg,monkeypatch,result)==first
    assert _state(pg,work,step)==before and counts(pg,work)['controlled_failure_dispositions']==1
    with _session(pg,monkeypatch) as db:
        assert reconcile_employee_step(db,claim=claim)['result_kind']=='DISPOSED'
        with pytest.raises(ControlledExecutionError):execute_claimed_employee_step(db,claim=claim,action_id=step.action.id)
    assert _state(pg,work,step)==before


@pytest.mark.parametrize('case',['wrong_job','wrong_run','wrong_attempt','wrong_owner','wrong_action','expired','repeatable read','serializable','read_only'])
def test_external_assertion_or_environment_error_never_mints_failure(pg,work,monkeypatch,case):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    assertion=claim
    if case=='wrong_job':assertion=replace(claim,job_id=uuid4())
    if case=='wrong_run':assertion=replace(claim,run_id=uuid4())
    if case=='wrong_attempt':assertion=replace(claim,attempt_number=2)
    if case=='wrong_owner':assertion=replace(claim,lease_owner='forged')
    if case=='expired':expire(pg,work,claim)
    before=_state(pg,work,step)
    with pg.engines['TEST_WORKER_A_DATABASE_URL'].connect() as c:
        if case in ('repeatable read','serializable'):c=c.execution_options(isolation_level=case.upper())
        if case=='read_only':c.execute(text('SET TRANSACTION READ ONLY'))
        with pytest.raises(DBAPIError):
            c.scalar(text('SELECT ap_execution.execute_claimed_step(:job,:run,:attempt,:owner,:action)'),
                {'job':assertion.job_id,'run':assertion.run_id,'attempt':assertion.attempt_number,'owner':assertion.lease_owner,'action':uuid4() if case=='wrong_action' else step.action.id})
    assert _state(pg,work,step)==before and not any(counts(pg,work).values())


@pytest.mark.parametrize('setting',['lock_timeout','statement_timeout'])
def test_caller_selected_timeout_or_cancellation_has_no_failure_authority(pg,work,monkeypatch,setting):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with pg.migration.connect() as blocker:
        _tenant(blocker,work.org);blocker.execute(text('SELECT id FROM invoices WHERE id=:id FOR UPDATE'),{'id':work.invoice})
        with pg.engines['TEST_WORKER_A_DATABASE_URL'].connect() as c:
            c.execute(text(f"SET LOCAL {setting}='50ms'"))
            with pytest.raises(DBAPIError) as error:
                c.scalar(text('SELECT ap_execution.execute_claimed_step(:job,:run,:attempt,:owner,:action)'),
                    {'job':claim.job_id,'run':claim.run_id,'attempt':claim.attempt_number,'owner':claim.lease_owner,'action':step.action.id})
            assert error.value.orig.sqlstate==('55P03' if setting=='lock_timeout' else '57014')
    assert _state(pg,work,step)==before and not any(counts(pg,work).values())


@pytest.mark.parametrize('table',TABLES)
@pytest.mark.parametrize('operation',['INSERT','UPDATE','DELETE','TRUNCATE'])
@pytest.mark.parametrize('label',['a','a2','b','unmapped','runtime'])
def test_no_direct_authoritative_or_diagnostic_history_dml(pg,work,monkeypatch,table,operation,label):
    key='TEST_RUNTIME_DATABASE_URL' if label=='runtime' else 'TEST_WORKER_'+label.upper()+'_DATABASE_URL'
    with pg.engines[key].connect() as c:
        with pytest.raises(DBAPIError) as error:
            c.execute(text({'INSERT':f'INSERT INTO {table} DEFAULT VALUES','UPDATE':f'UPDATE {table} SET organization_id=organization_id','DELETE':f'DELETE FROM {table}','TRUNCATE':f'TRUNCATE {table}'}[operation]))
        assert error.value.orig.sqlstate=='42501'


def test_forged_guc_cannot_reveal_other_tenant_failure_history(pg,work,monkeypatch):
    calculation_failure(pg,work,monkeypatch)
    with pg.engines['TEST_WORKER_B_DATABASE_URL'].connect() as c:
        for table in TABLES:
            with c.begin_nested():
                c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(work.org)})
                assert c.scalar(text("SELECT current_setting('app.current_organization_id')"))==str(work.org)
                assert c.scalar(text(f'SELECT count(*) FROM {table}'))==0


def test_final_failure_fence_expiry_rolls_back_witness_then_recovery_observes_expiry(pg,work,monkeypatch):
    _write(pg,work,"UPDATE invoice_versions SET total='NaN' WHERE id=:id",id=work.version)
    step=_validation_step(pg,work,monkeypatch);claim=_claim(pg,work,monkeypatch)
    _write(pg,work,"UPDATE background_jobs SET lease_expires_at=clock_timestamp()+interval '0.5 second' WHERE id=:id",id=claim.job_id)
    before=_state(pg,work,step)
    with write_fault(pg,'controlled_failure_observations','true',sleep_only=True):
        with pytest.raises(ControlledExecutionError):_run(pg,work,monkeypatch,claim)
    assert _state(pg,work,step)==before and not any(counts(pg,work).values())
    with _session(pg,monkeypatch,'a2') as db:recover_next_expired_job(db,organization_id=work.org);db.commit()
    assert _state(pg,work,step)['runs'][0][2]=='LEASE_EXPIRED'


def test_success_lost_acknowledgement_remains_handled_not_technical(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);_run(pg,work,monkeypatch,claim);before=_state(pg,work,step)
    with _session(pg,monkeypatch) as db:
        assert reconcile_employee_step(db,claim=claim)['result_kind']=='HANDLED'
        with pytest.raises(DBAPIError):fail_claimed_job(db,claim=claim,failure=TechnicalFailure(TechnicalFailureCode.EXECUTION_ERROR))
    with _session(pg,monkeypatch,'a2') as db:assert recover_next_expired_job(db,organization_id=work.org) is None
    assert _state(pg,work,step)==before and not any(counts(pg,work).values())


def test_competing_recovery_and_disposition_are_singleton_facts(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);expire(pg,work,claim)
    def recover(label):
        with pg.engines['TEST_WORKER_'+label+'_DATABASE_URL'].begin() as c:return c.scalar(text('SELECT ap_execution.recover_expired_step()'))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(recover,['A','A2']))
    assert sum(r is not None for r in results)==1
    assert counts(pg,work)['controlled_failure_observations']==1 and counts(pg,work)['controlled_failure_dispositions']==1
    before=_state(pg,work,step)
    def disposition(label):
        with pg.engines['TEST_WORKER_'+label+'_DATABASE_URL'].begin() as c:return c.scalar(text('SELECT ap_execution.dispose_controlled_failure(:job)'),{'job':claim.job_id})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(disposition,['A','A2']))
    assert results[0]==results[1] and _state(pg,work,step)==before


@pytest.mark.parametrize('decision',['RETRY','DEAD_LETTER'])
def test_first_disposition_race_from_committed_observation_is_atomic_and_idempotent(pg,work,monkeypatch,decision):
    if decision=='RETRY':
        step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
        observation=real_preparation_deadlock(pg,work,claim,step.action.id)
    else:
        step,claim,observation=calculation_failure(pg,work,monkeypatch)
    assert counts(pg,work)['controlled_failure_dispositions']==0
    before=_state(pg,work,step)
    ready=Barrier(3);identities={}

    def disposition(label):
        with pg.engines['TEST_WORKER_'+label+'_DATABASE_URL'].begin() as c:
            c.execute(text("SET LOCAL statement_timeout='15s'"))
            identities[label]=c.execute(text('SELECT pg_backend_pid(),pg_current_xact_id()::text')).one()
            ready.wait(timeout=5)
            return c.scalar(text('SELECT ap_execution.dispose_controlled_failure(:job,:run)'),
                            {'job':claim.job_id,'run':claim.run_id})

    # Both authenticated callers reach the first-disposition operation while
    # there is still no disposition. The held Job lock makes overlap explicit.
    with ThreadPoolExecutor(max_workers=2) as pool, pg.migration.connect() as blocker:
        _tenant(blocker,work.org)
        blocker.execute(text('SELECT id FROM background_jobs WHERE id=:id FOR UPDATE'),{'id':claim.job_id})
        futures=[pool.submit(disposition,label) for label in ('A','A2')]
        try:
            ready.wait(timeout=5)
            assert identities['A'][0]!=identities['A2'][0]
            deadline=monotonic()+5
            with pg.migration.connect() as watcher:
                while monotonic()<deadline:
                    waiting=watcher.scalar(text('SELECT count(DISTINCT pid) FROM pg_locks WHERE pid IN (:a,:a2) AND NOT granted'),
                                           {'a':identities['A'][0],'a2':identities['A2'][0]})
                    if waiting==2:break
                    sleep(.01)
                else:raise AssertionError('Both first-time disposition callers did not reach the Job lock')
            assert blocker.scalar(text('SELECT count(*) FROM controlled_failure_dispositions WHERE run_id=:run'),{'run':claim.run_id})==0
        finally:
            blocker.rollback()
        results=[future.result(timeout=15) for future in futures]

    assert results[0]==results[1]
    result=results[0]
    assert result['decision']==decision and result['run_id']==str(observation.run_id)
    assert result['service_identity_id'] in {str(pg.ids['service_a']),str(pg.ids['service_a2'])}
    assert result['transaction_id'] in {identities['A'][1],identities['A2'][1]}
    assert counts(pg,work)=={'controlled_failure_dispositions':1,'controlled_worker_reports':0,'controlled_failure_observations':1}
    after=_state(pg,work,step)
    assert after['job'][0]==decision and after['runs']==before['runs']
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        events=dict(c.execute(text('SELECT event_type,count(*) FROM audit_events WHERE entity_id=:run GROUP BY event_type'),{'run':claim.run_id}).all())
        expected={'employee.failure_observed':1}
        if decision=='RETRY':
            expected['employee.retry_scheduled']=1
            assert result['projection_status']=='NOT_APPLICABLE'
            assert c.scalar(text('SELECT extract(epoch FROM retry_at-decided_at) FROM controlled_failure_dispositions WHERE run_id=:run'),{'run':claim.run_id})==30
            for key in ('action','task','work','work_timestamps'):assert after[key]==before[key]
        else:
            expected.update({'employee.technical_projection':1,'employee.dead_letter_disposition':1})
            assert result['projection_status']=='APPLIED'
            assert (after['action'][0],after['task'][0],after['work'])==('FAILED','FAILED','FAILED_TECHNICAL')
        assert events==expected
        # The losing transaction must not rewrite the Job or terminal AP rows.
        # Row xmin is the low 32 bits of the protected full transaction ID.
        rows={'background_jobs':step.job.id}
        if decision=='DEAD_LETTER':rows.update({'employee_actions':step.action.id,'ap_tasks':step.task.id,'ap_work_items':work.work})
        for table,row_id in rows.items():
            assert c.scalar(text(f'SELECT xmin::text::bigint=mod(CAST(:xid AS numeric),4294967296) FROM {table} WHERE id=:id'),
                            {'xid':result['transaction_id'],'id':row_id}) is True
    snapshot=complete_snapshot(pg,work)
    assert dispose(pg,monkeypatch,observation,label='a2')==result
    assert complete_snapshot(pg,work)==snapshot


def test_protected_evidence_prevents_downgrade_without_history_loss(pg,work,monkeypatch):
    step,claim,result=calculation_failure(pg,work,monkeypatch);before=_state(pg,work,step);history=counts(pg,work)
    with pytest.raises(RuntimeError,match='protected failure evidence'):command.downgrade(pg.config,PREVIOUS)
    assert _state(pg,work,step)==before and counts(pg,work)==history


@pytest.mark.parametrize('stale',[False,True])
@pytest.mark.parametrize('corruption',['null_outcome','malformed_result','missing_prerequisite'])
def test_prerequisite_integrity_is_authoritative_technical_failure_for_verified_target(pg,work,monkeypatch,stale,corruption):
    from contextlib import nullcontext
    from tests.test_m3_controlled_employee_s3_postgresql import corrupt_certificate
    step=_validation_step(pg,work,monkeypatch);claim=_claim(pg,work,monkeypatch)
    if corruption=='missing_prerequisite':
        _write(pg,work,'UPDATE work_plan_revisions SET prerequisite_execution_run_id=NULL WHERE id=:id',id=step.plan.id)
        fault=nullcontext()
    else:
        fault=corrupt_certificate(pg,work,step.plan.prerequisite_execution_run_id,
            'business_outcome=NULL' if corruption=='null_outcome' else "canonical_result='{}'::jsonb",bypass_outcome=corruption=='null_outcome')
    with fault:
        if stale:_write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
        with _session(pg,monkeypatch) as db:
            observed=execute_claimed_employee_step(db,claim=claim)
            assert isinstance(observed,ObservedEmployeeFailure) and observed.classification=='INTEGRITY' and observed.target_binding=='VERIFIED';db.commit()
        assert dispose(pg,monkeypatch,observed)['projection_status']=='APPLIED'
        state=_state(pg,work,step)
        assert state['action'][1] is None and state['job'][0]=='DEAD_LETTER' and state['counts']['invoice_validations']==0


@pytest.mark.parametrize('case',['extra_action','extra_task','authorization'])
def test_database_observed_bad_target_withholds_instead_of_guessing(pg,work,monkeypatch,case):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    if case=='authorization':_write(pg,work,"UPDATE audit_events SET metadata='{}' WHERE id=:id",id=step.plan.authorization_audit_event_id)
    elif case=='extra_action':
        _write(pg,work,"INSERT INTO employee_actions(id,organization_id,employee_id,work_item_id,task_id,plan_revision_id,action_type,action_version,capability_assignment_id,background_job_id,status,input_data,output_data,policy_evaluation,permission_evaluation) SELECT :new,organization_id,employee_id,work_item_id,task_id,plan_revision_id,action_type,action_version,capability_assignment_id,background_job_id,status,input_data,output_data,policy_evaluation,permission_evaluation FROM employee_actions WHERE id=:id",id=step.action.id,new=uuid4())
    else:
        _write(pg,work,"INSERT INTO ap_tasks(id,organization_id,work_item_id,employee_id,plan_revision_id,task_type,status,priority,input_data,result_data) SELECT :new,organization_id,work_item_id,employee_id,plan_revision_id,task_type,status,priority,input_data,result_data FROM ap_tasks WHERE id=:id",id=step.task.id,new=uuid4())
    before=_state(pg,work,step)
    with _session(pg,monkeypatch) as db:
        result=execute_claimed_employee_step(db,claim=claim,action_id=step.action.id)
        assert result.target_binding=='WITHHELD_INTEGRITY';db.commit()
    assert dispose(pg,monkeypatch,result)['projection_status']=='WITHHELD_INTEGRITY'
    after=_state(pg,work,step)
    for key in ('action','task','work','work_timestamps'):assert after[key]==before[key]


@pytest.mark.parametrize('malformed',['namespace_only','action_only','plan_only','task_only'])
def test_partial_controlled_linkage_cannot_fall_through_generic_failure(pg,work,monkeypatch,malformed):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    if malformed!='namespace_only':_write(pg,work,"UPDATE background_jobs SET idempotency_key='other',payload=jsonb_build_object('work_item_id',CAST(:work_ref AS text)) WHERE id=:id",id=step.job.id,work_ref=str(work.work))
    if malformed in ('plan_only','task_only','namespace_only'):_write(pg,work,'DELETE FROM employee_actions WHERE id=:id',id=step.action.id)
    if malformed=='namespace_only':
        _write(pg,work,'DELETE FROM ap_tasks WHERE id=:id',id=step.task.id)
        _write(pg,work,'DELETE FROM work_plan_revisions WHERE id=:id',id=step.plan.id)
    before=complete_snapshot(pg,work)
    with _session(pg,monkeypatch) as db:
        with pytest.raises(DBAPIError):fail_claimed_job(db,claim=claim,failure=TechnicalFailure(TechnicalFailureCode.TRANSIENT_PRE_EXECUTION_FAILURE))
    assert complete_snapshot(pg,work)==before and not any(counts(pg,work).values())


def test_chunk2_handled_history_survives_0026_downgrade_reupgrade(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);_run(pg,work,monkeypatch,claim);before=_state(pg,work,step)
    command.downgrade(pg.config,PREVIOUS)
    try:
        assert _state(pg,work,step)==before
    finally:command.upgrade(pg.config,HEAD)
    assert _state(pg,work,step)==before


def test_failure_vs_recovery_race_losing_fence_has_no_partial_witness(pg,work,monkeypatch):
    _write(pg,work,"UPDATE invoice_versions SET total='NaN' WHERE id=:id",id=work.version)
    step=_validation_step(pg,work,monkeypatch);claim=_claim(pg,work,monkeypatch)
    _write(pg,work,"UPDATE background_jobs SET lease_expires_at=clock_timestamp()+interval '0.5 second' WHERE id=:id",id=claim.job_id)
    def execute():
        with pg.engines['TEST_WORKER_A_DATABASE_URL'].connect() as c:
            with pytest.raises(DBAPIError) as error:
                c.scalar(text('SELECT ap_execution.execute_claimed_step(:job,:run,:attempt,:owner,:action)'),
                    {'job':claim.job_id,'run':claim.run_id,'attempt':claim.attempt_number,'owner':claim.lease_owner,'action':step.action.id})
            assert error.value.orig.diag.message_primary=='CONTROLLED_FENCE'
    with write_fault(pg,'controlled_failure_observations','true',sleep_only=True):
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(execute);sleep(.65)
            with pg.engines['TEST_WORKER_A2_DATABASE_URL'].begin() as c:
                assert c.scalar(text('SELECT ap_execution.recover_expired_step()')) is None
            future.result(timeout=5)
    assert not any(counts(pg,work).values())
    with _session(pg,monkeypatch,'a2') as db:recover_next_expired_job(db,organization_id=work.org);db.commit()
    assert counts(pg,work)['controlled_failure_observations']==1


@pytest.mark.parametrize('table',TABLES)
@pytest.mark.parametrize('operation',['UPDATE','DELETE'])
def test_history_immutable_even_with_migration_maintenance_policy(pg,work,monkeypatch,table,operation):
    step,claim,result=calculation_failure(pg,work,monkeypatch,with_report=True)
    dispose(pg,monkeypatch,result)
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        with pytest.raises(DBAPIError) as error:
            with c.begin_nested():
                c.execute(text(f'CREATE POLICY fixture_c3_mutation ON {table} TO ap_employee_migration USING(true) WITH CHECK(true)'))
                c.execute(text(f'{operation} FROM {table} WHERE organization_id=:org' if operation=='DELETE' else f'UPDATE {table} SET organization_id=organization_id WHERE organization_id=:org'),{'org':work.org})
        assert error.value.orig.diag.message_primary=='CONTROLLED_FAILURE_IMMUTABLE'


@pytest.mark.parametrize('change,undo',[
    ('GRANT UPDATE(status) ON background_jobs TO ap_employee_worker','REVOKE UPDATE(status) ON background_jobs FROM ap_employee_worker'),
    ('GRANT SELECT ON employee_actions TO PUBLIC','REVOKE SELECT ON employee_actions FROM PUBLIC'),
    ('GRANT CREATE ON SCHEMA ap_execution TO ap_employee_execution_owner','REVOKE CREATE ON SCHEMA ap_execution FROM ap_employee_execution_owner'),
    ('GRANT EXECUTE ON FUNCTION ap_execution.proof_state(uuid) TO PUBLIC','REVOKE EXECUTE ON FUNCTION ap_execution.proof_state(uuid) FROM PUBLIC'),
])
def test_0026_contaminated_0025_authority_fails_closed(pg,change,undo):
    command.downgrade(pg.config,PREVIOUS)
    try:
        with pg.migration.begin() as c:
            if 'FUNCTION' in change:c.execute(text('SET LOCAL ROLE ap_employee_execution_owner'))
            c.execute(text(change))
        with pytest.raises(RuntimeError,match='authority|ACL|contaminated|restricted'):command.upgrade(pg.config,HEAD)
        with pg.migration.connect() as c:
            assert c.scalar(text('SELECT version_num FROM alembic_version'))==PREVIOUS
            assert c.scalar(text("SELECT to_regclass('controlled_failure_observations')")) is None
    finally:
        with pg.migration.begin() as c:
            if 'FUNCTION' in undo:c.execute(text('SET LOCAL ROLE ap_employee_execution_owner'))
            c.execute(text(undo))
        command.upgrade(pg.config,HEAD)


def test_withheld_and_verified_owner_ceiling_uses_session_user_not_guc(pg,work,monkeypatch):
    calculation_failure(pg,work,monkeypatch)
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        assert c.scalar(text('SELECT count(*) FROM controlled_failure_observations'))==1
        c.execute(text('SET LOCAL ROLE ap_employee_execution_owner'))
        assert c.scalar(text('SELECT session_user'))=='ap_employee_migration'
        assert c.scalar(text('SELECT current_user'))=='ap_employee_execution_owner'
        assert c.scalar(text("SELECT current_setting('app.current_organization_id')"))==str(work.org)
        assert c.scalar(text('SELECT count(*) FROM controlled_failure_observations'))==0
    with pg.engines['TEST_WORKER_A_DATABASE_URL'].connect() as c:
        with pytest.raises(DBAPIError):c.execute(text('SET ROLE ap_employee_execution_owner'))


def test_api_generic_orm_helpers_cannot_finalize_controlled_claim(pg,work,monkeypatch):
    from app.services.background_job_finalization import complete_claimed_job
    from app.services.background_job_recovery import disposition_failed_job
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with _api(pg,work) as db:
        for operation in (
            lambda:complete_claimed_job(db,claim=claim),
            lambda:fail_claimed_job(db,claim=claim,failure=TechnicalFailure(TechnicalFailureCode.EXECUTION_ERROR)),
            lambda:disposition_failed_job(db,organization_id=work.org,job_id=claim.job_id),
        ):
            with pytest.raises(RuntimeError,match='protected database failure authority'):operation()
    assert _state(pg,work,step)==before


def test_worker_reports_bound_code_and_python_error_are_not_witnesses(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with _session(pg,monkeypatch) as db:
        try:raise ValueError('local client error before executor invocation')
        except ValueError:report_worker_diagnostic(db,claim=claim,code='EXECUTION_ERROR')
        db.commit()
    with _session(pg,monkeypatch) as db:
        with pytest.raises(DBAPIError):report_worker_diagnostic(db,claim=claim,code='40P01 arbitrary text')
    assert counts(pg,work)['controlled_failure_observations']==0
    after=_state(pg,work,step)
    for key in before:
        if key!='counts':assert after[key]==before[key]


def test_handled_certificate_cannot_be_inserted_on_failed_run(pg,work,monkeypatch):
    step,claim,result=calculation_failure(pg,work,monkeypatch)
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        with pytest.raises(DBAPIError) as error:
            with c.begin_nested():
                # Isolate the new cross-history exclusion trigger from the
                # accepted 0025 insert-authority guard; leave exclusion enabled.
                c.execute(text('ALTER TABLE controlled_step_executions DISABLE TRIGGER execution_history_immutable'))
                c.execute(text('CREATE POLICY fixture_c3_certificate ON controlled_step_executions TO ap_employee_migration WITH CHECK(true)'))
                columns=c.scalars(text("SELECT attname FROM pg_attribute WHERE attrelid='controlled_step_executions'::regclass AND attnum>0 AND NOT attisdropped ORDER BY attnum")).all()
                values=[":failed_run" if col=='run_id' else col for col in columns]
                c.execute(text('INSERT INTO controlled_step_executions('+','.join(columns)+') SELECT '+','.join(values)+' FROM controlled_step_executions LIMIT 1'),{'failed_run':claim.run_id})
        assert error.value.orig.diag.message_primary=='CONTROLLED_FAILURE_CONFLICT'
    assert counts(pg,work)['controlled_failure_observations']==1 and _state(pg,work,step)['counts']['controlled_step_executions']==1


@pytest.mark.parametrize('kind,case',[
    ('duplicate','clean'),('duplicate','duplicate'),('duplicate','missing_null'),('duplicate','missing_blank'),('duplicate','missing_unicode'),
    ('validation',True),('validation',False),
    *[('gate',c) for c in ('revoked','new_revision','employee_inactive','membership_inactive','legal_entity','blocking_exception','stale_version','stale_row','obsolete_duplicate')],
])
def test_accepted_handled_outcomes_unchanged_at_0026(pg,work,monkeypatch,kind,case):
    from tests.test_m3_controlled_employee_execution_postgresql import (
        test_database_duplicate_authoritative_outcomes,
        test_database_validation_authoritative_outcomes_and_system_exception,
        test_handled_database_denied_and_stale,
    )
    original={'duplicate':test_database_duplicate_authoritative_outcomes,'validation':test_database_validation_authoritative_outcomes_and_system_exception,'gate':test_handled_database_denied_and_stale}[kind]
    original(pg,work,monkeypatch,case)
    assert not any(counts(pg,work).values())


def test_historical_unwitnessed_controlled_failure_stays_uncertified(pg,work,monkeypatch):
    step=_accepted(pg,work)
    command.downgrade(pg.config,PREVIOUS)
    try:
        claim=_claim(pg,work,monkeypatch)
        with _session(pg,monkeypatch) as db:
            fail_claimed_job(db,claim=claim,failure=TechnicalFailure(TechnicalFailureCode.TRANSIENT_PRE_EXECUTION_FAILURE));db.commit()
        before=_state(pg,work,step)
    finally:command.upgrade(pg.config,HEAD)
    assert _state(pg,work,step)==before and not any(counts(pg,work).values())
    with _session(pg,monkeypatch) as db:
        with pytest.raises(DBAPIError):db.scalar(text('SELECT ap_execution.dispose_failed_step(:job)'),{'job':claim.job_id})
    assert _state(pg,work,step)==before and not any(counts(pg,work).values())


@pytest.mark.parametrize('label',['B','UNMAPPED'])
def test_raw_cross_tenant_disposition_denied_with_forged_guc_active(pg,work,monkeypatch,label):
    step,claim,result=calculation_failure(pg,work,monkeypatch);before=complete_snapshot(pg,work)
    with pg.engines['TEST_WORKER_'+label+'_DATABASE_URL'].connect() as c:
        with pytest.raises(DBAPIError):
            with c.begin_nested():
                c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(work.org)})
                assert c.scalar(text("SELECT current_setting('app.current_organization_id')"))==str(work.org)
                c.scalar(text('SELECT ap_execution.dispose_controlled_failure(:job,:run)'),{'job':claim.job_id,'run':claim.run_id})
    assert complete_snapshot(pg,work)==before


@pytest.mark.parametrize('technical',[False,True])
def test_simultaneous_execution_of_same_committed_claim_has_one_durable_outcome(pg,work,monkeypatch,technical):
    if technical:
        _write(pg,work,"UPDATE invoice_versions SET total='NaN' WHERE id=:id",id=work.version)
        step=_validation_step(pg,work,monkeypatch)
    else:step=_accepted(pg,work)
    claim=_claim(pg,work,monkeypatch);barrier=Barrier(2)
    def execute(_):
        with pg.engines['TEST_WORKER_A_DATABASE_URL'].begin() as c:
            barrier.wait(timeout=5)
            try:
                return c.scalar(text('SELECT ap_execution.execute_claimed_step(:job,:run,:attempt,:owner,:action)'),
                    {'job':claim.job_id,'run':claim.run_id,'attempt':claim.attempt_number,'owner':claim.lease_owner,'action':step.action.id})
            except DBAPIError as error:
                assert error.orig.diag.message_primary=='CONTROLLED_FENCE'
                return None
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(execute,range(2)))
    assert sum(result is not None for result in results)==1
    assert counts(pg,work)['controlled_failure_observations']==int(technical)
    state=_state(pg,work,step)
    assert len(state['runs'])==1 and state['job'][0]==('FAILED_TECHNICAL' if technical else 'COMPLETED')


@pytest.mark.parametrize('sqlstate',['40001','P0001'])
def test_unclassified_raised_error_does_not_manufacture_database_failure(pg,work,monkeypatch,sqlstate):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with write_fault(pg,'employee_actions',"NEW.status='RUNNING'",sqlstate=sqlstate):
        with pytest.raises(ControlledExecutionError):_run(pg,work,monkeypatch,claim)
    assert _state(pg,work,step)==before and not any(counts(pg,work).values())


def test_post_preparation_deadlock_code_cannot_gain_automatic_retry(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    # A fixture trigger checks classification at the exact write boundary. The
    # eligible preparation-deadlock tests above use actual lock-manager cycles.
    with write_fault(pg,'employee_actions',"NEW.status='RUNNING'",sqlstate='40P01'):
        with _session(pg,monkeypatch) as db:
            observed=execute_claimed_employee_step(db,claim=claim)
            assert observed.classification=='EXECUTION_DEADLOCK';db.commit()
    assert dispose(pg,monkeypatch,observed)['decision']=='DEAD_LETTER'


def test_terminal_projection_cannot_be_bypassed_by_mutable_work_item_reopen(pg,work,monkeypatch):
    step,claim,observed=calculation_failure(pg,work,monkeypatch)
    dispose(pg,monkeypatch,observed)
    _write(pg,work,"UPDATE ap_work_items SET status='NEW' WHERE id=:id",id=work.work)
    with _api(pg,work) as db:
        before=_durable_counts(db,work)
        with pytest.raises(ControlledProofIntegrityError):plan_next_action(db,organization_id=work.org,work_item_id=work.work)
        with pytest.raises(ControlledStepConflict):_enqueue(db,work)
        db.flush();assert _durable_counts(db,work)==before


def test_missing_terminal_disposition_is_not_absence_or_new_intent(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    _write(pg,work,'DELETE FROM employee_actions WHERE id=:id',id=step.action.id)
    expire(pg,work,claim)
    with _session(pg,monkeypatch,'a2') as db:recover_next_expired_job(db,organization_id=work.org);db.commit()
    with pg.migration.begin() as c:
        _tenant(c,work.org)
        c.execute(text('CREATE POLICY fixture_c3_missing ON controlled_failure_dispositions TO ap_employee_migration USING(true) WITH CHECK(true)'))
        c.execute(text('ALTER TABLE controlled_failure_dispositions DISABLE TRIGGER failure_history_immutable'))
        c.execute(text('DELETE FROM controlled_failure_dispositions WHERE run_id=:run'),{'run':claim.run_id})
        c.execute(text('ALTER TABLE controlled_failure_dispositions ENABLE TRIGGER failure_history_immutable'))
        c.execute(text('DROP POLICY fixture_c3_missing ON controlled_failure_dispositions'))
    before=complete_snapshot(pg,work)
    with _api(pg,work) as db:
        with pytest.raises(ControlledProofIntegrityError):plan_next_action(db,organization_id=work.org,work_item_id=work.work)
    with _session(pg,monkeypatch) as db:
        with pytest.raises(DBAPIError):reconcile_employee_step(db,claim=claim)
    assert complete_snapshot(pg,work)==before


def test_noncontrolled_generic_job_retains_existing_failure_retry_semantics(pg,work,monkeypatch):
    from app.services.background_jobs import enqueue_job, JobType
    from app.services.background_job_recovery import disposition_failed_job
    with _api(pg,work) as db:
        job=enqueue_job(db,organization_id=work.org,job_type=JobType.AP_WORK_ITEM_STEP,
            payload={'work_item_id':str(work.work)},correlation_id=uuid4(),idempotency_key='employee-generic-'+str(uuid4()))
        db.commit()
    claim=_claim(pg,work,monkeypatch)
    assert claim.job_id==job.id
    with _session(pg,monkeypatch) as db:
        fail_claimed_job(db,claim=claim,failure=TechnicalFailure(TechnicalFailureCode.TRANSIENT_PRE_EXECUTION_FAILURE));db.commit()
    with _session(pg,monkeypatch) as db:
        assert disposition_failed_job(db,organization_id=work.org,job_id=job.id).value=='RETRY';db.commit()
    assert not any(counts(pg,work).values())
    with _api(pg,work) as db:
        assert _durable_counts(db,work)['employee_actions']==0 and _durable_counts(db,work)['ap_tasks']==0


@pytest.mark.parametrize('evidence',["'{}'::jsonb","to_jsonb('00000000-0000-0000-0000-000000000001'::text)"])
def test_corrupt_prerequisite_does_not_bless_bad_initiating_legal_entity_evidence(pg,work,monkeypatch,evidence):
    from tests.test_m3_controlled_employee_s3_postgresql import corrupt_certificate
    step=_validation_step(pg,work,monkeypatch);claim=_claim(pg,work,monkeypatch)
    _write(pg,work,"UPDATE audit_events SET metadata=jsonb_set(metadata::jsonb,'{legal_entity_id}',"+evidence+") WHERE id=:id",id=step.plan.authorization_audit_event_id)
    before=_state(pg,work,step)
    with corrupt_certificate(pg,work,step.plan.prerequisite_execution_run_id,'business_outcome=NULL',bypass_outcome=True):
        with _session(pg,monkeypatch) as db:
            observed=execute_claimed_employee_step(db,claim=claim)
            assert observed.classification=='INTEGRITY' and observed.target_binding=='WITHHELD_INTEGRITY';db.commit()
        assert dispose(pg,monkeypatch,observed)['projection_status']=='WITHHELD_INTEGRITY'
    after=_state(pg,work,step)
    for key in ('action','task','work','work_timestamps'):assert after[key]==before[key]


@pytest.mark.parametrize('business',['duplicate_found','validation_failed'])
def test_late_completion_failure_rolls_back_inserted_business_evidence_before_observation(pg,work,monkeypatch,business):
    if business=='duplicate_found':
        from tests.test_m3_controlled_employee_enqueue_postgresql import _unrelated_invoice
        _,version=_unrelated_invoice(pg,work)
        _write(pg,work,'UPDATE invoice_versions SET invoice_number=(SELECT invoice_number FROM invoice_versions WHERE id=:source) WHERE id=:id',source=work.version,id=version)
        step=_accepted(pg,work)
    else:step=_validation_step(pg,work,monkeypatch)
    claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with write_fault(pg,'background_jobs',"NEW.status='COMPLETED'"):
        with _session(pg,monkeypatch) as db:
            observed=execute_claimed_employee_step(db,claim=claim)
            assert observed.classification=='CONSTRAINT_VIOLATION' and observed.target_binding=='VERIFIED';db.commit()
    after=_state(pg,work,step)
    for key in ('action','task','work','work_timestamps'):assert after[key]==before[key]
    for table in ('ap_exceptions','invoice_validations','controlled_step_executions'):assert after['counts'][table]==before['counts'][table]
    assert after['counts']['audit_events']==before['counts']['audit_events']+1
