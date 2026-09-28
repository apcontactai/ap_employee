"""Read-time freshness for immutable validation and reconciliation results."""

from __future__ import annotations

from enum import Enum
from uuid import UUID

from app.domain.models import InvoiceReconciliation, InvoiceValidation


class FreshnessState(str, Enum):
    UNVERIFIED = "UNVERIFIED"
    STALE = "STALE"
    RECHECK_REQUIRED = "RECHECK_REQUIRED"
    CURRENT = "CURRENT"


def validation_authority_freshness(
    validation: InvoiceValidation, current_version_id: UUID | None
) -> FreshnessState:
    if validation.source_invoice_version_id is None or current_version_id is None:
        return FreshnessState.UNVERIFIED
    if validation.source_invoice_version_id != current_version_id:
        return FreshnessState.STALE
    return FreshnessState.CURRENT


def validation_freshness(
    validation: InvoiceValidation, current_version_id: UUID | None
) -> FreshnessState:
    authority = validation_authority_freshness(validation, current_version_id)
    if authority == FreshnessState.CURRENT:
        # A persisted duplicate check is an observation, not durable clearance.
        return FreshnessState.RECHECK_REQUIRED
    return authority


def reconciliation_freshness(
    reconciliation: InvoiceReconciliation,
    current_version_id: UUID | None,
    current_vendor_name: str | None,
) -> FreshnessState:
    if reconciliation.source_invoice_version_id is None or current_version_id is None:
        return FreshnessState.UNVERIFIED
    if reconciliation.source_invoice_version_id != current_version_id:
        return FreshnessState.STALE

    results = reconciliation.results_json
    observed = results.get("vendor_name") if isinstance(results, dict) else None
    observed_name = observed.get("stored_value") if isinstance(observed, dict) else None
    if not isinstance(observed_name, str) or not observed_name.strip():
        return FreshnessState.UNVERIFIED
    if current_vendor_name is None or not current_vendor_name.strip():
        return FreshnessState.UNVERIFIED
    if observed_name.strip() != current_vendor_name.strip():
        return FreshnessState.STALE
    return FreshnessState.CURRENT
