from __future__ import annotations

from collections.abc import Mapping

from app.domain.enums import InvoiceStatus
from app.domain.models import Invoice
from app.services.errors import InvalidInvoiceStatusTransition


ALLOWED_INVOICE_TRANSITIONS: Mapping[InvoiceStatus, frozenset[InvoiceStatus]] = {
    InvoiceStatus.RECEIVED: frozenset({InvoiceStatus.PROCESSING}),
    InvoiceStatus.PROCESSING: frozenset(
        {
            InvoiceStatus.NEEDS_REVIEW,
            InvoiceStatus.READY_FOR_APPROVAL,
            InvoiceStatus.EXCEPTION,
            # Legacy compatibility for the existing validation endpoint.
            InvoiceStatus.VALIDATION_REQUIRED,
        }
    ),
    InvoiceStatus.NEEDS_REVIEW: frozenset(
        {
            InvoiceStatus.PROCESSING,
            InvoiceStatus.READY_FOR_APPROVAL,
            InvoiceStatus.EXCEPTION,
        }
    ),
    InvoiceStatus.READY_FOR_APPROVAL: frozenset(
        {InvoiceStatus.APPROVED, InvoiceStatus.EXCEPTION}
    ),
    InvoiceStatus.APPROVED: frozenset({InvoiceStatus.COMPLETED}),
    InvoiceStatus.COMPLETED: frozenset(),
    InvoiceStatus.EXCEPTION: frozenset(
        {InvoiceStatus.PROCESSING, InvoiceStatus.NEEDS_REVIEW}
    ),
    # Legacy states remain readable and usable by the original validation flow.
    InvoiceStatus.VALIDATION_REQUIRED: frozenset(
        {InvoiceStatus.VALIDATED, InvoiceStatus.EXCEPTION}
    ),
    InvoiceStatus.VALIDATED: frozenset({InvoiceStatus.READY_FOR_APPROVAL}),
}


def transition_invoice_status(
    invoice: Invoice, target_status: InvoiceStatus
) -> InvoiceStatus:
    previous_status = invoice.status
    if target_status not in ALLOWED_INVOICE_TRANSITIONS[previous_status]:
        raise InvalidInvoiceStatusTransition(
            f"Cannot transition invoice from {previous_status.value} to {target_status.value}."
        )
    invoice.status = target_status
    return previous_status
