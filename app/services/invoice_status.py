from __future__ import annotations

from collections.abc import Mapping

from app.domain.enums import InvoiceStatus
from app.domain.models import Invoice
from app.services.errors import InvalidInvoiceStatusTransition


ALLOWED_INVOICE_TRANSITIONS: Mapping[InvoiceStatus, frozenset[InvoiceStatus]] = {
    InvoiceStatus.RECEIVED: frozenset({InvoiceStatus.PROCESSING}),
    InvoiceStatus.PROCESSING: frozenset({InvoiceStatus.VALIDATION_REQUIRED}),
    InvoiceStatus.VALIDATION_REQUIRED: frozenset(
        {InvoiceStatus.VALIDATED, InvoiceStatus.EXCEPTION}
    ),
    InvoiceStatus.VALIDATED: frozenset(),
    InvoiceStatus.EXCEPTION: frozenset(),
}


def transition_invoice_status(invoice: Invoice, target_status: InvoiceStatus) -> InvoiceStatus:
    previous_status = invoice.status
    if target_status not in ALLOWED_INVOICE_TRANSITIONS[previous_status]:
        raise InvalidInvoiceStatusTransition(
            f"Cannot transition invoice from {previous_status.value} to {target_status.value}."
        )
    invoice.status = target_status
    return previous_status

