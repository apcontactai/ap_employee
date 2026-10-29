"""One authenticated tenant, one in-flight claim; run with python -m app.worker.

PostgreSQL owns all execution decisions. This process owns transaction commits,
connections and diagnostics. Failure disposition belongs to maintenance/outbox.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import json
import logging
import random
import signal
from threading import Event, Lock, Timer
from typing import TYPE_CHECKING, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.domain.registered_employee_actions import ACTION_DEFINITIONS

if TYPE_CHECKING:
    from app.services.background_job_claims import ClaimedJob


def _load_runtime_dependencies() -> None:
    # These services transitively import app.db.session, which eagerly loads
    # shared settings. Keep that graph inside main's bounded startup boundary.
    global bind_configured_worker_context, JOB_DEFINITIONS, JobType, claim_next_job
    global ControlledExecutionError, ObservedEmployeeFailure
    global execute_claimed_employee_step, reconcile_employee_step
    from app.db.session import bind_configured_worker_context
    from app.services.background_jobs import JOB_DEFINITIONS, JobType
    from app.services.background_job_claims import claim_next_job
    from app.services.controlled_employee_execution import (
        ControlledExecutionError, ObservedEmployeeFailure,
        execute_claimed_employee_step, reconcile_employee_step,
    )


class WorkerStartupError(RuntimeError):
    """Bounded configuration/identity/schema failure; never AP failure truth."""


class _ClaimReconciliation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result_kind: Literal["LIVE_CLAIM", "EXPIRED_CLAIM"]
    job_id: UUID
    run_id: UUID


class _HandledReconciliation(_ClaimReconciliation):
    result_kind: Literal["HANDLED"]
    gate_decision: Literal["ALLOWED", "DENIED", "STALE"]


class _DisposedReconciliation(BaseModel):
    """0026 returns its disposition row, deliberately without job_id."""
    model_config = ConfigDict(extra="forbid")
    result_kind: Literal["DISPOSED"]
    run_id: UUID
    organization_id: UUID
    service_identity_id: UUID
    transaction_id: str = Field(pattern=r"^[0-9]+$")
    decided_at: datetime
    policy_version: Literal[1]
    decision: Literal["RETRY", "DEAD_LETTER"]
    retry_at: datetime | None
    projection_status: Literal["NOT_APPLICABLE", "APPLIED", "WITHHELD_INTEGRITY"]
    reason: Literal["PREPARATION_DEADLOCK", "RETRY_BUDGET_EXHAUSTED", "TERMINAL_DATABASE_FAILURE", "LEASE_EXPIRED"]
    projected_action_id: UUID | None
    audit_event_id: UUID
    projection_audit_event_id: UUID | None


class HealthState(str, Enum):
    STARTING = "STARTING"
    IDLE = "IDLE"
    EXECUTING = "EXECUTING"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    STOPPING = "STOPPING"
    FAILED = "FAILED"


@dataclass
class WorkerHealth:
    state: HealthState = HealthState.STARTING
    last_code: str = "STARTING"
    counts: dict[str, int] = field(default_factory=dict)


class ControlledWorker:
    _application_name_prefix = "ap_employee_worker:"

    def __init__(self) -> None:
        self.settings = get_settings()
        raw, self.expected_identity, self.expected_organization = self.settings.require_worker_configuration()
        # SQLAlchemy may accept whitespace in a parsed hostname. Reject it
        # before driver/DNS setup, which need not honor connect_timeout and can
        # otherwise turn malformed configuration into an unbounded startup.
        host = make_url(raw).host
        if host and any(character.isspace() or ord(character) < 32 or ord(character) == 127 for character in host):
            raise WorkerStartupError("WORKER_CONFIGURATION")
        if self.settings.worker_poll_max_seconds < self.settings.worker_poll_base_seconds:
            raise WorkerStartupError("WORKER_CONFIGURATION")
        _load_runtime_dependencies()
        self.instance_id = self.settings.worker_instance_id or uuid4()
        self.engine = create_engine(
            raw, isolation_level="READ COMMITTED", pool_size=1, max_overflow=0,
            pool_timeout=self.settings.worker_connect_timeout_seconds,
            pool_pre_ping=True, pool_recycle=300, hide_parameters=True,
            connect_args={"connect_timeout": self.settings.worker_connect_timeout_seconds,
                          "application_name": self._application_name_prefix + str(self.instance_id)},
        )
        self.sessions = sessionmaker(self.engine, expire_on_commit=False, autoflush=False)
        self.health = WorkerHealth()
        self.stop = Event()
        self._active_lock = Lock()
        self._active_connection = None
        self._shutdown_timer: Timer | None = None
        self._pending: ClaimedJob | None = None
        self._claim_commit_uncertain = False
        self._started = False
        self.log = logging.getLogger("ap_employee.worker")

    def _event(self, code: str, claim: ClaimedJob | None = None) -> None:
        self.health.last_code = code
        self.health.counts[code] = self.health.counts.get(code, 0) + 1
        record = {"event": code, "instance_id": str(self.instance_id), "state": self.health.state.value}
        if claim is not None:
            record.update(job_id=str(claim.job_id), run_id=str(claim.run_id), attempt=claim.attempt_number)
        self.log.info(json.dumps(record, sort_keys=True))

    def _bind(self, db: Session) -> UUID:
        # Read before bootstrap can normalize it. This is a restriction only;
        # accepted database functions still authenticate and gate independently.
        restriction = db.scalar(text("SELECT current_setting('app.current_organization_id',true)"))
        organization = bind_configured_worker_context(db)
        if restriction:
            db.execute(text("SELECT set_config('app.current_organization_id',:restriction,true)"),
                       {"restriction": restriction})
        identity = db.execute(text("SELECT id,organization_id FROM public.service_identities WHERE database_role_name=session_user AND status='ACTIVE' AND purpose='AP_WORK_ITEM_STEP'")).one_or_none()
        if (identity is None or tuple(identity) != (self.expected_identity, self.expected_organization)
                or organization != identity.organization_id):
            raise WorkerStartupError("WORKER_IDENTITY_CHANGED")
        if restriction:
            try:
                narrowed = UUID(restriction)
            except ValueError:
                raise WorkerStartupError("WORKER_TENANT_RESTRICTION") from None
            if narrowed != organization:
                raise WorkerStartupError("WORKER_TENANT_RESTRICTION")
        return organization

    def _prepare(self, db: Session) -> UUID:
        connection = db.connection()
        with self._active_lock:
            self._active_connection = connection.connection.driver_connection
        # Operational timeout, deliberately NOT trusted failure/retry evidence.
        db.execute(text("SET LOCAL statement_timeout='300s'"))
        db.execute(text("SET LOCAL search_path=pg_catalog,public,pg_temp"))
        return self._bind(db)

    def _release(self) -> None:
        with self._active_lock:
            self._active_connection = None

    def startup(self) -> None:
        definition = JOB_DEFINITIONS.get(JobType.AP_WORK_ITEM_STEP)
        if (set(ACTION_DEFINITIONS) != {("CHECK_DUPLICATE", 1), ("VALIDATE_INVOICE", 1)}
                or definition is None or (definition.payload_version, definition.max_attempts, definition.timeout_seconds) != (1, 3, 300)):
            raise WorkerStartupError("WORKER_REGISTRY")
        try:
            with self.sessions() as db:
                db.execute(text("SET TRANSACTION READ ONLY"))
                self._prepare(db)
                configured = make_url(self.settings.require_worker_configuration()[0])
                row = db.execute(text("SELECT current_database(),session_user,current_user,inet_server_port(),current_setting('transaction_isolation')")).one()
                if row != (configured.database, configured.username, configured.username, configured.port or 5432, "read committed"):
                    raise WorkerStartupError("WORKER_IDENTITY")
                flags = db.execute(text("SELECT rolcanlogin,rolinherit,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=session_user")).one()
                members = db.execute(text("SELECT g.rolname,m.admin_option,m.inherit_option,m.set_option FROM pg_auth_members m JOIN pg_roles g ON g.oid=m.roleid WHERE m.member=(SELECT oid FROM pg_roles WHERE rolname=session_user)")).all()
                if flags != (True, True, False, False, False, False, False) or members != [("ap_employee_worker", False, True, True)]:
                    raise WorkerStartupError("WORKER_ROLE")
                for role in ("ap_employee_worker", "ap_employee_execution_owner"):
                    if db.execute(text("SELECT rolcanlogin,rolinherit,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=:role"), {"role": role}).one_or_none() != (False,) * 7:
                        raise WorkerStartupError("WORKER_ROLE")
                if db.scalar(text("""SELECT has_schema_privilege(session_user,'public','CREATE')
                    OR has_schema_privilege(session_user,'ap_execution','CREATE')
                    OR has_database_privilege(session_user,current_database(),'CREATE')
                    OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                        WHERE n.nspname='public' AND c.relkind IN ('r','p')
                        AND (has_table_privilege(session_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE')
                            OR has_any_column_privilege(session_user,c.oid,'INSERT,UPDATE')))""")):
                    raise WorkerStartupError("WORKER_ROLE")
                # Catalog compatibility avoids granting workers Alembic-table
                # access. 0027's producer is mandatory for failure durability.
                for signature in ("claim_next_step(integer)", "execute_claimed_step(uuid,uuid,integer,text,uuid)", "reconcile_step(uuid,uuid)"):
                    valid = db.scalar(text("""SELECT p.prosecdef AND p.provolatile='v' AND p.proparallel='u'
                        AND pg_get_userbyid(p.proowner)='ap_employee_execution_owner'
                        AND p.proconfig=ARRAY['search_path=pg_catalog, ap_execution, pg_temp']
                        AND has_function_privilege(session_user,p.oid,'EXECUTE')
                        AND NOT EXISTS(SELECT 1 FROM aclexplode(p.proacl) a WHERE a.grantee=0)
                        FROM pg_proc p WHERE p.oid=to_regprocedure(:signature)"""), {"signature": "ap_execution." + signature})
                    if valid is not True:
                        raise WorkerStartupError("WORKER_SCHEMA")
                for table in ("service_identities", "background_jobs", "background_job_runs", "employee_actions", "ap_tasks", "ap_work_items", "controlled_step_executions", "controlled_failure_observations", "controlled_failure_dispositions", "controlled_outbox"):
                    valid = db.scalar(text("""SELECT relrowsecurity AND relforcerowsecurity
                        AND pg_get_userbyid(relowner)='ap_employee_migration'
                        AND NOT has_table_privilege(session_user,oid,'INSERT,UPDATE,DELETE,TRUNCATE')
                        FROM pg_class WHERE oid=to_regclass(:name)"""), {"name": "public." + table})
                    if valid is not True:
                        raise WorkerStartupError("WORKER_SCHEMA")
                if db.scalar(text("""SELECT count(*) FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
                    WHERE t.tgrelid=to_regclass('public.controlled_failure_observations')
                    AND t.tgname='controlled_failure_outbox' AND t.tgenabled='O'
                    AND p.oid=to_regprocedure('ap_execution.produce_failure_outbox()')
                    AND pg_get_userbyid(p.proowner)='ap_employee_execution_owner'
                    AND NOT p.prosecdef AND p.provolatile='v' AND p.proparallel='u'
                    AND p.proconfig=ARRAY['search_path=pg_catalog, ap_execution, pg_temp']""")) != 1:
                    raise WorkerStartupError("WORKER_SCHEMA")
                db.rollback()
            self._started = True
            self.health.state = HealthState.IDLE
            self._event("IDENTITY_VERIFIED")
        finally:
            self._release()

    def _reconcile(self, claim: ClaimedJob) -> str:
        with self.sessions() as db:
            try:
                self._prepare(db)
                result = reconcile_employee_step(db, claim=claim)
                db.commit()
            finally:
                self._release()
        models = {"HANDLED": _HandledReconciliation, "DISPOSED": _DisposedReconciliation,
                  "FAILURE_OBSERVED": ObservedEmployeeFailure,
                  "LIVE_CLAIM": _ClaimReconciliation, "EXPIRED_CLAIM": _ClaimReconciliation}
        kind = result.get("result_kind") if isinstance(result, dict) else None
        if not isinstance(kind, str) or kind not in models:
            raise WorkerStartupError("WORKER_RECONCILIATION")
        try:
            validated = models[kind].model_validate(result)
        except ValidationError:
            raise WorkerStartupError("WORKER_RECONCILIATION") from None
        if (validated.run_id != claim.run_id
                or (kind != "DISPOSED" and validated.job_id != claim.job_id)
                or (kind in {"DISPOSED", "FAILURE_OBSERVED"}
                    and validated.organization_id != claim.organization_id)):
            raise WorkerStartupError("WORKER_RECONCILIATION")
        self._event("RECONCILED_" + kind, claim)
        return kind

    def _execute(self, claim: ClaimedJob) -> str:
        self.health.state = HealthState.EXECUTING
        self._event("EXECUTION_STARTED", claim)
        with self.sessions() as db:
            try:
                self._prepare(db)
                result = execute_claimed_employee_step(db, claim=claim)
                db.commit()
            finally:
                self._release()
        kind = "FAILURE_OBSERVED" if isinstance(result, ObservedEmployeeFailure) else "HANDLED_" + result.gate_decision.value
        self._pending = None
        self.health.state = HealthState.STOPPING if self.stop.is_set() else HealthState.IDLE
        self._event(kind, claim)
        return kind

    def run_once(self) -> str:
        """One transaction sequence; no idle transaction survives this call."""
        if self.stop.is_set():
            return "STOPPING"
        if not self._started:
            self.startup()
        if self._pending is not None:
            claim = self._pending
            try:
                kind = self._reconcile(claim)
            except DBAPIError as error:
                # A claim COMMIT may have rolled back with no Run at all.
                # Forgetting an uncertain claim never writes failure truth.
                code = getattr(getattr(error.orig, "diag", None), "message_primary", None)
                if self._claim_commit_uncertain and code == "CONTROLLED_FENCE":
                    self._pending = None
                    return "CLAIM_NOT_COMMITTED"
                raise
            if kind == "LIVE_CLAIM" and self._claim_commit_uncertain:
                self._claim_commit_uncertain = False
                return self._execute(claim)
            self._pending = None
            return kind
        if self.stop.is_set():
            self.health.state = HealthState.STOPPING
            return "STOPPING"
        with self.sessions() as db:
            try:
                organization = self._prepare(db)
                # Preparation/reconnect can take time. Gate new work again at
                # the actual claim call; an existing committed claim may finish.
                if self.stop.is_set():
                    self.health.state = HealthState.STOPPING
                    db.rollback()
                    return "STOPPING"
                claim = claim_next_job(db, organization_id=organization, lease_owner=str(self.instance_id))
                self._pending = claim
                self._claim_commit_uncertain = claim is not None
                db.commit()
                self._claim_commit_uncertain = False
            finally:
                self._release()
        if claim is None:
            self.health.state = HealthState.IDLE
            self._event("NO_WORK")
            return "NO_WORK"
        self._event("CLAIM_COMMITTED", claim)
        return self._execute(claim)

    def run(self) -> int:
        delay = self.settings.worker_poll_base_seconds
        self._event("WORKER_STARTING")
        try:
            while not self.stop.is_set():
                reconnecting = self.health.state == HealthState.DATABASE_UNAVAILABLE
                try:
                    kind = self.run_once()
                    if reconnecting:
                        self._event("DATABASE_RECONNECTED")
                    self.health.state = HealthState.STOPPING if self.stop.is_set() else HealthState.IDLE
                    if kind not in {"NO_WORK", "LIVE_CLAIM", "EXPIRED_CLAIM", "CLAIM_NOT_COMMITTED"}:
                        delay = self.settings.worker_poll_base_seconds
                        continue
                except DBAPIError as error:
                    sqlstate = getattr(error.orig, "sqlstate", None)
                    if sqlstate is not None and (sqlstate.startswith("28") or sqlstate == "3D000"):
                        raise WorkerStartupError("WORKER_CONNECTION_CONFIGURATION") from None
                    if not (error.connection_invalidated or error.orig.__class__.__name__ in {"OperationalError", "InterfaceError"}):
                        raise WorkerStartupError("WORKER_DATABASE_CONTRACT") from None
                    self.health.state = HealthState.DATABASE_UNAVAILABLE
                    self._started = False
                    self._event("DATABASE_UNAVAILABLE", self._pending)
                except ControlledExecutionError:
                    # Includes an adapter-wrapped disconnect. Reconcile in a
                    # fresh transaction on the next iteration; never report AP
                    # failure or run disposition from this Python exception.
                    self._started = False
                    self._event("EXECUTION_UNCERTAIN", self._pending)
                wait = min(self.settings.worker_poll_max_seconds,
                           delay * (1 + random.uniform(0, self.settings.worker_poll_jitter_fraction)))
                self.stop.wait(wait)
                delay = min(self.settings.worker_poll_max_seconds, delay * 2)
            return 0
        except Exception:
            self.health.state = HealthState.FAILED
            self._event("WORKER_FATAL", self._pending)
            return 1
        finally:
            self.close()

    def request_stop(self) -> None:
        if self.stop.is_set():
            return
        self.stop.set()
        self.health.state = HealthState.STOPPING
        self._event("SHUTDOWN_REQUESTED", self._pending)
        self._shutdown_timer = Timer(self.settings.worker_shutdown_grace_seconds, self._cancel_active)
        self._shutdown_timer.daemon = True
        self._shutdown_timer.start()

    def _cancel_active(self) -> None:
        with self._active_lock:
            connection = self._active_connection
        if connection is not None:
            try:
                connection.cancel()
                self._event("SHUTDOWN_QUERY_CANCELLED", self._pending)
            except Exception:
                self._event("SHUTDOWN_CANCEL_UNAVAILABLE", self._pending)

    def close(self) -> None:
        if self._shutdown_timer is not None:
            self._shutdown_timer.cancel()
        self.engine.dispose()
        if self.health.state != HealthState.FAILED:
            self.health.state = HealthState.STOPPING
        self._event("WORKER_STOPPED")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        worker = ControlledWorker()
    except Exception:
        logging.getLogger("ap_employee.worker").error('{"event":"WORKER_CONFIGURATION_INVALID"}')
        return 1
    previous = {}
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            previous[sig] = signal.signal(sig, lambda *_: worker.request_stop())
    try:
        return worker.run()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    raise SystemExit(main())
