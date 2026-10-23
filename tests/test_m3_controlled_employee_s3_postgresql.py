"""X1/X2: required trusted history precedes outcome selection and freshness."""
from contextlib import contextmanager
from itertools import product
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.domain.controlled_execution import ControlledStepExecution
from app.domain.models import EmployeeAction
from app.services.controlled_execution_proof import (
    ControlledProofIntegrityError, ExecutionProofState,
    current_clean_duplicate_execution, execution_proof_state,
)
from app.services.employee_action_freshness import current_invoice_action_proof
from app.services.employee_planner import plan_next_action
from tests.test_m3_controlled_employee_state_authority_postgresql import pg, work, _write, HEAD, PREVIOUS
from tests.test_m3_controlled_employee_execution_postgresql import (
    _accepted, _claim, _run, _state, _validation_step,
)
from tests.test_m3_controlled_employee_enqueue_postgresql import _api, _enqueue, _durable_counts
from tests.test_m3_controlled_employee_foundation_postgresql import _tenant


@contextmanager
def corrupt_certificate(pg, work, run, change, *, bypass_outcome=False):
    """Scoped migration-only fault injection; normal writers cannot do this.

    Reinstall the exact tightened check NOT VALID around a deliberately corrupt
    pre-existing row, then restore the row and VALIDATE before fixture cleanup.
    Runtime ACL/RLS and the immutable trigger are restored before any attack.
    """
    with pg.migration.begin() as c:
        _tenant(c,work.org)
        definition=c.scalar(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='controlled_step_executions'::regclass AND conname='ck_execution_outcome'"))
        original=c.execute(text('SELECT gate_decision,business_outcome,canonical_result::text AS canonical_result FROM controlled_step_executions WHERE run_id=:run'),{'run':run}).one()
        c.execute(text('CREATE POLICY fixture_s3_history ON controlled_step_executions TO ap_employee_migration USING(true) WITH CHECK(true)'))
        c.execute(text('ALTER TABLE controlled_step_executions DISABLE TRIGGER execution_history_immutable'))
        if bypass_outcome:c.execute(text('ALTER TABLE controlled_step_executions DROP CONSTRAINT ck_execution_outcome'))
        c.execute(text('UPDATE controlled_step_executions SET '+change+' WHERE run_id=:run'),{'run':run})
        if bypass_outcome:c.execute(text('ALTER TABLE controlled_step_executions ADD CONSTRAINT ck_execution_outcome '+definition+' NOT VALID'))
        c.execute(text('ALTER TABLE controlled_step_executions ENABLE TRIGGER execution_history_immutable'))
        c.execute(text('DROP POLICY fixture_s3_history ON controlled_step_executions'))
    try:
        yield
    finally:
        with pg.migration.begin() as c:
            _tenant(c,work.org)
            c.execute(text('CREATE POLICY fixture_s3_history ON controlled_step_executions TO ap_employee_migration USING(true) WITH CHECK(true)'))
            c.execute(text('ALTER TABLE controlled_step_executions DISABLE TRIGGER execution_history_immutable'))
            c.execute(text('UPDATE controlled_step_executions SET gate_decision=:gate,business_outcome=:outcome,canonical_result=CAST(:canonical AS jsonb) WHERE run_id=:run'),
                      {'gate':original.gate_decision,'outcome':original.business_outcome,'canonical':original.canonical_result,'run':run})
            c.execute(text('ALTER TABLE controlled_step_executions VALIDATE CONSTRAINT ck_execution_outcome'))
            c.execute(text('ALTER TABLE controlled_step_executions ENABLE TRIGGER execution_history_immutable'))
            c.execute(text('DROP POLICY fixture_s3_history ON controlled_step_executions'))


def completed_duplicate(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    _run(pg,work,monkeypatch,claim)
    return step,claim


@pytest.mark.parametrize('staleness',['current','row','version'])
def test_x1_null_outcome_is_integrity_not_current_or_stale(pg,work,monkeypatch,staleness):
    step=_validation_step(pg,work,monkeypatch);claim=_claim(pg,work,monkeypatch)
    prior=step.plan.prerequisite_execution_run_id
    with corrupt_certificate(pg,work,prior,'business_outcome=NULL',bypass_outcome=True):
        if staleness=='row':_write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
        if staleness=='version':_write(pg,work,'UPDATE invoices SET current_version_id=NULL WHERE id=:id',id=work.invoice)
        before=_state(pg,work,step)
        with _api(pg,work) as db:
            proof=db.get(ControlledStepExecution,prior)
            with pytest.raises(ControlledProofIntegrityError):execution_proof_state(db,proof)
            with pytest.raises(ControlledProofIntegrityError):current_clean_duplicate_execution(db,organization_id=work.org,work_item_id=work.work)
        with pytest.raises(ControlledProofIntegrityError):_run(pg,work,monkeypatch,claim)
        assert _state(pg,work,step)==before
        assert before['job'][0]=='RUNNING' and before['runs'][0][1] is None


def test_x1_real_outcome_constraint_rejects_null_and_exact_gate_outcome_pairs(pg,work,monkeypatch):
    step,claim=completed_duplicate(pg,work,monkeypatch)
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        before=_state(pg,work,step)
        with pytest.raises(DBAPIError) as error:
            with c.begin_nested():
                c.execute(text('CREATE POLICY fixture_s3_history ON controlled_step_executions TO ap_employee_migration USING(true) WITH CHECK(true)'))
                c.execute(text('ALTER TABLE controlled_step_executions DISABLE TRIGGER execution_history_immutable'))
                c.execute(text('UPDATE controlled_step_executions SET business_outcome=NULL WHERE run_id=:run'),{'run':claim.run_id})
        assert error.value.orig.sqlstate=='23514'
        assert error.value.orig.diag.constraint_name=='ck_execution_outcome'
        assert _state(pg,work,step)==before
        # LIKE copies the real CHECKs, not a test reconstruction. No RLS,
        # triggers or FK artifacts interfere with this constraint truth table.
        c.execute(text('CREATE TEMP TABLE fixture_s3_outcomes (LIKE public.controlled_step_executions INCLUDING CONSTRAINTS) ON COMMIT DROP'))
        c.execute(text('INSERT INTO fixture_s3_outcomes SELECT * FROM controlled_step_executions WHERE run_id=:run'),{'run':claim.run_id})
        legal={'CHECK_DUPLICATE':{'DUPLICATE_CLEAR','DUPLICATE_FOUND','MISSING_INVOICE_NUMBER'},
               'VALIDATE_INVOICE':{'VALIDATION_PASSED','VALIDATION_FAILED'}}
        for gate,action,outcome in product(('ALLOWED','DENIED','STALE'),legal,(None,'DUPLICATE_CLEAR','DUPLICATE_FOUND','MISSING_INVOICE_NUMBER','VALIDATION_PASSED','VALIDATION_FAILED','UNKNOWN')):
            valid=(outcome in legal[action]) if gate=='ALLOWED' else outcome is None
            params={'gate':gate,'action':action,'outcome':outcome,'allowed':gate=='ALLOWED','validation':uuid4() if gate=='ALLOWED' and action=='VALIDATE_INVOICE' else None}
            sql=text("UPDATE fixture_s3_outcomes SET gate_decision=:gate,action_type=:action,business_outcome=:outcome,canonical_result=CASE WHEN :allowed THEN '{}'::jsonb ELSE NULL END,validation_id=:validation,exception_id=NULL")
            if valid:
                with c.begin_nested():c.execute(sql,params)
            else:
                with pytest.raises(DBAPIError) as error:
                    with c.begin_nested():c.execute(sql,params)
                assert error.value.orig.diag.constraint_name=='ck_execution_outcome'
        c.rollback()


@pytest.mark.parametrize('stale',[False,True])
@pytest.mark.parametrize('corruption',['missing','null_outcome','wrong_outcome','wrong_gate','malformed_result'])
def test_x2_required_history_cannot_disappear_before_new_intent(pg,work,monkeypatch,corruption,stale):
    step,claim=completed_duplicate(pg,work,monkeypatch)
    if corruption=='missing':
        with pg.migration.begin() as c:
            _tenant(c,work.org)
            c.execute(text('CREATE POLICY fixture_s3_history ON controlled_step_executions TO ap_employee_migration USING(true) WITH CHECK(true)'))
            c.execute(text('ALTER TABLE controlled_step_executions DISABLE TRIGGER execution_history_immutable'))
            c.execute(text('DELETE FROM controlled_step_executions WHERE run_id=:id'),{'id':claim.run_id})
            c.execute(text('ALTER TABLE controlled_step_executions ENABLE TRIGGER execution_history_immutable'))
            c.execute(text('DROP POLICY fixture_s3_history ON controlled_step_executions'))
    changes={'null_outcome':'business_outcome=NULL','wrong_outcome':"business_outcome='MISSING_INVOICE_NUMBER'",
             'wrong_gate':"gate_decision='DENIED'",'malformed_result':"canonical_result='{}'::jsonb"}
    from contextlib import nullcontext
    fault=(nullcontext() if corruption=='missing' else corrupt_certificate(pg,work,claim.run_id,changes[corruption],bypass_outcome=corruption in {'null_outcome','wrong_gate'}))
    with fault:
        if stale:_write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
        before=_state(pg,work,step)
        with _api(pg,work) as db:
            counts=_durable_counts(db,work)
            operations=(
                lambda:current_clean_duplicate_execution(db,organization_id=work.org,work_item_id=work.work),
                lambda:current_invoice_action_proof(db,action=db.get(EmployeeAction,step.action.id)),
                lambda:plan_next_action(db,organization_id=work.org,work_item_id=work.work,controlled_only=True),
                lambda:_enqueue(db,work,row_version=2 if stale else 1),
            )
            for operation in operations:
                with pytest.raises(ControlledProofIntegrityError):operation()
                db.flush()
                assert _durable_counts(db,work)==counts
            db.rollback()
        assert _state(pg,work,step)==before


def test_x2_genuine_legacy_completed_work_stays_uncertified(pg,work,monkeypatch):
    step=_accepted(pg,work)
    command.downgrade(pg.config,PREVIOUS)
    try:
        with pg.migration.begin() as c:
            _tenant(c,work.org)
            c.execute(text("UPDATE employee_actions SET status='COMPLETED',output_data=jsonb_build_object('duplicate_found',false),gate_decision='ALLOWED',gate_checked_at=clock_timestamp(),gate_service_identity_id=:service WHERE id=:id"),{'id':step.action.id,'service':pg.ids['service_a']})
            c.execute(text("UPDATE ap_tasks SET status='COMPLETED' WHERE id=:id"),{'id':step.task.id})
            c.execute(text("UPDATE background_jobs SET status='COMPLETED',attempt_count=1 WHERE id=:id"),{'id':step.job.id})
            c.execute(text("INSERT INTO background_job_runs(id,organization_id,job_id,attempt_number,lease_owner,started_at,finished_at,outcome) VALUES(:id,:org,:job,1,'legacy-human',clock_timestamp(),clock_timestamp(),'COMPLETED')"),{'id':uuid4(),'org':work.org,'job':step.job.id})
        command.upgrade(pg.config,HEAD)
        before=_state(pg,work,step)
        assert before['runs'][0][4:6]==(None,None)
        with _api(pg,work) as db:
            assert current_clean_duplicate_execution(db,organization_id=work.org,work_item_id=work.work) is None
            assert not current_invoice_action_proof(db,action=db.get(EmployeeAction,step.action.id))
            assert plan_next_action(db,organization_id=work.org,work_item_id=work.work,controlled_only=True).action_type=='CHECK_DUPLICATE'
            new=_enqueue(db,work)
            assert new.action.action_type=='CHECK_DUPLICATE' and new.plan.prerequisite_execution_run_id is None
            db.rollback()
        assert _state(pg,work,step)==before
    finally:command.upgrade(pg.config,HEAD)


@pytest.mark.parametrize('stale',[False,True])
def test_x2_intact_history_preserves_current_progression_and_obsolete_classification(pg,work,monkeypatch,stale):
    step,claim=completed_duplicate(pg,work,monkeypatch)
    if stale:_write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
    with _api(pg,work) as db:
        proof=db.get(ControlledStepExecution,claim.run_id)
        assert execution_proof_state(db,proof)==(ExecutionProofState.OBSOLETE if stale else ExecutionProofState.CURRENT)
        current=current_clean_duplicate_execution(db,organization_id=work.org,work_item_id=work.work)
        assert (current is None)==stale
        nxt=_enqueue(db,work,row_version=2 if stale else 1)
        assert nxt.action.action_type==('CHECK_DUPLICATE' if stale else 'VALIDATE_INVOICE')
        assert nxt.plan.prerequisite_execution_run_id==(None if stale else claim.run_id)
        db.rollback()


@pytest.mark.parametrize('decision',['DENIED','STALE'])
def test_x2_valid_handled_gate_results_are_not_clearance_or_corruption(pg,work,monkeypatch,decision):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    if decision=='DENIED':_write(pg,work,"UPDATE employees SET status='DISABLED' WHERE id=:id",id=work.employee)
    else:_write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
    _run(pg,work,monkeypatch,claim)
    with _api(pg,work) as db:
        assert current_clean_duplicate_execution(db,organization_id=work.org,work_item_id=work.work) is None
        assert not current_invoice_action_proof(db,action=db.get(EmployeeAction,step.action.id))


@pytest.mark.parametrize('missing',['identity','transaction','both'])
def test_x2_missing_claim_provenance_cannot_downgrade_certified_work_to_legacy(pg,work,monkeypatch,missing):
    step=_validation_step(pg,work,monkeypatch);claim=_claim(pg,work,monkeypatch)
    prior=step.plan.prerequisite_execution_run_id
    with pg.migration.begin() as c:
        _tenant(c,work.org)
        original=c.execute(text('SELECT claim_service_identity_id,claim_transaction_id::text FROM background_job_runs WHERE id=:id'),{'id':prior}).one()
        constraint=c.scalar(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='background_job_runs'::regclass AND conname='ck_job_run_claim_pair'"))
        c.execute(text('ALTER TABLE background_job_runs DISABLE TRIGGER job_run_claim_immutable'))
        if missing!='both':c.execute(text('ALTER TABLE background_job_runs DROP CONSTRAINT ck_job_run_claim_pair'))
        changes={'identity':'claim_service_identity_id=NULL','transaction':'claim_transaction_id=NULL','both':'claim_service_identity_id=NULL,claim_transaction_id=NULL'}
        c.execute(text('UPDATE background_job_runs SET '+changes[missing]+' WHERE id=:id'),{'id':prior})
        if missing!='both':c.execute(text('ALTER TABLE background_job_runs ADD CONSTRAINT ck_job_run_claim_pair '+constraint+' NOT VALID'))
        c.execute(text('ALTER TABLE background_job_runs ENABLE TRIGGER job_run_claim_immutable'))
    try:
        _write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
        before=_state(pg,work,step)
        with _api(pg,work) as db:
            with pytest.raises(ControlledProofIntegrityError):current_clean_duplicate_execution(db,organization_id=work.org,work_item_id=work.work)
        with pytest.raises(ControlledProofIntegrityError):_run(pg,work,monkeypatch,claim)
        assert _state(pg,work,step)==before
    finally:
        with pg.migration.begin() as c:
            _tenant(c,work.org)
            c.execute(text('ALTER TABLE background_job_runs DISABLE TRIGGER job_run_claim_immutable'))
            c.execute(text('UPDATE background_job_runs SET claim_service_identity_id=:identity,claim_transaction_id=CAST(:transaction AS xid8) WHERE id=:id'),
                      {'identity':original[0],'transaction':original[1],'id':prior})
            c.execute(text('ALTER TABLE background_job_runs VALIDATE CONSTRAINT ck_job_run_claim_pair'))
            c.execute(text('ALTER TABLE background_job_runs ENABLE TRIGGER job_run_claim_immutable'))


@pytest.mark.parametrize('stale',[False,True])
def test_x2_certified_validation_cannot_lose_required_prerequisite_link(pg,work,monkeypatch,stale):
    step=_validation_step(pg,work,monkeypatch)
    _run(pg,work,monkeypatch,_claim(pg,work,monkeypatch))
    _write(pg,work,'UPDATE work_plan_revisions SET prerequisite_execution_run_id=NULL WHERE id=:id',id=step.plan.id)
    if stale:_write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
    before=_state(pg,work,step)
    with _api(pg,work) as db:
        with pytest.raises(ControlledProofIntegrityError):current_clean_duplicate_execution(db,organization_id=work.org,work_item_id=work.work)
        with pytest.raises(ControlledProofIntegrityError):current_invoice_action_proof(db,action=db.get(EmployeeAction,step.action.id))
    assert _state(pg,work,step)==before
