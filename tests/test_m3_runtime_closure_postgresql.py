"""Final human-request -> independent worker -> maintenance one-step matrix."""
import pytest
from sqlalchemy import text

from tests.test_m3_internal_outbox_postgresql import pg, work
from tests.test_m3_controlled_employee_execution_postgresql import _accepted, _state
from tests.test_m3_controlled_employee_enqueue_postgresql import _api, _enqueue, _unrelated_invoice
from tests.test_m3_controlled_employee_state_authority_postgresql import _write
from tests.test_m3_controlled_employee_foundation_postgresql import _tenant
from tests.test_m3_controlled_employee_failure_postgresql import complete_snapshot, counts
from tests.test_worker_process_postgresql import child


@pytest.mark.parametrize('case', ['clean_duplicate','duplicate_found','missing_number',
                                  'validation_pass','validation_fail','denied','stale'])
def test_final_authorized_process_matrix_has_no_automatic_continuation(pg,work,case):
    if case=='duplicate_found':
        _,version=_unrelated_invoice(pg,work)
        _write(pg,work,'UPDATE invoice_versions SET invoice_number=(SELECT invoice_number FROM invoice_versions WHERE id=:source) WHERE id=:id',source=work.version,id=version)
    elif case=='missing_number':
        _write(pg,work,'UPDATE invoice_versions SET invoice_number=NULL WHERE id=:id',id=work.version)
    elif case=='validation_pass':
        _write(pg,work,"UPDATE invoice_versions SET invoice_date='2026-10-01' WHERE id=:id",id=work.version)
    step=_accepted(pg,work)  # Commits and closes the human/API unit of work.
    if case=='denied':_write(pg,work,"UPDATE employees SET status='INACTIVE' WHERE id=:id",id=work.employee)
    elif case=='stale':_write(pg,work,'UPDATE invoices SET row_version=row_version+1 WHERE id=:id',id=work.invoice)
    code="import sys\nfrom app.worker import ControlledWorker\nassert 'app.main' not in sys.modules\nw=ControlledWorker()\ntry:print(w.run_once())\nfinally:w.close()"
    expected_gate={'denied':'DENIED','stale':'STALE'}.get(case,'ALLOWED')
    result=child(pg,code)
    assert result.returncode==0 and result.stdout.strip()=='HANDLED_'+expected_gate
    first=_state(pg,work,step)
    for table in ('work_plan_revisions','ap_tasks','employee_actions','background_jobs','controlled_step_executions'):
        assert first['counts'][table]==1
    assert first['counts']['invoice_validations']==0
    expected_count=1
    if case.startswith('validation_'):
        # A separate human request is essential: the first worker created no
        # validation intent and cannot choose/authorize its own continuation.
        with _api(pg,work) as db:
            step=_enqueue(db,work)
            assert step.action.action_type=='VALIDATE_INVOICE'
            db.commit()
        result=child(pg,code)
        assert result.returncode==0 and result.stdout.strip()=='HANDLED_ALLOWED'
        expected_count=2
    after=_state(pg,work,step)
    for table in ('work_plan_revisions','ap_tasks','employee_actions','background_jobs','controlled_step_executions'):
        assert after['counts'][table]==expected_count
    assert after['job'][0]=='COMPLETED' and len(after['runs'])==1 and after['runs'][0][2]=='COMPLETED'
    if case.startswith('validation_'):
        assert after['action'][2]['is_valid'] is (case=='validation_pass')
        assert after['work']==('BLOCKED' if case=='validation_pass' else 'WAITING_FOR_HUMAN')
        assert after['counts']['invoice_validations']==1
        if case=='validation_pass':assert after['task'][1]['business_outcome']=='UNSUPPORTED_NEXT_STAGE'
    elif case in {'denied','stale'}:
        assert after['action'][:2]==('BLOCKED',expected_gate)
    else:
        assert after['action'][:2]==('COMPLETED','ALLOWED')
        assert after['action'][2]['outcome']=={'clean_duplicate':'passed','duplicate_found':'failed','missing_number':'warning'}[case]
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        assert c.scalar(text('SELECT count(*) FROM background_job_runs'))==expected_count
        assert c.scalar(text('SELECT count(*) FROM controlled_outbox'))==0
        assert c.scalar(text('SELECT count(*) FROM ap_exceptions'))==int(case in {'duplicate_found','validation_fail'})
    assert counts(pg,work)=={'controlled_failure_observations':0,'controlled_failure_dispositions':0,'controlled_worker_reports':0}
    snapshot=complete_snapshot(pg,work)
    assert child(pg,code).stdout.strip()=='NO_WORK'
    maintenance="import sys\nfrom app.maintenance import MaintenanceRuntime\nassert 'app.main' not in sys.modules\nm=MaintenanceRuntime()\ntry:print(m.run_once())\nfinally:m.close()"
    result=child(pg,maintenance)
    assert result.returncode==0 and result.stdout.strip()=="('EMPTY', 'EMPTY', 'EMPTY')"
    assert complete_snapshot(pg,work)==snapshot
