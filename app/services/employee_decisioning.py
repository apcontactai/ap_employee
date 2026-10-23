from __future__ import annotations

from uuid import UUID
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import (
    ActionStatus,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
)
from app.domain.models import APException, EmployeeAction
from app.services.employee import create_exception
from app.services.employee_action_freshness import current_invoice_action_proof
from app.services.errors import ResourceNotFoundError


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


def interpret_action_result(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    action_id: UUID,
) -> dict[str, object]:
    """Interpret the business meaning of a completed Employee action.

    The action executor answers:
        "Did the operation execute successfully?"

    This service answers:
        "What does the operation's result mean for the AP work?"

    It does not execute the underlying AP operation itself.
    """

    action = get_action(
        db,
        organization_id=organization_id,
        action_id=action_id,
    )

    if action.status != ActionStatus.COMPLETED:
        raise ValueError(
            f"Only completed actions can have their results interpreted. "
            f"Current status is {action.status.value}."
        )

    output = action.output_data or {}

    if action.action_type in {"CHECK_DUPLICATE", "VALIDATE_INVOICE"}:
        if not current_invoice_action_proof(
            db, action=action, lock_invoice=True
        ):
            return {
                "action_id": str(action.id),
                "action_type": action.action_type,
                "decision": "NO_DECISION",
                "continue_processing": False,
                "exception_created": False,
                "reason": "Action result cannot prove current invoice work; run it again.",
            }

    if action.action_type == "CHECK_DUPLICATE":
        return _interpret_duplicate_result(
            db,
            action=action,
            output=output,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
        )

    if action.action_type == "VALIDATE_INVOICE":
        return _interpret_invoice_validation_result(
            db,
            action=action,
            output=output,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
        )

    return {
        "action_id": str(action.id),
        "action_type": action.action_type,
        "decision": "NO_DECISION",
        "continue_processing": True,
        "exception_created": False,
        "reason": (
            "No business-result interpreter is registered for "
            f"action type '{action.action_type}'."
        ),
    }


def _interpret_duplicate_result(
    db: Session,
    *,
    action: EmployeeAction,
    output: dict[str, object],
    organization_id: UUID,
    actor_user_id: UUID | None,
) -> dict[str, object]:
    duplicate_found = output.get("duplicate_found")

    if duplicate_found is True:
        exception = _get_existing_open_exception(
            db,
            organization_id=organization_id,
            work_item_id=action.work_item_id,
            exception_type=ExceptionType.DUPLICATE,
        )

        if exception is None:
            exception = create_exception(
                db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                work_item_id=action.work_item_id,
                invoice_id=_optional_uuid(output.get("invoice_id")),
                exception_type=ExceptionType.DUPLICATE,
                severity=ExceptionSeverity.HIGH,
                description=(
                    "A possible duplicate invoice was detected by "
                    "the AP Employee."
                ),
                detected_by="employee_action:CHECK_DUPLICATE",
                evidence={
                    "action_id": str(action.id),
                    "invoice_id": output.get("invoice_id"),
                    "invoice_number": output.get("invoice_number"),
                    "vendor_id": output.get("vendor_id"),
                    "check": output.get("check"),
                },
                recommended_action=(
                    "Review the matching invoice records and determine "
                    "whether this invoice is a true duplicate."
                ),
            )

        return {
            "action_id": str(action.id),
            "action_type": action.action_type,
            "decision": "EXCEPTION",
            "continue_processing": False,
            "exception_created": True,
            "exception_id": str(exception.id),
            "exception_type": exception.exception_type.value,
            "reason": (
                "Duplicate invoice detection returned a positive result. "
                "Normal AP processing must stop until the duplicate is "
                "investigated."
            ),
        }

    if duplicate_found is False:
        return {
            "action_id": str(action.id),
            "action_type": action.action_type,
            "decision": "CONTINUE",
            "continue_processing": True,
            "exception_created": False,
            "reason": (
                "No duplicate invoice was found. "
                "Normal AP processing can continue."
            ),
        }

    return {
        "action_id": str(action.id),
        "action_type": action.action_type,
        "decision": "EXCEPTION",
        "continue_processing": False,
        "exception_created": False,
        "reason": (
            "The duplicate-check action completed, but its result "
            "did not contain a definitive duplicate_found value."
        ),
    }


def _interpret_invoice_validation_result(
    db: Session,
    *,
    action: EmployeeAction,
    output: dict[str, object],
    organization_id: UUID,
    actor_user_id: UUID | None,
) -> dict[str, object]:
    is_valid = output.get("is_valid")

    if is_valid is True:
        return {
            "action_id": str(action.id),
            "action_type": action.action_type,
            "decision": "CONTINUE",
            "continue_processing": True,
            "exception_created": False,
            "reason": (
                "Deterministic invoice validation passed. "
                "Normal AP processing can continue."
            ),
        }

    if is_valid is False:
        failed_checks = output.get("failed_checks", [])

        exception = _get_existing_open_exception(
            db,
            organization_id=organization_id,
            work_item_id=action.work_item_id,
            exception_type=ExceptionType.SYSTEM,
        )

        if exception is None:
            exception = create_exception(
                db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                work_item_id=action.work_item_id,
                invoice_id=_optional_uuid(output.get("invoice_id")),
                exception_type=ExceptionType.SYSTEM,
                severity=ExceptionSeverity.MEDIUM,
                description=(
                    "Deterministic invoice validation identified "
                    "one or more issues that prevent safe continuation."
                ),
                detected_by="employee_action:VALIDATE_INVOICE",
                evidence={
                    "action_id": str(action.id),
                    "invoice_id": output.get("invoice_id"),
                    "invoice_number": output.get("invoice_number"),
                    "validation_id": output.get("validation_id"),
                    "failed_checks": failed_checks,
                    "warnings": output.get("warnings", []),
                    "passed_checks": output.get("passed_checks", []),
                },
                recommended_action=(
                    "Review the failed validation checks, correct the "
                    "invoice data or obtain the required information, "
                    "then resume AP processing."
                ),
            )

        return {
            "action_id": str(action.id),
            "action_type": action.action_type,
            "decision": "EXCEPTION",
            "continue_processing": False,
            "exception_created": True,
            "exception_id": str(exception.id),
            "exception_type": exception.exception_type.value,
            "reason": (
                "Invoice validation failed. Normal AP processing "
                "must stop until the validation issue is resolved."
            ),
        }

    return {
        "action_id": str(action.id),
        "action_type": action.action_type,
        "decision": "EXCEPTION",
        "continue_processing": False,
        "exception_created": False,
        "reason": (
            "The invoice-validation action completed, but its result "
            "did not contain a definitive is_valid value."
        ),
    }


@dataclass(frozen=True)
class OpenExceptionReference:
    id: UUID
    exception_type: ExceptionType


def _get_existing_open_exception(
    db: Session,
    *,
    organization_id: UUID,
    work_item_id: UUID,
    exception_type: ExceptionType,
) -> OpenExceptionReference | None:
    exception = db.execute(
        select(APException.id, APException.exception_type).where(
            APException.organization_id == organization_id,
            APException.work_item_id == work_item_id,
            APException.exception_type == exception_type,
            APException.status.not_in(
                {
                    ExceptionStatus.RESOLVED,
                    ExceptionStatus.DISMISSED,
                }
            ),
        ).order_by(APException.opened_at, APException.id).limit(1)
    ).one_or_none()

    return OpenExceptionReference(*exception) if exception else None


def _optional_uuid(value: object) -> UUID | None:
    if value is None:
        return None

    if isinstance(value, UUID):
        return value

    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            return None

    return None
