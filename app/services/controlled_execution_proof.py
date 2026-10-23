"""Read-only proof integrity and freshness for human controlled planning."""
from enum import Enum

from pydantic import ValidationError
from sqlalchemy import or_, select, text

from app.domain.controlled_execution import ControlledStepExecution
from app.domain.models import APException, APTask, BackgroundJob, BackgroundJobRun, EmployeeAction, EmployeeCapabilityAssignment, Invoice, InvoiceValidation, InvoiceVersion, WorkPlanRevision
from app.domain.registered_employee_actions import registered_employee_action
from app.domain.registered_employee_actions import ACTION_DEFINITIONS
from app.validation.invoice import check_duplicate_invoice


class ExecutionProofState(str, Enum):
    CURRENT = "CURRENT"
    OBSOLETE = "OBSOLETE"


class ControlledProofIntegrityError(RuntimeError):
    """Persisted prerequisite is corrupt, not an outdated business observation."""


def reject_quarantined_history(db, *, organization_id, work_item_id):
    """0026 terminal quarantine stops proposals as well as durable enqueue."""
    if db.get_bind().dialect.name != "postgresql":
        return
    if db.scalar(text("SELECT to_regclass('public.controlled_failure_dispositions')")) is None:
        if db.scalar(text("SELECT to_regclass('public.controlled_failure_observations')")) is not None:
            raise ControlledProofIntegrityError("Controlled failure disposition history is unavailable.")
        return
    if db.scalar(text("""
        SELECT EXISTS(SELECT 1 FROM public.controlled_failure_observations o
          LEFT JOIN public.controlled_failure_dispositions d ON o.run_id=d.run_id
          JOIN public.background_jobs j ON j.id=o.job_id
          WHERE o.organization_id=:org AND (j.status='DEAD_LETTER'
            OR d.decision='DEAD_LETTER' OR d.projection_status='WITHHELD_INTEGRITY')
          AND (j.payload->>'work_item_id'=:work_text
            OR EXISTS(SELECT 1 FROM public.employee_actions a WHERE a.background_job_id=j.id AND a.work_item_id=:work)
            OR EXISTS(SELECT 1 FROM public.work_plan_revisions p WHERE p.correlation_id=j.correlation_id AND p.work_item_id=:work)))
    """), {"org": organization_id, "work": work_item_id, "work_text": str(work_item_id)}):
        raise ControlledProofIntegrityError("Controlled terminal history requires operator reconciliation.")


def execution_proof_state(db, execution):
    from app.services.controlled_employee_enqueue import _complete_plan_step, ControlledStepConflict
    from app.domain.models import APWorkItem

    if execution is None:
        raise ControlledProofIntegrityError("Protected execution proof is unavailable.")
    org = execution.organization_id
    item = db.scalar(select(APWorkItem).where(APWorkItem.id == execution.work_item_id, APWorkItem.organization_id == org))
    plan = db.scalar(select(WorkPlanRevision).where(WorkPlanRevision.id == execution.plan_revision_id, WorkPlanRevision.organization_id == org))
    run = db.scalar(select(BackgroundJobRun).where(BackgroundJobRun.id == execution.run_id, BackgroundJobRun.organization_id == org))
    invoice = db.scalar(select(Invoice).where(Invoice.id == execution.invoice_id, Invoice.organization_id == org))
    version = db.scalar(select(InvoiceVersion).where(InvoiceVersion.id == execution.source_invoice_version_id, InvoiceVersion.organization_id == org))
    if any(row is None for row in (item, plan, run, invoice, version)):
        raise ControlledProofIntegrityError("Protected proof relationship is unavailable.")
    if (execution.action_type, execution.action_version) not in ACTION_DEFINITIONS:
        raise ControlledProofIntegrityError("Protected proof action is unsupported.")
    try:
        step = _complete_plan_step(db, item=item, plan=plan)
        definition = registered_employee_action(execution.action_type, execution.action_version)
        if execution.gate_decision == "ALLOWED":
            result = definition.result_model.model_validate(execution.canonical_result)
        elif execution.gate_decision in {"DENIED", "STALE"}:
            result = None
        else:
            raise ControlledProofIntegrityError("Protected gate decision is invalid.")
    except (ControlledStepConflict, ValidationError) as error:
        raise ControlledProofIntegrityError("Protected proof relationship or result is invalid.") from error
    capability = db.scalar(select(EmployeeCapabilityAssignment).where(
        EmployeeCapabilityAssignment.id == step.action.capability_assignment_id,
        EmployeeCapabilityAssignment.organization_id == org,
        EmployeeCapabilityAssignment.employee_id == item.employee_id,
    ))
    allowed = execution.gate_decision == "ALLOWED"
    if (execution.gate_version != 1 or execution.handler_version != 1
        or capability is None or capability.decision != "ASSIGNED"
        or (capability.profile_key,capability.profile_version) != ("AP_DETERMINISTIC_CHECKS",1)
        or (plan.planner_key,plan.planner_version) != ("DETERMINISTIC_AP_STEP",1)
        or step.action.id != execution.action_id or run.job_id != step.job.id
        or run.claim_service_identity_id != execution.service_identity_id or run.claim_transaction_id is None
        or run.claim_transaction_id == execution.execution_transaction_id
        or run.finished_at is None or run.outcome is None or run.outcome.value != "COMPLETED" or run.failure is not None
        or step.job.status.value != "COMPLETED"
        or step.action.status.value != ("COMPLETED" if allowed else "BLOCKED")
        or step.task.status.value != ("COMPLETED" if allowed else "WAITING" if execution.gate_decision == "DENIED" else "CANCELLED")
        or run.attempt_number != step.job.attempt_count or step.job.lease_owner is not None
        or step.job.lease_expires_at is not None or step.action.gate_decision != execution.gate_decision
        or step.action.gate_service_identity_id != execution.service_identity_id
        or step.action.gate_checked_at != execution.gate_checked_at
        or step.action.started_at != (execution.gate_checked_at if allowed else None)
        or step.task.started_at != (execution.gate_checked_at if allowed else None)
        or step.action.completed_at != execution.completed_at
        or step.task.completed_at != (execution.completed_at if allowed else None)
        or run.finished_at < execution.completed_at
        or run.lease_owner != f"{execution.service_identity_id}:{run.id}"
        or step.job.max_attempts != 3 or step.job.timeout_seconds != 300
        or len(list(db.scalars(select(EmployeeAction.id).where(
            EmployeeAction.organization_id == org,EmployeeAction.background_job_id == step.job.id)))) != 1
        or db.scalar(select(BackgroundJobRun.id).where(BackgroundJobRun.job_id == step.job.id,
                    BackgroundJobRun.organization_id == org,BackgroundJobRun.finished_at.is_(None)).limit(1)) is not None
        or item.invoice_id != invoice.id or plan.invoice_id != invoice.id or version.invoice_id != invoice.id
        or plan.source_invoice_version_id != version.id
        or (execution.action_type == "CHECK_DUPLICATE" and plan.prerequisite_execution_run_id is not None)
        or (execution.action_type == "VALIDATE_INVOICE" and plan.prerequisite_execution_run_id is None)
        or step.action.input_data["expected_row_version"] != execution.expected_row_version):
        raise ControlledProofIntegrityError("Protected proof is incoherent.")
    if not allowed:
        reasons = ({"EMPLOYEE_INACTIVE", "CAPABILITY_NOT_CURRENT", "INITIATING_MEMBERSHIP_INACTIVE",
                    "LEGAL_ENTITY_INVALID", "OPEN_BLOCKING_EXCEPTION"} if execution.gate_decision == "DENIED"
                   else {"INVOICE_INPUT_CHANGED", "DUPLICATE_PROOF_OBSOLETE"})
        if (execution.business_outcome is not None or execution.canonical_result is not None
            or execution.validation_id is not None or execution.exception_id is not None
            or execution.gate_reason not in reasons
            or step.task.result_data != {"gate_decision":execution.gate_decision,"gate_reason":execution.gate_reason}):
            raise ControlledProofIntegrityError("Protected blocked result is incoherent.")
        # Valid handled denials certify no business clearance.
        return ExecutionProofState.CURRENT
    if (execution.gate_reason != "CONTROLLED_EXECUTION_AUTHORIZED"
        or step.action.output_data != execution.canonical_result or result.invoice_id != invoice.id
        or result.source_invoice_version_id != version.id or result.invoice_number != version.invoice_number):
        raise ControlledProofIntegrityError("Protected result source is incoherent.")
    if execution.action_type == "CHECK_DUPLICATE":
        outcomes = {
            "DUPLICATE_CLEAR":("passed", "No duplicate invoice was found."),
            "DUPLICATE_FOUND":("failed", "Another invoice exists with the same organization, vendor, and invoice number."),
            "MISSING_INVOICE_NUMBER":("warning", "Duplicate check skipped because invoice number is missing."),
        }
        expected = outcomes.get(execution.business_outcome)
        if (expected is None or (result.outcome,result.check.message) != expected
            or execution.validation_id is not None
            or plan.prerequisite_execution_run_id is not None
            or result.vendor_id != version.vendor_id
            or (not version.invoice_number or not version.invoice_number.strip()) != (result.outcome == "warning")
            or step.task.result_data != {"business_outcome":execution.business_outcome,"output":execution.canonical_result}):
            raise ControlledProofIntegrityError("Protected duplicate outcome is invalid.")
    else:
        validation = db.scalar(select(InvoiceValidation).where(
            InvoiceValidation.id == execution.validation_id, InvoiceValidation.organization_id == org,
            InvoiceValidation.invoice_id == invoice.id, InvoiceValidation.source_invoice_version_id == version.id,
        ))
        if (validation is None or result.validation_id != validation.id
            or execution.business_outcome != ("VALIDATION_PASSED" if result.is_valid else "VALIDATION_FAILED")
            or execution.canonical_result["passed_checks"] != validation.passed_checks
            or execution.canonical_result["failed_checks"] != validation.failed_checks
            or execution.canonical_result["warnings"] != validation.warnings
            or step.task.result_data != {"business_outcome":"UNSUPPORTED_NEXT_STAGE" if result.is_valid else "VALIDATION_FAILED","output":execution.canonical_result}):
            raise ControlledProofIntegrityError("Protected validation evidence is incoherent.")
        observations = [check for checks in (result.passed_checks,result.failed_checks,result.warnings)
                        for check in checks if check.code == "duplicate_invoice"]
        if len(observations) != 1:
            raise ControlledProofIntegrityError("Protected validation duplicate evidence is incoherent.")
    exceptional = execution.business_outcome in {"DUPLICATE_FOUND", "VALIDATION_FAILED"}
    if exceptional:
        exception = db.execute(select(APException.exception_type,APException.detected_by,APException.evidence).where(
            APException.id == execution.exception_id,APException.organization_id == org,
            APException.work_item_id == item.id,APException.invoice_id == invoice.id,
        )).one_or_none()
        evidence = {"work_item_id":str(item.id),"invoice_id":str(invoice.id),"action_id":str(step.action.id),
                    "source_invoice_version_id":str(version.id),"validation_id":str(execution.validation_id) if execution.validation_id else None}
        if (exception is None or exception.exception_type.value != ("DUPLICATE" if execution.action_type == "CHECK_DUPLICATE" else "SYSTEM")
            or exception.detected_by != "employee_action:" + execution.action_type or exception.evidence != evidence):
            raise ControlledProofIntegrityError("Protected exception evidence is incoherent.")
    elif execution.exception_id is not None:
        raise ControlledProofIntegrityError("Unexpected protected exception evidence.")
    if invoice.current_version_id != version.id or invoice.row_version != execution.expected_row_version:
        return ExecutionProofState.OBSOLETE
    if execution.action_type == "CHECK_DUPLICATE" and check_duplicate_invoice(db, invoice=invoice, current_version=version).outcome != result.outcome:
        return ExecutionProofState.OBSOLETE
    if execution.action_type == "VALIDATE_INVOICE" and check_duplicate_invoice(db, invoice=invoice, current_version=version).outcome != observations[0].outcome:
        return ExecutionProofState.OBSOLETE
    return ExecutionProofState.CURRENT


def validated_execution_history(db, *, organization_id, work_item_id):
    """Distinguish uncertified legacy work from missing required certificates.

    Immutable Run provenance and exact prerequisite links establish the need for
    history. Gate/outcome and mutable Action output are never discovery filters.
    """
    if db.get_bind().dialect.name == "postgresql" and db.scalar(text("SELECT to_regclass('public.controlled_step_executions')")) is None:
        if db.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid=to_regclass('public.background_job_runs') AND attname IN ('claim_service_identity_id','claim_transaction_id') AND NOT attisdropped)")):
            raise ControlledProofIntegrityError("Protected execution history is unavailable.")
        return []  # Actual pre-0025 schema; no legacy row is certified.
    reject_quarantined_history(db, organization_id=organization_id, work_item_id=work_item_id)
    plans = list(db.scalars(select(WorkPlanRevision).where(
        WorkPlanRevision.organization_id == organization_id,WorkPlanRevision.work_item_id == work_item_id,
    ).execution_options(populate_existing=True)))
    plan_ids = [p.id for p in plans]
    prerequisite_ids = [p.prerequisite_execution_run_id for p in plans if p.prerequisite_execution_run_id is not None]
    actions = list(db.scalars(select(EmployeeAction).where(
        EmployeeAction.organization_id == organization_id,
        or_(EmployeeAction.work_item_id == work_item_id,EmployeeAction.plan_revision_id.in_(plan_ids)),
    ).execution_options(populate_existing=True)))
    jobs = list(db.scalars(select(BackgroundJob).where(
        BackgroundJob.organization_id == organization_id,
        or_(BackgroundJob.id.in_([a.background_job_id for a in actions if a.background_job_id is not None]),
            BackgroundJob.payload["work_item_id"].as_string() == str(work_item_id)),
    ).execution_options(populate_existing=True)))
    runs = list(db.scalars(select(BackgroundJobRun).where(
        BackgroundJobRun.organization_id == organization_id,
        or_(BackgroundJobRun.job_id.in_([j.id for j in jobs]),BackgroundJobRun.id.in_(prerequisite_ids)),
    ).execution_options(populate_existing=True)))
    executions = list(db.scalars(select(ControlledStepExecution).where(
        ControlledStepExecution.organization_id == organization_id,
        or_(ControlledStepExecution.work_item_id == work_item_id,
            ControlledStepExecution.plan_revision_id.in_(plan_ids),
            ControlledStepExecution.action_id.in_([a.id for a in actions]),
            ControlledStepExecution.run_id.in_([r.id for r in runs] + prerequisite_ids)),
    ).order_by(ControlledStepExecution.completed_at.desc(), ControlledStepExecution.run_id)
      .execution_options(populate_existing=True)))
    certificates = {e.run_id:e for e in executions}
    for run in runs:
        identity = run.claim_service_identity_id is not None
        transaction = run.claim_transaction_id is not None
        if identity != transaction:
            raise ControlledProofIntegrityError("Claim provenance is incomplete.")
        if identity and run.outcome is not None and run.outcome.value == "COMPLETED" and run.id not in certificates:
            raise ControlledProofIntegrityError("Completed database execution certificate is missing.")
    if any(ref not in certificates for ref in prerequisite_ids):
        raise ControlledProofIntegrityError("Referenced execution certificate is missing.")
    for plan in plans:
        if plan.prerequisite_execution_run_id is not None:
            reference = certificates[plan.prerequisite_execution_run_id]
            if (plan.intended_action_type != "VALIDATE_INVOICE" or reference.action_type != "CHECK_DUPLICATE"
                or reference.action_version != 1 or reference.gate_decision != "ALLOWED"
                or reference.business_outcome != "DUPLICATE_CLEAR"
                or reference.work_item_id != plan.work_item_id or reference.invoice_id != plan.invoice_id
                or reference.source_invoice_version_id != plan.source_invoice_version_id):
                raise ControlledProofIntegrityError("Plan prerequisite is not trusted clean duplicate evidence.")
    tasks = list(db.scalars(select(APTask).where(APTask.organization_id == organization_id,
        or_(APTask.work_item_id == work_item_id,APTask.plan_revision_id.in_(plan_ids)))))
    for job in jobs:
        job_runs = [r for r in runs if r.job_id == job.id]
        if not any(r.claim_service_identity_id is not None for r in job_runs):
            continue  # Legacy/null provenance is explicitly uncertified.
        completed = (job.status.value == "COMPLETED"
            or any(a.background_job_id == job.id and a.status.value == "COMPLETED" for a in actions)
            or any(t.status.value == "COMPLETED" and any(a.background_job_id == job.id and a.task_id == t.id for a in actions) for t in tasks))
        if completed:
            current = [r for r in job_runs if r.attempt_number == job.attempt_count]
            if len(current) != 1 or current[0].claim_service_identity_id is None or current[0].id not in certificates:
                raise ControlledProofIntegrityError("Completed controlled work has inconsistent provenance.")
    classified = []
    for execution in executions:
        if execution.work_item_id != work_item_id:
            raise ControlledProofIntegrityError("Protected execution belongs to another work item.")
        classified.append((execution,execution_proof_state(db,execution)))
    return classified


def current_clean_duplicate_execution(db, *, organization_id, work_item_id):
    history = validated_execution_history(db,organization_id=organization_id,work_item_id=work_item_id)
    for execution, state in history:
        if (execution.action_type == "CHECK_DUPLICATE" and execution.gate_decision == "ALLOWED"
            and execution.business_outcome == "DUPLICATE_CLEAR" and state == ExecutionProofState.CURRENT):
            return execution
    return None
