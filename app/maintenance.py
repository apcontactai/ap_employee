"""Tenant-scoped recovery and fixed internal delivery; python -m app.maintenance.

Each protected operation owns a fresh, caller-committed transaction. Advisory
locks reduce competing scans; they confer no execution or disposition authority.
"""
from __future__ import annotations

from enum import Enum
from hashlib import sha256
import json
import logging
import random
import signal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.worker import ControlledWorker, WorkerStartupError, _DisposedReconciliation


def _load_dependencies() -> None:
    # Like the worker, contain settings-dependent imports inside construction.
    global recover_next_expired_job, claim_outbox, consume_outbox, recover_outbox
    global outbox_status, OutboxClaim
    from app.services.background_job_recovery import recover_next_expired_job
    from app.services.controlled_outbox import (
        OutboxClaim, claim_outbox, consume_outbox, recover_outbox, outbox_status,
    )


class Responsibility(str, Enum):
    EXECUTION_RECOVERY = "CONTROLLED_EXECUTION_RECOVERY"
    OUTBOX_RECOVERY = "CONTROLLED_OUTBOX_RECOVERY"
    OUTBOX_DISPATCH = "CONTROLLED_OUTBOX_DISPATCH"


class MaintenanceState(str, Enum):
    STARTING = "STARTING"
    IDLE = "IDLE"
    RECOVERING_EXECUTION = "RECOVERING_EXECUTION"
    RECOVERING_OUTBOX = "RECOVERING_OUTBOX"
    DISPATCHING_OUTBOX = "DISPATCHING_OUTBOX"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    STOPPING = "STOPPING"
    FAILED = "FAILED"


class _DeliveryState(BaseModel):
    """Reference-only validation of accepted database delivery results."""
    model_config = ConfigDict(extra="ignore")
    id: UUID
    organization_id: UUID
    source_run_id: UUID
    job_id: UUID
    event_kind: Literal["CONTROLLED_FAILURE_DISPOSITION_REQUIRED"]
    event_version: Literal[1]
    status: Literal["PENDING", "CLAIMED", "DELIVERED", "QUARANTINED"]
    delivery_attempts: int = Field(ge=0, le=3)
    acknowledged_run_id: UUID | None
    claim_service_identity_id: UUID | None
    lease_token: UUID | None


class MaintenanceRuntime(ControlledWorker):
    """One fixed worker LOGIN/tenant/pool; no AP execution or planning loop.

Existing WORKER_* bounds configure both process types. A pass handles at most
one execution recovery, one delivery recovery and one claimed delivery. The
round-robin starting responsibility rotates; no transaction spans polling.
"""
    _application_name_prefix = "ap_employee_maintenance:"

    def __init__(self) -> None:
        super().__init__()
        _load_dependencies()
        self.log = logging.getLogger("ap_employee.maintenance")
        self.health.state = MaintenanceState.STARTING
        self._delivery: OutboxClaim | None = None
        self._responsibility: Responsibility | None = None
        self._cursor = 0

    def _event(self, code, claim=None) -> None:
        self.health.last_code = code
        self.health.counts[code] = self.health.counts.get(code, 0) + 1
        record = {"event": code, "instance_id": str(self.instance_id), "state": self.health.state.value}
        if self._responsibility is not None:
            record["responsibility"] = self._responsibility.value
        item = claim if claim is not None else self._delivery
        if item is not None:
            record.update(job_id=str(item.job_id))
            if isinstance(item, (OutboxClaim, _DeliveryState)):
                record.update(outbox_id=str(item.id), run_id=str(item.source_run_id), delivery_attempt=item.delivery_attempts)
            else:
                record.update(run_id=str(item.run_id), attempt=item.attempt_number)
        self.log.info(json.dumps(record, sort_keys=True))

    def startup(self) -> None:
        super().startup()
        self._started = False
        try:
            with self.sessions() as db:
                db.execute(text("SET TRANSACTION READ ONLY"))
                self._prepare(db)
                for signature in ("recover_expired_step()", "claim_outbox(integer)",
                                  "consume_outbox(uuid,integer,uuid)", "recover_outbox()", "outbox_status(uuid)"):
                    valid = db.scalar(text("""SELECT p.prosecdef AND p.provolatile='v' AND p.proparallel='u'
                        AND pg_get_userbyid(p.proowner)='ap_employee_execution_owner'
                        AND p.proconfig=ARRAY['search_path=pg_catalog, ap_execution, pg_temp']
                        AND has_function_privilege(session_user,p.oid,'EXECUTE')
                        AND NOT EXISTS(SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0)
                        FROM pg_proc p WHERE p.oid=to_regprocedure(:signature)"""), {"signature":"ap_execution."+signature})
                    if valid is not True:
                        raise WorkerStartupError("MAINTENANCE_SCHEMA")
                db.rollback()
            self._started = True
            self.health.state = MaintenanceState.STOPPING if self.stop.is_set() else MaintenanceState.IDLE
            self._event("MAINTENANCE_IDENTITY_VERIFIED")
        finally:
            self._release()

    def _responsibility_lock(self, db, responsibility: Responsibility) -> bool:
        if not isinstance(responsibility, Responsibility):
            raise WorkerStartupError("MAINTENANCE_RESPONSIBILITY")
        organization = self._bind(db)  # Actual session_user ceiling, never a caller tenant/key.
        digest = sha256(b"ap_employee:maintenance:v1:" + organization.bytes + responsibility.value.encode("ascii")).digest()
        key = int.from_bytes(digest[:8], "big", signed=True)
        return db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key":key}) is True

    def _operation(self, responsibility, operation):
        """Runtime transaction owner; adapters never commit. No dynamic SQL."""
        if self.stop.is_set():
            return "STOPPING", None
        if not self._started:
            self.startup()
        if self.stop.is_set():
            return "STOPPING", None
        self._responsibility = responsibility
        try:
            with self.sessions() as db:
                try:
                    organization = self._prepare(db)
                    if self.stop.is_set():
                        return "STOPPING", None
                    if not self._responsibility_lock(db, responsibility):
                        return "BUSY", None
                    if self.stop.is_set():
                        return "STOPPING", None
                    result = operation(db, organization)
                    db.commit()
                    return "OK", result
                finally:
                    self._release()
        finally:
            self._responsibility = None

    def _delivery_state(self, raw, claim=None):
        try:
            state = _DeliveryState.model_validate(raw)
        except ValidationError:
            raise WorkerStartupError("MAINTENANCE_DELIVERY_RESULT") from None
        if state.organization_id != self.expected_organization or (claim is not None and
                (state.id, state.job_id, state.source_run_id) != (claim.id, claim.job_id, claim.source_run_id)):
            raise WorkerStartupError("MAINTENANCE_DELIVERY_RESULT")
        if state.status == "DELIVERED" and state.acknowledged_run_id != state.source_run_id:
            raise WorkerStartupError("MAINTENANCE_DELIVERY_RESULT")
        return state

    def recover_execution(self) -> str:
        self.health.state = MaintenanceState.RECOVERING_EXECUTION
        code, recovered = self._operation(Responsibility.EXECUTION_RECOVERY,
            lambda db, org: recover_next_expired_job(db, organization_id=org))
        if code != "OK" or recovered is None:
            return code if code != "OK" else "EMPTY"
        if recovered.organization_id != self.expected_organization or recovered.status.value != "DEAD_LETTER":
            raise WorkerStartupError("MAINTENANCE_RECOVERY_RESULT")
        # Accepted database routing alone distinguishes controlled and generic
        # timeout recovery. Generic work never acquires an AP failure certificate.
        self._event("EXECUTION_RECOVERED", recovered)
        return "EXECUTION_RECOVERED"

    def recover_delivery(self) -> str:
        self.health.state = MaintenanceState.RECOVERING_OUTBOX
        code, raw = self._operation(Responsibility.OUTBOX_RECOVERY, lambda db, org: recover_outbox(db))
        if code != "OK" or raw is None:
            return code if code != "OK" else "EMPTY"
        state = self._delivery_state(raw)
        if state.status not in {"PENDING", "DELIVERED", "QUARANTINED"}:
            raise WorkerStartupError("MAINTENANCE_DELIVERY_RESULT")
        result = "DELIVERY_RECOVERED_" + state.status
        self._event(result, state)
        return result

    def _claim_delivery(self):
        def claim(db, org):
            value = claim_outbox(db)
            if value is not None:
                if value.organization_id != org or value.claim_service_identity_id != self.expected_identity:
                    raise WorkerStartupError("MAINTENANCE_CLAIM_RESULT")
                # Save before COMMIT for claim-ack ambiguity; no delivery is
                # consumed until that COMMIT returns or durable truth is read.
                self._delivery = value
            return value
        return self._operation(Responsibility.OUTBOX_DISPATCH, claim)

    def _reconcile_delivery(self):
        with self.sessions() as db:
            try:
                self._prepare(db)
                state = self._delivery_state(outbox_status(db, event_id=self._delivery.id), self._delivery)
                db.commit()
            finally:
                self._release()
        self._event("DELIVERY_RECONCILED_" + state.status)
        return state

    def dispatch(self) -> str:
        if self.stop.is_set():
            return "STOPPING"
        if not self._started:
            self.startup()
        if self.stop.is_set():
            return "STOPPING"
        self.health.state = MaintenanceState.DISPATCHING_OUTBOX
        if self._delivery is not None:
            state = self._reconcile_delivery()
            if state.status != "CLAIMED":
                self._delivery = None
                return "DELIVERY_RECONCILED_" + state.status
            if (state.lease_token, state.delivery_attempts, state.claim_service_identity_id) != (
                    self._delivery.lease_token, self._delivery.delivery_attempts, self.expected_identity):
                self._delivery = None
                return "DELIVERY_REPLACED"
        else:
            code, claim = self._claim_delivery()
            if code != "OK" or claim is None:
                return code if code != "OK" else "EMPTY"
            self._event("DELIVERY_CLAIM_COMMITTED")
        def consume(db, org):
            raw = consume_outbox(db, claim=self._delivery)
            state = self._delivery_state(raw, self._delivery)
            try:
                disposition = _DisposedReconciliation.model_validate({**raw["disposition"], "result_kind":"DISPOSED"})
            except (KeyError, TypeError, ValidationError):
                raise WorkerStartupError("MAINTENANCE_DISPOSITION_RESULT") from None
            if state.status != "DELIVERED" or disposition.run_id != state.source_run_id or disposition.organization_id != org:
                raise WorkerStartupError("MAINTENANCE_DISPOSITION_RESULT")
            return state
        try:
            code, result = self._operation(Responsibility.OUTBOX_DISPATCH, consume)
        except DBAPIError as error:
            if getattr(getattr(error.orig, "diag", None), "message_primary", None) != "OUTBOX_FENCE":
                raise
            self._event("DELIVERY_FENCED")
            self._delivery = None
            return "DELIVERY_FENCED"
        if code != "OK":
            return code
        self._event("DELIVERY_ACKNOWLEDGED")
        self._delivery = None
        return "DELIVERY_ACKNOWLEDGED"

    def run_once(self) -> tuple[str, ...]:
        if self.stop.is_set():
            return ("STOPPING",)
        if not self._started:
            self.startup()
        operations = (self.recover_execution, self.recover_delivery, self.dispatch)
        start = self._cursor
        self._cursor = (self._cursor + 1) % len(operations)
        results = []
        for index in range(len(operations)):
            if self.stop.is_set():
                break
            results.append(operations[(start + index) % len(operations)]())
        self.health.state = MaintenanceState.STOPPING if self.stop.is_set() else MaintenanceState.IDLE
        return tuple(results)

    def snapshot(self) -> dict:
        """Tenant-scoped database facts only; no diagnostic fact grants authority."""
        if not self._started:
            self.startup()
        with self.sessions() as db:
            try:
                db.execute(text("SET TRANSACTION READ ONLY"))
                organization = self._prepare(db)
                outbox = outbox_status(db)
                jobs = db.execute(text("""SELECT
                    count(*) FILTER(WHERE status IN ('PENDING','RETRY') AND run_after<=clock_timestamp()) AS due,
                    extract(epoch FROM clock_timestamp()-min(run_after) FILTER(WHERE status IN ('PENDING','RETRY') AND run_after<=clock_timestamp())) AS oldest_due_seconds,
                    count(*) FILTER(WHERE status='RUNNING' AND lease_expires_at<=clock_timestamp()) AS expired
                    FROM public.background_jobs j WHERE organization_id=:org AND (idempotency_key LIKE 'employee-step:%'
                      OR EXISTS(SELECT 1 FROM public.employee_actions a WHERE a.background_job_id=j.id))"""), {"org":organization}).mappings().one()
                undisposed = db.scalar(text("""SELECT count(*) FROM public.controlled_failure_observations o
                    WHERE organization_id=:org AND NOT EXISTS(SELECT 1 FROM public.controlled_failure_dispositions d WHERE d.run_id=o.run_id)"""), {"org":organization})
                result = {"outbox":outbox, "jobs":dict(jobs), "undisposed_observations":undisposed}
                db.rollback()
                return result
            finally:
                self._release()

    def run(self) -> int:
        delay = self.settings.worker_poll_base_seconds
        self._event("MAINTENANCE_STARTING")
        try:
            while not self.stop.is_set():
                reconnecting = self.health.state == MaintenanceState.DATABASE_UNAVAILABLE
                try:
                    results = self.run_once()
                    if reconnecting:
                        self._event("DATABASE_RECONNECTED")
                    if any(code not in {"EMPTY", "BUSY", "STOPPING", "DELIVERY_FENCED"} for code in results):
                        delay = self.settings.worker_poll_base_seconds
                    else:
                        delay = min(self.settings.worker_poll_max_seconds, delay * 2)
                except DBAPIError as error:
                    state = getattr(error.orig, "sqlstate", None)
                    if self.stop.is_set() and state == "57014":
                        break  # Operational cancellation rolls back; never AP truth.
                    if state is not None and (state.startswith("28") or state == "3D000"):
                        raise WorkerStartupError("MAINTENANCE_CONNECTION_CONFIGURATION") from None
                    if not (error.connection_invalidated or error.orig.__class__.__name__ in {"OperationalError", "InterfaceError"}):
                        raise WorkerStartupError("MAINTENANCE_DATABASE_CONTRACT") from None
                    self._started = False
                    self.health.state = MaintenanceState.DATABASE_UNAVAILABLE
                    self._event("DATABASE_UNAVAILABLE")
                    delay = min(self.settings.worker_poll_max_seconds, delay * 2)
                wait = min(self.settings.worker_poll_max_seconds,
                           delay * (1 + random.uniform(0, self.settings.worker_poll_jitter_fraction)))
                self.stop.wait(wait)
            return 0
        except Exception:
            self.health.state = MaintenanceState.FAILED
            self._event("MAINTENANCE_FATAL")
            return 1
        finally:
            self.close()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        runtime = MaintenanceRuntime()
    except Exception:
        logging.getLogger("ap_employee.maintenance").error('{"event":"MAINTENANCE_CONFIGURATION_INVALID"}')
        return 1
    previous = {}
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            previous[sig] = signal.signal(sig, lambda *_: runtime.request_stop())
    try:
        return runtime.run()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    raise SystemExit(main())
