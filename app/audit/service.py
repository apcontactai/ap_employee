from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.domain.models import AuditEvent


def record_audit_event(
    db: Session,
    *,
    organization_id: UUID,
    event_type: str,
    entity_type: str,
    entity_id: UUID,
    actor_user_id: UUID | None,
    metadata: dict[str, Any] | None = None,
) -> AuditEvent:
    """Add an audit event to the current transaction; callers commit atomically."""

    event = AuditEvent(
        organization_id=organization_id,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_user_id=actor_user_id,
        event_metadata=metadata or {},
    )
    db.add(event)
    return event

