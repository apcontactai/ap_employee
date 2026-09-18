from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.domain.enums import ActionStatus
from app.domain.models import (
    APTask,
    APWorkItem,
    EmployeeAction,
    Invoice,
)
from app.services.errors import ResourceNotFoundError
from app.validation.invoice import (
    check_duplicate_invoice,
    persist_validation_result,
    validate_invoice,
)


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
    """Execute a registered deterministic Employee action."""

    action = get_action(
        db,
        organization_id=organization_id,
        action_id=action_id,
    )

    if action.status != ActionStatus.PENDING:
        raise ValueError(
            f"Action cannot execute from {action.status.value}."
        )

    action = start_action(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action_id=action.id,
    )

    try:
        handler = ACTION_HANDLERS.get(action.action_type)

        if handler is None:
            return fail_action(
                db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                action_id=action.id,
                error_message=(
                    f"No registered handler exists for "
                    f"action type '{action.action_type}'."
                ),
            )

        output = handler(
            db,
            action,
        )

        return complete_action(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action_id=action.id,
            output_data=output,
        )

    except Exception as exc:
        return fail_action(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action_id=action.id,
            error_message=str(exc),
        )


def _initial_invoice_processing_handler(
    db: Session,
    action: EmployeeAction,
) -> dict[str, object]:
    """Safe proof-of-execution handler."""

    work_item = db.scalar(
        select(APWorkItem).where(
            APWorkItem.id == action.work_item_id,
            APWorkItem.organization_id == action.organization_id,
        )
    )

    if work_item is None:
        raise ResourceNotFoundError(
            "Action work item not found in this organization."
        )

    if action.task_id is not None:
        task = db.scalar(
            select(APTask).where(
                APTask.id == action.task_id,
                APTask.organization_id == action.organization_id,
            )
        )

        if task is None:
            raise ResourceNotFoundError(
                "Action task not found in this organization."
            )

        if task.work_item_id != work_item.id:
            raise ValueError(
                "Action task does not belong to the action work item."
            )

    return {
        "executed": True,
        "action_type": action.action_type,
        "work_item_id": str(work_item.id),
        "invoice_id": (
            str(work_item.invoice_id)
            if work_item.invoice_id is not None
            else None
        ),
    }


def _check_duplicate_handler(
    db: Session,
    action: EmployeeAction,
) -> dict[str, object]:
    """Perform the deterministic duplicate-invoice check."""

    work_item = db.scalar(
        select(APWorkItem).where(
            APWorkItem.id == action.work_item_id,
            APWorkItem.organization_id == action.organization_id,
        )
    )

    if work_item is None:
        raise ResourceNotFoundError(
            "Action work item not found in this organization."
        )

    if work_item.invoice_id is None:
        raise ValueError(
            "Duplicate check requires the work item to reference an invoice."
        )

    invoice = db.scalar(
        select(Invoice).where(
            Invoice.id == work_item.invoice_id,
            Invoice.organization_id == action.organization_id,
        )
    )

    if invoice is None:
        raise ResourceNotFoundError(
            "Invoice for the action work item was not found."
        )

    result = check_duplicate_invoice(
        db,
        invoice=invoice,
    )

    return {
        "executed": True,
        "action_type": action.action_type,
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "vendor_id": (
            str(invoice.vendor_id)
            if invoice.vendor_id is not None
            else None
        ),
        "outcome": result.outcome,
        "duplicate_found": result.outcome == "failed",
        "check": result.as_dict(),
    }


def _validate_invoice_handler(
    db: Session,
    action: EmployeeAction,
) -> dict[str, object]:
    """Run and persist the deterministic invoice validation."""

    work_item = db.scalar(
        select(APWorkItem).where(
            APWorkItem.id == action.work_item_id,
            APWorkItem.organization_id == action.organization_id,
        )
    )

    if work_item is None:
        raise ResourceNotFoundError(
            "Action work item not found in this organization."
        )

    if work_item.invoice_id is None:
        raise ValueError(
            "Invoice validation requires the work item to reference an invoice."
        )

    invoice = db.scalar(
        select(Invoice).where(
            Invoice.id == work_item.invoice_id,
            Invoice.organization_id == action.organization_id,
        )
    )

    if invoice is None:
        raise ResourceNotFoundError(
            "Invoice for the action work item was not found."
        )

    result = validate_invoice(
        db,
        invoice,
    )

    validation = persist_validation_result(
        db,
        invoice=invoice,
        result=result,
    )

    return {
        "executed": True,
        "action_type": action.action_type,
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "validation_id": str(validation.id),
        "is_valid": result.is_valid,
        "passed_checks": [
            check.as_dict()
            for check in result.passed_checks
        ],
        "failed_checks": [
            check.as_dict()
            for check in result.failed_checks
        ],
        "warnings": [
            check.as_dict()
            for check in result.warnings
        ],
    }


ACTION_HANDLERS = {
    "INITIAL_INVOICE_PROCESSING":
        _initial_invoice_processing_handler,
    "CHECK_DUPLICATE":
        _check_duplicate_handler,
    "VALIDATE_INVOICE":
        _validate_invoice_handler,
}