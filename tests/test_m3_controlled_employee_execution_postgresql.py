"""Actual restricted principals prove database-mediated controlled execution."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from uuid import UUID,uuid4
import json
import pytest
from sqlalchemy import select,text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.db.session import bind_configured_worker_context
from app.domain.models import EmployeeAction,Invoice,InvoiceVersion
from app.services.background_job_claims import claim_next_job,ClaimedJob
from app.services.controlled_employee_execution import ControlledExecutionError,GateDecision,execute_claimed_employee_step
from app.services.controlled_execution_proof import ControlledProofIntegrityError,current_clean_duplicate_execution
from tests.test_m3_controlled_employee_state_authority_postgresql import pg,work,_write
from tests.test_m3_controlled_employee_enqueue_postgresql import _api,_assign,_enqueue,_unrelated_invoice
from tests.test_m3_controlled_employee_foundation_postgresql import _tenant


@contextmanager
def _session(pg,monkeypatch,label='a'):
    key=f'TEST_WORKER_{label.upper()}_DATABASE_URL'
    with monkeypatch.context() as patch:
        patch.setenv('WORKER_DATABASE_URL',pg.urls[key]);patch.setenv('WORKER_SERVICE_IDENTITY_ID',str(pg.ids.get('service_'+label,uuid4())))
        patch.setenv('WORKER_ORGANIZATION_ID',str(pg.ids.get(label,pg.ids['a'])));get_settings.cache_clear()
        try:
            with Session(pg.engines[key],expire_on_commit=False) as db:yield db
        finally:get_settings.cache_clear()


def _accepted(pg,work):
    _assign(pg,work)
    with _api(pg,work) as db:
        step=_enqueue(db,work);db.commit();return step


def _claim(pg,work,monkeypatch):
    with _session(pg,monkeypatch) as db:
        bind_configured_worker_context(db)
        claim=claim_next_job(db,organization_id=work.org,lease_owner='ignored assertion')
        assert claim is not None;db.commit();return claim


def _run(pg,work,monkeypatch,claim,commit=True):
    with _session(pg,monkeypatch) as db:
        result=execute_claimed_employee_step(db,claim=claim)
        db.commit() if commit else db.rollback()
        return result


def _state(pg,work,step):
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        return {
            'action':c.execute(text('SELECT status,gate_decision,output_data,gate_service_identity_id,gate_checked_at,policy_evaluation,permission_evaluation,error_message,started_at,completed_at,updated_at FROM employee_actions WHERE id=:id'),{'id':step.action.id}).one(),
            'task':c.execute(text('SELECT status,result_data,started_at,completed_at,updated_at FROM ap_tasks WHERE id=:id'),{'id':step.task.id}).one(),
            'work':c.scalar(text('SELECT status FROM ap_work_items WHERE id=:id'),{'id':work.work}),
            'work_timestamps':c.execute(text('SELECT assigned_at,started_at,updated_at,waiting_since FROM ap_work_items WHERE id=:id'),{'id':work.work}).one(),
            'job':c.execute(text('SELECT status,attempt_count,lease_owner,lease_expires_at,updated_at,last_failure,run_after FROM background_jobs WHERE id=:id'),{'id':step.job.id}).one(),
            'runs':c.execute(text('SELECT id,finished_at,outcome,failure,claim_service_identity_id,claim_transaction_id::text,lease_owner,started_at,created_at FROM background_job_runs WHERE job_id=:id ORDER BY attempt_number'),{'id':step.job.id}).all(),
            'counts':{t:c.scalar(text(f'SELECT count(*) FROM {t} WHERE organization_id=:org'),{'org':work.org}) for t in ('audit_events','ap_exceptions','invoice_validations','controlled_step_executions','employee_actions','ap_tasks','work_plan_revisions','background_jobs')},
        }


def _raw_execute(c,claim,action):
    return c.scalar(text('SELECT ap_execution.execute_claimed_step(:job,:run,:attempt,:owner,:action)'),{'job':claim.job_id,'run':claim.run_id,'attempt':claim.attempt_number,'owner':claim.lease_owner,'action':action})


def _validation_step(pg,work,monkeypatch):
    _accepted(pg,work);_run(pg,work,monkeypatch,_claim(pg,work,monkeypatch))
    with _api(pg,work) as db:
        step=_enqueue(db,work);assert step.action.action_type=='VALIDATE_INVOICE';assert step.plan.prerequisite_execution_run_id is not None
        db.commit();return step


@pytest.mark.parametrize('case',['clean','duplicate','missing_null','missing_blank','missing_unicode'])
def test_database_duplicate_authoritative_outcomes(pg,work,monkeypatch,case):
    if case=='duplicate':
        _,version=_unrelated_invoice(pg,work)
        _write(pg,work,'UPDATE invoice_versions SET invoice_number=(SELECT invoice_number FROM invoice_versions WHERE id=:source) WHERE id=:id',source=work.version,id=version)
    if case.startswith('missing'):
        _write(pg,work,'UPDATE invoice_versions SET invoice_number=:number WHERE id=:id',id=work.version,number={'missing_null':None,'missing_blank':'  \t','missing_unicode':'\u00a0\u2003'}[case])
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    result=_run(pg,work,monkeypatch,claim);state=_state(pg,work,step)
    assert state['action'][:2]==('COMPLETED','ALLOWED') and state['task'][0]==state['job'][0]=='COMPLETED'
    assert state['runs'][0][1] is not None and state['runs'][0][2:4]==('COMPLETED',None)
    assert state['runs'][0][4]==pg.ids['service_a'] and state['runs'][0][5] is not None
    assert state['work']==('WORKING' if case=='clean' else 'WAITING_FOR_HUMAN')
    assert (result.exception_id is not None)==(case=='duplicate')
    assert state['counts']['controlled_step_executions']==1
    with _api(pg,work) as db:
        assert (current_clean_duplicate_execution(db,organization_id=work.org,work_item_id=work.work) is not None)==(case=='clean')
        assert db.scalar(text('SELECT waiting_since FROM ap_work_items WHERE id=:id'),{'id':work.work}) is None
        if case=='clean':
            nxt=_enqueue(db,work);assert nxt.action.action_type=='VALIDATE_INVOICE';assert nxt.plan.prerequisite_execution_run_id==claim.run_id
        db.rollback()


@pytest.mark.parametrize('clean',[True,False])
def test_database_validation_authoritative_outcomes_and_system_exception(pg,work,monkeypatch,clean):
    if clean:_write(pg,work,"UPDATE invoice_versions SET invoice_date='2026-10-01' WHERE id=:id",id=work.version)
    step=_validation_step(pg,work,monkeypatch);claim=_claim(pg,work,monkeypatch);result=_run(pg,work,monkeypatch,claim)
    state=_state(pg,work,step)
    assert state['action'][:2]==('COMPLETED','ALLOWED') and state['task'][0]==state['job'][0]=='COMPLETED'
    assert state['action'][2]['is_valid'] is clean and state['work']==('BLOCKED' if clean else 'WAITING_FOR_HUMAN')
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        assert c.scalar(text('SELECT count(*) FROM invoice_validations WHERE invoice_id=:id'),{'id':work.invoice})==1
        if not clean:assert c.execute(text('SELECT exception_type,detected_by FROM ap_exceptions WHERE id=:id'),{'id':result.exception_id}).one()==('SYSTEM','employee_action:VALIDATE_INVOICE')
    from app.services.employee_action_freshness import current_invoice_action_proof
    with _api(pg,work) as db:assert current_invoice_action_proof(db,action=db.get(EmployeeAction,step.action.id))
    _write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
    with _api(pg,work) as db:assert not current_invoice_action_proof(db,action=db.get(EmployeeAction,step.action.id))


@pytest.mark.parametrize('case',['revoked','new_revision','employee_inactive','membership_inactive','legal_entity','blocking_exception','stale_version','stale_row','obsolete_duplicate'])
def test_handled_database_denied_and_stale(pg,work,monkeypatch,case):
    step=_validation_step(pg,work,monkeypatch) if case=='obsolete_duplicate' else _accepted(pg,work)
    claim=_claim(pg,work,monkeypatch)
    if case in ('revoked','new_revision'):
        from app.services.controlled_employee_enqueue import revise_employee_capability
        with _api(pg,work) as db:
            revise_employee_capability(db,tenant=work.tenant,employee_id=work.employee,decision='REVOKED' if case=='revoked' else 'ASSIGNED');db.commit()
    elif case=='employee_inactive':_write(pg,work,"UPDATE employees SET status='DISABLED' WHERE id=:id",id=work.employee)
    elif case=='membership_inactive':_write(pg,work,"UPDATE organization_memberships SET status='INACTIVE' WHERE id=:id",id=work.membership)
    elif case=='legal_entity':
        _write(pg,work,"INSERT INTO legal_entities(id,organization_id,name,status) VALUES(:id,:org,'New','ACTIVE')",id=work.entity)
        _write(pg,work,'UPDATE invoices SET legal_entity_id=:entity WHERE id=:id',id=work.invoice,entity=work.entity)
    elif case=='blocking_exception':_write(pg,work,"INSERT INTO ap_exceptions(id,organization_id,work_item_id,invoice_id,exception_type,severity,status,description,detected_by) VALUES(:id,:org,:w,:i,'SYSTEM','HIGH','OPEN','Block','human')",id=uuid4(),w=work.work,i=work.invoice)
    elif case=='stale_version':_write(pg,work,'UPDATE invoices SET current_version_id=NULL WHERE id=:id',id=work.invoice)
    elif case=='stale_row':_write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
    else:
        _,version=_unrelated_invoice(pg,work);_write(pg,work,'UPDATE invoice_versions SET invoice_number=(SELECT invoice_number FROM invoice_versions WHERE id=:source) WHERE id=:id',id=version,source=work.version)
    before=_state(pg,work,step);result=_run(pg,work,monkeypatch,claim);after=_state(pg,work,step)
    stale=case.startswith('stale') or case=='obsolete_duplicate'
    assert result.gate_decision==(GateDecision.STALE if stale else GateDecision.DENIED)
    assert after['action'][:2]==('BLOCKED','STALE' if stale else 'DENIED')
    assert after['task'][0]==('CANCELLED' if stale else 'WAITING') and after['work']=='BLOCKED' and after['job'][0]=='COMPLETED'
    for t in ('invoice_validations','ap_exceptions'):assert before['counts'][t]==after['counts'][t]


@pytest.mark.parametrize('label',['a2','b','unmapped'])
def test_principal_substitution_raw_sql_denied(pg,work,monkeypatch,label):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with pg.engines[f'TEST_WORKER_{label.upper()}_DATABASE_URL'].connect() as c:
        with pytest.raises(DBAPIError):
            with c.begin_nested():
                c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(work.org)})
                assert c.scalar(text("SELECT current_setting('app.current_organization_id')"))==str(work.org)
                _raw_execute(c,claim,step.action.id)
        c.rollback()
    assert _state(pg,work,step)==before


@pytest.mark.parametrize('case',['extra_task','extra_action','malformed_result','wrong_plan','wrong_version','missing_history','missing_source','inconsistent_task','inconsistent_run','warning_as_clean','bad_capability','bad_completion_time'])
def test_prerequisite_corruption_never_becomes_handled_stale(pg,work,monkeypatch,case):
    step=_validation_step(pg,work,monkeypatch);claim=_claim(pg,work,monkeypatch)
    with pg.migration.begin() as c:
        _tenant(c,work.org)
        prior=c.execute(text("SELECT e.run_id,e.action_id,e.plan_revision_id,a.task_id FROM controlled_step_executions e JOIN employee_actions a ON a.id=e.action_id WHERE e.work_item_id=:id"),{'id':work.work}).one()
        if case=='extra_task':c.execute(text("INSERT INTO ap_tasks(id,organization_id,work_item_id,employee_id,plan_revision_id,task_type,status,priority) SELECT :id,organization_id,work_item_id,employee_id,plan_revision_id,task_type,'CANCELLED',100 FROM ap_tasks WHERE id=:old"),{'id':uuid4(),'old':prior.task_id})
        elif case=='extra_action':c.execute(text("INSERT INTO employee_actions(id,organization_id,employee_id,work_item_id,task_id,plan_revision_id,action_version,action_type,status,input_data,output_data,policy_evaluation,permission_evaluation) SELECT :id,organization_id,employee_id,work_item_id,task_id,plan_revision_id,action_version,action_type,'COMPLETED',input_data,'{}','{}','{}' FROM employee_actions WHERE id=:old"),{'id':uuid4(),'old':prior.action_id})
        elif case=='wrong_plan':c.execute(text('UPDATE employee_actions SET plan_revision_id=:plan WHERE id=:id'),{'id':prior.action_id,'plan':step.plan.id})
        elif case=='wrong_version':c.execute(text('UPDATE employee_actions SET input_data=jsonb_set(input_data::jsonb,\'{source_invoice_version_id}\',to_jsonb(CAST(:wrong AS text))) WHERE id=:id'),{'id':prior.action_id,'wrong':str(uuid4())})
        elif case=='inconsistent_task':c.execute(text("UPDATE ap_tasks SET status='CANCELLED' WHERE id=:id"),{'id':prior.task_id})
        elif case=='inconsistent_run':c.execute(text("UPDATE background_job_runs SET outcome='CANCELLED' WHERE id=:id"),{'id':prior.run_id})
        elif case=='missing_source':c.execute(text("UPDATE employee_actions SET output_data='{}' WHERE id=:id"),{'id':prior.action_id})
        elif case=='bad_capability':c.execute(text('UPDATE employee_actions SET capability_assignment_id=NULL WHERE id=:id'),{'id':prior.action_id})
        elif case=='bad_completion_time':c.execute(text('UPDATE ap_tasks SET completed_at=NULL WHERE id=:id'),{'id':prior.task_id})
        else:
            # Disposable fault injection: temporarily bypass only the history
            # immutability guard under migration authority, then restore it.
            c.execute(text('CREATE POLICY fixture_corruption ON controlled_step_executions TO ap_employee_migration USING(true) WITH CHECK(true)'))
            c.execute(text('ALTER TABLE controlled_step_executions DISABLE TRIGGER execution_history_immutable'))
            if case=='missing_history':
                c.execute(text('UPDATE work_plan_revisions SET prerequisite_execution_run_id=NULL WHERE id=:id'),{'id':step.plan.id})
                c.execute(text('DELETE FROM controlled_step_executions WHERE run_id=:id'),{'id':prior.run_id})
            else:
                value='{}' if case=='malformed_result' else None
                if value:c.execute(text("UPDATE controlled_step_executions SET canonical_result='{}' WHERE run_id=:id"),{'id':prior.run_id})
                else:c.execute(text("UPDATE controlled_step_executions SET canonical_result=jsonb_set(canonical_result,'{outcome}','\"warning\"') WHERE run_id=:id"),{'id':prior.run_id})
            c.execute(text('ALTER TABLE controlled_step_executions ENABLE TRIGGER execution_history_immutable'))
            c.execute(text('DROP POLICY fixture_corruption ON controlled_step_executions'))
    # A freshness change must not mask an already-corrupt prerequisite.
    _write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
    before=_state(pg,work,step)
    from app.domain.controlled_execution import ControlledStepExecution
    from app.services.controlled_execution_proof import execution_proof_state
    with _api(pg,work) as db:
        proof=db.get(ControlledStepExecution,prior.run_id)
        with pytest.raises(ControlledProofIntegrityError):execution_proof_state(db,proof)
    with pytest.raises((ControlledExecutionError,ControlledProofIntegrityError)):_run(pg,work,monkeypatch,claim)
    assert _state(pg,work,step)==before and before['job'][0]=='RUNNING'


def test_existing_plan_contract_rejects_unsupported_planner_before_execution(pg,work,monkeypatch):
    step=_validation_step(pg,work,monkeypatch);_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        with pytest.raises(DBAPIError) as error:
            with c.begin_nested():c.execute(text("UPDATE work_plan_revisions SET planner_key='OTHER' WHERE id=:id"),{'id':step.plan.id})
        assert error.value.orig.sqlstate=='23514'
        c.rollback()
    assert _state(pg,work,step)==before


@pytest.mark.parametrize('case',[
    {},{'total':'0','subtotal':'0','tax':'0'}, {'total':None}, {'subtotal':None,'tax':None},
    {'total':'-1','subtotal':'-2','tax':'1'}, {'total':'0.30','subtotal':'0.10','tax':'0.20'},
    {'total':'0.31','subtotal':'0.10','tax':'0.20'}, {'invoice_date':None},
    {'currency':None},{'currency':'IN'},{'currency':' I '}, {'invoice_number':' \t'},
    {'invoice_number':'\u2003\u00a0'}, {'invoice_number':None},
])
def test_sql_python_validation_observation_parity(pg,work,monkeypatch,case):
    from app.validation.invoice import validate_invoice,check_duplicate_invoice
    settings={'invoice_date':'2026-10-01','total':'118','subtotal':'100','tax':'18',**case}
    _write(pg,work,'UPDATE invoice_versions SET '+','.join(f'{key}=:{key}' for key in settings)+' WHERE id=:id',id=work.version,**settings)
    with _api(pg,work) as db:
        invoice=db.get(Invoice,work.invoice);version=db.get(InvoiceVersion,work.version)
        reference=validate_invoice(db,invoice,version);duplicate=check_duplicate_invoice(db,invoice=invoice,current_version=version)
        expected={'is_valid':reference.is_valid,'passed_checks':[v.as_dict() for v in reference.passed_checks],'failed_checks':[v.as_dict() for v in reference.failed_checks],'warnings':[v.as_dict() for v in reference.warnings]}
    # Internal calculation functions are deliberately inaccessible to worker.
    # Actual executor result is exercised under Worker A; no Python observations
    # cross the authority boundary. Warning cases stop before validation.
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);_run(pg,work,monkeypatch,claim)
    state=_state(pg,work,step);assert state['action'][2]['check']==duplicate.as_dict()
    if duplicate.outcome=='passed':
        with _api(pg,work) as db:step=_enqueue(db,work);db.commit()
        _run(pg,work,monkeypatch,_claim(pg,work,monkeypatch))
        result=_state(pg,work,step)['action'][2]
        assert {key:result[key] for key in expected}==expected


@pytest.mark.parametrize('number',[None,'',' \t','\u00a0\u2003'])
def test_read_only_validation_calculation_missing_number_parity(pg,work,number):
    from app.validation.invoice import validate_invoice
    _write(pg,work,'UPDATE invoice_versions SET invoice_number=:number WHERE id=:id',number=number,id=work.version)
    with _api(pg,work) as db:
        reference=validate_invoice(db,db.get(Invoice,work.invoice),db.get(InvoiceVersion,work.version))
        expected={'is_valid':reference.is_valid,'passed_checks':[v.as_dict() for v in reference.passed_checks],
                  'failed_checks':[v.as_dict() for v in reference.failed_checks],'warnings':[v.as_dict() for v in reference.warnings]}
    # Exercise the pure calculation separately: the production executor correctly
    # refuses validation without clean duplicate proof. Temporarily expose this
    # read-only helper in the disposable fixture, then restore its exact ACL.
    with pg.migration.begin() as c:
        original=c.scalar(text("SELECT proacl::text FROM pg_proc WHERE oid='ap_execution.validation_result(uuid,uuid)'::regprocedure"))
        c.execute(text('SET LOCAL ROLE ap_employee_execution_owner'))
        c.execute(text('GRANT EXECUTE ON FUNCTION ap_execution.validation_result(uuid,uuid) TO ap_employee_worker'))
    try:
        with pg.engines['TEST_WORKER_A_DATABASE_URL'].begin() as c:
            assert c.scalar(text('SELECT ap_execution.validation_result(:invoice,:version)'),{'invoice':work.invoice,'version':work.version})==expected
            assert c.scalar(text('SELECT count(*) FROM public.controlled_step_executions'))==0
    finally:
        with pg.migration.begin() as c:
            c.execute(text('SET LOCAL ROLE ap_employee_execution_owner'))
            c.execute(text('REVOKE EXECUTE ON FUNCTION ap_execution.validation_result(uuid,uuid) FROM ap_employee_worker'))
            assert c.scalar(text("SELECT proacl::text FROM pg_proc WHERE oid='ap_execution.validation_result(uuid,uuid)'::regprocedure"))==original


def test_validation_vendor_absence_parity_under_real_rls(pg,work,monkeypatch):
    from app.validation.invoice import validate_invoice
    # A missing visible vendor is represented without violating the genuine FK.
    # Both reference and SQL calculation see the same restricted fixture input.
    with pg.migration.begin() as c:
        c.execute(text(f"CREATE POLICY fixture_hidden_vendor ON public.vendors AS RESTRICTIVE FOR SELECT TO ap_employee_user,ap_employee_execution_owner USING (id<>'{work.vendor}'::uuid)"))
    try:
        with _api(pg,work) as db:
            reference=validate_invoice(db,db.get(Invoice,work.invoice),db.get(InvoiceVersion,work.version))
            expected={'is_valid':reference.is_valid,'passed_checks':[v.as_dict() for v in reference.passed_checks],
                      'failed_checks':[v.as_dict() for v in reference.failed_checks],'warnings':[v.as_dict() for v in reference.warnings]}
        step=_validation_step(pg,work,monkeypatch);_run(pg,work,monkeypatch,_claim(pg,work,monkeypatch))
        result=_state(pg,work,step)['action'][2]
        assert {key:result[key] for key in expected}==expected
        assert result['failed_checks'][0]['code']=='vendor_organization'
    finally:
        with pg.migration.begin() as c:c.execute(text('DROP POLICY fixture_hidden_vendor ON public.vendors'))


@pytest.mark.parametrize('case',['zero','multiple','completed_action','blocked_action'])
def test_complete_open_run_cardinality_and_terminal_action_refusal(pg,work,monkeypatch,case):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    if case=='zero':_write(pg,work,'DELETE FROM background_job_runs WHERE id=:id',id=claim.run_id)
    elif case=='multiple':
        _write(pg,work,"INSERT INTO background_job_runs(id,organization_id,job_id,attempt_number,lease_owner,started_at) VALUES(:id,:org,:job,2,'legacy-extra',clock_timestamp())",id=uuid4(),job=claim.job_id)
    else:
        _write(pg,work,'UPDATE employee_actions SET status=:status WHERE id=:id',status='COMPLETED' if case=='completed_action' else 'BLOCKED',id=step.action.id)
    before=_state(pg,work,step)
    with pytest.raises(ControlledExecutionError):_run(pg,work,monkeypatch,claim)
    assert _state(pg,work,step)==before


def test_committed_claim_alone_blocks_downgrade_without_history_loss(pg,work,monkeypatch):
    from alembic import command
    step=_accepted(pg,work);_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    assert before['counts']['controlled_step_executions']==0
    with pytest.raises(RuntimeError,match='protected provenance'):command.downgrade(pg.config,'0024_controlled_employee_execution_authority')
    assert _state(pg,work,step)==before


def test_large_invoice_row_version_is_preserved_in_trusted_history(pg,work,monkeypatch):
    row_version=2**40
    _write(pg,work,'UPDATE invoices SET row_version=:version WHERE id=:id',version=row_version,id=work.invoice)
    _assign(pg,work)
    with _api(pg,work) as db:
        step=_enqueue(db,work,row_version=row_version);db.commit()
    _run(pg,work,monkeypatch,_claim(pg,work,monkeypatch))
    with _api(pg,work) as db:
        assert db.scalar(text('SELECT expected_row_version FROM controlled_step_executions WHERE action_id=:id'),{'id':step.action.id})==row_version


@pytest.mark.parametrize('code',['EXECUTION_ERROR','TIMEOUT','TRANSIENT_PRE_EXECUTION_FAILURE'])
def test_generic_worker_failure_preserved_only_through_bounded_functions(pg,work,monkeypatch,code):
    from app.services.background_job_finalization import fail_claimed_job,complete_claimed_job,StaleJobClaimError,TechnicalFailure,TechnicalFailureCode
    from app.services.background_job_recovery import disposition_failed_job
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with _session(pg,monkeypatch) as db:
        with pytest.raises(StaleJobClaimError):complete_claimed_job(db,claim=claim)
        db.rollback()
        fail_claimed_job(db,claim=claim,failure=TechnicalFailure(TechnicalFailureCode(code)));db.commit()
    with _session(pg,monkeypatch) as db:
        status=disposition_failed_job(db,organization_id=work.org,job_id=step.job.id);db.commit()
    assert status.value==('RETRY' if code=='TRANSIENT_PRE_EXECUTION_FAILURE' else 'DEAD_LETTER')
    after=_state(pg,work,step)
    for field in ('action','task','work','counts'):assert after[field]==before[field]
    assert after['runs'][0][2:4]==('FAILED_TECHNICAL',{'kind':'TECHNICAL','code':code})
    if status.value=='RETRY':
        _write(pg,work,"UPDATE background_jobs SET run_after=clock_timestamp()-interval '1 second' WHERE id=:id",id=step.job.id)
        with _session(pg,monkeypatch,'a2') as db:
            next_claim=claim_next_job(db,organization_id=work.org,lease_owner='ignored');db.commit()
        assert next_claim.attempt_number==2 and next_claim.run_id!=claim.run_id
        with pg.migration.connect() as c:
            _tenant(c,work.org)
            assert c.scalar(text('SELECT claim_service_identity_id FROM background_job_runs WHERE id=:id'),{'id':next_claim.run_id})==pg.ids['service_a2']


def test_generic_worker_expired_recovery_is_bounded_without_business_projection(pg,work,monkeypatch):
    from app.services.background_job_recovery import recover_next_expired_job
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    with _session(pg,monkeypatch) as db:
        assert recover_next_expired_job(db,organization_id=work.org) is None;db.commit()
    _write(pg,work,"UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id",id=claim.job_id)
    before=_state(pg,work,step)
    with _session(pg,monkeypatch,'a2') as db:
        recovered=recover_next_expired_job(db,organization_id=work.org);db.commit()
    after=_state(pg,work,step)
    assert recovered.job_id==claim.job_id and recovered.status.value=='DEAD_LETTER'
    for field in ('action','task','work','counts'):assert after[field]==before[field]
    assert after['runs'][0][2:4]==('LEASE_EXPIRED',{'kind':'TECHNICAL','code':'TIMEOUT'})


def test_concurrent_claims_skip_locked_and_bind_independent_principals(pg,work,monkeypatch):
    _accepted(pg,work)
    def claim(label):
        with pg.engines[f'TEST_WORKER_{label.upper()}_DATABASE_URL'].begin() as c:
            return c.scalar(text('SELECT ap_execution.claim_next_step(330)'))
    with ThreadPoolExecutor(max_workers=2) as pool:claims=list(pool.map(claim,['a','a2']))
    nonempty=[v for v in claims if v]
    assert len(nonempty)==1 and nonempty[0]['attempt_number']==1
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        assert c.scalar(text('SELECT count(*) FROM background_job_runs WHERE organization_id=:org'),{'org':work.org})==1
        assert c.scalar(text('SELECT claim_service_identity_id FROM background_job_runs WHERE id=:id'),{'id':UUID(nonempty[0]['run_id'])}) in (pg.ids['service_a'],pg.ids['service_a2'])


def test_database_claim_skips_an_actually_held_job_lock(pg,work):
    step=_accepted(pg,work)
    with pg.engines['TEST_WORKER_A_DATABASE_URL'].connect() as c:
        raw=c.scalar(text('SELECT ap_execution.claim_next_step(330)'))
        assert raw is not None
        def second_claim():
            with pg.engines['TEST_WORKER_A2_DATABASE_URL'].begin() as other:
                return other.scalar(text('SELECT ap_execution.claim_next_step(330)'))
        pool=ThreadPoolExecutor(max_workers=1)
        try:
            assert pool.submit(second_claim).result(timeout=3) is None
            c.commit()
        finally:
            c.rollback();pool.shutdown(wait=True)
    state=_state(pg,work,step)
    assert state['job'][:2]==('RUNNING',1) and len(state['runs'])==1
    assert state['runs'][0][4]==pg.ids['service_a']


def test_nested_claim_records_top_level_xid_and_cannot_execute_in_parent(pg,work):
    step=_accepted(pg,work);before=_state(pg,work,step)
    with pg.engines['TEST_WORKER_A_DATABASE_URL'].connect() as c:
        with c.begin_nested():raw=c.scalar(text('SELECT ap_execution.claim_next_step(330)'))
        claim=ClaimedJob(UUID(raw['organization_id']),UUID(raw['job_id']),UUID(raw['run_id']),raw['attempt_number'],raw['lease_owner'],datetime.fromisoformat(raw['lease_expires_at']))
        assert c.scalar(text('SELECT claim_transaction_id=pg_current_xact_id() FROM public.background_job_runs WHERE id=:id'),{'id':claim.run_id})
        with pytest.raises(DBAPIError) as error:
            with c.begin_nested():_raw_execute(c,claim,step.action.id)
        assert error.value.orig.diag.message_primary=='CONTROLLED_FENCE'
        c.rollback()
    assert _state(pg,work,step)==before


def test_temp_shadowing_forged_guc_and_trusted_audit(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    with pg.engines['TEST_WORKER_A_DATABASE_URL'].begin() as c:
        c.execute(text('CREATE TEMP TABLE invoices(id uuid,current_version_id uuid,row_version integer)'))
        c.execute(text("SET LOCAL search_path=pg_temp,public"))
        c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(pg.ids['b'])})
        assert c.scalar(text("SELECT current_setting('app.current_organization_id')"))==str(pg.ids['b'])
        result=_raw_execute(c,claim,step.action.id)
        assert result['gate_decision']=='ALLOWED' and UUID(result['job_id'])==claim.job_id
        c.execute(text('DROP TABLE pg_temp.invoices'))
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        rows=c.execute(text("SELECT actor_user_id,actor_service_identity_id,actor_employee_id,metadata->>'actor_type' FROM audit_events WHERE actor_service_identity_id IS NOT NULL")).all()
        assert len(rows)==5 and set(rows)=={(None,pg.ids['service_a'],work.employee,'AI_EMPLOYEE')}


def test_employee_lock_serializes_competing_capability_change(pg,work,monkeypatch):
    from threading import Event
    from app.services.controlled_employee_enqueue import revise_employee_capability
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    started=Event()
    with _session(pg,monkeypatch) as db:
        execute_claimed_employee_step(db,claim=claim)  # holds Employee anchor
        def revoke():
            with _api(pg,work) as human:
                started.set();revise_employee_capability(human,tenant=work.tenant,employee_id=work.employee,decision='REVOKED');human.commit()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(revoke);assert started.wait(5)
            assert not future.done();db.commit();future.result(timeout=10)
    assert _state(pg,work,step)['job'][0]=='COMPLETED'


def test_a2_can_execute_its_own_next_stage_but_not_a_claim(pg,work,monkeypatch):
    step=_validation_step(pg,work,monkeypatch)
    with _session(pg,monkeypatch,'a2') as db:
        bind_configured_worker_context(db)
        claim=claim_next_job(db,organization_id=work.org,lease_owner='ignored')
        db.commit()
    with _session(pg,monkeypatch,'a2') as db:
        execute_claimed_employee_step(db,claim=claim);db.commit()
    assert _state(pg,work,step)['action'][3]==pg.ids['service_a2']


def test_client_connection_loss_before_commit_discards_whole_attempt(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with _session(pg,monkeypatch) as db:
        execute_claimed_employee_step(db,claim=claim)
        db.connection().connection.driver_connection.close()
        with pytest.raises(DBAPIError):db.commit()
    assert _state(pg,work,step)==before


def test_unbound_session_is_bounded_failure(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with Session() as db:
        with pytest.raises(ControlledExecutionError):execute_claimed_employee_step(db,claim=claim)
    assert _state(pg,work,step)==before


def test_nan_validation_is_reference_computation_error_and_rolls_back(pg,work,monkeypatch):
    from decimal import InvalidOperation
    from app.validation.invoice import validate_invoice
    _write(pg,work,"UPDATE invoice_versions SET total='NaN' WHERE id=:id",id=work.version)
    with _api(pg,work) as db:
        with pytest.raises(InvalidOperation):validate_invoice(db,db.get(Invoice,work.invoice),db.get(InvoiceVersion,work.version))
    step=_validation_step(pg,work,monkeypatch);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    with pytest.raises(ControlledExecutionError):_run(pg,work,monkeypatch,claim)
    assert _state(pg,work,step)==before


@pytest.mark.parametrize('lease',[None,0,329,3601])
def test_database_claim_lease_duration_bounded(pg,work,lease):
    step=_accepted(pg,work);before=_state(pg,work,step)
    with pg.engines['TEST_WORKER_A_DATABASE_URL'].connect() as c:
        with pytest.raises(DBAPIError):c.scalar(text('SELECT ap_execution.claim_next_step(:lease)'),{'lease':lease})
        c.rollback()
    assert _state(pg,work,step)==before


@pytest.mark.parametrize('status,purpose',[('INACTIVE','AP_WORK_ITEM_STEP'),('ACTIVE','OTHER')])
def test_inactive_wrong_purpose_mapping_cannot_claim_or_execute(pg,work,monkeypatch,status,purpose):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    # Accepted ServiceIdentity purpose is immutable: an alternative purpose is
    # a separate, explicitly unmapped fixture principal, not a mutation of it.
    if purpose=='OTHER':
        _write(pg,work,"INSERT INTO service_identities(id,organization_id,database_role_name,purpose,status) VALUES(:id,:org,'ap_employee_worker_test_unmapped',:purpose,:status)",id=uuid4(),purpose=purpose,status=status)
        label='unmapped'
    else:_write(pg,work,'UPDATE service_identities SET status=:status WHERE id=:id',id=pg.ids['service_a'],status=status);label='a'
    before=_state(pg,work,step)
    try:
        with pg.engines[f'TEST_WORKER_{label.upper()}_DATABASE_URL'].connect() as c:
            with pytest.raises(DBAPIError):c.execute(text('SELECT ap_execution.claim_next_step(330)'))
            c.rollback()
            with pytest.raises(DBAPIError):_raw_execute(c,claim,step.action.id)
            c.rollback()
        assert _state(pg,work,step)==before
    finally:
        if label=='a':_write(pg,work,"UPDATE service_identities SET status='ACTIVE' WHERE id=:id",id=pg.ids['service_a'])
        else:_write(pg,work,"DELETE FROM service_identities WHERE database_role_name='ap_employee_worker_test_unmapped'")


@pytest.mark.parametrize('attack',[
    "UPDATE employee_actions SET gate_decision='ALLOWED',gate_checked_at=clock_timestamp() WHERE id=:action",
    "UPDATE employee_actions SET status='RUNNING' WHERE id=:action",
    "UPDATE employee_actions SET output_data='{}' WHERE id=:action",
    "UPDATE employee_actions SET gate_service_identity_id=:service,policy_evaluation='{}',permission_evaluation='{}' WHERE id=:action",
    "UPDATE ap_tasks SET result_data='{}',status='COMPLETED' WHERE id=:task",
    "UPDATE ap_work_items SET status='WAITING_FOR_HUMAN' WHERE id=:work",
    "INSERT INTO invoice_validations(id,organization_id,invoice_id,source_invoice_version_id,passed_checks,failed_checks,warnings) VALUES(:new,:org,:invoice,:version,'[]','[]','[]')",
    "INSERT INTO ap_exceptions(id,organization_id,work_item_id,invoice_id,exception_type,severity,status,description,detected_by) VALUES(:new,:org,:work,:invoice,'DUPLICATE','HIGH','OPEN','Forge','employee_action:CHECK_DUPLICATE')",
    "INSERT INTO audit_events(id,organization_id,actor_user_id,event_type,entity_type,entity_id,metadata) VALUES(:new,:org,:user,'employee.action_completed','employee_action',:action,'{\"actor_type\":\"HUMAN\"}')",
    "UPDATE background_jobs SET status='RUNNING',attempt_count=1,lease_owner='forged',lease_expires_at=clock_timestamp()+interval '1 hour' WHERE id=:job",
    "UPDATE background_jobs SET attempt_count=0 WHERE id=:job",
    "UPDATE background_jobs SET lease_expires_at=clock_timestamp()+interval '1 hour' WHERE id=:job",
    "UPDATE background_jobs SET status='COMPLETED',lease_owner=NULL,lease_expires_at=NULL WHERE id=:job",
    "INSERT INTO background_job_runs(id,organization_id,job_id,attempt_number,lease_owner,started_at) VALUES(:new,:org,:job,2,'forge',clock_timestamp())",
    "UPDATE background_job_runs SET finished_at=clock_timestamp(),outcome='COMPLETED' WHERE id=:run",
    "INSERT INTO controlled_step_executions(run_id) VALUES(:run)",
    "UPDATE controlled_step_executions SET gate_decision='ALLOWED' WHERE run_id=:run",
    "DELETE FROM controlled_step_executions WHERE run_id=:run",
    "UPDATE work_plan_revisions SET intended_action_type='VALIDATE_INVOICE' WHERE id=:plan",
    "UPDATE employee_capability_assignments SET decision='ASSIGNED' WHERE employee_id=:employee",
    "DELETE FROM background_jobs WHERE id=:job", "TRUNCATE background_jobs",
    "SET ROLE ap_employee_execution_owner",
    "SELECT ap_execution.identity()", "SELECT ap_execution.duplicate_result(:invoice,:version)",
])
@pytest.mark.parametrize('label',['a','a2','b','unmapped'])
def test_raw_sql_authoritative_writes_and_internal_functions_closed(pg,work,monkeypatch,attack,label):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    args={'action':step.action.id,'task':step.task.id,'plan':step.plan.id,'job':step.job.id,'run':claim.run_id,
          'work':work.work,'employee':work.employee,'invoice':work.invoice,'version':work.version,'user':work.user,'service':pg.ids['service_a2'],'org':work.org,'new':uuid4()}
    with pg.engines[f'TEST_WORKER_{label.upper()}_DATABASE_URL'].connect() as c:
        forged=pg.ids['a'] if label=='b' else pg.ids['b']
        with pytest.raises(DBAPIError) as denied:
            with c.begin_nested():
                c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"),{'org':str(forged)})
                assert c.scalar(text("SELECT current_setting('app.current_organization_id')"))==str(forged)
                c.execute(text(attack),args)
        assert denied.value.orig.sqlstate=='42501'
        c.rollback()
    assert _state(pg,work,step)==before


@pytest.mark.parametrize('case',['job','run','action','attempt','owner','expired','closed','same_transaction','isolation_rr','isolation_serializable'])
def test_execution_assertions_and_fences(pg,work,monkeypatch,case):
    step=_accepted(pg,work)
    if case=='same_transaction':
        with _session(pg,monkeypatch) as db:
            bind_configured_worker_context(db);claim=claim_next_job(db,organization_id=work.org,lease_owner='ignored')
            with pytest.raises(ControlledExecutionError):
                with db.begin_nested():execute_claimed_employee_step(db,claim=claim)
        assert _state(pg,work,step)['job'][0]=='PENDING'
        return
    claim=_claim(pg,work,monkeypatch)
    if case=='expired':_write(pg,work,"UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id",id=claim.job_id)
    if case=='closed':_write(pg,work,"UPDATE background_job_runs SET finished_at=clock_timestamp(),outcome='CANCELLED' WHERE id=:id",id=claim.run_id)
    before=_state(pg,work,step)
    if case.startswith('isolation'):
        isolation='REPEATABLE READ' if case.endswith('rr') else 'SERIALIZABLE'
        with pg.engines['TEST_WORKER_A_DATABASE_URL'].connect().execution_options(isolation_level=isolation) as c:
            with pytest.raises(DBAPIError):_raw_execute(c,claim,step.action.id)
            c.rollback()
    else:
        change={'job':{'job_id':uuid4()},'run':{'run_id':uuid4()},'attempt':{'attempt_number':2},'owner':{'lease_owner':'forged'}}.get(case,{})
        with _session(pg,monkeypatch) as db:
            with pytest.raises(ControlledExecutionError):execute_claimed_employee_step(db,claim=replace(claim,**change),action_id=uuid4() if case=='action' else step.action.id)
    assert _state(pg,work,step)==before


@pytest.mark.parametrize('case',['extra_task','extra_action','unknown','unversioned','malformed_input','authorization','wrong_task_type','wrong_capability'])
def test_corrupt_current_intent_is_technical_not_handled(pg,work,monkeypatch,case):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    if case=='extra_task':_write(pg,work,"INSERT INTO ap_tasks(id,organization_id,work_item_id,employee_id,plan_revision_id,task_type,status,priority) SELECT :new,organization_id,work_item_id,employee_id,plan_revision_id,task_type,'CANCELLED',100 FROM ap_tasks WHERE id=:id",new=uuid4(),id=step.task.id)
    elif case=='extra_action':_write(pg,work,"INSERT INTO employee_actions(id,organization_id,employee_id,work_item_id,task_id,plan_revision_id,action_version,action_type,status,input_data,output_data,policy_evaluation,permission_evaluation) SELECT :new,organization_id,employee_id,work_item_id,task_id,plan_revision_id,action_version,action_type,'COMPLETED',input_data,'{}','{}','{}' FROM employee_actions WHERE id=:id",new=uuid4(),id=step.action.id)
    elif case=='unknown':_write(pg,work,"UPDATE employee_actions SET action_type='OTHER' WHERE id=:id",id=step.action.id)
    elif case=='unversioned':_write(pg,work,'UPDATE employee_actions SET action_version=NULL,plan_revision_id=NULL WHERE id=:id',id=step.action.id)
    elif case=='malformed_input':_write(pg,work,"UPDATE employee_actions SET input_data='{}' WHERE id=:id",id=step.action.id)
    elif case=='authorization':_write(pg,work,"UPDATE audit_events SET metadata='{}' WHERE id=:id",id=step.plan.authorization_audit_event_id)
    elif case=='wrong_task_type':_write(pg,work,"UPDATE ap_tasks SET task_type='OTHER' WHERE id=:id",id=step.task.id)
    else:_write(pg,work,'UPDATE employee_actions SET capability_assignment_id=NULL WHERE id=:id',id=step.action.id)
    before=_state(pg,work,step)
    with pytest.raises(ControlledExecutionError):_run(pg,work,monkeypatch,claim)
    assert _state(pg,work,step)==before


@pytest.mark.parametrize('stage',['calculation','validation','exception','exception_validate','audit','audit_validate','history','history_validate','run','job','lease_after_computation','result_handling','rollback','savepoint'])
def test_attempt_atomicity_at_independent_write_boundaries(pg,work,monkeypatch,stage):
    if stage=='exception':
        _,version=_unrelated_invoice(pg,work);_write(pg,work,'UPDATE invoice_versions SET invoice_number=(SELECT invoice_number FROM invoice_versions WHERE id=:source) WHERE id=:id',id=version,source=work.version)
    step=_validation_step(pg,work,monkeypatch) if stage=='validation' or stage.endswith('_validate') else _accepted(pg,work)
    claim=_claim(pg,work,monkeypatch);before=_state(pg,work,step)
    table={'calculation':'employee_actions','validation':'invoice_validations','exception':'ap_exceptions','exception_validate':'ap_exceptions','audit':'audit_events','audit_validate':'audit_events','history':'controlled_step_executions','history_validate':'controlled_step_executions','run':'background_job_runs','job':'background_jobs','lease_after_computation':'employee_actions'}.get(stage)
    if table:
        condition="WHEN (NEW.status='COMPLETED')" if stage in ('calculation','job','lease_after_computation') else ''
        if stage in ('audit','audit_validate'):condition="WHEN (NEW.event_type='employee.action_completed')"
        body="PERFORM pg_sleep(0.2); RETURN NEW;" if stage=='lease_after_computation' else "RAISE EXCEPTION 'TEST_ATTEMPT_FAILURE';"
        with pg.migration.begin() as c:
            c.execute(text(f'CREATE FUNCTION public.fixture_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN {body} END $$'))
            c.execute(text(f'CREATE TRIGGER fixture_failure BEFORE INSERT OR UPDATE ON public.{table} FOR EACH ROW {condition} EXECUTE FUNCTION public.fixture_failure()'))
        if stage=='lease_after_computation':_write(pg,work,"UPDATE background_jobs SET lease_expires_at=clock_timestamp()+interval '0.15 second' WHERE id=:id",id=claim.job_id);before=_state(pg,work,step)
    try:
        if stage=='rollback':_run(pg,work,monkeypatch,claim,commit=False)
        elif stage=='savepoint':
            with _session(pg,monkeypatch) as db:
                nested=db.begin_nested();execute_claimed_employee_step(db,claim=claim);nested.rollback();db.commit()
        elif stage=='result_handling':
            with _session(pg,monkeypatch) as db:
                execute_claimed_employee_step(db,claim=claim)
                with pytest.raises(RuntimeError):raise RuntimeError('caller parsing failed before commit')
                db.rollback()
        else:
            with pytest.raises(ControlledExecutionError):_run(pg,work,monkeypatch,claim)
    finally:
        if table:
            with pg.migration.begin() as c:
                c.execute(text(f'DROP TRIGGER fixture_failure ON public.{table}'));c.execute(text('DROP FUNCTION public.fixture_failure()'))
    assert _state(pg,work,step)==before


def test_replay_and_downgrade_history_refusal(pg,work,monkeypatch):
    from alembic import command
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch);_run(pg,work,monkeypatch,claim);before=_state(pg,work,step)
    with pytest.raises(ControlledExecutionError):_run(pg,work,monkeypatch,claim)
    with pytest.raises(RuntimeError,match='protected provenance'):command.downgrade(pg.config,'0024_controlled_employee_execution_authority')
    assert _state(pg,work,step)==before


def test_python_permits_and_old_handlers_cannot_bypass(pg,work,monkeypatch):
    from app.services.employee_actions import _check_duplicate_handler,_validate_invoice_handler,execute_registered_action,ControlledExecutionRequired
    from app.services.employee import run_employee_step
    step=_accepted(pg,work)
    with _session(pg,monkeypatch) as db:
        db.info.update(controlled_execution_gate_permit=object(),controlled_execution_locked_context=object(),controlled_execution_action_id=step.action.id)
        for handler in (_check_duplicate_handler,_validate_invoice_handler):
            with pytest.raises(ControlledExecutionRequired):handler(db,step.action,object())
        with pytest.raises(ControlledExecutionRequired):execute_registered_action(db,organization_id=work.org,actor_user_id=work.user,action_id=step.action.id)
        with pytest.raises(ControlledExecutionRequired):run_employee_step(db,organization_id=work.org,actor_user_id=work.user,work_item_id=work.work)
    before=_state(pg,work,step)
    with _session(pg,monkeypatch) as db:
        fake=ClaimedJob(work.org,step.job.id,uuid4(),1,'forged',datetime.now().astimezone())
        db.info.update(controlled_execution_gate_permit=True,controlled_execution_locked_context=True,controlled_execution_action_id=step.action.id)
        with pytest.raises(ControlledExecutionError):execute_claimed_employee_step(db,claim=fake)
    assert _state(pg,work,step)==before
