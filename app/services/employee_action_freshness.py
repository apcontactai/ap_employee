"""Current proof checks for the prototype's invoice Employee actions."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import ActionStatus
from app.domain.models import (
    APWorkItem,
    EmployeeAction,
    Invoice,
    InvoiceValidation,
    InvoiceVersion,
)
from app.validation.invoice import check_duplicate_invoice


def _output_uuid(value: object) -> UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def current_invoice_action_proof(
    db: Session, *, action: EmployeeAction, lock_invoice: bool = False
) -> bool:
    """Reject historical or malformed action output as current proof.

    The interpreter locks the Invoice through its decision and any exception
    write. Planning makes a read-time observation and rechecks on its next run.
    """
    if action.status != ActionStatus.COMPLETED or action.action_type not in {
        "CHECK_DUPLICATE", "VALIDATE_INVOICE",
    }:
        return False
    output = action.output_data
    if not isinstance(output, dict):
        return False
    source_id = _output_uuid(output.get("source_invoice_version_id"))
    if source_id is None:
        return False

    work_item = db.scalar(
        select(APWorkItem).where(
            APWorkItem.id == action.work_item_id,
            APWorkItem.organization_id == action.organization_id,
        )
    )
    if work_item is None or work_item.invoice_id is None:
        return False
    if _output_uuid(output.get("invoice_id")) != work_item.invoice_id:
        return False

    statement = select(Invoice).where(
        Invoice.id == work_item.invoice_id,
        Invoice.organization_id == action.organization_id,
    )
    if lock_invoice:
        statement = statement.with_for_update()
    invoice = db.scalar(statement.execution_options(populate_existing=True))
    if invoice is None or invoice.current_version_id != source_id:
        return False
    version = db.scalar(
        select(InvoiceVersion).where(
            InvoiceVersion.id == source_id,
            InvoiceVersion.invoice_id == invoice.id,
            InvoiceVersion.organization_id == action.organization_id,
        )
    )
    if version is None:
        return False

    if action.action_type == "VALIDATE_INVOICE":
        validation_id = _output_uuid(output.get("validation_id"))
        if validation_id is None:
            return False
        validation = db.scalar(
            select(InvoiceValidation.id).where(
                InvoiceValidation.id == validation_id,
                InvoiceValidation.organization_id == action.organization_id,
                InvoiceValidation.invoice_id == invoice.id,
                InvoiceValidation.source_invoice_version_id == source_id,
            )
        )
        if validation is None:
            return False
        # Validation includes duplicate detection. Its old passed result is
        # historical observation, so it cannot grant later clearance alone.
        if output.get("is_valid") is True:
            return check_duplicate_invoice(
                db, invoice=invoice, current_version=version
            ).outcome == "passed"
        return True

    duplicate_found = output.get("duplicate_found")
    if not isinstance(duplicate_found, bool):
        return False
    fresh = check_duplicate_invoice(db, invoice=invoice, current_version=version)
    return (
        (duplicate_found is False and fresh.outcome == "passed")
        or (duplicate_found is True and fresh.outcome == "failed")
    )
