"""Human acceptance/provisioning only; all writes belong to the caller.

This module never executes an action and never commits or rolls back.
"""
from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.audit.service import allowed_human_authorization_metadata, record_audit_event
from app.db.session import validated_tenant_context
from app.domain.employee_capabilities import AP_DETERMINISTIC_CHECKS_KEY, AP_DETERMINISTIC_CHECKS_VERSION
from app.domain.enums import (
    ActionStatus, BackgroundJobStatus, EmployeeStatus, EmployeeType,
    MembershipStatus, TaskStatus, WorkItemStatus,
)
from app.domain.models import (
    APTask, APWorkItem, BackgroundJob, Employee, EmployeeAction,
    EmployeeCapabilityAssignment, OrganizationMembership, WorkPlanRevision,
)
from app.domain.permissions import PermissionCode as P
from app.domain.registered_employee_actions import InvoiceStepReference, registered_employee_action
from app.services.authorization import (
    AuthorizationDeniedError, AuthorizationDenialReason, TenantContext,
    require_legal_entity_scope, require_permissions,
)
from app.services.background_jobs import JobType, enqueue_job
from app.services.employee_planner import plan_next_action
from app.services.errors import ResourceNotFoundError, StaleInvoiceVersionError
from app.services.invoice import lock_invoice_with_current_version


class ControlledStepConflict(ValueError):
    """Persisted work is ineligible or has ambiguous controlled linkage."""


def _human(db: Session, tenant: TenantContext, permission: P) -> OrganizationMembership:
    if not isinstance(tenant, TenantContext) or validated_tenant_context(db) != tenant.organization_id:
        raise AuthorizationDeniedError(AuthorizationDenialReason.HUMAN_TENANT_CONTEXT_REQUIRED)
    # Session metadata is insufficient to authenticate a human on a worker
    # connection. Check the actual database principal before human RBAC reads.
    if db.get_bind().dialect.name == "postgresql" and db.scalar(text(
        "SELECT pg_has_role(session_user, 'ap_employee_worker', 'MEMBER')"
    )):
        raise AuthorizationDeniedError(AuthorizationDenialReason.HUMAN_TENANT_CONTEXT_REQUIRED)
    require_permissions(db, tenant, (permission,))
    membership = db.scalar(select(OrganizationMembership).where(
        OrganizationMembership.organization_id == tenant.organization_id,
        OrganizationMembership.user_id == tenant.user_id,
        OrganizationMembership.status == MembershipStatus.ACTIVE,
    ))
    if membership is None:
        raise AuthorizationDeniedError(AuthorizationDenialReason.ACTIVE_MEMBERSHIP_REQUIRED)
    return membership


def _employee(db: Session, organization_id: UUID, employee_id: UUID) -> Employee:
    employee = db.scalar(select(Employee).where(
        Employee.id == employee_id, Employee.organization_id == organization_id,
    ).with_for_update(of=Employee).execution_options(populate_existing=True))
    if employee is None:
        raise ResourceNotFoundError("Employee not found in this organization.")
    return employee


def latest_capability(db: Session, organization_id: UUID, employee_id: UUID):
    return db.scalar(select(EmployeeCapabilityAssignment).where(
        EmployeeCapabilityAssignment.organization_id == organization_id,
        EmployeeCapabilityAssignment.employee_id == employee_id,
    ).order_by(EmployeeCapabilityAssignment.revision_number.desc()).limit(1)
        .execution_options(populate_existing=True))


def revise_employee_capability(
    db: Session, *, tenant: TenantContext, employee_id: UUID,
    decision: Literal["ASSIGNED", "REVOKED"],
) -> EmployeeCapabilityAssignment:
    membership = _human(db, tenant, P.EMPLOYEE_CAPABILITIES_MANAGE)
    if decision not in {"ASSIGNED", "REVOKED"}:
        raise ValueError("Unsupported capability decision.")
    employee = _employee(db, tenant.organization_id, employee_id)
    if employee.employee_type != EmployeeType.ACCOUNTS_PAYABLE:
        raise ControlledStepConflict("Unsupported Employee type.")
    previous = latest_capability(db, tenant.organization_id, employee.id)
    assignment = EmployeeCapabilityAssignment(
        organization_id=tenant.organization_id, employee_id=employee.id,
        revision_number=1 if previous is None else previous.revision_number + 1,
        profile_key=AP_DETERMINISTIC_CHECKS_KEY, profile_version=AP_DETERMINISTIC_CHECKS_VERSION,
        decision=decision, changed_by_membership_id=membership.id,
    )
    db.add(assignment)
    db.flush()
    record_audit_event(
        db, organization_id=tenant.organization_id, actor_user_id=tenant.user_id,
        event_type="employee.capability_revision", entity_type="employee_capability_assignment",
        entity_id=assignment.id,
        metadata={**allowed_human_authorization_metadata(P.EMPLOYEE_CAPABILITIES_MANAGE),
                  "initiating_membership_id": str(membership.id), "employee_id": str(employee.id),
                  "revision_number": assignment.revision_number, "decision": decision,
                  "profile_key": assignment.profile_key, "profile_version": assignment.profile_version},
    )
    db.flush()
    return assignment


@dataclass(frozen=True)
class AcceptedEmployeeStep:
    plan: WorkPlanRevision
    task: APTask
    action: EmployeeAction
    job: BackgroundJob
    reused: bool


def _complete_plan_step(db, *, item, plan) -> AcceptedEmployeeStep:
    """Validate the entire bounded relationship, regardless of row status.

    The caller holds the WorkItem lock. Filtering by work item or active status
    here could hide additional or mislinked rows attached to this plan.
    """
    actions = list(db.scalars(select(EmployeeAction).where(
        EmployeeAction.organization_id == item.organization_id,
        EmployeeAction.plan_revision_id == plan.id,
    ).execution_options(populate_existing=True)))
    tasks = list(db.scalars(select(APTask).where(
        APTask.organization_id == item.organization_id, APTask.plan_revision_id == plan.id,
    ).execution_options(populate_existing=True)))
    if len(actions) != 1 or len(tasks) != 1:
        raise ControlledStepConflict("Incomplete or ambiguous accepted plan relationship.")
    action, task = actions[0], tasks[0]
    job = db.scalar(select(BackgroundJob).where(
        BackgroundJob.organization_id == item.organization_id,
        BackgroundJob.id == action.background_job_id,
    ).execution_options(populate_existing=True))
    try:
        definition = registered_employee_action(action.action_type, action.action_version)
        reference = InvoiceStepReference.model_validate(action.input_data)
    except ValueError:
        raise ControlledStepConflict("Invalid accepted controlled step definition.") from None
    if (plan.organization_id != item.organization_id or plan.work_item_id != item.id
        or plan.invoice_id != item.invoice_id or action.work_item_id != item.id
        or task.work_item_id != item.id or action.employee_id != item.employee_id
        or task.employee_id != item.employee_id or action.task_id != task.id
        or action.capability_assignment_id is None
        or plan.intended_action_type != definition.action_type
        or plan.intended_action_version != definition.version or task.task_type != definition.task_type
        or task.input_data != action.input_data or reference.work_item_id != item.id
        or reference.invoice_id != plan.invoice_id
        or reference.source_invoice_version_id != plan.source_invoice_version_id
        or job is None or job.job_type != JobType.AP_WORK_ITEM_STEP.value or job.payload_version != 1
        or job.payload != {"work_item_id": str(item.id)} or job.correlation_id != plan.correlation_id
        or job.idempotency_key != f"employee-step:{plan.id}"):
        raise ControlledStepConflict("Accepted controlled step relationships do not match.")
    return AcceptedEmployeeStep(plan, task, action, job, True)


def _active_step(db, *, item, version, row_version, assignment) -> AcceptedEmployeeStep | None:
    active_actions = list(db.scalars(select(EmployeeAction).where(
        EmployeeAction.organization_id == item.organization_id,
        EmployeeAction.work_item_id == item.id,
        EmployeeAction.status.in_((ActionStatus.PENDING, ActionStatus.RUNNING)),
        (EmployeeAction.plan_revision_id.is_not(None) | EmployeeAction.action_version.is_not(None)
         | EmployeeAction.background_job_id.is_not(None)),
    ).execution_options(populate_existing=True)))
    active_tasks = list(db.scalars(select(APTask).where(
        APTask.organization_id == item.organization_id, APTask.work_item_id == item.id,
        APTask.plan_revision_id.is_not(None),
        APTask.status.in_((TaskStatus.PENDING, TaskStatus.WORKING, TaskStatus.WAITING)),
    ).execution_options(populate_existing=True)))
    active_jobs = list(db.scalars(select(BackgroundJob).where(
        BackgroundJob.organization_id == item.organization_id,
        BackgroundJob.job_type == JobType.AP_WORK_ITEM_STEP.value,
        BackgroundJob.payload["work_item_id"].as_string() == str(item.id),
        BackgroundJob.status.in_((BackgroundJobStatus.PENDING, BackgroundJobStatus.RUNNING,
                                 BackgroundJobStatus.RETRY)),
    ).execution_options(populate_existing=True)))
    latest_plan = db.scalar(select(WorkPlanRevision).where(
        WorkPlanRevision.organization_id == item.organization_id,
        WorkPlanRevision.work_item_id == item.id,
    ).order_by(WorkPlanRevision.revision_number.desc()).limit(1)
        .execution_options(populate_existing=True))
    if not active_actions and not active_tasks and not active_jobs:
        if latest_plan is not None:
            previous = _complete_plan_step(db, item=item, plan=latest_plan)
            # Ordinary enqueue is not a restart/recovery command. Only a fully
            # successful terminal step may reach the planner, which still
            # requires current clean proof before advancing to validation.
            if (previous.action.status != ActionStatus.COMPLETED
                or previous.task.status != TaskStatus.COMPLETED
                or previous.job.status != BackgroundJobStatus.COMPLETED):
                raise ControlledStepConflict("Unsuccessful controlled step requires explicit recovery.")
        return None
    if len(active_actions) != 1 or len(active_tasks) != 1 or len(active_jobs) != 1:
        raise ControlledStepConflict("Ambiguous or incomplete active controlled step.")
    if latest_plan is None:
        raise ControlledStepConflict("Active controlled step has no accepted plan.")
    complete = _complete_plan_step(db, item=item, plan=latest_plan)
    plan, task, action, job = complete.plan, complete.task, complete.action, complete.job
    expected_input = InvoiceStepReference(
        work_item_id=item.id, invoice_id=item.invoice_id,
        source_invoice_version_id=version.id, expected_row_version=row_version,
    ).model_dump(mode="json")
    if (action.id != active_actions[0].id or task.id != active_tasks[0].id or job.id != active_jobs[0].id
        or plan.source_invoice_version_id != version.id
        or action.capability_assignment_id != assignment.id or action.input_data != expected_input):
        raise ControlledStepConflict("Active controlled step no longer matches accepted work.")
    return complete


def enqueue_authorized_employee_step(
    db: Session, *, tenant: TenantContext, work_item_id: UUID,
    expected_invoice_version_id: UUID, expected_row_version: int,
) -> AcceptedEmployeeStep:
    membership = _human(db, tenant, P.INVOICE_PROCESS)
    invoice_id = db.scalar(select(APWorkItem.invoice_id).where(
        APWorkItem.id == work_item_id, APWorkItem.organization_id == tenant.organization_id,
    ))
    if invoice_id is None:
        raise ResourceNotFoundError("Invoice work item not found in this organization.")
    # Shared authority-change ordering: Invoice first, then WorkItem. The
    # subsequent Employee lock also serializes against capability provisioning.
    invoice, version = lock_invoice_with_current_version(
        db, organization_id=tenant.organization_id, invoice_id=invoice_id,
    )
    item = db.scalar(select(APWorkItem).where(
        APWorkItem.id == work_item_id, APWorkItem.organization_id == tenant.organization_id,
    ).with_for_update(of=APWorkItem).execution_options(populate_existing=True))
    if item is None or item.invoice_id != invoice.id:
        raise ControlledStepConflict("Work item invoice relationship changed.")
    if invoice.legal_entity_id is not None:
        require_legal_entity_scope(db, tenant, invoice.legal_entity_id)
    if (type(expected_row_version) is not int or expected_row_version < 1
        or invoice.row_version != expected_row_version or version.id != expected_invoice_version_id):
        raise StaleInvoiceVersionError("Invoice version or row version is stale.")
    if item.status not in {WorkItemStatus.NEW, WorkItemStatus.WORKING}:
        raise ControlledStepConflict("Work item is not eligible for controlled planning.")
    employee = _employee(db, tenant.organization_id, item.employee_id)
    if employee.status != EmployeeStatus.ACTIVE or employee.employee_type != EmployeeType.ACCOUNTS_PAYABLE:
        raise ControlledStepConflict("The AP Employee is not active.")
    assignment = latest_capability(db, tenant.organization_id, employee.id)
    if (assignment is None or assignment.decision != "ASSIGNED"
        or (assignment.profile_key, assignment.profile_version)
        != (AP_DETERMINISTIC_CHECKS_KEY, AP_DETERMINISTIC_CHECKS_VERSION)):
        raise ControlledStepConflict("An explicit current AP checks capability is required.")
    # Check exceptions before reuse as well as before planning.
    from app.domain.models import APException
    from app.domain.enums import ExceptionStatus
    if db.scalar(select(APException.id).where(
        APException.organization_id == tenant.organization_id, APException.work_item_id == item.id,
        APException.status.not_in((ExceptionStatus.RESOLVED, ExceptionStatus.DISMISSED)),
    ).limit(1)) is not None:
        raise ControlledStepConflict("An open exception blocks controlled planning.")
    active = _active_step(db, item=item, version=version, row_version=invoice.row_version,
                          assignment=assignment)
    if active is not None:
        return active
    proposal = plan_next_action(db, organization_id=tenant.organization_id,
                                work_item_id=item.id, controlled_only=True)
    if proposal is None:
        raise ControlledStepConflict("No registered deterministic action is currently eligible.")
    definition = registered_employee_action(proposal.action_type, 1)
    if proposal.task_type != definition.task_type:
        raise ControlledStepConflict("Planner task does not match the registered action.")
    prerequisite = None
    if definition.action_type == "VALIDATE_INVOICE":
        from app.services.controlled_execution_proof import current_clean_duplicate_execution
        prerequisite = current_clean_duplicate_execution(db, organization_id=tenant.organization_id, work_item_id=item.id)
        if prerequisite is None:
            raise ControlledStepConflict("A trusted current clean duplicate execution is required.")
    revision = db.scalar(select(func.max(WorkPlanRevision.revision_number)).where(
        WorkPlanRevision.organization_id == tenant.organization_id,
        WorkPlanRevision.work_item_id == item.id,
    )) or 0
    correlation_id = uuid4()
    authorization = record_audit_event(
        db, organization_id=tenant.organization_id, actor_user_id=tenant.user_id,
        event_type="employee.step_authorized", entity_type="ap_work_item", entity_id=item.id,
        metadata={**allowed_human_authorization_metadata(P.INVOICE_PROCESS),
                  "initiating_membership_id": str(membership.id), "correlation_id": str(correlation_id),
                  "invoice_id": str(invoice.id), "source_invoice_version_id": str(version.id),
                  "row_version": invoice.row_version, "legal_entity_id":
                  str(invoice.legal_entity_id) if invoice.legal_entity_id else None},
    )
    db.flush()
    plan = WorkPlanRevision(
        organization_id=tenant.organization_id, work_item_id=item.id, invoice_id=invoice.id,
        source_invoice_version_id=version.id, revision_number=revision + 1,
        planner_key="DETERMINISTIC_AP_STEP", planner_version=1,
        intended_action_type=definition.action_type, intended_action_version=definition.version,
        initiating_membership_id=membership.id, authorization_audit_event_id=authorization.id,
        correlation_id=correlation_id,
        prerequisite_execution_run_id=prerequisite.run_id if prerequisite else None,
    )
    db.add(plan)
    db.flush()
    durable_input = definition.input_model(
        work_item_id=item.id, invoice_id=invoice.id, source_invoice_version_id=version.id,
        expected_row_version=invoice.row_version,
    ).model_dump(mode="json")
    task = APTask(
        organization_id=tenant.organization_id, work_item_id=item.id, employee_id=employee.id,
        plan_revision_id=plan.id, task_type=definition.task_type, status=TaskStatus.PENDING,
        priority=proposal.priority, description=proposal.reason, input_data=durable_input, result_data={},
    )
    db.add(task)
    db.flush()
    job = enqueue_job(
        db, organization_id=tenant.organization_id, job_type=JobType.AP_WORK_ITEM_STEP,
        payload={"work_item_id": str(item.id)}, correlation_id=correlation_id,
        idempotency_key=f"employee-step:{plan.id}",
    )
    action = EmployeeAction(
        organization_id=tenant.organization_id, employee_id=employee.id, work_item_id=item.id,
        task_id=task.id, plan_revision_id=plan.id, action_type=definition.action_type,
        action_version=definition.version, capability_assignment_id=assignment.id,
        background_job_id=job.id, status=ActionStatus.PENDING, input_data=durable_input,
        output_data={}, policy_evaluation={}, permission_evaluation={},
    )
    db.add(action)
    db.flush()
    record_audit_event(
        db, organization_id=tenant.organization_id, actor_user_id=tenant.user_id,
        event_type="employee.plan_accepted", entity_type="work_plan_revision", entity_id=plan.id,
        metadata={"actor_type": "HUMAN", "initiating_membership_id": str(membership.id),
                  "authorization_audit_event_id": str(authorization.id), "work_item_id": str(item.id),
                  "task_id": str(task.id), "action_id": str(action.id), "job_id": str(job.id),
                  "capability_assignment_id": str(assignment.id), "correlation_id": str(correlation_id)},
    )
    db.flush()
    return AcceptedEmployeeStep(plan, task, action, job, False)
