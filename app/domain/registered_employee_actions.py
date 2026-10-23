"""Closed, immutable definitions for the two supported deterministic AP steps.

Handler references are descriptive identities only. This registry does not
import, resolve, or dispatch execution handlers.
"""
from dataclasses import dataclass
from typing import Literal
from types import MappingProxyType
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.domain.employee_capabilities import (
    AP_DETERMINISTIC_CHECKS_KEY, AP_DETERMINISTIC_CHECKS_VERSION,
)


class InvoiceStepReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    work_item_id: UUID
    invoice_id: UUID
    source_invoice_version_id: UUID
    expected_row_version: int = Field(ge=1, strict=True)


class ValidationObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(min_length=1, max_length=100)
    outcome: Literal["passed", "failed", "warning"]
    message: str = Field(min_length=1, max_length=2000)


class DuplicateResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    executed: Literal[True]
    action_type: Literal["CHECK_DUPLICATE"]
    invoice_id: UUID
    source_invoice_version_id: UUID
    invoice_number: str | None
    vendor_id: UUID
    outcome: Literal["passed", "failed", "warning"]
    duplicate_found: StrictBool
    check: ValidationObservation

    @model_validator(mode="after")
    def consistent_observation(self):
        if (self.check.code != "duplicate_invoice" or self.check.outcome != self.outcome
                or self.duplicate_found != (self.outcome == "failed")):
            raise ValueError("Inconsistent duplicate observation.")
        return self


class ValidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    executed: Literal[True]
    action_type: Literal["VALIDATE_INVOICE"]
    invoice_id: UUID
    source_invoice_version_id: UUID
    invoice_number: str | None
    validation_id: UUID
    is_valid: StrictBool
    passed_checks: tuple[ValidationObservation, ...]
    failed_checks: tuple[ValidationObservation, ...]
    warnings: tuple[ValidationObservation, ...]

    @model_validator(mode="after")
    def consistent_observations(self):
        for checks, outcome in ((self.passed_checks, "passed"), (self.failed_checks, "failed"),
                                (self.warnings, "warning")):
            if any(check.outcome != outcome for check in checks):
                raise ValueError("Validation observation is in the wrong result group.")
        if self.is_valid != (not self.failed_checks):
            raise ValueError("Inconsistent validation outcome.")
        return self


@dataclass(frozen=True)
class RegisteredEmployeeAction:
    action_type: str
    version: int
    task_type: str
    input_model: type[InvoiceStepReference]
    result_model: type[BaseModel]
    capability_profile_key: str
    capability_profile_version: int
    freshness_requirement: str
    ordering_prerequisite: tuple[str, int] | None
    replay_classification: str
    handler_reference: str


ACTION_DEFINITIONS = MappingProxyType({
    ("CHECK_DUPLICATE", 1): RegisteredEmployeeAction(
        "CHECK_DUPLICATE", 1, "DUPLICATE_CHECK", InvoiceStepReference,
        DuplicateResult, AP_DETERMINISTIC_CHECKS_KEY,
        AP_DETERMINISTIC_CHECKS_VERSION, "CURRENT_INVOICE_VERSION_AND_DUPLICATE_PROOF",
        None, "TRANSACTIONAL_DETERMINISTIC_EVIDENCE",
        "ap_execution.execute_claimed_step:CHECK_DUPLICATE:v1",
    ),
    ("VALIDATE_INVOICE", 1): RegisteredEmployeeAction(
        "VALIDATE_INVOICE", 1, "INVOICE_VALIDATION", InvoiceStepReference,
        ValidationResult, AP_DETERMINISTIC_CHECKS_KEY,
        AP_DETERMINISTIC_CHECKS_VERSION, "CURRENT_INVOICE_VERSION_AND_VALIDATION_PROOF",
        ("CHECK_DUPLICATE", 1), "TRANSACTIONAL_DETERMINISTIC_EVIDENCE",
        "ap_execution.execute_claimed_step:VALIDATE_INVOICE:v1",
    ),
})


def registered_employee_action(action_type: str, version: int) -> RegisteredEmployeeAction:
    if type(version) is not int:
        raise ValueError("Unregistered Employee action version.")
    try:
        return ACTION_DEFINITIONS[(action_type, version)]
    except (KeyError, TypeError):
        raise ValueError("Unregistered Employee action/version.") from None
