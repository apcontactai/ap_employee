"""Database-authenticated intake principal and bounded persistence operations.

No credentials or caller-selected tenant become authority. The canonical intake
algorithm is shared; only its persistence transport differs for restricted LOGINs.
"""

from dataclasses import dataclass
import json
from uuid import UUID, uuid4

from sqlalchemy import inspect, text


@dataclass(frozen=True)
class ServiceIntakePrincipal:
    organization_id: UUID
    service_identity_id: UUID
    purpose: str
    inbound_message_id: UUID | None = None
    job_id: UUID | None = None
    run_id: UUID | None = None
    attempt_number: int | None = None


def parameters(principal):
    return {
        "receipt": principal.inbound_message_id,
        "job": principal.job_id,
        "run": principal.run_id,
        "attempt": principal.attempt_number,
    }


def authorize_service(db, principal):
    if db.get_bind().dialect.name != "postgresql":
        raise ValueError("INTAKE_POSTGRESQL_REQUIRED")
    actual = db.scalar(
        text("SELECT ap_execution.intake_context(:receipt,:job,:run,:attempt)"),
        parameters(principal),
    )
    if (
        actual["organization_id"],
        actual["service_identity_id"],
        actual["purpose"],
    ) != (
        str(principal.organization_id),
        str(principal.service_identity_id),
        principal.purpose,
    ):
        raise ValueError("INTAKE_IDENTITY_CHANGED")
    return actual


def write(db, principal, operation, values):
    return db.scalar(
        text(
            "SELECT ap_execution.intake_write(:operation,CAST(:values AS jsonb),:receipt,:job,:run,:attempt)"
        ),
        {
            **parameters(principal),
            "operation": operation,
            "values": json.dumps(
                values,
                default=lambda v: v.value if hasattr(v, "value") else str(v),
                separators=(",", ":"),
            ),
        },
    )


def insert(db, principal, model):
    if not isinstance(principal, ServiceIntakePrincipal):
        db.add(model)
        db.flush()
        return model
    if model.id is None:
        model.id = uuid4()
    values = {
        column.key: getattr(model, column.key)
        for column in inspect(type(model)).columns
        if column.key in model.__dict__
    }
    write(db, principal, model.__tablename__, values)
    return db.get(type(model), model.id)
