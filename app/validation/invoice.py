from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.models import Invoice, InvoiceValidation, InvoiceVersion, Vendor


CheckOutcome = Literal["passed", "failed", "warning"]


@dataclass(frozen=True)
class ValidationCheck:
    code: str
    outcome: CheckOutcome
    message: str

    def as_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "outcome": self.outcome,
            "message": self.message,
        }


@dataclass(frozen=True)
class InvoiceValidationResult:
    passed_checks: list[ValidationCheck]
    failed_checks: list[ValidationCheck]
    warnings: list[ValidationCheck]

    @property
    def is_valid(self) -> bool:
        return not self.failed_checks


def check_duplicate_invoice(
    db: Session,
    *,
    invoice: Invoice,
    current_version: InvoiceVersion,
) -> ValidationCheck:
    """Perform the deterministic duplicate-invoice check.

    A duplicate is defined by the existing V1 validation rule:

    - same organization
    - same vendor
    - same invoice number
    - different invoice record

    This function does not modify the invoice or create an exception.
    It only returns the deterministic result.
    """

    if (
        not current_version.invoice_number
        or not current_version.invoice_number.strip()
    ):
        return ValidationCheck(
            code="duplicate_invoice",
            outcome="warning",
            message=(
                "Duplicate check skipped because invoice number is missing."
            ),
        )

    duplicate = db.scalar(
        select(Invoice.id)
        .join(
            InvoiceVersion,
            (InvoiceVersion.id == Invoice.current_version_id)
            & (InvoiceVersion.invoice_id == Invoice.id)
            & (InvoiceVersion.organization_id == Invoice.organization_id),
        )
        .where(
            Invoice.organization_id == invoice.organization_id,
            InvoiceVersion.vendor_id == current_version.vendor_id,
            InvoiceVersion.invoice_number == current_version.invoice_number,
            Invoice.id != invoice.id,
        )
    )

    if duplicate is None:
        return ValidationCheck(
            code="duplicate_invoice",
            outcome="passed",
            message="No duplicate invoice was found.",
        )

    return ValidationCheck(
        code="duplicate_invoice",
        outcome="failed",
        message=(
            "Another invoice exists with the same organization, "
            "vendor, and invoice number."
        ),
    )


def validate_invoice(
    db: Session,
    invoice: Invoice,
    current_version: InvoiceVersion,
) -> InvoiceValidationResult:
    """Apply explicit, provider-independent rules to an invoice."""

    passed: list[ValidationCheck] = []
    failed: list[ValidationCheck] = []
    warnings: list[ValidationCheck] = []

    def add(
        outcome: CheckOutcome,
        code: str,
        message: str,
    ) -> None:
        target = {
            "passed": passed,
            "failed": failed,
            "warning": warnings,
        }[outcome]

        target.append(
            ValidationCheck(
                code=code,
                outcome=outcome,
                message=message,
            )
        )

    vendor = db.scalar(
        select(Vendor.id).where(
            Vendor.id == current_version.vendor_id,
            Vendor.organization_id == invoice.organization_id,
        )
    )

    if vendor is None:
        add(
            "failed",
            "vendor_organization",
            "Vendor does not belong to the invoice organization.",
        )
    else:
        add(
            "passed",
            "vendor_organization",
            "Vendor belongs to the invoice organization.",
        )

    if (
        current_version.invoice_number
        and current_version.invoice_number.strip()
    ):
        add(
            "passed",
            "invoice_number_present",
            "Invoice number is present.",
        )
    else:
        add(
            "failed",
            "invoice_number_present",
            "Invoice number is required.",
        )

    if current_version.invoice_date is not None:
        add(
            "passed",
            "invoice_date_valid",
            "Invoice date is present and valid.",
        )
    else:
        add(
            "failed",
            "invoice_date_valid",
            "Invoice date is required.",
        )

    if current_version.currency and current_version.currency.strip():
        add(
            "passed",
            "currency_present",
            "Currency is present.",
        )

        if len(current_version.currency.strip()) != 3:
            add(
                "warning",
                "currency_format",
                "Currency is not a three-character code.",
            )
    else:
        add(
            "failed",
            "currency_present",
            "Currency is required.",
        )

    _validate_money_field(
        "total",
        current_version.total,
        required=True,
        add=add,
    )

    _validate_money_field(
        "subtotal",
        current_version.subtotal,
        required=False,
        add=add,
    )

    _validate_money_field(
        "tax",
        current_version.tax,
        required=False,
        add=add,
    )

    if (
        current_version.subtotal is not None
        and current_version.tax is not None
        and current_version.total is not None
    ):
        component_total = current_version.subtotal + current_version.tax
        if component_total == current_version.total:
            add(
                "passed",
                "amount_components_match_total",
                "Subtotal plus tax equals total.",
            )
        else:
            add(
                "failed",
                "amount_components_match_total",
                "Subtotal plus tax must equal total.",
            )
    else:
        add(
            "warning",
            "amount_components_match_total",
            (
                "Subtotal, tax, and total are required "
                "to compare amount components."
            ),
        )

    duplicate_check = check_duplicate_invoice(
        db,
        invoice=invoice,
        current_version=current_version,
    )

    add(
        duplicate_check.outcome,
        duplicate_check.code,
        duplicate_check.message,
    )

    return InvoiceValidationResult(
        passed_checks=passed,
        failed_checks=failed,
        warnings=warnings,
    )


def persist_validation_result(
    db: Session,
    *,
    invoice: Invoice,
    current_version: InvoiceVersion,
    result: InvoiceValidationResult,
) -> InvoiceValidation:
    validation = InvoiceValidation(
        organization_id=invoice.organization_id,
        invoice_id=invoice.id,
        source_invoice_version_id=current_version.id,
        passed_checks=[
            check.as_dict()
            for check in result.passed_checks
        ],
        failed_checks=[
            check.as_dict()
            for check in result.failed_checks
        ],
        warnings=[
            check.as_dict()
            for check in result.warnings
        ],
    )

    db.add(validation)
    db.flush()

    return validation


def _validate_money_field(
    field_name: str,
    value: Decimal | None,
    *,
    required: bool,
    add,
) -> None:
    if value is None:
        if required:
            add(
                "failed",
                f"{field_name}_present",
                f"{field_name.capitalize()} is required.",
            )
        else:
            add(
                "warning",
                f"{field_name}_present",
                f"{field_name.capitalize()} was not provided.",
            )

        return

    if value < Decimal("0"):
        add(
            "failed",
            f"{field_name}_non_negative",
            f"{field_name.capitalize()} must be non-negative.",
        )
    else:
        add(
            "passed",
            f"{field_name}_non_negative",
            f"{field_name.capitalize()} is non-negative.",
        )
