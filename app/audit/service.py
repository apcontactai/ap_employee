from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.domain.models import AuditEvent
from app.domain.permissions import PermissionCode


class DurableAuditWriteError(RuntimeError):
    """Required durable audit evidence could not be committed safely."""


_MATERIAL_ACTION_SPECS = {
    "document.review": ("document", (PermissionCode.DOCUMENT_READ.value, PermissionCode.INVOICE_CORRECT.value)),
    "document.promote": ("document", (PermissionCode.DOCUMENT_READ.value, PermissionCode.INVOICE_CORRECT.value)),
    "document.promote_create": ("document", (PermissionCode.DOCUMENT_READ.value, PermissionCode.INVOICE_CORRECT.value, PermissionCode.INVOICE_CREATE.value)),
    "document.promote_existing": ("document", (PermissionCode.DOCUMENT_READ.value, PermissionCode.INVOICE_CORRECT.value, PermissionCode.INVOICE_READ.value)),
    "invoice.approve": ("invoice", (PermissionCode.APPROVAL_DECIDE.value,)),
    "invoice.complete": ("invoice", (PermissionCode.INVOICE_COMPLETE.value,)),
    "invoice.correct": ("invoice", (PermissionCode.INVOICE_CORRECT.value,)),
    "invoice.promote_candidate": (
        "invoice",
        (
            PermissionCode.DOCUMENT_READ.value,
            PermissionCode.INVOICE_CORRECT.value,
        ),
    ),
    "vendor.create": ("vendor", (PermissionCode.VENDOR_CREATE.value,)),
}
_MATERIAL_DENIAL_REASONS = frozenset({
    "active_legal_entity_scope_required",
    "active_membership_required",
    "human_tenant_context_required",
    "inactive_membership",
    "invalid_authorization_requirement",
    "required_permission_not_granted",
})


def _permission_values(
    permissions: Iterable[str | PermissionCode],
) -> list[str]:
    return sorted({
        permission.value if isinstance(permission, PermissionCode) else permission
        for permission in permissions
    })


def allowed_human_authorization_metadata(
    *permissions: str | PermissionCode,
) -> dict[str, object]:
    """Return the allowlisted evidence for a successful human decision."""

    return {
        "actor_type": "HUMAN",
        "authorization": {
            "decision": "ALLOWED",
            "required_permissions": _permission_values(permissions),
        },
    }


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


def persist_material_authorization_denial(
    *,
    request_db: Session,
    audit_db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    action: str,
    required_permissions: Iterable[str | PermissionCode],
    reason: str,
    attempted_entity_type: str,
    attempted_entity_id: UUID | None,
    existing_resource_verified: bool = False,
) -> AuditEvent:
    """Roll back request work, then commit only material denial evidence.

    ``audit_db`` must be a distinct Session reserved for this audit write. The
    request Session is never committed here. Keeping the rollback before the
    first audit operation is important both for business safety and for pools
    that may have only one physical connection available.
    """

    if audit_db is request_db:
        try:
            request_db.rollback()
        except Exception:
            pass
        raise DurableAuditWriteError(
            "Material authorization evidence is unavailable."
        )

    try:
        request_db.rollback()
    except Exception as error:
        raise DurableAuditWriteError(
            "Material authorization evidence is unavailable."
        ) from error

    if audit_db.in_transaction():
        try:
            audit_db.rollback()
        except Exception:
            pass
        raise DurableAuditWriteError(
            "Material authorization evidence is unavailable."
        )

    permission_values = _permission_values(required_permissions)
    action_spec = _MATERIAL_ACTION_SPECS.get(action)
    if (
        action_spec is None
        or attempted_entity_type != action_spec[0]
        or tuple(permission_values) != action_spec[1]
        or reason not in _MATERIAL_DENIAL_REASONS
    ):
        raise DurableAuditWriteError(
            "Material authorization evidence is unavailable."
        )

    attempt_id = uuid4()
    if existing_resource_verified and attempted_entity_id is None:
        raise DurableAuditWriteError(
            "Material authorization evidence is unavailable."
        )

    attempted_target: dict[str, object] = {
        "entity_type": attempted_entity_type,
        "existing_resource_verified": existing_resource_verified,
    }
    if attempted_entity_id is not None:
        attempted_target.update({
            "entity_id": str(attempted_entity_id),
            "reference_source": (
                "server_verified_resource"
                if existing_resource_verified
                else "request_path"
            ),
        })

    metadata: dict[str, object] = {
        "actor_type": "HUMAN",
        "action": action,
        "authorization": {
            "decision": "DENIED",
            "required_permissions": permission_values,
            "reason": reason,
        },
        "attempted_target": attempted_target,
    }

    try:
        event = record_audit_event(
            audit_db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            event_type="authorization.material_denied",
            entity_type="authorization_attempt",
            entity_id=attempt_id,
            metadata=metadata,
        )
        audit_db.commit()
        return event
    except Exception as error:
        try:
            audit_db.rollback()
        except Exception:
            pass
        raise DurableAuditWriteError(
            "Material authorization evidence is unavailable."
        ) from error
