"""Human-only capability revisions and acceptance of one durable AP step."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import require_permissions
from app.db.session import get_db
from app.domain.permissions import PermissionCode as P
from app.schemas.employee import (
    CapabilityRevisionRead, CapabilityRevisionRequest, EmployeeStepEnqueueRequest, EmployeeStepRead,
)
from app.services.authorization import AuthorizationDeniedError, TenantContext
from app.services.controlled_employee_enqueue import (
    ControlledStepConflict, enqueue_authorized_employee_step, revise_employee_capability,
)
from app.services.errors import ResourceNotFoundError, StaleInvoiceVersionError

router = APIRouter(prefix="/organizations/{organization_id}", tags=["employees"])


def _http_error(error):
    if isinstance(error, AuthorizationDeniedError):
        return HTTPException(403, "Operation is not authorized.")
    if isinstance(error, ResourceNotFoundError):
        return HTTPException(404, str(error))
    return HTTPException(409, str(error))


@router.post("/employees/{employee_id}/capability-revisions", response_model=CapabilityRevisionRead)
def capability_revision_endpoint(
    organization_id: UUID, employee_id: UUID, payload: CapabilityRevisionRequest,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.EMPLOYEE_CAPABILITIES_MANAGE))],
    db: Session = Depends(get_db),
) -> CapabilityRevisionRead:
    try:
        assignment = revise_employee_capability(db, tenant=tenant, employee_id=employee_id,
                                              decision=payload.decision)
        response = CapabilityRevisionRead.model_validate(assignment)
        db.commit()
        return response
    except (AuthorizationDeniedError, ResourceNotFoundError, ControlledStepConflict) as error:
        db.rollback()
        raise _http_error(error) from error
    except Exception:
        db.rollback()
        raise


@router.post("/work-items/{work_item_id}/employee-steps", response_model=EmployeeStepRead)
def enqueue_employee_step_endpoint(
    organization_id: UUID, work_item_id: UUID, payload: EmployeeStepEnqueueRequest,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_PROCESS))],
    db: Session = Depends(get_db),
) -> EmployeeStepRead:
    try:
        step = enqueue_authorized_employee_step(
            db, tenant=tenant, work_item_id=work_item_id,
            expected_invoice_version_id=payload.expected_invoice_version_id,
            expected_row_version=payload.expected_row_version,
        )
        response = EmployeeStepRead(
            plan_id=step.plan.id, plan_revision_number=step.plan.revision_number,
            task_id=step.task.id, task_status=step.task.status.value,
            action_id=step.action.id, action_type=step.action.action_type,
            action_version=step.action.action_version, action_status=step.action.status.value,
            job_id=step.job.id, job_status=step.job.status.value, reused=step.reused,
        )
        db.commit()
        return response
    except (AuthorizationDeniedError, ResourceNotFoundError, ControlledStepConflict,
            StaleInvoiceVersionError, ValueError) as error:
        db.rollback()
        raise _http_error(error) from error
    except Exception:
        db.rollback()
        raise
