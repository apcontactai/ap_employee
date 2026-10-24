"""Real restricted maintenance processes, transactions and concurrency; no HTTP."""
import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier
from time import monotonic, sleep
from uuid import uuid4

from pydantic import SecretStr
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

import app.maintenance as runtime
from app.maintenance import MaintenanceRuntime, MaintenanceState, Responsibility
from app.worker import WorkerStartupError
from app.db.session import TenantContextBindingError
from app.core.config import get_settings
from tests.test_m3_internal_outbox_postgresql import (
    pg, work, event, audit_counts, delivery_claim, expire_delivery, due,
    calculation_failure, real_preparation_deadlock, dispose, consume,
)
from tests.test_m3_controlled_employee_execution_postgresql import (
    _accepted, _claim, _session, _state, _validation_step,
)
from tests.test_m3_controlled_employee_failure_postgresql import complete_snapshot, counts
from tests.test_m3_controlled_employee_state_authority_postgresql import _write
from tests.test_m3_controlled_employee_foundation_postgresql import _tenant
from tests.test_worker_process_postgresql import child_env


@contextmanager
def maintenance(pg, monkeypatch, label="a"):
    with _session(pg, monkeypatch, label):
        m = MaintenanceRuntime()
        try:yield m
        finally:m.close()


def child(pg, code, label="a"):
    return subprocess.run([sys.executable, "-B", "-c", code], env=child_env(pg, label),
                          capture_output=True, text=True, timeout=25)


def failure(pg, work, monkeypatch, decision):
    if decision == "RETRY":
        step = _accepted(pg, work)
        claim = _claim(pg, work, monkeypatch)
        observed = real_preparation_deadlock(pg, work, claim, step.action.id)
        return step, claim, observed
    return calculation_failure(pg, work, monkeypatch)


@pytest.mark.parametrize("label", ["a", "a2", "b"])
def test_authenticated_startup_read_only_dedicated_engine(pg, work, monkeypatch, label):
    before = complete_snapshot(pg, work)
    with maintenance(pg, monkeypatch, label) as m:
        m.startup()
        assert m.health.state == MaintenanceState.IDLE
        assert m.engine.pool.size() == 1 and m.engine.pool._max_overflow == 0
        assert m.engine.get_execution_options() == {}  # Isolation is set on its own engine.
        assert m.run_once() == ("EMPTY",) * 3
        snapshot = m.snapshot()
        assert snapshot["outbox"]["pending_due"] == 0
        assert snapshot["undisposed_observations"] == 0
    assert complete_snapshot(pg, work) == before


@pytest.mark.parametrize("case", ["unmapped", "identity", "organization"])
def test_startup_rejects_unmapped_or_wrong_configuration(pg, work, monkeypatch, case):
    with maintenance(pg, monkeypatch, "unmapped" if case == "unmapped" else "a") as m:
        settings = get_settings()
        field = "worker_service_identity_id" if case == "identity" else "worker_organization_id"
        original = getattr(settings, field)
        if case != "unmapped":setattr(settings, field, pg.ids["b"])
        try:
            with pytest.raises((TenantContextBindingError, WorkerStartupError)):m.startup()
        finally:setattr(settings, field, original)
    assert counts(pg, work)["controlled_failure_observations"] == 0


@pytest.mark.parametrize("signature", ["recover_expired_step()", "claim_outbox(integer)", "consume_outbox(uuid,integer,uuid)", "recover_outbox()", "outbox_status(uuid)"])
def test_startup_checks_maintenance_function_contract(pg, work, monkeypatch, signature):
    def alter(mode):
        with pg.migration.begin() as c:
            c.execute(text("SET LOCAL ROLE ap_employee_execution_owner"))
            c.execute(text(f"ALTER FUNCTION ap_execution.{signature} PARALLEL {mode}"))
    alter("SAFE")
    try:
        with maintenance(pg, monkeypatch) as m:
            with pytest.raises(WorkerStartupError, match="MAINTENANCE_SCHEMA"):m.startup()
    finally:alter("UNSAFE")


@pytest.mark.parametrize("case", ["url", "numeric", "missing"])
def test_secret_safe_module_startup_without_connection(tmp_path, case):
    # A real entry point, with all DB connections forbidden before app imports.
    marker = "synthetic_maintenance_input_must_not_escape"
    attempted = tmp_path / "connection_attempted"
    loaded = tmp_path / "probe_loaded"
    (tmp_path / "sitecustomize.py").write_text(
        "from pathlib import Path\nimport psycopg,socket\nfrom sqlalchemy.engine import Engine\n"
        f"Path({str(loaded)!r}).touch()\n"
        "def forbidden(*args,**kwargs):\n"
        f"    Path({str(attempted)!r}).touch()\n"
        "    raise RuntimeError('connection_forbidden')\n"
        "psycopg.connect=forbidden\npsycopg.Connection.connect=classmethod(forbidden)\n"
        "socket.socket.connect=forbidden\nEngine.connect=forbidden\n", encoding="utf-8")
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith("WORKER_")}
    from sqlalchemy.engine import URL
    raw = URL.create("postgresql+psycopg", username="ap_employee_worker_test_a", password=marker,
                     host="localhost", port=5433, database="ap_employee_test").render_as_string(hide_password=False)
    env.update(APP_ENVIRONMENT="testing", DATABASE_URL="sqlite+pysqlite://", WORKER_DATABASE_URL=raw,
               WORKER_SERVICE_IDENTITY_ID=str(uuid4()), WORKER_ORGANIZATION_ID=str(uuid4()),
               PYTHONPATH=os.pathsep.join((str(tmp_path), str(Path.cwd()))), PYTHONDONTWRITEBYTECODE="1")
    if case == "url":env["WORKER_DATABASE_URL"]=raw.replace(":5433/", ":invalid/")
    if case == "numeric":env["WORKER_POLL_BASE_SECONDS"]=marker
    if case == "missing":env.pop("WORKER_DATABASE_URL")
    result = subprocess.run([sys.executable, "-B", "-m", "app.maintenance"], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 1 and result.stdout == ""
    assert json.loads(result.stderr) == {"event":"MAINTENANCE_CONFIGURATION_INVALID"}
    assert all(word not in result.stderr for word in (marker, "postgresql", "Traceback"))
    assert loaded.exists() and not attempted.exists()


@pytest.mark.parametrize("decision", ["RETRY", "DEAD_LETTER"])
def test_real_maintenance_process_disposes_and_acks_once(pg, work, monkeypatch, decision):
    step, claim, _ = failure(pg, work, monkeypatch, decision)
    before = _state(pg, work, step)
    result = child(pg, "import sys\nfrom app.maintenance import MaintenanceRuntime\nassert 'app.main' not in sys.modules\nm=MaintenanceRuntime()\ntry:print(m.run_once())\nfinally:m.close()")
    assert result.returncode == 0 and "DELIVERY_ACKNOWLEDGED" in result.stdout
    assert event(pg, work)["status"] == "DELIVERED" and event(pg, work)["delivery_attempts"] == 1
    assert counts(pg, work)["controlled_failure_dispositions"] == 1
    assert audit_counts(pg, work) == {"runtime.outbox_created":1, "runtime.delivery_claimed":1, "runtime.delivery_acknowledged":1}
    state = _state(pg, work, step)
    assert state["job"][0] == decision and state["job"][1] == before["job"][1]
    if decision == "DEAD_LETTER":
        assert (state["action"][0], state["task"][0], state["work"]) == ("FAILED", "FAILED", "FAILED_TECHNICAL")
    else:
        for key in ("action", "task", "work"):assert state[key] == before[key]
    snapshot = complete_snapshot(pg, work); delivery = dict(event(pg, work))
    assert child(pg, "from app.maintenance import MaintenanceRuntime\nm=MaintenanceRuntime()\ntry:print(m.run_once())\nfinally:m.close()").returncode == 0
    assert complete_snapshot(pg, work) == snapshot and dict(event(pg, work)) == delivery
    assert state["counts"]["background_jobs"] == (1 if decision == "RETRY" else 2)


def test_worker_failure_commit_survives_worker_exit_then_maintenance(pg, work, monkeypatch):
    _write(pg, work, "UPDATE invoice_versions SET total='NaN' WHERE id=:id", id=work.version)
    step = _validation_step(pg, work, monkeypatch)
    result = child(pg, "import os\nfrom app.worker import ControlledWorker\nw=ControlledWorker()\nassert w.run_once()=='FAILURE_OBSERVED'\nos._exit(23)")
    assert result.returncode == 23 and event(pg, work)["status"] == "PENDING"
    assert counts(pg, work)["controlled_failure_dispositions"] == 0
    result = child(pg, "from app.maintenance import MaintenanceRuntime\nm=MaintenanceRuntime()\ntry:print(m.run_once())\nfinally:m.close()", "a2")
    assert result.returncode == 0 and event(pg, work)["status"] == "DELIVERED"
    assert _state(pg, work, step)["job"][0] == "DEAD_LETTER"


def test_expired_worker_claim_is_recovered_by_a2_process(pg, work):
    step = _accepted(pg, work)
    code = "import os\nfrom app.worker import ControlledWorker\nw=ControlledWorker()\nw._execute=lambda claim:os._exit(23)\nw.run_once()"
    assert child(pg, code).returncode == 23
    assert _state(pg, work, step)["job"][0] == "RUNNING"
    _write(pg, work, "UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id", id=step.job.id)
    result = child(pg, "from app.maintenance import MaintenanceRuntime\nm=MaintenanceRuntime()\ntry:print(m.run_once())\nfinally:m.close()", "a2")
    assert result.returncode == 0 and "EXECUTION_RECOVERED" in result.stdout
    state = _state(pg, work, step)
    assert (state["job"][0], state["action"][0], state["task"][0], state["work"]) == ("DEAD_LETTER", "FAILED", "FAILED", "FAILED_TECHNICAL")
    assert state["runs"][0][2] == "LEASE_EXPIRED" and state["counts"]["controlled_step_executions"] == 0
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        assert c.execute(text("SELECT origin,claim_service_identity_id,observer_service_identity_id FROM controlled_failure_observations WHERE run_id=:run"), {"run":state["runs"][0][0]}).one() == ("RECOVERY_OBSERVED", pg.ids["service_a"], pg.ids["service_a2"])
    assert counts(pg, work)["controlled_failure_dispositions"] == 1


def test_claim_commit_precedes_fresh_consume_transaction(pg, work, monkeypatch):
    calculation_failure(pg, work, monkeypatch)
    with maintenance(pg, monkeypatch) as m:
        m.startup(); opened=[]; factory=m.sessions
        def session():
            db=factory();opened.append(db);return db
        m.sessions=session
        original=runtime.consume_outbox
        def consume(db, **kwargs):
            assert len(opened)==2 and opened[0] is not db and opened[0].get_transaction() is None
            assert db.scalar(text("SELECT pg_xact_status(claim_transaction_id) FROM controlled_outbox WHERE id=:id"), {"id":kwargs["claim"].id}) == "committed"
            return original(db, **kwargs)
        monkeypatch.setattr(runtime,"consume_outbox",consume)
        assert m.dispatch()=="DELIVERY_ACKNOWLEDGED"
        assert all(db.get_transaction() is None for db in opened)


@pytest.mark.parametrize("point,committed", [(1,False),(1,True),(2,False),(2,True)])
def test_lost_delivery_commit_ack_reconciles_fresh_sessions(pg,work,monkeypatch,point,committed):
    calculation_failure(pg,work,monkeypatch)
    with maintenance(pg,monkeypatch) as m:
        m.startup();opened=[]
        class Lost(Session):
            n=0
            def __init__(self,*args,**kwargs):
                super().__init__(*args,**kwargs);opened.append(self)
            def commit(self):
                Lost.n+=1
                if Lost.n==point:
                    if committed:super().commit()
                    raise OperationalError(None,None,ConnectionError(),connection_invalidated=True)
                return super().commit()
        m.sessions=sessionmaker(m.engine,class_=Lost,expire_on_commit=False)
        with pytest.raises(OperationalError):m.dispatch()
        assert m.dispatch() in {"DELIVERY_ACKNOWLEDGED","DELIVERY_RECONCILED_DELIVERED","DELIVERY_RECONCILED_PENDING"}
        if event(pg,work)["status"]=="PENDING":assert m.dispatch()=="DELIVERY_ACKNOWLEDGED"
        assert len({id(db) for db in opened})==len(opened)
        assert all(db.get_transaction() is None for db in opened)
    assert counts(pg,work)["controlled_failure_dispositions"]==1
    assert audit_counts(pg,work)["runtime.delivery_claimed"]==1
    assert audit_counts(pg,work)["runtime.delivery_acknowledged"]==1


@pytest.mark.parametrize("responsibility", list(Responsibility))
@pytest.mark.parametrize("competitor", ["a2", "b"])
def test_transaction_responsibility_ownership_is_tenant_scoped(pg,work,monkeypatch,responsibility,competitor):
    code = f"""from app.maintenance import MaintenanceRuntime,Responsibility
m=MaintenanceRuntime()
try:
    m.startup()
    with m.sessions() as db:
        m._prepare(db)
        print(m._responsibility_lock(db,Responsibility({responsibility.value!r})))
finally:m.close()
"""
    with maintenance(pg,monkeypatch) as m, m.sessions() as db:
        m.startup();m._prepare(db)
        assert m._responsibility_lock(db,responsibility)
        result=child(pg,code,competitor)
        assert result.returncode==0 and result.stdout.strip()==("False" if competitor=="a2" else "True")
        db.rollback()
        result=child(pg,code,"a2")
        assert result.returncode==0 and result.stdout.strip()=="True"


def test_responsibility_namespace_cannot_be_caller_selected(pg,work,monkeypatch):
    with maintenance(pg,monkeypatch) as m, m.sessions() as db:
        with pytest.raises(WorkerStartupError,match="MAINTENANCE_RESPONSIBILITY"):
            m._responsibility_lock(db,"arbitrary_lock_namespace")


@pytest.mark.parametrize("decision", ["RETRY","DEAD_LETTER"])
@pytest.mark.parametrize("advisory", [True,False])
def test_competing_processes_singleton_delivery_with_or_without_coordination(pg,work,monkeypatch,tmp_path,decision,advisory):
    failure(pg,work,monkeypatch,decision)
    children=[]
    try:
        for index in range(2):
            code=f"""from pathlib import Path
from time import sleep
from app.maintenance import MaintenanceRuntime
m=MaintenanceRuntime()
m.startup()
if not {advisory!r}:m._responsibility_lock=lambda db,responsibility:True
root=Path({str(tmp_path)!r})
(root/{str(index)!r}).write_text('ready')
while not (root/'go').exists():sleep(.01)
try:
    print(m.run_once())
    print(m.run_once())
finally:m.close()
"""
            children.append(subprocess.Popen([sys.executable,"-B","-c",code],env=child_env(pg),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
        deadline=monotonic()+10
        while not all((tmp_path/str(i)).exists() for i in range(2)):
            assert monotonic()<deadline and all(p.poll() is None for p in children)
            sleep(.01)
        (tmp_path/'go').write_text('go')
        for p in children:
            p.communicate(timeout=20)
            assert p.returncode==0
    finally:
        for p in children:
            if p.poll() is None:p.kill();p.wait(timeout=5)
    # A claimed-but-not-consumed result may lose its coordination turn. A later
    # pass by its owner or ordinary expiry recovery remains safe.
    if event(pg,work)["status"]=="CLAIMED":
        expire_delivery(pg,work)
        with maintenance(pg,monkeypatch) as m:m.recover_delivery()
        due(pg,work)
    if event(pg,work)["status"]=="PENDING":
        with maintenance(pg,monkeypatch) as m:assert m.dispatch()=="DELIVERY_ACKNOWLEDGED"
    assert counts(pg,work)["controlled_failure_dispositions"]==1
    assert audit_counts(pg,work)["runtime.delivery_acknowledged"]==1
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        kind="employee.retry_scheduled" if decision=="RETRY" else "employee.dead_letter_disposition"
        assert c.scalar(text("SELECT count(*) FROM audit_events WHERE event_type=:kind"),{"kind":kind})==1


@pytest.mark.parametrize("advisory",[True,False])
def test_competing_execution_recoverers_singleton(pg,work,monkeypatch,tmp_path,advisory):
    step=_accepted(pg,work);_claim(pg,work,monkeypatch)
    _write(pg,work,"UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id",id=step.job.id)
    children=[]
    try:
        for index,label in enumerate(("a","a2")):
            code=f"""from pathlib import Path
from time import sleep
from sqlalchemy import text
from app.maintenance import MaintenanceRuntime
m=MaintenanceRuntime()
m.startup()
if not {advisory!r}:m._responsibility_lock=lambda db,responsibility:True
with m.sessions() as db:
    m._prepare(db)
    pid=db.scalar(text('SELECT pg_backend_pid()'))
root=Path({str(tmp_path)!r})
(root/{('ready-'+str(index))!r}).write_text(str(pid))
(root/{('ready-'+str(index))!r}).replace(root/{str(index)!r})
while not (root/'go').exists():sleep(.01)
try:print(m.recover_execution())
finally:m.close()
"""
            children.append(subprocess.Popen([sys.executable,"-B","-c",code],env=child_env(pg,label),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
        deadline=monotonic()+10
        while not all((tmp_path/str(i)).exists() for i in range(2)):
            assert monotonic()<deadline and all(p.poll() is None for p in children)
            sleep(.01)
        assert (tmp_path/'0').read_text()!=(tmp_path/'1').read_text()
        (tmp_path/'go').write_text('go')
        results=[p.communicate(timeout=20)[0].strip() for p in children]
        assert all(p.returncode==0 for p in children)
        assert results.count('EXECUTION_RECOVERED')==1
        assert all(r in {'EXECUTION_RECOVERED','EMPTY','BUSY'} for r in results)
    finally:
        for p in children:
            if p.poll() is None:p.kill();p.wait(timeout=5)
    assert counts(pg,work)["controlled_failure_observations"]==counts(pg,work)["controlled_failure_dispositions"]==1


def test_recovery_diagnostic_uses_recovered_event_not_another_pending_delivery(pg,work,monkeypatch,caplog):
    _,first_run,_=calculation_failure(pg,work,monkeypatch)
    from tests.test_m3_controlled_employee_enqueue_postgresql import work as make_work
    other=make_work.__wrapped__(pg)
    _,second_run,_=calculation_failure(pg,other,monkeypatch)
    first=delivery_claim(pg,monkeypatch)
    assert first.source_run_id==first_run.run_id
    # The older single-event helper updates every row in its organization.
    # Expire only this claimed delivery, leaving the second PENDING row valid.
    with pg.migration.begin() as c:
        _tenant(c,work.org)
        c.execute(text('ALTER TABLE controlled_outbox DISABLE TRIGGER controlled_outbox_immutable'))
        c.execute(text("UPDATE controlled_outbox SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id"),{'id':first.id})
        c.execute(text('ALTER TABLE controlled_outbox ENABLE TRIGGER controlled_outbox_immutable'))
    pending=delivery_claim(pg,monkeypatch)
    assert pending.source_run_id==second_run.run_id and pending.id!=first.id
    before=complete_snapshot(pg,work)
    with maintenance(pg,monkeypatch) as m:
        m._delivery=pending
        with caplog.at_level('INFO',logger='ap_employee.maintenance'):
            assert m.recover_delivery()=='DELIVERY_RECOVERED_PENDING'
        assert m._delivery==pending
    entries=[json.loads(r.message) for r in caplog.records if r.name=='ap_employee.maintenance']
    recovered=[e for e in entries if e['event']=='DELIVERY_RECOVERED_PENDING']
    assert len(recovered)==1
    assert (recovered[0]['outbox_id'],recovered[0]['job_id'],recovered[0]['run_id'])==(
        str(first.id),str(first.job_id),str(first.source_run_id))
    assert recovered[0]['delivery_attempt']==1 and recovered[0]['outbox_id']!=str(pending.id)
    after=complete_snapshot(pg,work)
    for table in before:
        if table!='audit_events':assert after[table]==before[table]
    assert counts(pg,work)['controlled_failure_dispositions']==0


def test_expired_delivery_reclaim_fences_old_owner_and_other_tenant(pg,work,monkeypatch):
    calculation_failure(pg,work,monkeypatch)
    old=delivery_claim(pg,monkeypatch)
    expire_delivery(pg,work)
    before=dict(event(pg,work))
    with maintenance(pg,monkeypatch,"b") as m:
        assert m.recover_delivery()=="EMPTY" and m.dispatch()=="EMPTY"
        assert m.snapshot()["outbox"]["claimed"]==0
    assert dict(event(pg,work))==before
    with maintenance(pg,monkeypatch,"a2") as m:
        assert m.recover_delivery()=="DELIVERY_RECOVERED_PENDING"
        assert m.dispatch()=="EMPTY"  # database-owned 30s delay
    due(pg,work)
    with maintenance(pg,monkeypatch,"a2") as m:
        assert m.dispatch()=="DELIVERY_ACKNOWLEDGED"
    snapshot=complete_snapshot(pg,work);delivery=dict(event(pg,work))
    with maintenance(pg,monkeypatch) as m:
        m._delivery=old
        assert m.dispatch()=="DELIVERY_RECONCILED_DELIVERED"
    with pytest.raises(DBAPIError):consume(pg,monkeypatch,old)
    assert complete_snapshot(pg,work)==snapshot and dict(event(pg,work))==delivery


def test_quarantine_budget_is_delivery_only(pg,work,monkeypatch):
    step,_,_=calculation_failure(pg,work,monkeypatch)
    before=_state(pg,work,step)
    for attempt in (1,2,3):
        claim=delivery_claim(pg,monkeypatch)
        assert claim.delivery_attempts==attempt
        expire_delivery(pg,work)
        with maintenance(pg,monkeypatch,"a2") as m:
            assert m.recover_delivery()==("DELIVERY_RECOVERED_PENDING" if attempt<3 else "DELIVERY_RECOVERED_QUARANTINED")
            assert m.dispatch()=="EMPTY"
        current=event(pg,work)
        if attempt<3:
            assert (current["next_attempt_at"]-current["updated_at"]).total_seconds()==(30 if attempt==1 else 60)
            due(pg,work)
    assert event(pg,work)["delivery_attempts"]==3
    assert counts(pg,work)["controlled_failure_dispositions"]==0
    after=_state(pg,work,step)
    for key in ("job","action","task","work","runs"):assert after[key]==before[key]
    assert audit_counts(pg,work)["runtime.delivery_quarantined"]==1


@pytest.mark.parametrize("table,expression",[("controlled_outbox","status<>'DELIVERED'"),
    ("audit_events","event_type<>'runtime.delivery_acknowledged'"),("employee_actions","status<>'FAILED'")])
def test_runtime_preserves_disposition_ack_rollback_atomicity(pg,work,monkeypatch,table,expression):
    step,_,_=calculation_failure(pg,work,monkeypatch)
    before=_state(pg,work,step)
    _write(pg,work,f"ALTER TABLE {table} ADD CONSTRAINT maintenance_inject CHECK({expression}) NOT VALID")
    try:
        with maintenance(pg,monkeypatch) as m:
            with pytest.raises(DBAPIError):m.dispatch()
        assert event(pg,work)["status"]=="CLAIMED"
        assert counts(pg,work)["controlled_failure_dispositions"]==0
        after=_state(pg,work,step)
        for key in ("job","action","task","work","runs"):assert after[key]==before[key]
    finally:_write(pg,work,f"ALTER TABLE {table} DROP CONSTRAINT maintenance_inject")


@pytest.mark.parametrize("phase",["before_claim_commit","after_claim_commit","before_consume_commit","after_consume_commit","before_execution_recovery_commit","after_execution_recovery"])
def test_maintenance_process_crash_boundaries(pg,work,monkeypatch,phase):
    if phase in {"before_execution_recovery_commit","after_execution_recovery"}:
        step=_accepted(pg,work);_claim(pg,work,monkeypatch)
        _write(pg,work,"UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id",id=step.job.id)
    else:step,_,_=calculation_failure(pg,work,monkeypatch)
    code=f"""import os
from sqlalchemy.orm import Session,sessionmaker
from app.maintenance import MaintenanceRuntime
m=MaintenanceRuntime()
class Crash(Session):
    n=0
    def commit(self):
        Crash.n+=1
        if {phase!r}=='before_claim_commit' and Crash.n==1:os._exit(23)
        if {phase!r}=='before_consume_commit' and Crash.n==2:os._exit(23)
        if {phase!r}=='before_execution_recovery_commit':os._exit(23)
        super().commit()
        if {phase!r}=='after_claim_commit' and Crash.n==1:os._exit(23)
        if {phase!r}=='after_consume_commit' and Crash.n==2:os._exit(23)
        if {phase!r}=='after_execution_recovery':os._exit(23)
m.sessions=sessionmaker(m.engine,class_=Crash,expire_on_commit=False)
m.recover_execution() if {phase!r} in {{'before_execution_recovery_commit','after_execution_recovery'}} else m.dispatch()
"""
    assert child(pg,code).returncode==23
    if phase=="after_execution_recovery":
        assert _state(pg,work,step)["job"][0]=="DEAD_LETTER"
        assert counts(pg,work)["controlled_failure_dispositions"]==1
    elif phase=="before_execution_recovery_commit":
        assert _state(pg,work,step)["job"][0]=="RUNNING"
        assert counts(pg,work)["controlled_failure_observations"]==0
    elif phase=="before_claim_commit":
        assert event(pg,work)["status"]=="PENDING" and event(pg,work)["delivery_attempts"]==0
    elif phase=="after_consume_commit":
        assert event(pg,work)["status"]=="DELIVERED"
    else:
        assert event(pg,work)["status"]=="CLAIMED" and counts(pg,work)["controlled_failure_dispositions"]==0
        expire_delivery(pg,work)
        with maintenance(pg,monkeypatch,"a2") as m:m.recover_delivery()
        due(pg,work)
    result=child(pg,"from app.maintenance import MaintenanceRuntime\nm=MaintenanceRuntime()\ntry:print(m.run_once())\nfinally:m.close()","a2")
    assert result.returncode==0 and counts(pg,work)["controlled_failure_dispositions"]==1


@pytest.mark.parametrize("phase",["startup","reconnect","preparation","after_claim"])
def test_stop_never_starts_new_maintenance_work(pg,work,monkeypatch,phase):
    calculation_failure(pg,work,monkeypatch)
    before=complete_snapshot(pg,work)
    with maintenance(pg,monkeypatch) as m:
        if phase in {"startup","reconnect"}:
            original=m.startup
            calls=[]
            def start():
                calls.append(1)
                if phase=="reconnect" and len(calls)==1:
                    raise OperationalError(None,None,ConnectionError(),connection_invalidated=True)
                original();m.request_stop()
            monkeypatch.setattr(m,"startup",start)
            monkeypatch.setattr(m.stop,"wait",lambda delay:None)
        elif phase=="preparation":
            m.startup();original=m._prepare
            def prepare(db):
                org=original(db);m.request_stop();return org
            monkeypatch.setattr(m,"_prepare",prepare)
        else:
            original=m._claim_delivery
            def claim():
                result=original();m.request_stop();return result
            monkeypatch.setattr(m,"_claim_delivery",claim)
        assert m.run()==0
    after=complete_snapshot(pg,work)
    for table in before:
        if phase!="after_claim" or table!="audit_events":assert after[table]==before[table]
    assert event(pg,work)["status"]==("CLAIMED" if phase=="after_claim" else "PENDING")
    assert counts(pg,work)["controlled_failure_dispositions"]==0


def test_process_dies_after_quarantine_without_ap_consequence(pg,work,monkeypatch):
    step,_,_=calculation_failure(pg,work,monkeypatch)
    before=_state(pg,work,step)
    for _ in range(2):
        delivery_claim(pg,monkeypatch);expire_delivery(pg,work)
        with maintenance(pg,monkeypatch) as m:assert m.recover_delivery()=="DELIVERY_RECOVERED_PENDING"
        due(pg,work)
    delivery_claim(pg,monkeypatch);expire_delivery(pg,work)
    code="import os\nfrom app.maintenance import MaintenanceRuntime\nm=MaintenanceRuntime()\nassert m.recover_delivery()=='DELIVERY_RECOVERED_QUARANTINED'\nos._exit(23)"
    assert child(pg,code).returncode==23
    assert event(pg,work)["status"]=="QUARANTINED" and event(pg,work)["delivery_attempts"]==3
    assert counts(pg,work)["controlled_failure_dispositions"]==0
    after=_state(pg,work,step)
    for key in ("job","action","task","work","runs"):assert after[key]==before[key]
    assert audit_counts(pg,work)["runtime.delivery_quarantined"]==1


@pytest.mark.parametrize("restriction",["different","malformed"])
@pytest.mark.parametrize("entry",["recover_execution","recover_delivery","dispatch","snapshot"])
def test_connection_restriction_cannot_expand_maintenance_authority(pg,work,monkeypatch,restriction,entry):
    calculation_failure(pg,work,monkeypatch)
    before=complete_snapshot(pg,work);delivery=dict(event(pg,work))
    from sqlalchemy.engine import make_url
    with _session(pg,monkeypatch):
        settings=get_settings();original=settings.worker_database_url
        value=str(pg.ids["b"]) if restriction=="different" else "not-a-uuid"
        url=make_url(original.get_secret_value()).update_query_dict({"options":"-c app.current_organization_id="+value})
        settings.worker_database_url=SecretStr(url.render_as_string(hide_password=False))
        try:
            m=MaintenanceRuntime()
            try:
                with pytest.raises(WorkerStartupError,match="WORKER_TENANT_RESTRICTION"):getattr(m,entry)()
            finally:m.close()
        finally:settings.worker_database_url=original
    assert complete_snapshot(pg,work)==before and dict(event(pg,work))==delivery


@pytest.mark.parametrize("restriction",["different","malformed"])
def test_reused_session_savepoint_preserves_narrowing_before_coordination(pg,work,monkeypatch,restriction):
    with maintenance(pg,monkeypatch) as m,m.sessions() as db:
        m._prepare(db)
        value=str(pg.ids["b"]) if restriction=="different" else "not-a-uuid"
        db.execute(text("SELECT set_config('app.current_organization_id',:value,true)"),{"value":value})
        with pytest.raises(WorkerStartupError,match="WORKER_TENANT_RESTRICTION"):
            with db.begin_nested():m._responsibility_lock(db,Responsibility.OUTBOX_DISPATCH)
        assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)"))==value


def test_polling_outage_revalidation_and_shutdown_are_diagnostic_only(pg,work,monkeypatch):
    before=complete_snapshot(pg,work)
    with maintenance(pg,monkeypatch) as m:
        turns=[];waits=[];original=m.startup
        def startup():
            turns.append(1)
            if len(turns)==1:raise OperationalError(None,None,ConnectionError(),connection_invalidated=True)
            original()
        def wait(delay):
            waits.append(delay)
            if len(waits)==4:m.request_stop()
        monkeypatch.setattr(m,"startup",startup);monkeypatch.setattr(m.stop,"wait",wait)
        assert m.run()==0 and m.health.counts["DATABASE_UNAVAILABLE"]==1
        assert m.health.counts["DATABASE_RECONNECTED"]==1
        assert len(turns)==2 and all(0<v<=m.settings.worker_poll_max_seconds for v in waits)
        assert m._active_connection is None
    assert complete_snapshot(pg,work)==before


def test_empty_responsibilities_rotate_without_open_transaction_while_waiting(pg,work,monkeypatch):
    with maintenance(pg,monkeypatch) as m:
        sequence=[];original=m._operation
        def operation(responsibility,callback):
            sequence.append(responsibility);return original(responsibility,callback)
        monkeypatch.setattr(m,"_operation",operation)
        for _ in range(3):assert m.run_once()==("EMPTY",)*3
        expected=list(Responsibility)
        assert sequence==expected+expected[1:]+expected[:1]+expected[2:]+expected[:2]
        assert m.engine.pool.checkedout()==0


def test_bounded_pass_services_real_execution_and_outbox_without_starvation(pg,work,monkeypatch):
    calculation_failure(pg,work,monkeypatch)
    from tests.test_m3_controlled_employee_enqueue_postgresql import work as make_work
    other=make_work.__wrapped__(pg)
    step=_accepted(pg,other);_claim(pg,other,monkeypatch)
    _write(pg,other,"UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id",id=step.job.id)
    before=complete_snapshot(pg,work)
    with maintenance(pg,monkeypatch) as m:
        assert m.run_once()==("EXECUTION_RECOVERED","EMPTY","DELIVERY_ACKNOWLEDGED")
        assert m.engine.pool.checkedout()==0
    assert counts(pg,work)["controlled_failure_dispositions"]==2
    after=complete_snapshot(pg,work)
    for table in ("work_plan_revisions",):assert after[table]==before[table]
    for table in ("employee_actions","ap_tasks"):
        assert len(after[table])==len(before[table])


@pytest.mark.parametrize("mode",["terminate","cancel"])
def test_actual_connection_loss_or_graceful_query_cancel_preserves_delivery(pg,work,monkeypatch,mode):
    step,_,_=calculation_failure(pg,work,monkeypatch)
    from sqlalchemy import create_engine
    admin=create_engine(os.environ["TEST_ADMIN_DATABASE_URL"],hide_parameters=True)
    try:
        with maintenance(pg,monkeypatch) as m,pg.migration.connect() as blocker:
            m.settings.worker_shutdown_grace_seconds=.05
            _tenant(blocker,work.org)
            blocker.execute(text("SELECT id FROM background_jobs WHERE id=:id FOR UPDATE"),{"id":step.job.id})
            original=m._event
            def report(code,claim=None):
                original(code,claim)
                if mode=="terminate" and code=="DELIVERY_RECONCILED_CLAIMED":m.request_stop()
            monkeypatch.setattr(m,"_event",report)
            monkeypatch.setattr(m.stop,"wait",lambda delay:None)
            with ThreadPoolExecutor(1) as pool:
                future=pool.submit(m.run)
                try:
                    deadline=monotonic()+6
                    with pg.engines["TEST_WORKER_A_DATABASE_URL"].connect() as observer:
                        pid=None
                        while pid is None:
                            pid=observer.scalar(text("SELECT pid FROM pg_stat_activity WHERE application_name=:name AND wait_event_type='Lock'"),{"name":"ap_employee_maintenance:"+str(m.instance_id)})
                            observer.rollback()
                            assert monotonic()<deadline
                            if pid is None:sleep(.01)
                    if mode=="terminate":
                        with admin.begin() as c:
                            assert c.execute(text("SELECT current_database(),session_user,inet_server_port()")).one()==("ap_employee_test","postgres",5433)
                            assert c.scalar(text("SELECT pg_terminate_backend(:pid)"),{"pid":pid})
                    else:m.request_stop()
                    assert future.result(timeout=8)==0
                finally:m.request_stop();blocker.rollback()
            if mode=="terminate":
                assert m.health.counts["DATABASE_UNAVAILABLE"]==1
                assert m.health.counts["MAINTENANCE_IDENTITY_VERIFIED"]==2
        assert event(pg,work)["status"]=="CLAIMED"
        assert counts(pg,work)["controlled_failure_dispositions"]==0
        assert counts(pg,work)["controlled_failure_observations"]==1
    finally:admin.dispose()


def test_snapshot_tenant_bound_counts_are_non_authoritative(pg,work,monkeypatch):
    calculation_failure(pg,work,monkeypatch)
    before=complete_snapshot(pg,work)
    with maintenance(pg,monkeypatch) as m:
        status=m.snapshot()
        assert status["outbox"]["pending_due"]==1 and status["undisposed_observations"]==1
        assert status["outbox"]["delivery_attempts"]==0 and m.engine.pool.checkedout()==0
    with maintenance(pg,monkeypatch,"b") as m:
        assert m.snapshot()["outbox"]["pending_due"]==0 and m.snapshot()["undisposed_observations"]==0
    assert complete_snapshot(pg,work)==before


def test_generic_timeout_is_never_controlled_ap_failure_or_outbox(pg,work,monkeypatch):
    from app.services.background_jobs import enqueue_job,JobType
    from tests.test_m3_controlled_employee_enqueue_postgresql import _api
    with _api(pg,work) as db:
        job=enqueue_job(db,organization_id=work.org,job_type=JobType.AP_WORK_ITEM_STEP,
                        payload={"work_item_id":str(work.work)},correlation_id=uuid4(),idempotency_key="generic:"+str(uuid4()))
        db.commit()
    claim=_claim(pg,work,monkeypatch)
    _write(pg,work,"UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id",id=job.id)
    with maintenance(pg,monkeypatch) as m:assert m.recover_execution()=="EXECUTION_RECOVERED"
    assert counts(pg,work)=={"controlled_failure_observations":0,"controlled_failure_dispositions":0,"controlled_worker_reports":0}
    with pg.migration.connect() as c:
        _tenant(c,work.org)
        assert c.scalar(text("SELECT count(*) FROM controlled_outbox"))==0
        assert c.scalar(text("SELECT status FROM ap_work_items WHERE id=:id"),{"id":work.work})=="NEW"
        assert c.scalar(text("SELECT count(*) FROM employee_actions"))==0


def test_new_runtime_has_no_direct_dml_or_business_execution_routes():
    tree=ast.parse(Path("app/maintenance.py").read_text(encoding="utf-8"))
    names={n.id for n in ast.walk(tree) if isinstance(n,ast.Name)}|{n.attr for n in ast.walk(tree) if isinstance(n,ast.Attribute)}
    assert not names & {"run_employee_step","execute_registered_action","execute_claimed_employee_step","claim_next_job",
                        "dispose_controlled_failure","plan_next_action","enqueue_controlled_step","enqueue_job","add","delete","flush"}
    assert {"recover_next_expired_job","claim_outbox","consume_outbox","recover_outbox","outbox_status"}<=names
    for node in ast.walk(tree):
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=="text":
            assert isinstance(node.args[0],ast.Constant) and node.args[0].value.lstrip().split()[0] in {"SELECT","SET"}


@pytest.mark.parametrize("expired",[False,True])
def test_existing_disposition_only_acknowledges_once(pg,work,monkeypatch,expired):
    step,_,observation=calculation_failure(pg,work,monkeypatch)
    claim=delivery_claim(pg,monkeypatch)
    dispose(pg,monkeypatch,observation,"a2")
    before=_state(pg,work,step)
    if expired:expire_delivery(pg,work)
    with maintenance(pg,monkeypatch) as m:
        if expired:assert m.recover_delivery()=="DELIVERY_RECOVERED_DELIVERED"
        else:
            m._delivery=claim
            assert m.dispatch()=="DELIVERY_ACKNOWLEDGED"
    after=_state(pg,work,step)
    for key in ("job","action","task","work","runs"):assert after[key]==before[key]
    assert counts(pg,work)["controlled_failure_dispositions"]==1
    assert audit_counts(pg,work)["runtime.delivery_acknowledged"]==1
