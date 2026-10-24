"""Thin, caller-committed adapter; PostgreSQL owns delivery and AP disposition."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import bind_configured_worker_context


class OutboxClaim(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    id: UUID
    organization_id: UUID
    source_run_id: UUID
    job_id: UUID
    status: Literal["CLAIMED"]
    delivery_attempts: int
    claim_service_identity_id: UUID
    lease_token: UUID
    lease_expires_at: datetime


def _bind_outbox_context(db: Session) -> None:
    """Keep optional caller narrowing across the accepted worker bootstrap.

    PostgreSQL checks the preserved restriction against session_user's identity;
    neither this value nor Session metadata supplies outbox authority.
    """
    restriction = db.scalar(text("SELECT current_setting('app.current_organization_id',true)"))
    bind_configured_worker_context(db)
    db.execute(text("SELECT set_config('app.current_organization_id',:restriction,true)"),
               {"restriction": restriction or ""})


def claim_outbox(db: Session, *, lease_seconds: int = 60) -> OutboxClaim | None:
    """Commit this claim separately before consumption. No helper commits."""
    _bind_outbox_context(db)
    raw = db.scalar(text("SELECT ap_execution.claim_outbox(:seconds)"), {"seconds": lease_seconds})
    return None if raw is None else OutboxClaim.model_validate(raw)


def consume_outbox(db: Session, *, claim: OutboxClaim) -> dict:
    _bind_outbox_context(db)
    return db.scalar(text("SELECT ap_execution.consume_outbox(:id,:attempt,:token)"),
                     {"id": claim.id, "attempt": claim.delivery_attempts, "token": claim.lease_token})


def recover_outbox(db: Session) -> dict | None:
    _bind_outbox_context(db)
    return db.scalar(text("SELECT ap_execution.recover_outbox()"))


def outbox_status(db: Session, *, event_id: UUID | None = None) -> dict:
    """Diagnostic/reconciliation read, not a claim or authority assertion."""
    _bind_outbox_context(db)
    return db.scalar(text("SELECT ap_execution.outbox_status(:id)"), {"id": event_id})
