"""0027: real restricted identities, protected source, atomic consumption and races."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from time import monotonic, sleep
from uuid import UUID, uuid4
import subprocess

import pytest
from alembic import command
from sqlalchemy import create_engine, event as sa_event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from app.db.session import (
    TenantContextBindingError, establish_validated_tenant_context, validated_tenant_context,
)

from app.services.controlled_outbox import claim_outbox, consume_outbox, recover_outbox, outbox_status
from app.services.controlled_employee_execution import ControlledExecutionError, report_worker_diagnostic, execute_claimed_employee_step, ObservedEmployeeFailure
from app.services.background_job_recovery import recover_next_expired_job
from tests.test_m3_controlled_employee_failure_postgresql import (
    pg as failure_pg, work as failure_work, calculation_failure, real_preparation_deadlock,
    dispose, counts, complete_snapshot,
)
from tests.test_m3_controlled_employee_execution_postgresql import _session, _state, _accepted, _claim, _run, _validation_step
from tests.test_m3_controlled_employee_enqueue_postgresql import _catalog
from tests.test_m3_controlled_employee_foundation_postgresql import _tenant
from tests.test_m3_controlled_employee_state_authority_postgresql import _write

HEAD = "0027_controlled_internal_outbox"
PREVIOUS = "0026_controlled_employee_failure_authority"
TABLE = "controlled_outbox"
PUBLIC = {"claim_outbox", "consume_outbox", "recover_outbox", "outbox_status"}
INTERNAL = {"outbox_source", "outbox_audit", "create_outbox_intent", "produce_failure_outbox", "guard_outbox"}


@pytest.fixture(scope="module")
def pg():
    # Every mutating fixture invocation independently guards the isolated
    # endpoint, including the intentionally privileged contamination credential.
    import os
    roles = {"TEST_DATABASE_URL": "ap_employee_migration", "TEST_RUNTIME_DATABASE_URL": "ap_employee_user",
             "TEST_WORKER_A_DATABASE_URL": "ap_employee_worker_test_a", "TEST_WORKER_A2_DATABASE_URL": "ap_employee_worker_test_a2",
             "TEST_WORKER_B_DATABASE_URL": "ap_employee_worker_test_b", "TEST_WORKER_UNMAPPED_DATABASE_URL": "ap_employee_worker_test_unmapped",
             "TEST_ADMIN_DATABASE_URL": "postgres"}
    for key, role in roles.items():
        raw = os.environ.get(key)
        assert raw, key + " is required"
        url = make_url(raw)
        assert (url.database, url.port, url.username) == ("ap_employee_test", 5433, role)
        assert url.host in ("localhost", "127.0.0.1", "::1")
    for key, role in roles.items():
        engine = create_engine(os.environ[key], connect_args={"options": "-c default_transaction_read_only=on"}, hide_parameters=True)
        try:
            with engine.connect() as c:
                assert c.execute(text("SELECT current_database(),session_user,current_user,inet_server_port(),current_setting('server_version_num'),current_setting('server_encoding')")).one() == ("ap_employee_test", role, role, 5433, "170011", "UTF8")
        finally:engine.dispose()
    original = failure_pg.__wrapped__()
    p = next(original)
    with p.migration.connect() as c:
        p.pre_outbox_catalog = _catalog(c)
        p.pre_outbox_functions = dict(c.execute(text("SELECT proname,pg_get_functiondef(oid) FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace")).all())
    command.upgrade(p.config, HEAD)
    try:
        yield p
    finally:
        command.downgrade(p.config, PREVIOUS)
        original.close()


def cleanup_outbox(pg, org):
    with pg.migration.begin() as c:
        _tenant(c, org)
        c.execute(text("ALTER TABLE controlled_outbox DISABLE TRIGGER controlled_outbox_immutable"))
        c.execute(text("DELETE FROM controlled_outbox WHERE organization_id=:org"), {"org": org})
        c.execute(text("ALTER TABLE controlled_outbox ENABLE TRIGGER controlled_outbox_immutable"))


@pytest.fixture
def work(pg):
    original = failure_work.__wrapped__(pg)
    w = next(original)
    try:
        yield w
    finally:
        # Disposable fixture organization only; never runtime authority.
        cleanup_outbox(pg, w.org)
        original.close()


def event(pg, work):
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        return c.execute(text("SELECT * FROM controlled_outbox WHERE organization_id=:org"), {"org": work.org}).mappings().one()


def audit_counts(pg, work):
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        return dict(c.execute(text("SELECT event_type,count(*) FROM audit_events WHERE organization_id=:org AND event_type LIKE 'runtime.%' GROUP BY event_type"), {"org": work.org}).all())


def delivery_claim(pg, monkeypatch, label="a"):
    with _session(pg, monkeypatch, label) as db:
        claim = claim_outbox(db)
        db.commit()
        return claim


def consume(pg, monkeypatch, claim, label="a", commit=True):
    with _session(pg, monkeypatch, label) as db:
        result = consume_outbox(db, claim=claim)
        db.commit() if commit else db.rollback()
        return result


def expire_delivery(pg, work):
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        c.execute(text("ALTER TABLE controlled_outbox DISABLE TRIGGER controlled_outbox_immutable"))
        c.execute(text("UPDATE controlled_outbox SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE organization_id=:org"), {"org": work.org})
        c.execute(text("ALTER TABLE controlled_outbox ENABLE TRIGGER controlled_outbox_immutable"))


def due(pg, work):
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        c.execute(text("ALTER TABLE controlled_outbox DISABLE TRIGGER controlled_outbox_immutable"))
        c.execute(text("UPDATE controlled_outbox SET next_attempt_at=clock_timestamp() WHERE organization_id=:org"), {"org": work.org})
        c.execute(text("ALTER TABLE controlled_outbox ENABLE TRIGGER controlled_outbox_immutable"))


def test_exact_0027_catalog_and_empty_lifecycle(pg):
    with pg.migration.connect() as c:
        catalog = _catalog(c)
        assert catalog[0] == pg.pre_outbox_catalog[0] | {(TABLE, "SELECT", False)}
        assert catalog[1] == pg.pre_outbox_catalog[1]
        assert {r for r in catalog[2] if r[0] != TABLE} == pg.pre_outbox_catalog[2]
        assert catalog[3] == pg.pre_outbox_catalog[3] | {(TABLE, True, True)}
        assert set(c.scalars(text("SELECT policyname FROM pg_policies WHERE tablename='controlled_outbox'"))) == {
            "outbox_read", "outbox_worker_ceiling", "outbox_owner_authority", "outbox_owner_ceiling_authority", "outbox_migration_maintenance"}
        assert c.scalar(text("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='controlled_outbox'::regclass")) == "ap_employee_migration"
        owner = c.scalar(text("SELECT oid FROM pg_roles WHERE rolname='ap_employee_execution_owner'"))
        worker = c.scalar(text("SELECT oid FROM pg_roles WHERE rolname='ap_employee_worker'"))
        functions = c.execute(text("SELECT oid,proname,prosecdef,provolatile,proparallel,proconfig,proowner FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace")).all()
        assert len(functions) == 31
        for f in functions:
            if f.proname not in PUBLIC | INTERNAL:
                assert c.scalar(text("SELECT pg_get_functiondef(:oid)"), {"oid": f.oid}) == pg.pre_outbox_functions[f.proname]
                continue
            assert tuple(f[2:]) == (f.proname in PUBLIC, "v", "u", ["search_path=pg_catalog, ap_execution, pg_temp"], owner)
            assert set(c.execute(text("SELECT grantee,privilege_type,is_grantable FROM aclexplode((SELECT proacl FROM pg_proc WHERE oid=:oid))"), {"oid": f.oid})) == {(owner, "EXECUTE", False)} | ({(worker, "EXECUTE", False)} if f.proname in PUBLIC else set())
        acl = set(c.execute(text("SELECT pg_get_userbyid(grantee),privilege_type,is_grantable FROM aclexplode((SELECT relacl FROM pg_class WHERE oid='controlled_outbox'::regclass)) WHERE grantee<>(SELECT oid FROM pg_roles WHERE rolname='ap_employee_migration')")))
        assert acl == {("ap_employee_worker", "SELECT", False), ("ap_employee_user", "SELECT", False), ("ap_employee_execution_owner", "SELECT", False), ("ap_employee_execution_owner", "INSERT", False)}
        assert set(c.execute(text("SELECT col.attname,a.privilege_type,a.is_grantable FROM pg_attribute col,LATERAL aclexplode(col.attacl) a WHERE col.attrelid='controlled_outbox'::regclass AND a.grantee=:owner"), {"owner": owner})) == {
            (col, "UPDATE", False) for col in ("status", "next_attempt_at", "delivery_attempts", "claim_service_identity_id", "claim_transaction_id", "lease_token", "lease_expires_at", "acknowledged_run_id", "acknowledged_at", "failure_code", "updated_at")}
        assert {i["name"] for i in inspect(c).get_indexes(TABLE)} == {"uq_controlled_outbox_source", "ix_outbox_due", "ix_outbox_expired"}
        assert {x["name"] for x in inspect(c).get_check_constraints(TABLE)} == {"ck_outbox_kind", "ck_outbox_budget", "ck_outbox_failure", "ck_outbox_delivery", "ck_outbox_retry_state"}
    command.downgrade(pg.config, PREVIOUS)
    with pg.migration.connect() as c:
        assert _catalog(c) == pg.pre_outbox_catalog
        assert dict(c.execute(text("SELECT proname,pg_get_functiondef(oid) FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace")).all()) == pg.pre_outbox_functions
    command.upgrade(pg.config, HEAD)


@pytest.mark.parametrize("commit", [False, True])
def test_observation_and_intent_share_outer_commit(pg, work, monkeypatch, commit):
    step, execution_claim, _ = calculation_failure(pg, work, monkeypatch, commit=commit)
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        assert c.scalar(text("SELECT count(*) FROM controlled_outbox")) == int(commit)
    assert counts(pg, work)["controlled_failure_observations"] == int(commit)
    if commit:
        b = event(pg, work)
        assert b["source_run_id"] == execution_claim.run_id and b["job_id"] == step.job.id
        assert b["status"] == "PENDING" and b["delivery_attempts"] == 0
        assert audit_counts(pg, work) == {"runtime.outbox_created": 1}


@pytest.mark.parametrize("point", ["producer", "created_audit"])
def test_producer_failure_rolls_back_outer_observation(pg, work, monkeypatch, point):
    _write(pg, work, "UPDATE invoice_versions SET total='NaN' WHERE id=:id", id=work.version)
    step = _validation_step(pg, work, monkeypatch)
    claim = _claim(pg, work, monkeypatch)
    table = TABLE if point == "producer" else "audit_events"
    expression = "false" if point == "producer" else "event_type<>'runtime.outbox_created'"
    _write(pg, work, f"ALTER TABLE {table} ADD CONSTRAINT outbox_fixture_failure CHECK ({expression}) NOT VALID")
    try:
        with pytest.raises(ControlledExecutionError):
            _run(pg, work, monkeypatch, claim)
        assert counts(pg, work)["controlled_failure_observations"] == 0
        assert _state(pg, work, step)["job"][0] == "RUNNING"
        with pg.migration.connect() as c:
            _tenant(c, work.org)
            assert c.scalar(text("SELECT count(*) FROM controlled_outbox")) == 0
    finally:
        _write(pg, work, f"ALTER TABLE {table} DROP CONSTRAINT outbox_fixture_failure")


@pytest.mark.parametrize("decision", ["RETRY", "DEAD_LETTER"])
@pytest.mark.parametrize("commit", [False, True])
def test_consume_atomically_disposes_and_acknowledges(pg, work, monkeypatch, decision, commit):
    if decision == "RETRY":
        step = _accepted(pg, work); execution_claim = _claim(pg, work, monkeypatch)
        real_preparation_deadlock(pg, work, execution_claim, step.action.id)
    else:
        step, execution_claim, _ = calculation_failure(pg, work, monkeypatch)
    before = _state(pg, work, step)
    claim = delivery_claim(pg, monkeypatch)
    result = consume(pg, monkeypatch, claim, commit=commit)
    assert result["disposition"]["decision"] == decision
    assert event(pg, work)["status"] == ("DELIVERED" if commit else "CLAIMED")
    assert counts(pg, work)["controlled_failure_dispositions"] == int(commit)
    after = _state(pg, work, step)
    if not commit:
        for key in ("action", "task", "work", "job", "runs"):
            assert after[key] == before[key]
    else:
        snapshot = complete_snapshot(pg, work)
        assert consume(pg, monkeypatch, claim) == result
        assert complete_snapshot(pg, work) == snapshot
        assert audit_counts(pg, work) == {"runtime.outbox_created": 1, "runtime.delivery_claimed": 1, "runtime.delivery_acknowledged": 1}
        assert after["job"][1] == before["job"][1]  # delivery never increments AP attempts


@pytest.mark.parametrize("label", ["a2", "b", "unmapped"])
def test_other_principal_cannot_consume_live_claim(pg, work, monkeypatch, label):
    calculation_failure(pg, work, monkeypatch)
    claim = delivery_claim(pg, monkeypatch)
    with pytest.raises((DBAPIError, TenantContextBindingError)):
        consume(pg, monkeypatch, claim, label=label)
    assert event(pg, work)["status"] == "CLAIMED"
    assert counts(pg, work)["controlled_failure_dispositions"] == 0


@pytest.mark.parametrize("label", ["A", "A2"])
def test_first_claim_race_uses_separate_connections(pg, work, monkeypatch, label):
    calculation_failure(pg, work, monkeypatch)
    ready = Barrier(3)
    def run():
        with pg.engines[f"TEST_WORKER_{label}_DATABASE_URL"].begin() as c:
            pid = c.scalar(text("SELECT pg_backend_pid()")); ready.wait(timeout=5)
            return pid, c.scalar(text("SELECT ap_execution.claim_outbox(60)"))
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(run) for _ in range(2)]; ready.wait(timeout=5)
        result = [f.result(timeout=10) for f in futures]
    assert result[0][0] != result[1][0]
    assert sum(r[1] is not None for r in result) == 1
    assert event(pg, work)["delivery_attempts"] == 1
    assert audit_counts(pg, work)["runtime.delivery_claimed"] == 1


@pytest.mark.parametrize("decision", ["RETRY", "DEAD_LETTER"])
def test_simultaneous_consumption_singleton_disposition_and_audits(pg, work, monkeypatch, decision):
    if decision == "RETRY":
        step = _accepted(pg, work); ex = _claim(pg, work, monkeypatch)
        real_preparation_deadlock(pg, work, ex, step.action.id)
    else:
        step, _, _ = calculation_failure(pg, work, monkeypatch)
    claim = delivery_claim(pg, monkeypatch)
    ready = Barrier(3)
    def run():
        with pg.engines["TEST_WORKER_A_DATABASE_URL"].begin() as c:
            c.execute(text("SET LOCAL statement_timeout='15s'"))
            pid = c.scalar(text("SELECT pg_backend_pid()")); ready.wait(timeout=5)
            return pid, c.scalar(text("SELECT ap_execution.consume_outbox(:id,:attempt,:token)"), {"id": claim.id, "attempt": claim.delivery_attempts, "token": claim.lease_token})
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(run) for _ in range(2)]; ready.wait(timeout=5)
        results = [f.result(timeout=20) for f in futures]
    assert results[0][0] != results[1][0] and results[0][1] == results[1][1]
    assert results[0][1]["disposition"]["decision"] == decision
    assert counts(pg, work)["controlled_failure_dispositions"] == 1
    assert audit_counts(pg, work)["runtime.delivery_acknowledged"] == 1
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        assert c.scalar(text("SELECT count(*) FROM audit_events WHERE event_type=:e"), {"e": "employee.retry_scheduled" if decision == "RETRY" else "employee.dead_letter_disposition"}) == 1


def test_expiry_reclaim_backoff_budget_is_separate_from_ap_authority(pg, work, monkeypatch):
    step, _, _ = calculation_failure(pg, work, monkeypatch)
    before = _state(pg, work, step)
    for attempt in (1, 2, 3):
        claim = delivery_claim(pg, monkeypatch, "a2" if attempt == 2 else "a")
        assert claim.delivery_attempts == attempt
        expire_delivery(pg, work)
        with pytest.raises(DBAPIError):consume(pg, monkeypatch, claim, "a2" if attempt == 2 else "a")
        with _session(pg, monkeypatch, "a2") as db:
            recovered = recover_outbox(db); db.commit()
        assert recovered["status"] == ("PENDING" if attempt < 3 else "QUARANTINED")
        assert counts(pg, work)["controlled_failure_dispositions"] == 0
        if attempt < 3:
            b = event(pg, work)
            assert (b["next_attempt_at"] - b["updated_at"]).total_seconds() == (30 if attempt == 1 else 60)
            assert delivery_claim(pg, monkeypatch) is None
            due(pg, work)
    after = _state(pg, work, step)
    for key in ("action", "task", "work", "job", "runs"):
        assert after[key] == before[key]
    assert delivery_claim(pg, monkeypatch) is None
    assert audit_counts(pg, work)["runtime.delivery_quarantined"] == 1


@pytest.mark.parametrize("expired", [False, True])
def test_existing_disposition_is_reconciled_without_duplicate_effect(pg, work, monkeypatch, expired):
    step, _, observation = calculation_failure(pg, work, monkeypatch)
    claim = delivery_claim(pg, monkeypatch)
    disposition = dispose(pg, monkeypatch, observation, label="a2")
    snapshot = _state(pg, work, step)
    if expired:
        expire_delivery(pg, work)
        with _session(pg, monkeypatch, "a2") as db:
            assert recover_outbox(db)["status"] == "DELIVERED"; db.commit()
    else:
        assert consume(pg, monkeypatch, claim)["disposition"] == disposition
    after = _state(pg, work, step)
    for key in ("action", "task", "work", "job", "runs"):
        assert after[key] == snapshot[key]
    assert counts(pg, work)["controlled_failure_dispositions"] == 1


@pytest.mark.parametrize("table,expression", [(TABLE, "status<>'DELIVERED'"), ("audit_events", "event_type<>'runtime.delivery_acknowledged'"), ("employee_actions", "status<>'FAILED'")])
def test_ack_projection_or_audit_failure_rolls_back_both(pg, work, monkeypatch, table, expression):
    step, _, _ = calculation_failure(pg, work, monkeypatch)
    claim = delivery_claim(pg, monkeypatch); before = _state(pg, work, step)
    _write(pg, work, f"ALTER TABLE {table} ADD CONSTRAINT fixture_ack_failure CHECK ({expression}) NOT VALID")
    try:
        with pytest.raises(DBAPIError):consume(pg, monkeypatch, claim)
        assert counts(pg, work)["controlled_failure_dispositions"] == 0
        assert event(pg, work)["status"] == "CLAIMED"
        assert _state(pg, work, step) == before
    finally:
        _write(pg, work, f"ALTER TABLE {table} DROP CONSTRAINT fixture_ack_failure")


@pytest.mark.parametrize("role", ["TEST_WORKER_A_DATABASE_URL", "TEST_RUNTIME_DATABASE_URL"])
@pytest.mark.parametrize("sql", ["INSERT INTO controlled_outbox(id) VALUES(gen_random_uuid())", "UPDATE controlled_outbox SET status='DELIVERED'", "UPDATE controlled_outbox SET delivery_attempts=0", "UPDATE controlled_outbox SET organization_id=gen_random_uuid()", "UPDATE controlled_outbox SET source_run_id=gen_random_uuid()", "UPDATE controlled_outbox SET event_version=2", "UPDATE controlled_outbox SET lease_expires_at=clock_timestamp()", "UPDATE controlled_outbox SET status='PENDING'", "DELETE FROM controlled_outbox", "TRUNCATE controlled_outbox", "SELECT ap_execution.create_outbox_intent(gen_random_uuid(),true)"])
def test_direct_authority_attacks_denied(pg, work, monkeypatch, role, sql):
    calculation_failure(pg, work, monkeypatch)
    with pg.engines[role].connect() as c:
        with pytest.raises(DBAPIError):c.execute(text(sql))
    assert event(pg, work)["status"] == "PENDING"


def test_forged_guc_and_cross_tenant_reads_or_delivery_do_not_expand_identity(pg, work, monkeypatch):
    calculation_failure(pg, work, monkeypatch)
    b = event(pg, work)
    for label, forged in (("A", pg.ids["b"]), ("B", work.org), ("UNMAPPED", work.org)):
        with pg.engines[f"TEST_WORKER_{label}_DATABASE_URL"].connect() as c:
            with c.begin_nested():
                c.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(forged)})
                assert c.scalar(text("SELECT current_setting('app.current_organization_id')")) == str(forged)
                assert c.scalar(text("SELECT count(*) FROM controlled_outbox")) == 0
            if label != "A":
                with pytest.raises(DBAPIError):c.scalar(text("SELECT ap_execution.outbox_status(:id)"), {"id": b["id"]})
    with _session(pg, monkeypatch) as db:
        status = outbox_status(db)
        assert status["pending_due"] == 1 and status["oldest_due_seconds"] >= 0
        assert status["claimed"] == status["quarantined"] == status["delivery_attempts"] == 0


def test_claim_rollback_and_uncommitted_claim_cannot_consume(pg, work, monkeypatch):
    calculation_failure(pg, work, monkeypatch)
    with _session(pg, monkeypatch) as db:
        claim = claim_outbox(db)
        with pytest.raises(DBAPIError):consume_outbox(db, claim=claim)
        db.rollback()
    assert event(pg, work)["delivery_attempts"] == 0


def test_downgrade_refuses_protected_outbox_history(pg, work, monkeypatch):
    calculation_failure(pg, work, monkeypatch)
    before = event(pg, work)
    with pytest.raises(RuntimeError, match="protected outbox evidence"):
        command.downgrade(pg.config, PREVIOUS)
    assert event(pg, work) == before


@pytest.mark.parametrize("disposed", [False, True])
def test_existing_0026_observation_backfill(pg, work, monkeypatch, disposed):
    command.downgrade(pg.config, PREVIOUS)
    try:
        _, _, observation = calculation_failure(pg, work, monkeypatch)
        if disposed:dispose(pg, monkeypatch, observation)
        command.upgrade(pg.config, HEAD)
        with pg.migration.connect() as c:
            _tenant(c, work.org)
            assert c.scalar(text("SELECT count(*) FROM controlled_outbox")) == int(not disposed)
        if not disposed:
            claim = delivery_claim(pg, monkeypatch)
            assert consume(pg, monkeypatch, claim)["status"] == "DELIVERED"
    finally:
        command.upgrade(pg.config, HEAD)


def test_accepted_migration_sources_unchanged():
    files = [p for p in Path("alembic/versions").rglob("*") if p.is_file() and p.suffix in (".py", ".sql") and p.name.startswith(("0023", "0024", "0025", "0026"))]
    for path in files:
        accepted = subprocess.check_output(["git", "show", "88a5e41838deedc5a9713faefd23fb9fdfc4aa53:" + path.as_posix()])
        assert path.read_bytes().replace(b"\r\n", b"\n") == accepted.replace(b"\r\n", b"\n")


@pytest.mark.parametrize("kind", ["handled", "worker_report", "recovery"])
def test_other_origins_do_not_mint_outbox_intent(pg, work, monkeypatch, kind):
    _accepted(pg, work); claim = _claim(pg, work, monkeypatch)
    if kind == "handled":_run(pg, work, monkeypatch, claim)
    elif kind == "worker_report":
        with _session(pg, monkeypatch) as db:
            report_worker_diagnostic(db, claim=claim, code="EXECUTION_ERROR"); db.commit()
    else:
        _write(pg, work, "UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id", id=claim.job_id)
        with _session(pg, monkeypatch, "a2") as db:
            recover_next_expired_job(db, organization_id=work.org); db.commit()
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        assert c.scalar(text("SELECT count(*) FROM controlled_outbox")) == 0


def test_coherent_job_with_withheld_target_uses_existing_safe_disposition(pg, work, monkeypatch):
    step = _accepted(pg, work); claim = _claim(pg, work, monkeypatch)
    _write(pg, work, "UPDATE employee_actions SET action_version=99 WHERE id=:id", id=step.action.id)
    with _session(pg, monkeypatch) as db:
        observation = execute_claimed_employee_step(db, claim=claim)
        assert isinstance(observation, ObservedEmployeeFailure) and observation.target_binding == "WITHHELD_INTEGRITY"
        db.commit()
    before = _state(pg, work, step)
    result = consume(pg, monkeypatch, delivery_claim(pg, monkeypatch))
    assert result["disposition"]["projection_status"] == "WITHHELD_INTEGRITY"
    after = _state(pg, work, step)
    for key in ("action", "task", "work", "runs"):assert after[key] == before[key]


@pytest.mark.parametrize("field,value", [("status", "'UNKNOWN'"), ("delivery_attempts", "4"), ("event_version", "2"), ("claim_service_identity_id", "gen_random_uuid()"), ("acknowledged_run_id", "source_run_id"), ("status", "'DELIVERED'"), ("status", "'QUARANTINED'"), ("lease_expires_at", "clock_timestamp()"), ("claim_transaction_id", "pg_current_xact_id()"), ("failure_code", "'unbounded text'"), ("lease_token", "gen_random_uuid()")])
def test_null_safe_state_constraints_reject_impossible_combinations(pg, work, monkeypatch, field, value):
    calculation_failure(pg, work, monkeypatch)
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        c.execute(text("ALTER TABLE controlled_outbox DISABLE TRIGGER controlled_outbox_immutable"))
        with pytest.raises(DBAPIError):
            with c.begin_nested():c.execute(text(f"UPDATE controlled_outbox SET {field}={value}"))
        c.rollback()


@pytest.mark.parametrize("field,value", [("correlation_id", "gen_random_uuid()"), ("source_run_id", "gen_random_uuid()"), ("event_kind", "'OTHER'"), ("delivery_attempts", "0"), ("lease_expires_at", "clock_timestamp()")])
def test_owner_guard_rejects_identity_and_delivery_rewrites(pg, work, monkeypatch, field, value):
    calculation_failure(pg, work, monkeypatch); delivery_claim(pg, monkeypatch)
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        with pytest.raises(DBAPIError):c.execute(text(f"UPDATE controlled_outbox SET {field}={value}"))


@pytest.mark.parametrize("sql", ["SELECT ap_execution.claim_outbox(NULL)", "SELECT ap_execution.claim_outbox(0)", "SELECT ap_execution.claim_outbox(301)", "SELECT ap_execution.consume_outbox(NULL,1,gen_random_uuid())"])
def test_invalid_arguments_do_not_claim_or_dispose(pg, work, monkeypatch, sql):
    calculation_failure(pg, work, monkeypatch)
    with pg.engines["TEST_WORKER_A_DATABASE_URL"].connect() as c:
        with pytest.raises(DBAPIError):c.execute(text(sql))
    assert event(pg, work)["delivery_attempts"] == 0 and counts(pg, work)["controlled_failure_dispositions"] == 0


def test_final_fence_expiry_rolls_back_disposition_and_ack(pg, work, monkeypatch):
    step, _, _ = calculation_failure(pg, work, monkeypatch)
    claim = delivery_claim(pg, monkeypatch)
    with pg.migration.begin() as c:
        _tenant(c, work.org)
        c.execute(text("CREATE FUNCTION public.fixture_outbox_delay() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.event_type='runtime.delivery_acknowledged' THEN PERFORM pg_sleep(0.4); END IF; RETURN NEW; END $$"))
        c.execute(text("CREATE TRIGGER fixture_outbox_delay BEFORE INSERT ON audit_events FOR EACH ROW EXECUTE FUNCTION public.fixture_outbox_delay()"))
        c.execute(text("ALTER TABLE controlled_outbox DISABLE TRIGGER controlled_outbox_immutable"))
        c.execute(text("UPDATE controlled_outbox SET lease_expires_at=clock_timestamp()+interval '0.2 seconds'"))
        c.execute(text("ALTER TABLE controlled_outbox ENABLE TRIGGER controlled_outbox_immutable"))
    before = _state(pg, work, step)
    try:
        with pytest.raises(DBAPIError, match="OUTBOX_FENCE"):consume(pg, monkeypatch, claim)
        assert _state(pg, work, step) == before
        assert event(pg, work)["status"] == "CLAIMED" and counts(pg, work)["controlled_failure_dispositions"] == 0
    finally:
        _write(pg, work, "DROP TRIGGER fixture_outbox_delay ON audit_events")
        _write(pg, work, "DROP FUNCTION public.fixture_outbox_delay()")


def test_consumer_waits_on_job_without_holding_outbox_lock(pg, work, monkeypatch):
    calculation_failure(pg, work, monkeypatch); claim = delivery_claim(pg, monkeypatch)
    ready = Barrier(3); pids = []
    def run():
        with pg.engines["TEST_WORKER_A_DATABASE_URL"].begin() as c:
            c.execute(text("SET LOCAL statement_timeout='15s'"))
            pids.append(c.scalar(text("SELECT pg_backend_pid()"))); ready.wait(timeout=5)
            return c.scalar(text("SELECT ap_execution.consume_outbox(:id,:attempt,:token)"), {"id": claim.id, "attempt": claim.delivery_attempts, "token": claim.lease_token})
    with ThreadPoolExecutor(2) as pool, pg.migration.connect() as blocker:
        _tenant(blocker, work.org)
        blocker.execute(text("SELECT id FROM background_jobs WHERE id=:id FOR UPDATE"), {"id": claim.job_id})
        futures = [pool.submit(run) for _ in range(2)]; ready.wait(timeout=5)
        try:
            with pg.migration.connect() as watcher:
                deadline = monotonic()+5
                while monotonic()<deadline:
                    if watcher.scalar(text("SELECT count(DISTINCT pid) FROM pg_locks WHERE pid IN (:a,:b) AND NOT granted"), {"a": pids[0], "b": pids[1]}) == 2:break
                    sleep(.01)
                else:raise AssertionError("Both consumers must reach the Job fence")
            blocker.execute(text("SELECT id FROM controlled_outbox WHERE id=:id FOR UPDATE NOWAIT"), {"id": claim.id})
        finally:blocker.rollback()
        results = [f.result(timeout=20) for f in futures]
    assert results[0] == results[1] and audit_counts(pg, work)["runtime.delivery_acknowledged"] == 1


def test_competing_recoverers_are_idempotent_and_stale_claim_cannot_ack(pg, work, monkeypatch):
    calculation_failure(pg, work, monkeypatch); claim = delivery_claim(pg, monkeypatch)
    expire_delivery(pg, work); ready = Barrier(3)
    def run(label):
        with pg.engines[f"TEST_WORKER_{label}_DATABASE_URL"].begin() as c:
            ready.wait(timeout=5)
            return c.scalar(text("SELECT ap_execution.recover_outbox()"))
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(run, label) for label in ("A", "A2")]; ready.wait(timeout=5)
        results = [f.result(timeout=10) for f in futures]
    assert sum(r is not None for r in results) == 1
    assert audit_counts(pg, work)["runtime.delivery_retry"] == 1
    due(pg, work); second = delivery_claim(pg, monkeypatch, "a2")
    with pytest.raises(DBAPIError):consume(pg, monkeypatch, claim)
    assert consume(pg, monkeypatch, second, "a2")["status"] == "DELIVERED"


def test_recovery_and_expired_consumer_cannot_project_twice(pg, work, monkeypatch):
    calculation_failure(pg, work, monkeypatch); claim = delivery_claim(pg, monkeypatch)
    expire_delivery(pg, work); ready = Barrier(3)
    def run(recover):
        with pg.engines["TEST_WORKER_A_DATABASE_URL"].connect() as c:
            ready.wait(timeout=5)
            try:
                result = c.scalar(text("SELECT ap_execution.recover_outbox()") if recover else text("SELECT ap_execution.consume_outbox(:id,:attempt,:token)"), {"id": claim.id, "attempt": claim.delivery_attempts, "token": claim.lease_token})
                c.commit();return result
            except DBAPIError:
                c.rollback()
                if recover:raise
                return "FENCED"
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(run, True); b = pool.submit(run, False); ready.wait(timeout=5)
        assert a.result(timeout=10)["status"] == "PENDING" and b.result(timeout=10) == "FENCED"
    assert counts(pg, work)["controlled_failure_dispositions"] == 0


def test_corrupt_historical_source_aborts_upgrade_without_certifying(pg, work, monkeypatch):
    command.downgrade(pg.config, PREVIOUS)
    _, claim, _ = calculation_failure(pg, work, monkeypatch)
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        original = c.scalar(text("SELECT metadata FROM audit_events WHERE entity_id=:id AND event_type='employee.failure_observed'"), {"id": claim.run_id})
    _write(pg, work, "UPDATE audit_events SET metadata='{}' WHERE entity_id=:id AND event_type='employee.failure_observed'", id=claim.run_id)
    try:
        with pytest.raises(DBAPIError, match="OUTBOX_SOURCE_INTEGRITY"):command.upgrade(pg.config, HEAD)
        with pg.migration.connect() as c:
            assert c.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS
            assert c.scalar(text("SELECT to_regclass('controlled_outbox')")) is None
    finally:
        import json
        _write(pg, work, "UPDATE audit_events SET metadata=CAST(:data AS json) WHERE entity_id=:id AND event_type='employee.failure_observed'", id=claim.run_id, data=json.dumps(original))
        command.upgrade(pg.config, HEAD)


@pytest.mark.parametrize("contamination", ["worker_dml", "worker_extra_select", "public_execute", "owner_create"])
def test_0027_refuses_contaminated_baseline(pg, contamination):
    command.downgrade(pg.config, PREVIOUS)
    sql, undo = {
        "worker_dml": ("GRANT UPDATE(status) ON ap_tasks TO ap_employee_worker", "REVOKE UPDATE(status) ON ap_tasks FROM ap_employee_worker"),
        "worker_extra_select": ("GRANT SELECT ON vendors TO ap_employee_worker", "REVOKE SELECT ON vendors FROM ap_employee_worker; GRANT SELECT(id,organization_id) ON vendors TO ap_employee_worker"),
        "public_execute": ("SET LOCAL ROLE ap_employee_execution_owner; GRANT EXECUTE ON FUNCTION ap_execution.observe_failure(uuid,uuid,text,text,text) TO PUBLIC", "SET LOCAL ROLE ap_employee_execution_owner; REVOKE EXECUTE ON FUNCTION ap_execution.observe_failure(uuid,uuid,text,text,text) FROM PUBLIC"),
        "owner_create": ("GRANT CREATE ON SCHEMA ap_execution TO ap_employee_execution_owner", "REVOKE CREATE ON SCHEMA ap_execution FROM ap_employee_execution_owner"),
    }[contamination]
    try:
        with pg.migration.begin() as c:c.execute(text(sql))
        with pytest.raises(RuntimeError, match="contaminated|exact accepted"):command.upgrade(pg.config, HEAD)
        with pg.migration.connect() as c:
            assert c.scalar(text("SELECT version_num FROM alembic_version")) == PREVIOUS
            assert c.scalar(text("SELECT to_regclass('controlled_outbox')")) is None
    finally:
        with pg.migration.begin() as c:c.execute(text(undo))
        command.upgrade(pg.config, HEAD)


def test_claim_audit_retains_lease_provenance_after_recovery(pg, work, monkeypatch):
    calculation_failure(pg, work, monkeypatch)
    claim = delivery_claim(pg, monkeypatch)
    expire_delivery(pg, work)
    with _session(pg, monkeypatch, "a2") as db:
        recover_outbox(db); db.commit()
    with pg.migration.connect() as c:
        _tenant(c, work.org)
        rows = c.execute(text("SELECT actor_user_id,actor_service_identity_id,actor_employee_id,event_type,metadata FROM audit_events WHERE entity_id=:id ORDER BY occurred_at,id"), {"id": claim.id}).all()
    by_type = {r.event_type: r for r in rows}
    claimed = by_type["runtime.delivery_claimed"]
    assert claimed.actor_user_id is None and claimed.actor_employee_id is None and claimed.actor_service_identity_id == pg.ids["service_a"]
    assert claimed.metadata["lease_expires_at"] is not None and claimed.metadata["claim_transaction_id"] is not None
    assert claimed.metadata["delivery_attempt"] == 1 and claimed.metadata["claim_service_identity_id"] == str(pg.ids["service_a"])
    assert by_type["runtime.delivery_retry"].actor_service_identity_id == pg.ids["service_a2"]
    assert by_type["runtime.delivery_retry"].metadata["source_run_id"] == str(claim.source_run_id)


@pytest.mark.parametrize("interface", ["sql", "adapter"])
@pytest.mark.parametrize("restriction", ["absent", "empty", "equal", "different", "malformed"])
@pytest.mark.parametrize("operation", ["claim", "consume", "recover", "status", "status_event"])
def test_outbox_tenant_narrowing(pg, work, monkeypatch, interface, restriction, operation):
    """The same authenticated A must retain caller narrowing at every boundary.

    Raw SQL proves database enforcement; the adapter independently must preserve
    the restriction across its own bootstrap. Rejections preserve ALL durable
    business/history/audit state, not just the delivery status.
    """
    calculation_failure(pg, work, monkeypatch)
    claim = delivery_claim(pg, monkeypatch) if operation in ("consume", "recover") else None
    if operation == "recover":
        expire_delivery(pg, work)
    before = dict(event(pg, work))
    history = complete_snapshot(pg, work)
    value = {"absent": None, "empty": "", "equal": str(work.org),
             "different": str(pg.ids["b"]), "malformed": "not-a-uuid"}[restriction]
    rejected = restriction in ("different", "malformed")

    def invoke(db):
        if interface == "adapter":
            if operation == "claim":return claim_outbox(db)
            if operation == "consume":return consume_outbox(db, claim=claim)
            if operation == "recover":return recover_outbox(db)
            return outbox_status(db, event_id=before["id"] if operation == "status_event" else None)
        sql, params = {
            "claim": ("SELECT ap_execution.claim_outbox()", {}),
            "consume": ("SELECT ap_execution.consume_outbox(:id,:attempt,:token)",
                        {"id": before["id"], "attempt": before["delivery_attempts"], "token": before["lease_token"]}),
            "recover": ("SELECT ap_execution.recover_outbox()", {}),
            "status": ("SELECT ap_execution.outbox_status()", {}),
            "status_event": ("SELECT ap_execution.outbox_status(:id)", {"id": before["id"]}),
        }[operation]
        return db.scalar(text(sql), params)

    # Ensure 'absent' really starts without a GUC, rather than merely inheriting
    # a normalized tenant from a previously pooled backend. No other connection
    # is active here; process-like/race tests retain their separate connections.
    pg.engines["TEST_WORKER_A_DATABASE_URL"].dispose()
    with _session(pg, monkeypatch) as db:
        assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)")) is None
        assert db.scalar(text("SELECT session_user")) == "ap_employee_worker_test_a"
        if value is not None:
            db.execute(text("SELECT set_config('app.current_organization_id',:value,true)"), {"value": value})
        assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)")) == value
        if rejected:
            with pytest.raises(DBAPIError, match="OUTBOX_TENANT_RESTRICTION"):
                with db.begin_nested():
                    invoke(db)
            assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)")) == value
            db.rollback()
        else:
            result = invoke(db)
            db.commit()

    if rejected:
        assert dict(event(pg, work)) == before
        assert complete_snapshot(pg, work) == history
        # The denial must not consume/lease/ack/recover the event or emit an
        # audit. The same A with an explicitly matching restriction still works.
        with _session(pg, monkeypatch) as db:
            db.execute(text("SELECT set_config('app.current_organization_id',:value,true)"), {"value": str(work.org)})
            result = invoke(db)
            db.commit()

    if operation == "claim":
        assert result is not None
        assert event(pg, work)["status"] == "CLAIMED"
        assert event(pg, work)["delivery_attempts"] == 1
        assert audit_counts(pg, work)["runtime.delivery_claimed"] == 1
    elif operation == "consume":
        assert result["status"] == "DELIVERED"
        assert counts(pg, work)["controlled_failure_dispositions"] == 1
        assert audit_counts(pg, work)["runtime.delivery_acknowledged"] == 1
    elif operation == "recover":
        assert result["status"] == "PENDING" and result["delivery_attempts"] == 1
        assert result["lease_token"] is None
        assert audit_counts(pg, work)["runtime.delivery_retry"] == 1
    else:
        if operation == "status":
            assert result["pending_due"] == 1
        else:
            assert result["id"] == str(before["id"])
        assert dict(event(pg, work)) == before
        assert complete_snapshot(pg, work) == history


@pytest.mark.parametrize("restriction", ["different", "malformed"])
@pytest.mark.parametrize("operation", ["claim", "consume", "recover", "status", "status_event"])
def test_reused_session_savepoint_outbox_restriction(pg, work, monkeypatch, restriction, operation):
    calculation_failure(pg, work, monkeypatch)
    claim = delivery_claim(pg, monkeypatch) if operation in ("consume", "recover") else None
    if operation == "recover":
        expire_delivery(pg, work)
    before = dict(event(pg, work))
    history = complete_snapshot(pg, work)
    value = str(pg.ids["b"]) if restriction == "different" else "not-a-uuid"
    observed = []

    def began(_session, transaction, connection):
        if transaction.nested:
            observed.append(connection.scalar(text("SELECT current_setting('app.current_organization_id',true)")))

    def invoke(db):
        if operation == "claim":return claim_outbox(db)
        if operation == "consume":return consume_outbox(db, claim=claim)
        if operation == "recover":return recover_outbox(db)
        return outbox_status(db, event_id=before["id"] if operation == "status_event" else None)

    with _session(pg, monkeypatch) as db:
        # Exact reviewer sequence: prime validated Session context, narrow in
        # the outer transaction, then let the adapter's FIRST query initialize
        # the savepoint. Do not pre-initialize it with a test capture query.
        outbox_status(db)
        assert validated_tenant_context(db) == work.org
        db.execute(text("SELECT set_config('app.current_organization_id',:value,true)"), {"value": value})
        assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)")) == value
        sa_event.listen(db, "after_begin", began)
        try:
            with pytest.raises(DBAPIError, match="OUTBOX_TENANT_RESTRICTION"):
                with db.begin_nested():
                    invoke(db)
            assert observed == [value]
            assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)")) == value
            db.commit()
        finally:
            sa_event.remove(db, "after_begin", began)

        assert dict(event(pg, work)) == before
        assert complete_snapshot(pg, work) == history
        # Reuse the SAME Session after the denial/outer commit. A correctly
        # scoped request must still succeed, without a replacement intent.
        db.execute(text("SELECT set_config('app.current_organization_id',:value,true)"), {"value": str(work.org)})
        with db.begin_nested():
            result = invoke(db)
        db.commit()

    current = event(pg, work)
    if operation == "claim":
        assert result.id == before["id"] and current["status"] == "CLAIMED"
        assert current["delivery_attempts"] == 1
        assert current["lease_token"] is not None and current["lease_expires_at"] is not None
        assert audit_counts(pg, work)["runtime.delivery_claimed"] == 1
    elif operation == "consume":
        assert result["status"] == "DELIVERED"
        assert counts(pg, work)["controlled_failure_dispositions"] == 1
        assert audit_counts(pg, work)["runtime.delivery_acknowledged"] == 1
    elif operation == "recover":
        assert result["status"] == "PENDING" and result["delivery_attempts"] == 1
        assert current["lease_token"] is None
        assert audit_counts(pg, work)["runtime.delivery_retry"] == 1
    else:
        if operation == "status":assert result["pending_due"] == 1
        else:assert result["id"] == str(before["id"])
        assert dict(current) == before
        assert complete_snapshot(pg, work) == history


@pytest.mark.parametrize("actor", ["worker", "runtime"])
@pytest.mark.parametrize("boundary", ["commit", "rollback"])
def test_outer_transaction_restores_validated_context(pg, work, monkeypatch, actor, boundary):
    key = "TEST_WORKER_A_DATABASE_URL" if actor == "worker" else "TEST_RUNTIME_DATABASE_URL"
    context = _session(pg, monkeypatch) if actor == "worker" else Session(pg.engines[key])
    # Hold the physical Connection across Session transaction boundaries so we
    # can inspect the vanished SET LOCAL before the next Session hook restores it.
    with pg.engines[key].connect() as connection, context as db:
        db.bind = connection
        if actor == "worker":outbox_status(db)
        else:establish_validated_tenant_context(db, work.org)
        assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)")) == str(work.org)
        getattr(db, boundary)()
        assert not connection.in_transaction()
        assert connection.scalar(text("SELECT current_setting('app.current_organization_id',true)")) in (None, "")
        connection.rollback()
        # No explicit rebinding or outbox operation: the new OUTER hook alone
        # restores the trusted context and tenant-scoped visibility.
        assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)")) == str(work.org)
        assert not db.get_transaction().nested
        assert validated_tenant_context(db) == work.org
        assert db.scalar(text("SELECT count(*) FROM ap_work_items WHERE id=:id"), {"id": work.work}) == 1
        if actor == "runtime":
            with pytest.raises(TenantContextBindingError):
                establish_validated_tenant_context(db, pg.ids["b"])


@pytest.mark.parametrize("actor", ["worker", "runtime"])
@pytest.mark.parametrize("restriction", ["equal", "empty", "reset", "different", "malformed"])
def test_nested_transaction_preserves_current_restriction(pg, work, monkeypatch, actor, restriction):
    context = _session(pg, monkeypatch) if actor == "worker" else Session(pg.engines["TEST_RUNTIME_DATABASE_URL"])
    value = {"equal": str(work.org), "empty": "", "reset": "",
             "different": str(pg.ids["b"]), "malformed": "not-a-uuid"}[restriction]
    with context as db:
        if actor == "worker":outbox_status(db)
        else:establish_validated_tenant_context(db, work.org)
        if restriction == "reset":
            # Once a custom GUC has been initialized, RESET represents its
            # unset/default state as empty text inside this transaction.
            db.execute(text("RESET app.current_organization_id"))
        else:
            db.execute(text("SELECT set_config('app.current_organization_id',:value,true)"), {"value": value})
        assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)")) == value
        with db.begin_nested():
            assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)")) == value
            assert db.get_nested_transaction().nested
            assert validated_tenant_context(db) == work.org
            if actor == "worker":
                # Authenticated ServiceIdentity discovery never comes from the
                # narrowed/malformed GUC, and cannot expose another identity.
                assert db.scalar(text("SELECT count(*) FROM service_identities WHERE database_role_name=session_user")) == 1
                assert db.scalar(text("SELECT count(*) FROM service_identities WHERE database_role_name<>session_user")) == 0
            if restriction == "malformed":
                with pytest.raises(DBAPIError):
                    with db.begin_nested():
                        db.scalar(text("SELECT count(*) FROM ap_work_items WHERE id=:id"), {"id": work.work})
            else:
                assert db.scalar(text("SELECT count(*) FROM ap_work_items WHERE id=:id"), {"id": work.work}) == int(restriction == "equal")
                if actor == "worker" and restriction == "different":
                    assert db.scalar(text("SELECT count(*) FROM employees WHERE organization_id=:id"), {"id": pg.ids["b"]}) == 0
        assert db.scalar(text("SELECT current_setting('app.current_organization_id',true)")) == value
