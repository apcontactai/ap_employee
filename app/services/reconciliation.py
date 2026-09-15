from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.models import (
    Invoice,
    InvoiceExtraction,
    InvoiceReconciliation,
    Vendor,
)
from app.services.errors import ResourceNotFoundError


ReconciliationOutcome = Literal[
    "match",
    "difference",
    "missing_from_extraction",
    "missing_from_record",
    "unknown",
    "not_comparable",
]

OverallReconciliationStatus = Literal[
    "match",
    "difference",
    "incomplete",
]


@dataclass(frozen=True)
class ReconciliationFieldResult:
    result: ReconciliationOutcome
    stored_value: str | None
    extracted_value: str | None
    message: str


@dataclass(frozen=True)
class InvoiceReconciliationResult:
    overall_status: OverallReconciliationStatus
    results: dict[str, ReconciliationFieldResult]


def _value_to_string(value: object) -> str | None:
    if value is None:
        return None

    if isinstance(value, date):
        return value.isoformat()

    if isinstance(value, Decimal):
        return str(value)

    return str(value)


def _normalize_string(value: object) -> str | None:
    if value is None:
        return None

    value = str(value).strip()

    return value or None


def _normalize_currency(value: object) -> str | None:
    value = _normalize_string(value)

    if value is None:
        return None

    return value.upper()


def _normalize_date(value: object) -> date | None:
    if value is None:
        return None

    if isinstance(value, date):
        return value

    value = _normalize_string(value)

    if value is None:
        return None

    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _normalize_decimal(value: object) -> Decimal | None:
    if value is None:
        return None

    if isinstance(value, Decimal):
        return value

    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _compare_string(
    *,
    stored: object,
    extracted: object,
    label: str,
    currency: bool = False,
) -> ReconciliationFieldResult:
    stored_normalized = (
        _normalize_currency(stored)
        if currency
        else _normalize_string(stored)
    )

    extracted_normalized = (
        _normalize_currency(extracted)
        if currency
        else _normalize_string(extracted)
    )

    if stored_normalized is None and extracted_normalized is None:
        return ReconciliationFieldResult(
            result="unknown",
            stored_value=None,
            extracted_value=None,
            message=f"{label} is unavailable in both records.",
        )

    if extracted_normalized is None:
        return ReconciliationFieldResult(
            result="missing_from_extraction",
            stored_value=_value_to_string(stored_normalized),
            extracted_value=None,
            message=(
                f"{label} is present in the stored invoice "
                "but missing from the extraction."
            ),
        )

    if stored_normalized is None:
        return ReconciliationFieldResult(
            result="missing_from_record",
            stored_value=None,
            extracted_value=_value_to_string(extracted_normalized),
            message=(
                f"{label} is present in the extraction "
                "but missing from the stored invoice."
            ),
        )

    if stored_normalized == extracted_normalized:
        return ReconciliationFieldResult(
            result="match",
            stored_value=_value_to_string(stored_normalized),
            extracted_value=_value_to_string(extracted_normalized),
            message=f"{label} matches.",
        )

    return ReconciliationFieldResult(
        result="difference",
        stored_value=_value_to_string(stored_normalized),
        extracted_value=_value_to_string(extracted_normalized),
        message=(
            f"{label} differs between the stored invoice "
            "and extraction."
        ),
    )


def _compare_date(
    *,
    stored: object,
    extracted: object,
    label: str,
) -> ReconciliationFieldResult:
    stored_normalized = _normalize_date(stored)
    extracted_normalized = _normalize_date(extracted)

    if stored_normalized is None and extracted_normalized is None:
        return ReconciliationFieldResult(
            result="unknown",
            stored_value=None,
            extracted_value=None,
            message=f"{label} is unavailable in both records.",
        )

    if extracted_normalized is None:
        return ReconciliationFieldResult(
            result="missing_from_extraction",
            stored_value=_value_to_string(stored_normalized),
            extracted_value=None,
            message=(
                f"{label} is present in the stored invoice "
                "but missing from the extraction."
            ),
        )

    if stored_normalized is None:
        return ReconciliationFieldResult(
            result="missing_from_record",
            stored_value=None,
            extracted_value=_value_to_string(extracted_normalized),
            message=(
                f"{label} is present in the extraction "
                "but missing from the stored invoice."
            ),
        )

    if stored_normalized == extracted_normalized:
        return ReconciliationFieldResult(
            result="match",
            stored_value=_value_to_string(stored_normalized),
            extracted_value=_value_to_string(extracted_normalized),
            message=f"{label} matches.",
        )

    return ReconciliationFieldResult(
        result="difference",
        stored_value=_value_to_string(stored_normalized),
        extracted_value=_value_to_string(extracted_normalized),
        message=(
            f"{label} differs between the stored invoice "
            "and extraction."
        ),
    )


def _compare_money(
    *,
    stored: object,
    extracted: object,
    label: str,
) -> ReconciliationFieldResult:
    stored_normalized = _normalize_decimal(stored)
    extracted_normalized = _normalize_decimal(extracted)

    if stored_normalized is None and extracted_normalized is None:
        return ReconciliationFieldResult(
            result="unknown",
            stored_value=None,
            extracted_value=None,
            message=f"{label} is unavailable in both records.",
        )

    if extracted_normalized is None:
        return ReconciliationFieldResult(
            result="missing_from_extraction",
            stored_value=_value_to_string(stored_normalized),
            extracted_value=None,
            message=(
                f"{label} is present in the stored invoice "
                "but missing from the extraction."
            ),
        )

    if stored_normalized is None:
        return ReconciliationFieldResult(
            result="missing_from_record",
            stored_value=None,
            extracted_value=_value_to_string(extracted_normalized),
            message=(
                f"{label} is present in the extraction "
                "but missing from the stored invoice."
            ),
        )

    if stored_normalized == extracted_normalized:
        return ReconciliationFieldResult(
            result="match",
            stored_value=_value_to_string(stored_normalized),
            extracted_value=_value_to_string(extracted_normalized),
            message=f"{label} matches.",
        )

    return ReconciliationFieldResult(
        result="difference",
        stored_value=_value_to_string(stored_normalized),
        extracted_value=_value_to_string(extracted_normalized),
        message=(
            f"{label} differs between the stored invoice "
            "and extraction."
        ),
    )


def _get_extracted_value(
    extracted_data: dict[str, object],
    field_name: str,
) -> object:
    aliases: dict[str, tuple[str, ...]] = {
        "vendor_name": (
            "vendor_name",
            "vendor",
            "vendorName",
        ),
        "invoice_number": (
            "invoice_number",
            "invoiceNumber",
            "invoice_no",
        ),
        "invoice_date": (
            "invoice_date",
            "invoiceDate",
        ),
        "currency": (
            "currency",
            "currency_code",
            "currencyCode",
        ),
        "subtotal": (
            "subtotal",
        ),
        "tax": (
            "tax",
        ),
        "total": (
            "total",
        ),
    }

    for key in aliases[field_name]:
        if key in extracted_data:
            return extracted_data[key]

    return None


def _calculate_overall_status(
    results: dict[str, ReconciliationFieldResult],
) -> OverallReconciliationStatus:
    outcomes = {
        result.result
        for result in results.values()
    }

    if "difference" in outcomes:
        return "difference"

    if (
        "missing_from_extraction" in outcomes
        or "missing_from_record" in outcomes
        or "unknown" in outcomes
        or "not_comparable" in outcomes
    ):
        return "incomplete"

    return "match"


def _serialize_results(
    results: dict[str, ReconciliationFieldResult],
) -> dict[str, dict[str, object]]:
    return {
        field_name: {
            "result": field_result.result,
            "stored_value": field_result.stored_value,
            "extracted_value": field_result.extracted_value,
            "message": field_result.message,
        }
        for field_name, field_result in results.items()
    }


def reconcile_invoice(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
    extraction_id: UUID,
) -> tuple[
    InvoiceReconciliation,
    InvoiceReconciliationResult,
]:
    # ---------------------------------------------------------
    # 1. Load invoice within the organization.
    # ---------------------------------------------------------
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

    # ---------------------------------------------------------
    # 2. Load the invoice's vendor within the organization.
    # ---------------------------------------------------------
    vendor = db.scalar(
        select(Vendor).where(
            Vendor.id == invoice.vendor_id,
            Vendor.organization_id == organization_id,
        )
    )

    if vendor is None:
        raise ResourceNotFoundError(
            "Vendor not found in this organization."
        )

    # ---------------------------------------------------------
    # 3. Load the requested extraction.
    #
    # IMPORTANT:
    # Use extraction_id from the function argument.
    # Do not reference `extraction` before it exists.
    # ---------------------------------------------------------
    extraction = db.scalar(
        select(InvoiceExtraction).where(
            InvoiceExtraction.id == extraction_id,
            InvoiceExtraction.organization_id == organization_id,
            InvoiceExtraction.invoice_id == invoice_id,
        )
    )

    if extraction is None:
        raise ResourceNotFoundError(
            "Invoice extraction not found for this invoice."
        )

    # ---------------------------------------------------------
    # 4. Only completed extractions can be reconciled.
    # ---------------------------------------------------------
    if extraction.status.value != "COMPLETED":
        raise ValueError(
            "Only completed invoice extractions can be reconciled."
        )

    # ---------------------------------------------------------
    # 5. Make sure structured extraction data exists.
    # ---------------------------------------------------------
    extracted_data = extraction.extracted_data

    if not isinstance(extracted_data, dict):
        raise ValueError(
            "The selected invoice extraction does not contain "
            "structured extracted data."
        )

    # ---------------------------------------------------------
    # 6. Compare stored invoice with AI extraction.
    # ---------------------------------------------------------
    results: dict[str, ReconciliationFieldResult] = {
        "vendor_name": _compare_string(
            stored=vendor.name,
            extracted=_get_extracted_value(
                extracted_data,
                "vendor_name",
            ),
            label="Vendor name",
        ),
        "invoice_number": _compare_string(
            stored=invoice.invoice_number,
            extracted=_get_extracted_value(
                extracted_data,
                "invoice_number",
            ),
            label="Invoice number",
        ),
        "invoice_date": _compare_date(
            stored=invoice.invoice_date,
            extracted=_get_extracted_value(
                extracted_data,
                "invoice_date",
            ),
            label="Invoice date",
        ),
        "currency": _compare_string(
            stored=invoice.currency,
            extracted=_get_extracted_value(
                extracted_data,
                "currency",
            ),
            label="Currency",
            currency=True,
        ),
        "subtotal": _compare_money(
            stored=invoice.subtotal,
            extracted=_get_extracted_value(
                extracted_data,
                "subtotal",
            ),
            label="Subtotal",
        ),
        "tax": _compare_money(
            stored=invoice.tax,
            extracted=_get_extracted_value(
                extracted_data,
                "tax",
            ),
            label="Tax",
        ),
        "total": _compare_money(
            stored=invoice.total,
            extracted=_get_extracted_value(
                extracted_data,
                "total",
            ),
            label="Total",
        ),
    }

    overall_status = _calculate_overall_status(results)

    serialized_results = _serialize_results(results)

    # ---------------------------------------------------------
    # 7. Find the current reconciliation for this exact
    #    organization + invoice + extraction combination.
    # ---------------------------------------------------------
    reconciliation = db.scalar(
        select(InvoiceReconciliation).where(
            InvoiceReconciliation.organization_id == organization_id,
            InvoiceReconciliation.invoice_id == invoice_id,
            InvoiceReconciliation.extraction_id == extraction_id,
        )
    )

    now = datetime.now(timezone.utc)

    # ---------------------------------------------------------
    # 8. Update existing reconciliation or create a new one.
    #
    # This allows a human correction to be reflected when the
    # same extraction is reconciled again.
    # ---------------------------------------------------------
    if reconciliation is None:
        reconciliation = InvoiceReconciliation(
            organization_id=organization_id,
            invoice_id=invoice_id,
            extraction_id=extraction_id,
            overall_status=overall_status,
            results_json=serialized_results,
            performed_at=now,
        )

        db.add(reconciliation)

    else:
        reconciliation.overall_status = overall_status
        reconciliation.results_json = serialized_results
        reconciliation.performed_at = now

    db.flush()

    return (
        reconciliation,
        InvoiceReconciliationResult(
            overall_status=overall_status,
            results=results,
        ),
    )