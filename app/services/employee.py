from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import String, cast, select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.domain.enums import (
    ActionStatus,
    EmployeeStatus,
    EmployeeType,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    TaskStatus,
    WorkItemStatus,
    WorkItemType,
)
from app.domain.models import (
    APException,
    APTask,
    APWorkItem,
    Employee,
    EmployeeAction,
    Invoice,
)
from app.services.errors import ResourceNotFoundError
from app.services.invoice import get_invoice_with_current_version


def get_or_create_ap_employee(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None = None,
) -> Employee:
    """Return the organization's AP Employee, creating it if necessary.

    V1 has one employee type: Accounts Payable.

    Employee creation is deterministic and does not involve the LLM.
    """

    employee = db.scalar(
        select(Employee).where(
            Employee.organization_id == organization_id,
            Employee.employee_type == EmployeeType.ACCOUNTS_PAYABLE,
        )
    )

    if employee is not None:
        if employee.status == EmployeeStatus.DISABLED:
            raise ValueError(
                "The organization's AP Employee is disabled."
            )

        return employee

    employee = Employee(
        organization_id=organization_id,
        name="AP Employee",
        employee_type=EmployeeType.ACCOUNTS_PAYABLE,
        status=EmployeeStatus.ACTIVE,
        configuration={},
    )

    db.add(employee)
    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.created",
        entity_type="employee",
        entity_id=employee.id,
        metadata={
            "employee_type": EmployeeType.ACCOUNTS_PAYABLE.value,
            "name": employee.name,
        },
    )

    db.commit()
    db.refresh(employee)

    return employee


def get_employee(
    db: Session,
    *,
    organization_id: UUID,
    employee_id: UUID,
) -> Employee:
    employee = db.scalar(
        select(Employee).where(
            Employee.id == employee_id,
            Employee.organization_id == organization_id,
        )
    )

    if employee is None:
        raise ResourceNotFoundError(
            "Employee not found in this organization."
        )

    return employee


def create_invoice_work_item(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    invoice_id: UUID,
    employee_id: UUID | None = None,
    priority: int = 100,
    source_type: str | None = None,
    source_reference: str | None = None,
) -> APWorkItem:
    """Create AP work owned by the AP Employee for an invoice.

    This function only creates the responsibility record. It does not
    process, approve, pay, or post the invoice.
    """

    invoice = db.scalar(
        select(Invoice).where(
            Invoice.id == invoice_id,
            Invoice.organization_id == organization_id,
        )
    )

    if invoice is None:
        raise ResourceNotFoundError(
            "Invoice not found in this organization."
        )

    if employee_id is None:
        employee = get_or_create_ap_employee(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
        )
    else:
        employee = get_employee(
            db,
            organization_id=organization_id,
            employee_id=employee_id,
        )

        if employee.employee_type != EmployeeType.ACCOUNTS_PAYABLE:
            raise ValueError(
                "The selected employee is not an Accounts Payable Employee."
            )

        if employee.status != EmployeeStatus.ACTIVE:
            raise ValueError(
                "The selected AP Employee is not active."
            )

    existing_work_item = db.scalar(
        select(APWorkItem).where(
            APWorkItem.organization_id == organization_id,
            APWorkItem.invoice_id == invoice_id,
            APWorkItem.employee_id == employee.id,
            APWorkItem.work_type == WorkItemType.INVOICE,
            APWorkItem.status.not_in(
                {
                    WorkItemStatus.COMPLETED,
                    WorkItemStatus.CANCELLED,
                }
            ),
        )
    )

    if existing_work_item is not None:
        return existing_work_item

    work_item = APWorkItem(
        organization_id=organization_id,
        employee_id=employee.id,
        invoice_id=invoice.id,
        work_type=WorkItemType.INVOICE,
        status=WorkItemStatus.NEW,
        priority=priority,
        source_type=source_type,
        source_reference=source_reference,
    )

    db.add(work_item)
    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.work_item_created",
        entity_type="ap_work_item",
        entity_id=work_item.id,
        metadata={
            "employee_id": str(employee.id),
            "invoice_id": str(invoice.id),
            "work_type": work_item.work_type.value,
            "priority": work_item.priority,
        },
    )

    db.commit()
    db.refresh(work_item)

    return work_item


def get_work_item(
    db: Session,
    *,
    organization_id: UUID,
    work_item_id: UUID,
) -> APWorkItem:
    """Return an AP work item scoped to its organization.

    The database column remains a PostgreSQL UUID. The explicit cast on
    the ID comparison avoids the UUID-binding issue encountered in the
    current development environment while preserving organization
    isolation through the native UUID comparison.
    """

    work_item = db.scalar(
        select(APWorkItem).where(
            cast(APWorkItem.id, String) == str(work_item_id),
            APWorkItem.organization_id == organization_id,
        )
    )

    if work_item is None:
        raise ResourceNotFoundError(
            "AP work item not found in this organization."
        )

    return work_item


def create_task(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    work_item_id: UUID,
    task_type: str,
    description: str | None = None,
    priority: int = 100,
    input_data: dict[str, object] | None = None,
    due_at: datetime | None = None,
) -> APTask:
    """Create a task for the AP Employee's work item."""

    work_item = get_work_item(
        db,
        organization_id=organization_id,
        work_item_id=work_item_id,
    )

    task = APTask(
        organization_id=organization_id,
        work_item_id=work_item.id,
        employee_id=work_item.employee_id,
        task_type=task_type,
        status=TaskStatus.PENDING,
        priority=priority,
        description=description,
        input_data=input_data or {},
        result_data={},
        due_at=due_at,
    )

    db.add(task)
    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.task_created",
        entity_type="ap_task",
        entity_id=task.id,
        metadata={
            "work_item_id": str(work_item.id),
            "employee_id": str(work_item.employee_id),
            "task_type": task.task_type,
        },
    )

    db.commit()
    db.refresh(task)

    return task


def start_work_item(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    work_item_id: UUID,
) -> APWorkItem:
    work_item = get_work_item(
        db,
        organization_id=organization_id,
        work_item_id=work_item_id,
    )

    if work_item.status != WorkItemStatus.NEW:
        raise ValueError(
            f"Work item cannot start from {work_item.status.value}."
        )

    now = datetime.now().astimezone()

    work_item.status = WorkItemStatus.WORKING
    work_item.started_at = now
    work_item.assigned_at = now

    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.work_item_started",
        entity_type="ap_work_item",
        entity_id=work_item.id,
        metadata={
            "previous_status": WorkItemStatus.NEW.value,
            "new_status": WorkItemStatus.WORKING.value,
        },
    )

    db.commit()
    db.refresh(work_item)

    return work_item


def start_task(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    task_id: UUID,
) -> APTask:
    task = db.scalar(
        select(APTask).where(
            APTask.id == task_id,
            APTask.organization_id == organization_id,
        )
    )

    if task is None:
        raise ResourceNotFoundError(
            "AP task not found in this organization."
        )

    if task.status != TaskStatus.PENDING:
        raise ValueError(
            f"Task cannot start from {task.status.value}."
        )

    now = datetime.now().astimezone()

    task.status = TaskStatus.WORKING
    task.started_at = now

    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.task_started",
        entity_type="ap_task",
        entity_id=task.id,
        metadata={
            "work_item_id": str(task.work_item_id),
            "task_type": task.task_type,
        },
    )

    db.commit()
    db.refresh(task)

    return task


def record_employee_action(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    employee_id: UUID,
    work_item_id: UUID,
    action_type: str,
    task_id: UUID | None = None,
    input_data: dict[str, object] | None = None,
    policy_evaluation: dict[str, object] | None = None,
    permission_evaluation: dict[str, object] | None = None,
) -> EmployeeAction:
    """Record an action the AI Employee intends to or has performed.

    Recording an action does not mean the action itself has been
    authorized or completed.
    """

    employee = get_employee(
        db,
        organization_id=organization_id,
        employee_id=employee_id,
    )

    work_item = get_work_item(
        db,
        organization_id=organization_id,
        work_item_id=work_item_id,
    )

    if work_item.employee_id != employee.id:
        raise ValueError(
            "The work item does not belong to the specified employee."
        )

    if task_id is not None:
        task = db.scalar(
            select(APTask).where(
                APTask.id == task_id,
                APTask.organization_id == organization_id,
            )
        )

        if task is None:
            raise ResourceNotFoundError(
                "AP task not found in this organization."
            )

        if task.work_item_id != work_item.id:
            raise ValueError(
                "The task does not belong to the specified work item."
            )

    action = EmployeeAction(
        organization_id=organization_id,
        employee_id=employee.id,
        work_item_id=work_item.id,
        task_id=task_id,
        action_type=action_type,
        status=ActionStatus.PENDING,
        input_data=input_data or {},
        output_data={},
        policy_evaluation=policy_evaluation or {},
        permission_evaluation=permission_evaluation or {},
    )

    db.add(action)
    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.action_recorded",
        entity_type="employee_action",
        entity_id=action.id,
        metadata={
            "employee_id": str(employee.id),
            "work_item_id": str(work_item.id),
            "task_id": (
                str(task_id)
                if task_id is not None
                else None
            ),
            "action_type": action.action_type,
            "status": action.status.value,
        },
    )

    db.commit()
    db.refresh(action)

    return action


def complete_task(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    task_id: UUID,
    result_data: dict[str, object] | None = None,
) -> APTask:
    task = db.scalar(
        select(APTask).where(
            APTask.id == task_id,
            APTask.organization_id == organization_id,
        )
    )

    if task is None:
        raise ResourceNotFoundError(
            "AP task not found in this organization."
        )

    if task.status != TaskStatus.WORKING:
        raise ValueError(
            f"Task cannot be completed from {task.status.value}."
        )

    task.status = TaskStatus.COMPLETED
    task.result_data = result_data or {}
    task.completed_at = datetime.now().astimezone()

    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.task_completed",
        entity_type="ap_task",
        entity_id=task.id,
        metadata={
            "work_item_id": str(task.work_item_id),
            "task_type": task.task_type,
        },
    )

    db.commit()
    db.refresh(task)

    return task


def wait_for_information(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    work_item_id: UUID,
) -> APWorkItem:
    work_item = get_work_item(
        db,
        organization_id=organization_id,
        work_item_id=work_item_id,
    )

    if work_item.status != WorkItemStatus.WORKING:
        raise ValueError(
            f"Work item cannot wait for information from "
            f"{work_item.status.value}."
        )

    now = datetime.now().astimezone()

    work_item.status = WorkItemStatus.WAITING_FOR_INFORMATION
    work_item.waiting_since = now

    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.work_item_waiting",
        entity_type="ap_work_item",
        entity_id=work_item.id,
        metadata={
            "previous_status": WorkItemStatus.WORKING.value,
            "new_status": WorkItemStatus.WAITING_FOR_INFORMATION.value,
        },
    )

    db.commit()
    db.refresh(work_item)

    return work_item


def wait_for_human(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    work_item_id: UUID,
) -> APWorkItem:
    work_item = get_work_item(
        db,
        organization_id=organization_id,
        work_item_id=work_item_id,
    )

    if work_item.status != WorkItemStatus.WORKING:
        raise ValueError(
            f"Work item cannot wait for human from "
            f"{work_item.status.value}."
        )

    now = datetime.now().astimezone()

    work_item.status = WorkItemStatus.WAITING_FOR_HUMAN
    work_item.waiting_since = now

    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.work_item_waiting_for_human",
        entity_type="ap_work_item",
        entity_id=work_item.id,
        metadata={
            "previous_status": WorkItemStatus.WORKING.value,
            "new_status": WorkItemStatus.WAITING_FOR_HUMAN.value,
        },
    )

    db.commit()
    db.refresh(work_item)

    return work_item


def complete_work_item(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    work_item_id: UUID,
) -> APWorkItem:
    work_item = get_work_item(
        db,
        organization_id=organization_id,
        work_item_id=work_item_id,
    )

    if work_item.status not in {
        WorkItemStatus.WORKING,
        WorkItemStatus.RECONCILING,
        WorkItemStatus.READY_FOR_ACCOUNTING,
        WorkItemStatus.READY_FOR_PAYMENT,
    }:
        raise ValueError(
            f"Work item cannot be completed from "
            f"{work_item.status.value}."
        )

    work_item.status = WorkItemStatus.COMPLETED
    work_item.completed_at = datetime.now().astimezone()

    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.work_item_completed",
        entity_type="ap_work_item",
        entity_id=work_item.id,
        metadata={
            "previous_status": "ACTIVE",
            "new_status": WorkItemStatus.COMPLETED.value,
        },
    )

    db.commit()
    db.refresh(work_item)

    return work_item


def create_exception(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    work_item_id: UUID,
    exception_type: ExceptionType,
    severity: ExceptionSeverity,
    description: str,
    detected_by: str,
    invoice_id: UUID | None = None,
    evidence: dict[str, object] | None = None,
    recommended_action: str | None = None,
) -> APException:
    """Create an operational exception for Employee investigation."""

    work_item = get_work_item(
        db,
        organization_id=organization_id,
        work_item_id=work_item_id,
    )

    if invoice_id is not None:
        invoice = db.scalar(
            select(Invoice).where(
                Invoice.id == invoice_id,
                Invoice.organization_id == organization_id,
            )
        )

        if invoice is None:
            raise ResourceNotFoundError(
                "Invoice not found in this organization."
            )

        if work_item.invoice_id != invoice.id:
            raise ValueError(
                "The invoice does not belong to the specified work item."
            )

    exception = APException(
        organization_id=organization_id,
        work_item_id=work_item.id,
        invoice_id=invoice_id,
        exception_type=exception_type,
        severity=severity,
        status=ExceptionStatus.OPEN,
        detected_by=detected_by,
        description=description,
        evidence=evidence or {},
        recommended_action=recommended_action,
    )

    db.add(exception)
    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="employee.exception_created",
        entity_type="ap_exception",
        entity_id=exception.id,
        metadata={
            "work_item_id": str(work_item.id),
            "invoice_id": (
                str(invoice_id)
                if invoice_id is not None
                else None
            ),
            "exception_type": exception_type.value,
            "severity": severity.value,
            "detected_by": detected_by,
        },
    )

    db.commit()
    db.refresh(exception)

    return exception


def run_employee_step(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    work_item_id: UUID,
) -> dict[str, object]:
    """Run exactly one controlled AP Employee work cycle.

    The cycle is:

        planner
        -> task
        -> action
        -> execution
        -> result interpretation

    This function intentionally executes only one planned action.
    It does not create an unrestricted autonomous loop.
    """

    from app.services.employee_actions import execute_registered_action
    from app.services.employee_decisioning import interpret_action_result
    from app.services.employee_planner import plan_next_action

    work_item = get_work_item(
        db,
        organization_id=organization_id,
        work_item_id=work_item_id,
    )

    if work_item.invoice_id is not None:
        get_invoice_with_current_version(
            db,
            organization_id=organization_id,
            invoice_id=work_item.invoice_id,
        )

    employee = get_employee(
        db,
        organization_id=organization_id,
        employee_id=work_item.employee_id,
    )

    if employee.status != EmployeeStatus.ACTIVE:
        raise ValueError(
            "The AP Employee assigned to this work item is not active."
        )

    if work_item.status == WorkItemStatus.NEW:
        start_work_item(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            work_item_id=work_item.id,
        )

    plan = plan_next_action(
        db,
        organization_id=organization_id,
        work_item_id=work_item.id,
    )

    if plan is None:
        return {
            "work_item_id": str(work_item.id),
            "employee_id": str(employee.id),
            "decision": "NO_ACTION",
            "action_created": False,
            "reason": (
                "The planner found no executable action for "
                "the current work-item state."
            ),
        }

    task = create_task(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        work_item_id=work_item.id,
        task_type=plan.task_type,
        description=plan.reason,
        priority=plan.priority,
        input_data={
            "planned_action_type": plan.action_type,
            "planner_reason": plan.reason,
            "planner_priority": plan.priority,
        },
    )

    start_task(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        task_id=task.id,
    )

    action = record_employee_action(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        employee_id=employee.id,
        work_item_id=work_item.id,
        task_id=task.id,
        action_type=plan.action_type,
        input_data={
            "planned_by": "employee_planner",
            "planner_reason": plan.reason,
            "planner_priority": plan.priority,
        },
    )

    executed_action = execute_registered_action(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action_id=action.id,
    )

    if executed_action.status != ActionStatus.COMPLETED:
        return {
            "work_item_id": str(work_item.id),
            "employee_id": str(employee.id),
            "task_id": str(task.id),
            "action_id": str(executed_action.id),
            "decision": "ACTION_FAILED",
            "action_created": True,
            "action_status": executed_action.status.value,
            "error": executed_action.error_message,
        }

    decision = interpret_action_result(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action_id=executed_action.id,
    )

    complete_task(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        task_id=task.id,
        result_data=decision,
    )

    return {
        "work_item_id": str(work_item.id),
        "employee_id": str(employee.id),
        "task_id": str(task.id),
        "action_id": str(executed_action.id),
        "action_type": executed_action.action_type,
        "action_status": executed_action.status.value,
        "decision": decision,
    }
