from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import (
    ActionStatus,
    EmployeeStatus,
    ExceptionStatus,
    TaskStatus,
    WorkItemStatus,
)
from app.domain.models import (
    APException,
    APTask,
    APWorkItem,
    Employee,
    EmployeeAction,
)
from app.services.employee_action_freshness import current_invoice_action_proof
from app.domain.registered_employee_actions import registered_employee_action
from pydantic import ValidationError


@dataclass(frozen=True)
class PlannedAction:
    action_type: str
    task_type: str
    reason: str
    priority: int


def get_work_item(
    db: Session,
    *,
    organization_id: UUID,
    work_item_id: UUID,
) -> APWorkItem | None:
    return db.scalar(
        select(APWorkItem).where(
            APWorkItem.id == work_item_id,
            APWorkItem.organization_id == organization_id,
        )
    )


def plan_next_action(
    db: Session,
    *,
    organization_id: UUID,
    work_item_id: UUID,
    controlled_only: bool = False,
) -> PlannedAction | None:
    """Determine the next deterministic AP Employee action.

    This planner does not execute anything.

    It answers:
        "What should this Employee do next?"

    Actual execution is handled by employee_actions.py.
    """

    work_item = get_work_item(
        db,
        organization_id=organization_id,
        work_item_id=work_item_id,
    )

    if work_item is None:
        raise ValueError(
            "AP work item not found in this organization."
        )

    employee = db.scalar(
        select(Employee).where(
            Employee.id == work_item.employee_id,
            Employee.organization_id == organization_id,
        )
    )

    if employee is None:
        raise ValueError(
            "Employee assigned to this work item was not found."
        )

    if employee.status != EmployeeStatus.ACTIVE:
        return None

    if work_item.status in {
        WorkItemStatus.COMPLETED,
        WorkItemStatus.CANCELLED,
        WorkItemStatus.FAILED,
        WorkItemStatus.BLOCKED,
        WorkItemStatus.FAILED_TECHNICAL,
    }:
        return None

    open_exception = db.scalar(
        select(APException.id).where(
            APException.organization_id == organization_id,
            APException.work_item_id == work_item.id,
            APException.status.not_in(
                {
                    ExceptionStatus.RESOLVED,
                    ExceptionStatus.DISMISSED,
                }
            ),
        )
    )

    if open_exception is not None:
        return None

    from app.services.controlled_execution_proof import reject_quarantined_history
    reject_quarantined_history(db, organization_id=organization_id, work_item_id=work_item.id)

    completed_actions = list(
        db.scalars(
            select(EmployeeAction).where(
                EmployeeAction.organization_id == organization_id,
                EmployeeAction.work_item_id == work_item.id,
                EmployeeAction.status == ActionStatus.COMPLETED,
            )
        ).all()
    )
    completed_action_types = {
        action.action_type for action in completed_actions
        if action.action_type not in {"CHECK_DUPLICATE", "VALIDATE_INVOICE"}
    }
    if controlled_only:
        from app.services.controlled_execution_proof import current_clean_duplicate_execution
        proof = current_clean_duplicate_execution(db, organization_id=organization_id, work_item_id=work_item.id)
        if proof is not None:
            completed_action_types.add("CHECK_DUPLICATE")
    for action in completed_actions:
        if controlled_only:
            # Mutable/legacy Action JSON is diagnostic history, never controlled
            # planning evidence. Current clean proof came from protected history.
            continue
        if action.action_type in {"CHECK_DUPLICATE", "VALIDATE_INVOICE"}:
            if (action.action_type == "CHECK_DUPLICATE"
                    and (not isinstance(action.output_data, dict)
                         or action.output_data.get("duplicate_found") is not False)):
                continue
            if current_invoice_action_proof(db, action=action):
                completed_action_types.add(action.action_type)

    pending_or_running_action = db.scalar(
        select(EmployeeAction.id).where(
            EmployeeAction.organization_id == organization_id,
            EmployeeAction.work_item_id == work_item.id,
            EmployeeAction.status.in_(
                {
                    ActionStatus.PENDING,
                    ActionStatus.RUNNING,
                }
            ),
            *([EmployeeAction.plan_revision_id.is_not(None)] if controlled_only else []),
        )
    )

    if pending_or_running_action is not None:
        return None

    if "CHECK_DUPLICATE" not in completed_action_types:
        return PlannedAction(
            action_type="CHECK_DUPLICATE",
            task_type="DUPLICATE_CHECK",
            reason=(
                "Duplicate detection is the next required "
                "deterministic AP control."
            ),
            priority=20,
        )

    if "VALIDATE_INVOICE" not in completed_action_types:
        return PlannedAction(
            action_type="VALIDATE_INVOICE",
            task_type="INVOICE_VALIDATION",
            reason=(
                "The invoice has passed duplicate detection "
                "but has not completed deterministic validation."
            ),
            priority=30,
        )

    return None


def get_active_tasks(
    db: Session,
    *,
    organization_id: UUID,
    work_item_id: UUID,
) -> list[APTask]:
    return list(
        db.scalars(
            select(APTask).where(
                APTask.organization_id == organization_id,
                APTask.work_item_id == work_item_id,
                APTask.status.in_(
                    {
                        TaskStatus.PENDING,
                        TaskStatus.WORKING,
                        TaskStatus.WAITING,
                    }
                ),
            )
        ).all()
    )
