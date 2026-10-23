"""Thin worker adapter. PostgreSQL alone gates, computes, records and completes.

Claim is committed separately. This adapter never commits. Uncaught errors roll
back the execution transaction; observed failures return for caller commit, then
fixed database disposition in a fresh transaction.
"""
from dataclasses import dataclass
from enum import Enum
from uuid import UUID
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.session import bind_configured_worker_context
from app.domain.enums import WorkItemStatus
from app.domain.models import EmployeeAction
from app.services.background_job_claims import ClaimedJob
from app.services.background_job_finalization import TechnicalFailure, TechnicalFailureCode
from app.services.controlled_execution_proof import ControlledProofIntegrityError


class ControlledExecutionError(RuntimeError):
    """Uncaptured error; the code is diagnostic, never controlled authority."""
    failure = TechnicalFailure(TechnicalFailureCode.EXECUTION_ERROR)


class GateDecision(str, Enum):
    ALLOWED = 'ALLOWED'
    DENIED = 'DENIED'
    STALE = 'STALE'


@dataclass(frozen=True)
class HandledEmployeeStep:
    plan_id: UUID
    task_id: UUID
    action_id: UUID
    job_id: UUID
    gate_decision: GateDecision
    work_item_status: WorkItemStatus
    exception_id: UUID | None


class ObservedEmployeeFailure(BaseModel):
    """Commit this outer transaction before requesting its fixed disposition."""
    model_config = ConfigDict(extra='forbid', frozen=True)
    result_kind: Literal['FAILURE_OBSERVED']
    organization_id: UUID
    job_id: UUID
    run_id: UUID
    classification: Literal['PREPARATION_DEADLOCK','EXECUTION_DEADLOCK','INTEGRITY','COMPUTATION','DATA_EXCEPTION','CONSTRAINT_VIOLATION','LEASE_EXPIRED']
    origin: Literal['DATABASE_OBSERVED','RECOVERY_OBSERVED']
    target_binding: Literal['VERIFIED','WITHHELD_INTEGRITY']


class _DatabaseResult(BaseModel):
    model_config = ConfigDict(extra='forbid')
    plan_id: UUID
    task_id: UUID
    action_id: UUID
    job_id: UUID
    run_id: UUID
    gate_decision: GateDecision
    work_item_status: WorkItemStatus
    exception_id: UUID | None
    business_outcome: str | None


def execute_claimed_employee_step(db: Session, *, claim: ClaimedJob, action_id: UUID | None = None) -> HandledEmployeeStep | ObservedEmployeeFailure:
    try:
        if not isinstance(claim, ClaimedJob) or db.get_bind().dialect.name != 'postgresql':
            raise ControlledExecutionError('A PostgreSQL claimed delivery is required.')
        organization = bind_configured_worker_context(db)  # deployment assertions only
        if organization != claim.organization_id:
            raise ControlledExecutionError('Claim assertion is unavailable.')
        with db.no_autoflush:
            if action_id is None:
                ids = list(db.scalars(select(EmployeeAction.id).where(
                    EmployeeAction.organization_id == organization,
                    EmployeeAction.background_job_id == claim.job_id,
                )))
                if len(ids) != 1:
                    raise ControlledExecutionError('Controlled relationship is unavailable.')
                action_id = ids[0]
            raw = db.scalar(text('SELECT ap_execution.execute_claimed_step(:job,:run,:attempt,:owner,:action)'),
                {'job':claim.job_id,'run':claim.run_id,'attempt':claim.attempt_number,
                 'owner':claim.lease_owner,'action':action_id})
        if isinstance(raw, dict) and raw.get('result_kind') == 'FAILURE_OBSERVED':
            observed = ObservedEmployeeFailure.model_validate(raw)
            if (observed.job_id != claim.job_id or observed.run_id != claim.run_id
                    or observed.organization_id != organization or observed.origin != 'DATABASE_OBSERVED'):
                raise ControlledExecutionError('Database observation assertion failed.')
            # Do not raise or roll back: the caller owns the observation commit.
            return observed
        result = _DatabaseResult.model_validate(raw)
        if (result.job_id != claim.job_id or result.run_id != claim.run_id or result.action_id != action_id):
            raise ControlledExecutionError('Database result assertion failed.')
        return HandledEmployeeStep(result.plan_id,result.task_id,result.action_id,result.job_id,
                                  result.gate_decision,result.work_item_status,result.exception_id)
    except DBAPIError as error:
        db.rollback()
        diagnostic = getattr(getattr(error.orig,'diag',None),'message_primary',None)
        if diagnostic == 'CONTROLLED_PROOF_INTEGRITY':
            raise ControlledProofIntegrityError('Protected prerequisite integrity failed.') from None
        raise ControlledExecutionError('Controlled execution transaction failed.') from None
    except (ControlledExecutionError, ControlledProofIntegrityError):
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise ControlledExecutionError('Controlled execution transaction failed.') from None


def disposition_observed_failure(db: Session, *, observation: ObservedEmployeeFailure) -> dict:
    """Fresh transaction only; PostgreSQL requires a committed observation.

    The IDs are assertions/references, never failure authority. No helper commits.
    """
    organization = bind_configured_worker_context(db)
    if organization != observation.organization_id:
        raise ControlledExecutionError('Observation assertion is unavailable.')
    result = db.scalar(text('SELECT ap_execution.dispose_controlled_failure(:job,:run)'),
                       {'job': observation.job_id, 'run': observation.run_id})
    if UUID(result['run_id']) != observation.run_id:
        raise ControlledExecutionError('Disposition assertion failed.')
    return result


def report_worker_diagnostic(db: Session, *, claim: ClaimedJob, code: str) -> dict:
    """Bounded and powerless diagnostic; cannot close a claim or consume budget."""
    bind_configured_worker_context(db)
    return db.scalar(text('SELECT ap_execution.report_claim(:job,:run,:attempt,:owner,:code)'),
        {'job': claim.job_id, 'run': claim.run_id, 'attempt': claim.attempt_number,
         'owner': claim.lease_owner, 'code': code})


def reconcile_employee_step(db: Session, *, claim: ClaimedJob) -> dict:
    """Read durable truth after uncertain acknowledgement; never infer failure."""
    bind_configured_worker_context(db)
    return db.scalar(text('SELECT ap_execution.reconcile_step(:job,:run)'),
                     {'job': claim.job_id, 'run': claim.run_id})
