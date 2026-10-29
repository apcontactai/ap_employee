"""One configured mailbox/LOGIN/ServiceIdentity/tenant, independent of HTTP."""

import signal
from threading import Event
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError

from app.email_ingress.mime import parse_message
from app.email_ingress.mime_core import MimeFailure
from app.email_ingress.spool import cleanup_spools
from app.email_ingress.provider import ImapMailbox, MailboxFailure
from app.email_ingress.runtime import IngressSettings, ServiceRuntime
from app.services.intake import submit_intake, reconcile_intake


class EmailWorker:
    def __init__(self, settings, *, provider=None, storage=None):
        self.settings = settings
        self.runtime = ServiceRuntime(
            settings.database_url.get_secret_value(),
            settings.service_identity_id,
            settings.organization_id,
            "EMAIL_INTAKE",
            environment=settings.app_environment,
        )
        self.provider = provider or ImapMailbox(
            settings.host,
            settings.username,
            settings.password.get_secret_value(),
            port=settings.port,
            mailbox=settings.mailbox,
        )
        self.stop = Event()
        self.storage = storage

    def phase(self, sql, values=None):
        with Session(self.runtime.engine) as db:
            self.runtime.bind(db)
            result = db.scalar(text(sql), values or {})
            db.commit()
            return result

    def route(self):
        route = self.phase("SELECT ap_execution.email_route()")
        if (route["id"], route["mailbox_identity"]) != (
            str(self.settings.route_id),
            self.settings.mailbox_identity,
        ):
            raise ValueError("EMAIL_ROUTE_CONFIGURATION")
        return route

    def startup(self):
        cleanup_spools()
        self.runtime.startup()
        self.route()
        if self.storage is None:
            self.storage = self.runtime.storage()

    def discover(self):
        route = self.route()
        if route["status"] != "ACTIVE":
            return "ROUTE_INACTIVE"
        if route["reconciliation_required"]:
            return "UID_RECONCILIATION_REQUIRED"
        result = self.provider.discover(route["discovery_cursor"])
        value = self.phase(
            "SELECT ap_execution.email_discover(:route,:epoch,CAST(:messages AS jsonb),:cursor)",
            {
                "route": self.settings.route_id,
                "epoch": result.epoch,
                "messages": __import__("json").dumps(result.messages),
                "cursor": result.scan_end,
            },
        )
        self.runtime.event(
            "email_discovery"
            if value["code"] == "DISCOVERED"
            else "email_reconciliation_required"
        )
        if value.get("replayed", 0):
            self.runtime.event("email_replay")
        return value

    def run_once(self):
        # Also sweep while idle: an orphan younger than the expiry at startup
        # must not remain indefinitely just because no further mail arrives.
        cleanup_spools()
        self.phase("SELECT ap_execution.email_recover()")
        claim = self.phase("SELECT ap_execution.email_claim()")
        if claim is None:
            return "IDLE"
        values = {
            "receipt": claim["inbound_message_id"],
            "job": claim["job_id"],
            "run": claim["run_id"],
            "attempt": claim["attempt_number"],
        }
        code, retry = "CANONICALIZED", False
        try:
            # Claim is durably committed. No DB transaction spans provider/parser I/O.
            with self.provider.fetch(
                claim["transport_epoch"], claim["provider_message_id"]
            ) as source:
                with parse_message(source, self.runtime.canonical_settings) as (
                    plan,
                    inputs,
                ):
                    for part in plan["parts"]:
                        if part["disposition"] not in ("SELECTED", "BODY_CONTEXT"):
                            self.runtime.event(
                                "email_part_" + part["disposition"].lower(),
                                receipt_id=values["receipt"],
                            )
                    self.phase(
                        "SELECT ap_execution.email_plan(:receipt,:job,:run,:attempt,CAST(:plan AS jsonb))",
                        {**values, "plan": __import__("json").dumps(plan)},
                    )
                    if not inputs:
                        code = "NO_SUPPORTED_ATTACHMENT"
                    else:
                        with Session(self.runtime.engine) as db:
                            principal, _ = self.runtime.bind(
                                db,
                                inbound_message_id=UUID(values["receipt"]),
                                job_id=UUID(values["job"]),
                                run_id=UUID(values["run"]),
                                attempt_number=values["attempt"],
                            )
                            db.commit()
                            storage = self.storage
                            if storage is None:
                                raise OSError("INTAKE_STORAGE_UNAVAILABLE")
                            status = submit_intake(
                                db,
                                storage=storage,
                                tenant=principal,
                                idempotency_key="email:" + values["receipt"],
                                inputs=inputs,
                                settings=self.runtime.canonical_settings,
                                channel="EMAIL",
                            )
                            if status["status"] == "REVIEW_REQUIRED":
                                code = "HISTORICAL_REVIEW_REQUIRED"
                            elif status["status"] == "INCOMPLETE":
                                reconcile_intake(
                                    db,
                                    storage=storage,
                                    tenant=principal,
                                    submission_id=UUID(status["id"]),
                                )
                                code, retry = "CANONICAL_INCOMPLETE", True
        except MailboxFailure as error:
            code = str(error)
            retry = code in ("PROVIDER_UNAVAILABLE",)
        except MimeFailure as error:
            code = str(error)
            retry = code == "PARSER_UNAVAILABLE"
            self.runtime.event("email_parse_failure", receipt_id=values["receipt"])
        except DBAPIError as error:
            changed = (
                getattr(getattr(error.orig, "diag", None), "message_primary", None)
                == "EMAIL_SOURCE_CHANGED"
            )
            code, retry = (
                ("SOURCE_CHANGED", False) if changed else ("INTAKE_UNAVAILABLE", True)
            )
        except OSError:
            code, retry = "INTAKE_UNAVAILABLE", True
        self.runtime.event(
            "email_retry" if retry else "email_handled", receipt_id=values["receipt"]
        )
        try:
            result = self.phase(
                "SELECT ap_execution.email_finish(:receipt,:job,:run,:attempt,:code,:retry)",
                {**values, "code": code, "retry": retry},
            )
            if result["job_status"] == "DEAD_LETTER":
                self.runtime.event(
                    "email_terminal_failure", receipt_id=values["receipt"]
                )
            return result
        except DBAPIError:
            # Lost acknowledgement never blindly repeats a consequential phase.
            return self.phase(
                "SELECT ap_execution.email_reconcile(:receipt,:job,:run)", values
            )

    def close(self):
        self.provider.close()
        self.runtime.close()
        if self.storage is not None and hasattr(self.storage, "close"):
            self.storage.close()


def main():
    worker = None
    try:
        worker = EmailWorker(IngressSettings())
        worker.startup()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: worker.stop.set())
        while not worker.stop.is_set():
            try:
                worker.discover()
                worker.run_once()
            except (MailboxFailure, DBAPIError, ValueError):
                worker.runtime.event("email_technical_unavailable")
            worker.stop.wait(2)
        return 0
    except Exception:
        return 2
    finally:
        if worker is not None:
            worker.close()


if __name__ == "__main__":
    raise SystemExit(main())
