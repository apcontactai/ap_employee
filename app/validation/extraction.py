from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Mapping


CheckOutcome = str


@dataclass(frozen=True)
class ExtractionValidationCheck:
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
class ExtractionValidationResult:
    passed_checks: list[ExtractionValidationCheck]
    failed_checks: list[ExtractionValidationCheck]
    warnings: list[ExtractionValidationCheck]

    @property
    def is_valid(self) -> bool:
        return not self.failed_checks

    def as_dict(self) -> dict[str, object]:
        return {
            "is_valid": self.is_valid,
            "passed_checks": [
                check.as_dict() for check in self.passed_checks
            ],
            "failed_checks": [
                check.as_dict() for check in self.failed_checks
            ],
            "warnings": [
                check.as_dict() for check in self.warnings
            ],
        }


def validate_extraction_candidate(
    fields: Mapping[str, object],
) -> ExtractionValidationResult:
    """Validate AI-extracted invoice fields using deterministic rules.

    This function never calls an AI provider and never changes the invoice
    record. It evaluates the extracted candidate as untrusted data.
    """

    passed: list[ExtractionValidationCheck] = []
    failed: list[ExtractionValidationCheck] = []
    warnings: list[ExtractionValidationCheck] = []

    def add(
        outcome: CheckOutcome,
        code: str,
        message: str,
    ) -> None:
        check = ExtractionValidationCheck(
            code=code,
            outcome=outcome,
            message=message,
        )

        if outcome == "passed":
            passed.append(check)
        elif outcome == "failed":
            failed.append(check)
        else:
            warnings.append(check)

    _validate_text_field(
        fields,
        field_name="vendor_name",
        required=True,
        add=add,
    )

    _validate_text_field(
        fields,
        field_name="invoice_number",
        required=True,
        add=add,
    )

    _validate_date_field(
        fields,
        field_name="invoice_date",
        required=True,
        add=add,
    )

    _validate_currency_field(
        fields,
        field_name="currency",
        required=True,
        add=add,
    )

    subtotal = _validate_money_field(
        fields,
        field_name="subtotal",
        required=False,
        add=add,
    )

    tax = _validate_money_field(
        fields,
        field_name="tax",
        required=False,
        add=add,
    )

    total = _validate_money_field(
        fields,
        field_name="total",
        required=True,
        add=add,
    )

    if subtotal is not None and tax is not None and total is not None:
        if subtotal + tax == total:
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
            "Subtotal, tax, and total are required to compare amount components.",
        )

    return ExtractionValidationResult(
        passed_checks=passed,
        failed_checks=failed,
        warnings=warnings,
    )


def _validate_text_field(
    fields: Mapping[str, object],
    *,
    field_name: str,
    required: bool,
    add,
) -> None:
    value = fields.get(field_name)

    if value is None:
        if required:
            add(
                "failed",
                f"{field_name}_present",
                f"{field_name.replace('_', ' ').capitalize()} is required.",
            )
        else:
            add(
                "warning",
                f"{field_name}_present",
                f"{field_name.replace('_', ' ').capitalize()} was not provided.",
            )
        return

    if not isinstance(value, str):
        add(
            "failed",
            f"{field_name}_type",
            f"{field_name.replace('_', ' ').capitalize()} must be text.",
        )
        return

    if not value.strip():
        add(
            "failed",
            f"{field_name}_present",
            f"{field_name.replace('_', ' ').capitalize()} cannot be blank.",
        )
        return

    add(
        "passed",
        f"{field_name}_present",
        f"{field_name.replace('_', ' ').capitalize()} is present.",
    )


def _validate_date_field(
    fields: Mapping[str, object],
    *,
    field_name: str,
    required: bool,
    add,
) -> None:
    value = fields.get(field_name)

    if value is None:
        if required:
            add(
                "failed",
                f"{field_name}_present",
                "Invoice date is required.",
            )
        else:
            add(
                "warning",
                f"{field_name}_present",
                "Invoice date was not provided.",
            )
        return

    if not isinstance(value, str):
        add(
            "failed",
            f"{field_name}_format",
            "Invoice date must be an ISO date string in YYYY-MM-DD format.",
        )
        return

    try:
        date.fromisoformat(value)
    except ValueError:
        add(
            "failed",
            f"{field_name}_format",
            "Invoice date must be a valid ISO date in YYYY-MM-DD format.",
        )
        return

    add(
        "passed",
        f"{field_name}_format",
        "Invoice date is a valid ISO date.",
    )


def _validate_currency_field(
    fields: Mapping[str, object],
    *,
    field_name: str,
    required: bool,
    add,
) -> None:
    value = fields.get(field_name)

    if value is None:
        if required:
            add(
                "failed",
                f"{field_name}_present",
                "Currency is required.",
            )
        else:
            add(
                "warning",
                f"{field_name}_present",
                "Currency was not provided.",
            )
        return

    if not isinstance(value, str):
        add(
            "failed",
            f"{field_name}_format",
            "Currency must be a three-letter ISO-style code.",
        )
        return

    normalized = value.strip().upper()

    if len(normalized) != 3 or not normalized.isalpha():
        add(
            "failed",
            f"{field_name}_format",
            "Currency must be a three-letter alphabetic code.",
        )
        return

    add(
        "passed",
        f"{field_name}_format",
        "Currency has a valid three-letter format.",
    )


def _validate_money_field(
    fields: Mapping[str, object],
    *,
    field_name: str,
    required: bool,
    add,
) -> Decimal | None:
    value = fields.get(field_name)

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
        return None

    if not isinstance(value, str):
        add(
            "failed",
            f"{field_name}_format",
            f"{field_name.capitalize()} must be a decimal string.",
        )
        return None

    try:
        amount = Decimal(value.strip())
    except InvalidOperation:
        add(
            "failed",
            f"{field_name}_format",
            f"{field_name.capitalize()} must be a valid decimal value.",
        )
        return None

    if not amount.is_finite():
        add(
            "failed",
            f"{field_name}_format",
            f"{field_name.capitalize()} must be a finite decimal value.",
        )
        return None

    if amount < Decimal("0"):
        add(
            "failed",
            f"{field_name}_non_negative",
            f"{field_name.capitalize()} must be non-negative.",
        )
        return None

    add(
        "passed",
        f"{field_name}_valid",
        f"{field_name.capitalize()} is a valid non-negative decimal.",
    )

    return amount