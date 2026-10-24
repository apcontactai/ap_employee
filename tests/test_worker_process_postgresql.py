"""Real worker processes and restricted PostgreSQL transactions; no HTTP server."""
from contextlib import contextmanager
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from uuid import uuid4

from alembic import command
from pydantic import SecretStr, ValidationError
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import TenantContextBindingError
import app.worker as runtime
from app.worker import ControlledWorker, HealthState, WorkerStartupError
from app.services.controlled_employee_execution import ControlledExecutionError
from app.services.background_job_recovery import recover_next_expired_job
from tests.test_m3_internal_outbox_postgresql import pg, work, event, calculation_failure
from tests.test_m3_controlled_employee_execution_postgresql import _accepted, _claim, _run, _validation_step, _state, _session
from tests.test_m3_controlled_employee_failure_postgresql import complete_snapshot, counts, dispose, real_preparation_deadlock
from tests.test_m3_controlled_employee_foundation_postgresql import _tenant
from tests.test_m3_controlled_employee_state_authority_postgresql import _write


@contextmanager
def worker(pg, monkeypatch, label="a"):
    with _session(pg, monkeypatch, label):
        w = ControlledWorker()
        try:yield w
        finally:w.close()


def child_env(pg, label="a"):
    env = dict(os.environ)
    env.update(APP_ENVIRONMENT="testing", DATABASE_URL="sqlite+pysqlite://",
               WORKER_DATABASE_URL=pg.urls[f"TEST_WORKER_{label.upper()}_DATABASE_URL"],
               WORKER_SERVICE_IDENTITY_ID=str(pg.ids["service_" + label]),
               WORKER_ORGANIZATION_ID=str(pg.ids[label]), PYTHONDONTWRITEBYTECODE="1")
    return env


def child(pg, code, label="a"):
    return subprocess.run([sys.executable, "-B", "-c", code], env=child_env(pg, label),
                          capture_output=True, text=True, timeout=25)


def test_startup_is_read_only_and_uses_dedicated_pool(pg, work, monkeypatch):
    from app.db.session import engine as api_engine
    before = complete_snapshot(pg, work)
    with worker(pg, monkeypatch) as w:
        w.startup()
        assert w.health.state == HealthState.IDLE
        assert w.engine is not api_engine and w.engine.pool.size() == 1
        assert w.engine.pool._max_overflow == 0
        assert w.engine.url.username == "ap_employee_worker_test_a"
    assert complete_snapshot(pg, work) == before


@pytest.mark.parametrize("label", ["a", "a2", "b"])
def test_mapped_principals_start_and_poll_without_authorizing_work(pg, work, monkeypatch, label):
    with worker(pg, monkeypatch, label) as w:
        assert w.run_once() == "NO_WORK"
    assert counts(pg, work)["controlled_failure_observations"] == 0


def test_unmapped_principal_fails_startup(pg, work, monkeypatch):
    with worker(pg, monkeypatch, "unmapped") as w:
        with pytest.raises(TenantContextBindingError):w.startup()


@pytest.mark.parametrize("field", ["worker_service_identity_id", "worker_organization_id"])
def test_wrong_assignment_fails_closed(pg, work, monkeypatch, field):
    with worker(pg, monkeypatch) as w:
        setattr(w.settings, field, pg.ids["b"])
        try:
            with pytest.raises(TenantContextBindingError):w.startup()
        finally:
            setattr(w.settings, field, w.expected_identity if field.endswith("identity_id") else w.expected_organization)


@pytest.mark.parametrize("setting,value", [("worker_poll_base_seconds", 0), ("worker_poll_max_seconds", 1000),
    ("worker_poll_jitter_fraction", 1), ("worker_shutdown_grace_seconds", 0), ("worker_connect_timeout_seconds", 0),
    ("worker_poll_base_seconds", float("nan"))])
def test_nonsecret_configuration_is_bounded(setting, value):
    with pytest.raises(ValidationError):Settings(_env_file=None, app_environment="testing", database_url="sqlite+pysqlite://", **{setting:value})


def test_missing_0027_fails_startup(pg, monkeypatch):
    command.downgrade(pg.config, "0026_controlled_employee_failure_authority")
    try:
        with worker(pg, monkeypatch) as w:
            with pytest.raises(WorkerStartupError, match="WORKER_SCHEMA"):w.startup()
    finally:command.upgrade(pg.config, "0027_controlled_internal_outbox")


def test_registry_drift_fails_startup(pg, monkeypatch):
    with worker(pg, monkeypatch) as w:
        monkeypatch.setattr(runtime, "ACTION_DEFINITIONS", {})
        with pytest.raises(WorkerStartupError, match="WORKER_REGISTRY"):w.startup()


@pytest.mark.parametrize("validation", [False, True])
def test_real_process_executes_only_human_authorized_step(pg, work, monkeypatch, validation):
    step = _validation_step(pg, work, monkeypatch) if validation else _accepted(pg, work)
    result = child(pg, "from app.worker import ControlledWorker\nw=ControlledWorker()\ntry: print(w.run_once())\nfinally: w.close()")
    assert result.returncode == 0
    assert result.stdout.strip() == "HANDLED_ALLOWED"
    state = _state(pg, work, step)
    assert state["job"][0] == state["task"][0] == state["action"][0] == "COMPLETED"
    assert state["counts"]["background_jobs"] == state["counts"]["employee_actions"] == (2 if validation else 1)
    if not validation:
        assert state["work"] == "WORKING"  # No automatic validation plan/job.
    else:
        assert state["work"] in {"BLOCKED", "WAITING_FOR_HUMAN"}


@pytest.mark.parametrize("decision", ["DENIED", "STALE"])
def test_worker_preserves_handled_gate_decisions(pg, work, monkeypatch, decision):
    step = _accepted(pg, work)
    with worker(pg, monkeypatch) as w:
        original = runtime.execute_claimed_employee_step
        def execute(db, **kwargs):
            if decision == "DENIED":
                # Disablement after human enqueue is a settled gate-denial
                # reason; only the isolated migration fixture changes it.
                _write(pg, work, "UPDATE employees SET status='INACTIVE' WHERE id=:id", id=work.employee)
            else:_write(pg, work, "UPDATE invoices SET row_version=row_version+1 WHERE id=:id", id=work.invoice)
            return original(db, **kwargs)
        monkeypatch.setattr(runtime, "execute_claimed_employee_step", execute)
        assert w.run_once() == "HANDLED_" + decision
    assert _state(pg, work, step)["action"][:2] == ("BLOCKED", decision)


def test_transaction_sessions_and_committed_claim_provenance(pg, work, monkeypatch):
    step = _accepted(pg, work)
    with worker(pg, monkeypatch) as w:
        w.startup()
        opened = []
        factory = w.sessions
        def session():
            db = factory();opened.append(db);return db
        w.sessions = session
        original = runtime.execute_claimed_employee_step
        def execute(db, **kwargs):
            assert len(opened) == 2 and opened[0] is not db
            assert opened[0].get_transaction() is None
            assert db.scalar(text("SELECT pg_xact_status(claim_transaction_id) FROM background_job_runs WHERE id=:id"), {"id":kwargs["claim"].run_id}) == "committed"
            return original(db, **kwargs)
        monkeypatch.setattr(runtime, "execute_claimed_employee_step", execute)
        assert w.run_once() == "HANDLED_ALLOWED"
        assert all(db.get_transaction() is None for db in opened)
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        assert c.scalar(text("SELECT execution_transaction_id<>r.claim_transaction_id FROM controlled_step_executions e JOIN background_job_runs r ON r.id=e.run_id WHERE r.job_id=:id"), {"id":step.job.id}) is True


@pytest.mark.parametrize("point,committed", [(1, False), (1, True), (2, True)])
def test_lost_commit_ack_reconciles_durable_truth(pg, work, monkeypatch, point, committed):
    step = _accepted(pg, work)
    with worker(pg, monkeypatch) as w:
        commits = [];opened = []
        class LostAcknowledgement(Session):
            def __init__(self,*args,**kwargs):
                super().__init__(*args,**kwargs)
                opened.append(self)
            def commit(self):
                commits.append(1)
                if len(commits) == point:
                    if committed:super().commit()
                    raise OperationalError(None, None, ConnectionError(), connection_invalidated=True)
                return super().commit()
        w.sessions = sessionmaker(w.engine, class_=LostAcknowledgement, expire_on_commit=False)
        with pytest.raises(OperationalError):w.run_once()
        assert w.run_once() == ("HANDLED_ALLOWED" if point == 1 and committed else "CLAIM_NOT_COMMITTED" if not committed else "HANDLED")
        if not committed:assert w.run_once() == "HANDLED_ALLOWED"
        assert len(opened) == (5 if not committed else 4)
        assert len({id(db) for db in opened}) == len(opened)
        assert all(db.get_transaction() is None for db in opened)
    state = _state(pg, work, step)
    assert state["job"][0] == "COMPLETED" and len(state["runs"]) == 1
    assert state["counts"]["controlled_step_executions"] == 1
    assert counts(pg, work)["controlled_failure_observations"] == 0


@pytest.mark.parametrize("phase", ["before_claim_commit", "after_claim_commit", "before_execution_commit", "after_failure_commit"])
def test_process_crash_boundaries_leave_only_committed_truth(pg, work, monkeypatch, phase):
    if phase == "after_failure_commit":
        _write(pg, work, "UPDATE invoice_versions SET total='NaN' WHERE id=:id", id=work.version)
        step = _validation_step(pg, work, monkeypatch)
    else:step = _accepted(pg, work)
    code = """import os
from sqlalchemy.orm import Session,sessionmaker
from app.worker import ControlledWorker
w=ControlledWorker()
class Crash(Session):
    n=0
    def commit(self):
        Crash.n+=1
        if PHASE=='before_claim_commit' and Crash.n==1: os._exit(23)
        if PHASE=='before_execution_commit' and Crash.n==2: os._exit(23)
        super().commit()
        if PHASE=='after_failure_commit' and Crash.n==2: os._exit(23)
w.sessions=sessionmaker(w.engine,class_=Crash,expire_on_commit=False)
if PHASE=='after_claim_commit': w._execute=lambda claim: os._exit(23)
w.run_once()
""".replace("PHASE", repr(phase))
    assert child(pg, code).returncode == 23
    state = _state(pg, work, step)
    if phase == "before_claim_commit":
        assert state["job"][:2] == ("PENDING", 0) and state["runs"] == []
    elif phase == "after_failure_commit":
        assert state["job"][0] == "FAILED_TECHNICAL"
        assert counts(pg, work)["controlled_failure_observations"] == 1
        assert counts(pg, work)["controlled_failure_dispositions"] == 0
        assert event(pg, work)["status"] == "PENDING"
    else:
        assert state["job"][0] == "RUNNING" and state["action"][0] == "PENDING"
        assert state["counts"]["controlled_step_executions"] == 0
        restarted = child(pg, "from app.worker import ControlledWorker\nw=ControlledWorker()\ntry:print(w.run_once())\nfinally:w.close()")
        assert restarted.returncode == 0 and restarted.stdout.strip() == "NO_WORK"
        _write(pg, work, "UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id", id=step.job.id)
        with _session(pg, monkeypatch, "a2") as db:
            from app.db.session import bind_configured_worker_context
            bind_configured_worker_context(db)
            assert recover_next_expired_job(db, organization_id=work.org) is not None
            db.commit()
        assert _state(pg, work, step)["job"][0] == "DEAD_LETTER"


def test_two_independent_processes_same_identity_execute_once(pg, work, tmp_path):
    step = _accepted(pg, work)
    children=[]
    try:
        for index in range(2):
            code = f"""from pathlib import Path
from time import sleep
from app.worker import ControlledWorker
w=ControlledWorker()
w.startup()
root=Path({str(tmp_path)!r})
(root/{str(index)!r}).write_text('ready')
while not (root/'go').exists():sleep(.01)
try:print(w.run_once())
finally:w.close()
"""
            children.append(subprocess.Popen([sys.executable,"-B","-c",code],env=child_env(pg),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
        deadline=monotonic()+10
        while not all((tmp_path/str(i)).exists() for i in range(2)):
            assert monotonic()<deadline and all(p.poll() is None for p in children)
            sleep(.01)
        (tmp_path/'go').write_text('go')
        results=[p.communicate(timeout=20)[0].strip() for p in children]
        assert all(p.returncode==0 for p in children)
        assert sorted(results)==["HANDLED_ALLOWED","NO_WORK"]
    finally:
        for p in children:
            if p.poll() is None:p.kill();p.wait(timeout=5)
    state = _state(pg, work, step)
    assert len(state["runs"]) == 1 and state["counts"]["controlled_step_executions"] == 1


@pytest.mark.parametrize("label", ["a2", "b"])
def test_other_principal_cannot_execute_live_claim(pg, work, monkeypatch, label):
    step = _accepted(pg, work);claim = _claim(pg, work, monkeypatch)
    before = complete_snapshot(pg, work)
    with worker(pg, monkeypatch, label) as w:
        w.startup()
        assert w.run_once() == "NO_WORK"
        with pytest.raises(ControlledExecutionError):w._execute(claim)
    assert complete_snapshot(pg, work) == before


@pytest.mark.parametrize("restriction", ["different", "malformed"])
def test_worker_scope_preserves_reused_savepoint_narrowing(pg, work, monkeypatch, restriction):
    with worker(pg, monkeypatch) as w, w.sessions() as db:
        w._bind(db)
        value = str(pg.ids["b"]) if restriction == "different" else "not-a-uuid"
        db.execute(text("SELECT set_config('app.current_organization_id',:value,true)"), {"value":value})
        with pytest.raises(WorkerStartupError, match="WORKER_TENANT_RESTRICTION"):
            with db.begin_nested():w._bind(db)
        assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)")) == value


def test_polling_outage_and_stop_are_bounded_diagnostics(pg, monkeypatch):
    with worker(pg, monkeypatch) as w:
        waits=[];turns=[]
        def once():
            turns.append(1)
            if len(turns)==1:raise OperationalError(None,None,ConnectionError(),connection_invalidated=True)
            return "NO_WORK"
        def wait(delay):
            waits.append(delay)
            if len(waits)==4:w.request_stop()
        monkeypatch.setattr(w,"run_once",once);monkeypatch.setattr(w.stop,"wait",wait)
        assert w.run()==0
        assert len(waits)==4 and all(0<delay<=w.settings.worker_poll_max_seconds for delay in waits)
        assert waits[1]>=waits[0] and w.health.counts["DATABASE_UNAVAILABLE"]==1


def test_shutdown_after_claim_finishes_current_work_and_stops_polling(pg, work, monkeypatch):
    step = _accepted(pg, work)
    with worker(pg, monkeypatch) as w:
        original=w._execute
        def execute(claim):
            w.request_stop()
            return original(claim)
        monkeypatch.setattr(w,"_execute",execute)
        assert w.run()==0
        assert w.health.counts["CLAIM_COMMITTED"]==1
        assert _state(pg, work, step)["job"][0]=="COMPLETED"


def test_entrypoint_has_no_legacy_or_maintenance_routes():
    tree=ast.parse(Path("app/worker.py").read_text(encoding="utf-8"))
    names={n.id for n in ast.walk(tree) if isinstance(n,ast.Name)}|{n.attr for n in ast.walk(tree) if isinstance(n,ast.Attribute)}
    assert not names & {"run_employee_step","execute_registered_action","dispose_controlled_failure","disposition_observed_failure",
                        "recover_next_expired_job","consume_outbox","recover_outbox","enqueue_controlled_step","plan_next_action",
                        "fail_claimed_job","fail_claimed_step","dispose_failed_step","enqueue_job"}
    assert {"claim_next_job","execute_claimed_employee_step","reconcile_employee_step"}<=names


def test_real_shutdown_cancellation_preserves_claim_for_recovery(pg, work, monkeypatch):
    step=_accepted(pg,work)
    with worker(pg,monkeypatch) as w, pg.migration.connect() as blocker:
        w.settings.worker_shutdown_grace_seconds=.05
        _tenant(blocker,work.org)
        blocker.execute(text("SELECT id FROM invoices WHERE id=:id FOR UPDATE"),{"id":work.invoice})
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(w.run)
            try:
                deadline=monotonic()+5
                # pg_stat_activity details are visible to the same LOGIN;
                # migration is deliberately not granted pg_read_all_stats.
                with pg.engines["TEST_WORKER_A_DATABASE_URL"].connect() as observer:
                    while not observer.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE application_name=:name AND wait_event_type='Lock')"),{"name":"ap_employee_worker:"+str(w.instance_id)}):
                        observer.rollback()
                        assert monotonic()<deadline
                        sleep(.01)
                w.request_stop()
                assert future.result(timeout=5)==0
            finally:
                w.request_stop();blocker.rollback()
    state=_state(pg,work,step)
    assert state["job"][0]=="RUNNING" and state["action"][0]=="PENDING"
    assert counts(pg,work)["controlled_failure_observations"]==0
    assert state["counts"]["controlled_step_executions"]==0


def test_skip_locked_worker_does_not_wait_or_execute_locked_job(pg,work):
    step=_accepted(pg,work)
    code="from app.worker import ControlledWorker\nw=ControlledWorker()\ntry:print(w.run_once())\nfinally:w.close()"
    with pg.migration.connect() as blocker:
        _tenant(blocker,work.org)
        blocker.execute(text("SELECT id FROM background_jobs WHERE id=:id FOR UPDATE"),{"id":step.job.id})
        result=child(pg,code)
        assert result.returncode==0 and result.stdout.strip()=="NO_WORK"
    result=child(pg,code)
    assert result.returncode==0 and result.stdout.strip()=="HANDLED_ALLOWED"


def test_python_bug_is_diagnostic_only(pg,work,monkeypatch,caplog):
    step=_accepted(pg,work)
    def bug(*args,**kwargs):raise ValueError("uncontrolled_exception_must_not_be_logged")
    with worker(pg,monkeypatch) as w:
        monkeypatch.setattr(runtime,"execute_claimed_employee_step",bug)
        with caplog.at_level("INFO",logger="ap_employee.worker"):
            assert w.run()==1 and w.health.state==HealthState.FAILED
    assert "uncontrolled_exception_must_not_be_logged" not in caplog.text
    assert _state(pg,work,step)["job"][0]=="RUNNING"
    assert counts(pg,work)["controlled_failure_observations"]==0


def test_module_entrypoint_fails_bounded_without_api_or_credentials_in_logs(pg):
    env=child_env(pg);env["WORKER_ORGANIZATION_ID"]=str(pg.ids["b"])
    result=subprocess.run([sys.executable,"-B","-m","app.worker"],env=env,capture_output=True,text=True,timeout=15)
    assert result.returncode==1 and '"event": "WORKER_FATAL"' in result.stderr
    assert "Traceback" not in result.stderr and "postgresql" not in result.stderr
    result=child(pg,"import sys\nfrom app.worker import ControlledWorker\nassert 'app.main' not in sys.modules\nw=ControlledWorker()\ntry:w.startup()\nfinally:w.close()")
    assert result.returncode==0


def test_expired_claim_cannot_execute_or_mint_failure(pg,work,monkeypatch):
    step=_accepted(pg,work);claim=_claim(pg,work,monkeypatch)
    _write(pg,work,"UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id",id=step.job.id)
    before=complete_snapshot(pg,work)
    with worker(pg,monkeypatch) as w:
        with pytest.raises(ControlledExecutionError):w._execute(claim)
    assert complete_snapshot(pg,work)==before


@pytest.mark.parametrize("restriction",["different","malformed"])
def test_startup_rejects_connection_guc_narrowing(pg,monkeypatch,restriction):
    from sqlalchemy.engine import make_url
    with _session(pg,monkeypatch):
        settings=get_settings();original=settings.worker_database_url
        value=str(pg.ids["b"]) if restriction=="different" else "not-a-uuid"
        url=make_url(original.get_secret_value()).update_query_dict({"options":"-c app.current_organization_id="+value})
        settings.worker_database_url=SecretStr(url.render_as_string(hide_password=False))
        try:
            w=ControlledWorker()
            try:
                with pytest.raises(WorkerStartupError,match="WORKER_TENANT_RESTRICTION"):w.startup()
            finally:w.close()
        finally:settings.worker_database_url=original


@pytest.mark.parametrize("key",["TEST_DATABASE_URL","TEST_RUNTIME_DATABASE_URL","TEST_ADMIN_DATABASE_URL"])
def test_migration_runtime_admin_credentials_cannot_be_worker_configuration(pg,key):
    with pytest.raises(ValidationError):
        Settings(_env_file=None,app_environment="testing",database_url="sqlite+pysqlite://",
                 worker_database_url=SecretStr(os.environ[key]),worker_service_identity_id=pg.ids["service_a"],worker_organization_id=pg.ids["a"])


def test_missing_worker_configuration_never_falls_back_to_api_engine(monkeypatch):
    settings=Settings(_env_file=None,app_environment="testing",database_url="sqlite+pysqlite://")
    monkeypatch.setattr(runtime,"get_settings",lambda:settings)
    def forbidden(*args,**kwargs):raise AssertionError("No engine without explicit worker configuration")
    monkeypatch.setattr(runtime,"create_engine",forbidden)
    with pytest.raises(RuntimeError):ControlledWorker()


def test_startup_rejects_direct_column_dml_contamination(pg,work,monkeypatch):
    _write(pg,work,"GRANT UPDATE(status) ON ap_work_items TO ap_employee_worker")
    try:
        with worker(pg,monkeypatch) as w:
            with pytest.raises(WorkerStartupError,match="WORKER_ROLE"):w.startup()
    finally:_write(pg,work,"REVOKE UPDATE(status) ON ap_work_items FROM ap_employee_worker")


def test_startup_requires_enabled_accepted_outbox_producer(pg,work,monkeypatch):
    _write(pg,work,"ALTER TABLE controlled_failure_observations DISABLE TRIGGER controlled_failure_outbox")
    try:
        with worker(pg,monkeypatch) as w:
            with pytest.raises(WorkerStartupError,match="WORKER_SCHEMA"):w.startup()
    finally:_write(pg,work,"ALTER TABLE controlled_failure_observations ENABLE TRIGGER controlled_failure_outbox")


def test_real_backend_disconnect_reconnects_and_preserves_live_claim(pg,work,monkeypatch):
    step=_accepted(pg,work)
    admin=create_engine(os.environ["TEST_ADMIN_DATABASE_URL"],hide_parameters=True)
    try:
        with worker(pg,monkeypatch) as w, pg.migration.connect() as blocker:
            _tenant(blocker,work.org)
            blocker.execute(text("SELECT id FROM invoices WHERE id=:id FOR UPDATE"),{"id":work.invoice})
            original=w._event
            def report(code,claim=None):
                original(code,claim)
                if code=="RECONCILED_LIVE_CLAIM":w.request_stop()
            monkeypatch.setattr(w,"_event",report)
            monkeypatch.setattr(w.stop,"wait",lambda delay: None)
            with ThreadPoolExecutor(1) as pool:
                future=pool.submit(w.run)
                try:
                    deadline=monotonic()+5
                    with pg.engines["TEST_WORKER_A_DATABASE_URL"].connect() as observer:
                        pid=None
                        while pid is None:
                            pid=observer.scalar(text("SELECT pid FROM pg_stat_activity WHERE application_name=:name AND wait_event_type='Lock'"),{"name":"ap_employee_worker:"+str(w.instance_id)})
                            observer.rollback()
                            assert monotonic()<deadline
                            if pid is None:sleep(.01)
                    with admin.begin() as c:
                        assert c.execute(text("SELECT current_database(),session_user,inet_server_port()")).one()==("ap_employee_test","postgres",5433)
                        assert c.scalar(text("SELECT pg_terminate_backend(:pid)"),{"pid":pid}) is True
                    assert future.result(timeout=8)==0
                finally:w.request_stop();blocker.rollback()
            assert w.health.counts["IDENTITY_VERIFIED"]==2
            assert w.health.counts["EXECUTION_UNCERTAIN"]==1
            assert w.health.counts["RECONCILED_LIVE_CLAIM"]==1
        assert _state(pg,work,step)["job"][0]=="RUNNING"
        assert counts(pg,work)["controlled_failure_observations"]==0
    finally:admin.dispose()


@pytest.mark.parametrize("restriction",["different","malformed"])
def test_caught_scope_denial_does_not_normalize_transaction_guc(pg,work,monkeypatch,restriction):
    with worker(pg,monkeypatch) as w, w.sessions() as db:
        w._bind(db)
        value=str(pg.ids["b"]) if restriction=="different" else "not-a-uuid"
        db.execute(text("SELECT set_config('app.current_organization_id',:value,true)"),{"value":value})
        # No savepoint rollback to rescue the caller's restriction here.
        with pytest.raises(WorkerStartupError,match="WORKER_TENANT_RESTRICTION"):w._bind(db)
        assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)"))==value


@pytest.mark.parametrize("entry",["startup","direct_bind"])
def test_temporary_identity_shadow_cannot_validate_wrong_organization(pg,work,monkeypatch,entry):
    before=complete_snapshot(pg,work)
    with _session(pg,monkeypatch):
        settings=get_settings();original=settings.worker_organization_id
        settings.worker_organization_id=pg.ids["b"]
        w=ControlledWorker()
        try:
            with w.engine.begin() as c:
                c.execute(text("CREATE TEMP TABLE service_identities AS SELECT * FROM public.service_identities"))
                c.execute(text("UPDATE pg_temp.service_identities SET organization_id=:org"),{"org":pg.ids["b"]})
            with pytest.raises((TenantContextBindingError,WorkerStartupError)):
                if entry=="startup":w.startup()
                else:
                    with w.sessions() as db:w._bind(db)
        finally:
            w.close();settings.worker_organization_id=original
    assert complete_snapshot(pg,work)==before


@pytest.mark.parametrize("case", ["url", "poll", "jitter", "timeout", "shutdown", "missing"])
def test_configuration_failure_is_bounded_before_any_connection(tmp_path, case):
    marker = "synthetic_worker_configuration_must_not_escape"
    attempted = tmp_path / "connection_attempted"
    loaded = tmp_path / "probe_loaded"
    # A real -m entry point, with a test-only connection tripwire installed
    # before app imports. No server/credential is needed for these denials.
    (tmp_path / "sitecustomize.py").write_text(
        "from pathlib import Path\nimport socket, psycopg\nfrom sqlalchemy.engine import Engine\n"
        f"Path({str(loaded)!r}).touch()\n"
        "def forbidden(*args, **kwargs):\n"
        f"    Path({str(attempted)!r}).touch()\n"
        "    raise RuntimeError('connection_forbidden')\n"
        "socket.socket.connect=forbidden\nsocket.create_connection=forbidden\n"
        "psycopg.connect=forbidden\npsycopg.Connection.connect=classmethod(forbidden)\n"
        "Engine.connect=forbidden\n", encoding="utf-8")
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("WORKER_")}
    raw = URL.create("postgresql+psycopg", username="ap_employee_worker_test_a", password=marker,
                     host="localhost", port=5433, database="ap_employee_test").render_as_string(hide_password=False)
    env.update(APP_ENVIRONMENT="testing", DATABASE_URL="sqlite+pysqlite://",
               WORKER_DATABASE_URL=raw, WORKER_SERVICE_IDENTITY_ID=str(uuid4()),
               WORKER_ORGANIZATION_ID=str(uuid4()), PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join((str(tmp_path), str(Path.cwd()))))
    if case == "url":env["WORKER_DATABASE_URL"]=raw.replace(":5433/", ":invalid/")
    elif case == "missing":env.pop("WORKER_DATABASE_URL")
    else:
        field = {"poll":"WORKER_POLL_BASE_SECONDS", "jitter":"WORKER_POLL_JITTER_FRACTION",
                 "timeout":"WORKER_CONNECT_TIMEOUT_SECONDS", "shutdown":"WORKER_SHUTDOWN_GRACE_SECONDS"}[case]
        env[field] = marker
    imported = subprocess.run([sys.executable, "-B", "-c",
        "import sys; import app.worker; assert 'app.db.session' not in sys.modules"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15)
    assert imported.returncode == 0
    result = subprocess.run([sys.executable, "-B", "-m", "app.worker"], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=15)
    assert loaded.exists() and not attempted.exists()
    assert result.returncode == 1 and result.stdout == ""
    assert json.loads(result.stderr) == {"event":"WORKER_CONFIGURATION_INVALID"}
    for output in (imported.stdout, imported.stderr, result.stdout, result.stderr):
        assert marker not in output and "Traceback" not in output and "postgresql" not in output


@pytest.mark.parametrize("decision", ["RETRY", "DEAD_LETTER"])
def test_disposed_reconciliation_reuses_canonical_durable_result(pg, work, monkeypatch, decision):
    if decision == "RETRY":
        step = _accepted(pg, work)
        claim = _claim(pg, work, monkeypatch)
        observed = real_preparation_deadlock(pg, work, claim, step.action.id)
    else:
        step, claim, observed = calculation_failure(pg, work, monkeypatch)
    disposition = dispose(pg, monkeypatch, observed)
    assert disposition["decision"] == decision
    before = complete_snapshot(pg, work)
    delivery_before = dict(event(pg, work))
    with worker(pg, monkeypatch) as w:
        w._pending = claim
        original = runtime.reconcile_employee_step
        def reconcile(db, **kwargs):
            result = original(db, **kwargs)
            assert result == {**disposition, "result_kind":"DISPOSED"}
            assert "job_id" not in result
            return result
        def forbidden(*args, **kwargs):raise AssertionError("A disposed execution must not run again")
        monkeypatch.setattr(runtime, "reconcile_employee_step", reconcile)
        monkeypatch.setattr(w, "_execute", forbidden)
        assert w.run_once() == "DISPOSED" and w._pending is None
        assert w.health.counts["RECONCILED_DISPOSED"] == 1
        original_event = w._event
        def stop_when_idle(code, claim=None):
            original_event(code, claim)
            if code == "NO_WORK":w.request_stop()
        monkeypatch.setattr(w, "_event", stop_when_idle)
        assert w.run() == 0 and w.health.state != HealthState.FAILED
    assert complete_snapshot(pg, work) == before and dict(event(pg, work)) == delivery_before
    assert counts(pg, work) == {"controlled_failure_observations":1,
                               "controlled_failure_dispositions":1, "controlled_worker_reports":0}
    state = _state(pg, work, step)
    assert state["job"][0] == decision
    assert state["counts"]["controlled_step_executions"] == (0 if decision == "RETRY" else 1)
    assert state["counts"]["employee_actions"] == (1 if decision == "RETRY" else 2)
    assert state["counts"]["ap_tasks"] == state["counts"]["employee_actions"]
    if decision == "DEAD_LETTER":
        assert (state["action"][0], state["task"][0], state["work"]) == ("FAILED", "FAILED", "FAILED_TECHNICAL")
    else:
        assert (state["action"][0], state["task"][0], state["work"]) == ("PENDING", "PENDING", "NEW")
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        audits = dict(c.execute(text("SELECT event_type,count(*) FROM audit_events WHERE entity_id=:run GROUP BY event_type"), {"run":claim.run_id}).all())
    assert audits == ({"employee.failure_observed":1, "employee.retry_scheduled":1} if decision == "RETRY"
                      else {"employee.failure_observed":1, "employee.technical_projection":1, "employee.dead_letter_disposition":1})


@pytest.mark.parametrize("case", ["disposed_run", "disposed_audit", "disposed_tenant", "handled_job",
                                  "handled_gate", "handled_run", "observed_origin", "live_job", "unknown"])
def test_reconciliation_rejects_malformed_canonical_shape(pg, work, monkeypatch, case):
    if case.startswith("disposed"):
        step, claim, observed = calculation_failure(pg, work, monkeypatch)
        result = {**dispose(pg, monkeypatch, observed), "result_kind":"DISPOSED"}
        if case == "disposed_tenant":result["organization_id"]=str(pg.ids["b"])
        else:result.pop("run_id" if case == "disposed_run" else "audit_event_id")
    else:
        step = _accepted(pg, work)
        claim = _claim(pg, work, monkeypatch)
        result = {"result_kind":"HANDLED", "run_id":str(claim.run_id), "job_id":str(claim.job_id), "gate_decision":"ALLOWED"}
        if case.startswith("handled"):
            result.pop({"handled_job":"job_id", "handled_gate":"gate_decision", "handled_run":"run_id"}[case])
        elif case == "observed_origin":
            result = {"result_kind":"FAILURE_OBSERVED", "job_id":str(claim.job_id), "run_id":str(claim.run_id),
                      "organization_id":str(work.org), "classification":"COMPUTATION", "target_binding":"VERIFIED", "origin":"WORKER_REPORTED"}
        elif case == "live_job":result={"result_kind":"LIVE_CLAIM", "run_id":str(claim.run_id)}
        else:result["result_kind"]="UNKNOWN"
    before = complete_snapshot(pg, work)
    with worker(pg, monkeypatch) as w:
        monkeypatch.setattr(runtime, "reconcile_employee_step", lambda *args, **kwargs:result)
        with pytest.raises(WorkerStartupError, match="WORKER_RECONCILIATION"):w._reconcile(claim)
    assert complete_snapshot(pg, work) == before


@pytest.mark.parametrize("phase", ["startup", "reconnect", "preparation"])
def test_stop_during_bootstrap_or_preparation_prevents_new_claim(pg, work, monkeypatch, phase):
    step = _accepted(pg, work)
    before = complete_snapshot(pg, work)
    with worker(pg, monkeypatch) as w:
        calls = []
        def forbidden(*args, **kwargs):
            calls.append(1)
            raise AssertionError("No new claim after stop")
        monkeypatch.setattr(runtime, "claim_next_job", forbidden)
        if phase == "preparation":
            w.startup()
            original = w._prepare
            def prepare(db):
                organization = original(db)
                w.request_stop()
                return organization
            monkeypatch.setattr(w, "_prepare", prepare)
        else:
            original = w.startup
            bootstraps = []
            def bootstrap():
                bootstraps.append(1)
                if phase == "reconnect" and len(bootstraps) == 1:
                    raise OperationalError(None, None, ConnectionError(), connection_invalidated=True)
                original()
                w.request_stop()
            monkeypatch.setattr(w, "startup", bootstrap)
            monkeypatch.setattr(w.stop, "wait", lambda delay:None)
        assert w.run() == 0 and w.health.state == HealthState.STOPPING
        assert calls == [] and "CLAIM_COMMITTED" not in w.health.counts
        if phase == "reconnect":assert w.health.counts["DATABASE_UNAVAILABLE"] == 1
    assert complete_snapshot(pg, work) == before
    state = _state(pg, work, step)
    assert state["job"][:2] == ("PENDING", 0) and state["runs"] == []
