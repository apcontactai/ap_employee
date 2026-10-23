from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.domain.enums import ActionStatus
from app.domain.models import (
    APWorkItem,
    EmployeeAction,
    Invoice,
    InvoiceVersion,
)
from app.services.errors import ResourceNotFoundError
from app.services.invoice import (
    get_invoice_with_current_version,
    lock_invoice_with_current_version,
)


class ControlledExecutionRequired(ValueError):
    """The synchronous prototype is closed; use the authenticated central gate."""


@dataclass(frozen=True)
class _InvoiceActionContext:
    work_item: APWorkItem
    invoice: Invoice
    current_version: InvoiceVersion


_AUTHORITATIVE_INVOICE_ACTIONS = frozenset({
    "CHECK_DUPLICATE",
    "VALIDATE_INVOICE",
})


def get_action(
    db: Session,
    *,
    organization_id: UUID,
    action_id: UUID,
) -> EmployeeAction:
    action = db.scalar(
        select(EmployeeAction).where(
            EmployeeAction.id == action_id,
            EmployeeAction.organization_id == organization_id,
        )
    )

    if action is None:
        raise ResourceNotFoundError(
            "Employee action not found in this organization."
        )

    return action


def start_action(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    action_id: UUID,
) -> EmployeeAction:
    """Move a pending Employee action into execution."""

    action = get_action(
        db,
        organization_id=organization_id,
        action_id=action_id,
    )

    if action.action_type in _AUTHORITATIVE_INVOICE_ACTIONS:
        raise ControlledExecutionRequired("Controlled action lifecycle requires claimed-job execution.")

    if action.status != ActionStatus.PENDING:
        raise ValueError(
            f"Action cannot start from {action.status.value}."
        )

    now = datetime.now().astimezone()

    action.status = ActionStatus.RUNNING
    action.started_at = now

    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.action_started",
        entity_type="employee_action",
        entity_id=action.id,
        metadata={
            "action_type": action.action_type,
            "work_item_id": str(action.work_item_id),
            "task_id": (
                str(action.task_id)
                if action.task_id is not None
                else None
            ),
            "status": ActionStatus.RUNNING.value,
        },
    )

    db.commit()
    db.refresh(action)

    return action


def complete_action(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    action_id: UUID,
    output_data: dict[str, object] | None = None,
) -> EmployeeAction:
    """Mark a successfully executed Employee action as completed."""

    action = get_action(
        db,
        organization_id=organization_id,
        action_id=action_id,
    )

    if action.action_type in _AUTHORITATIVE_INVOICE_ACTIONS:
        raise ControlledExecutionRequired("Controlled action lifecycle requires claimed-job execution.")

    if action.status != ActionStatus.RUNNING:
        raise ValueError(
            f"Action cannot be completed from {action.status.value}."
        )

    action.status = ActionStatus.COMPLETED
    action.output_data = output_data or {}
    action.completed_at = datetime.now().astimezone()

    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.action_completed",
        entity_type="employee_action",
        entity_id=action.id,
        metadata={
            "action_type": action.action_type,
            "work_item_id": str(action.work_item_id),
            "task_id": (
                str(action.task_id)
                if action.task_id is not None
                else None
            ),
            "status": ActionStatus.COMPLETED.value,
        },
    )

    db.commit()
    db.refresh(action)

    return action


def fail_action(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    action_id: UUID,
    error_message: str,
) -> EmployeeAction:
    """Mark a running action as failed."""

    action = get_action(
        db,
        organization_id=organization_id,
        action_id=action_id,
    )

    if action.action_type in _AUTHORITATIVE_INVOICE_ACTIONS:
        raise ControlledExecutionRequired("Controlled action lifecycle requires claimed-job execution.")

    if action.status != ActionStatus.RUNNING:
        raise ValueError(
            f"Action cannot fail from {action.status.value}."
        )

    action.status = ActionStatus.FAILED
    action.error_message = error_message
    action.completed_at = datetime.now().astimezone()

    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.action_failed",
        entity_type="employee_action",
        entity_id=action.id,
        metadata={
            "action_type": action.action_type,
            "work_item_id": str(action.work_item_id),
            "task_id": (
                str(action.task_id)
                if action.task_id is not None
                else None
            ),
            "error_message": error_message,
            "status": ActionStatus.FAILED.value,
        },
    )

    db.commit()
    db.refresh(action)

    return action


def block_action(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    action_id: UUID,
    reason: str,
    policy_evaluation: dict[str, object] | None = None,
    permission_evaluation: dict[str, object] | None = None,
) -> EmployeeAction:
    """Block an action before execution."""

    action = get_action(
        db,
        organization_id=organization_id,
        action_id=action_id,
    )

    if action.action_type in _AUTHORITATIVE_INVOICE_ACTIONS:
        raise ControlledExecutionRequired("Controlled action lifecycle requires claimed-job execution.")

    if action.status != ActionStatus.PENDING:
        raise ValueError(
            f"Action cannot be blocked from {action.status.value}."
        )

    action.status = ActionStatus.BLOCKED
    action.error_message = reason

    if policy_evaluation is not None:
        action.policy_evaluation = policy_evaluation

    if permission_evaluation is not None:
        action.permission_evaluation = permission_evaluation

    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.action_blocked",
        entity_type="employee_action",
        entity_id=action.id,
        metadata={
            "action_type": action.action_type,
            "work_item_id": str(action.work_item_id),
            "task_id": (
                str(action.task_id)
                if action.task_id is not None
                else None
            ),
            "reason": reason,
            "status": ActionStatus.BLOCKED.value,
        },
    )

    db.commit()
    db.refresh(action)

    return action


def execute_registered_action(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    action_id: UUID,
) -> EmployeeAction:
    """Closed prototype entrypoint: only a claimed worker delivery may execute."""
    raise ControlledExecutionRequired("Use authenticated claimed-job execution.")


def _check_duplicate_handler(*args, **kwargs):
    raise ControlledExecutionRequired("Only the database executor may execute controlled actions.")


def _validate_invoice_handler(*args, **kwargs):
    raise ControlledExecutionRequired("Only the database executor may execute controlled actions.")


def _get_invoice_action_context(
    db: Session,
    action: EmployeeAction,
    *,
    lock_invoice: bool = False,
) -> _InvoiceActionContext:
    work_item = db.scalar(
        select(APWorkItem).where(
            APWorkItem.id == action.work_item_id,
            APWorkItem.organization_id == action.organization_id,
        ).execution_options(populate_existing=lock_invoice)
    )

    if work_item is None:
        raise ResourceNotFoundError(
            "Action work item not found in this organization."
        )

    if work_item.invoice_id is None:
        raise ValueError(
            "Invoice action requires the work item to reference an invoice."
        )

    loader = (
        lock_invoice_with_current_version
        if lock_invoice else get_invoice_with_current_version
    )
    invoice, current_version = loader(
        db,
        organization_id=action.organization_id,
        invoice_id=work_item.invoice_id,
    )

    return _InvoiceActionContext(
        work_item=work_item,
        invoice=invoice,
        current_version=current_version,
    )
