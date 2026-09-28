from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import allowed_human_authorization_metadata, record_audit_event
from app.domain.enums import ExtractionStatus, InvoiceStatus
from app.domain.models import (
    Invoice,
    InvoiceExtraction,
    InvoiceReconciliation,
    InvoiceVersion,
    Vendor,
)
from app.domain.permissions import PermissionCode as P
from app.services.errors import InvalidInvoiceStatusTransition
from app.services.extraction_history import get_latest_extraction_attempt
from app.services.derived_result_freshness import (
    FreshnessState,
    reconciliation_freshness,
)
from app.services.invoice import (
    get_invoice,
    lock_invoice_with_current_version,
    require_evaluated_version_still_current,
)
from app.services.invoice_status import transition_invoice_status
from app.validation.invoice import persist_validation_result, validate_invoice


class InvoiceWorkflowService:
    """Application service for the V1 invoice work lifecycle."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def process(
        self,
        *,
        organization_id: UUID,
        invoice_id: UUID,
        actor_user_id: UUID,
    ) -> Invoice:
        return self._transition_and_commit(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=actor_user_id,
            target_status=InvoiceStatus.PROCESSING,
            reason="processing_started",
        )

    def prepare_extraction_start(
        self,
        *,
        organization_id: UUID,
        invoice_id: UUID,
        actor_user_id: UUID,
    ) -> Invoice:
        """Validate/prepare processing without committing the caller's transaction."""

        invoice = get_invoice(
            self.db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )
        if invoice.status in {InvoiceStatus.RECEIVED, InvoiceStatus.NEEDS_REVIEW}:
            self._transition_without_commit(
                invoice=invoice,
                target_status=InvoiceStatus.PROCESSING,
                actor_user_id=actor_user_id,
                reason="processing_started",
            )
        elif invoice.status != InvoiceStatus.PROCESSING:
            raise InvalidInvoiceStatusTransition(
                f"Invoice extraction cannot run from {invoice.status.value}."
            )
        return invoice

    def move_to_review(
        self,
        *,
        organization_id: UUID,
        invoice_id: UUID,
        actor_user_id: UUID,
        reason: str = "human_review_required",
    ) -> Invoice:
        return self._transition_and_commit(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=actor_user_id,
            target_status=InvoiceStatus.NEEDS_REVIEW,
            reason=reason,
        )

    def mark_ready_for_approval(
        self,
        *,
        organization_id: UUID,
        invoice_id: UUID,
        actor_user_id: UUID,
    ) -> Invoice:
        invoice, current_version = lock_invoice_with_current_version(
            self.db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

        try:
            if invoice.status not in {
                InvoiceStatus.PROCESSING,
                InvoiceStatus.NEEDS_REVIEW,
                InvoiceStatus.VALIDATED,
            }:
                raise InvalidInvoiceStatusTransition(
                    f"Invoice cannot be prepared for approval "
                    f"from {invoice.status.value}."
                )

            latest_extraction = self._get_latest_extraction(invoice)

            # A normal PROCESSING invoice must have a safe extraction.
            if invoice.status == InvoiceStatus.PROCESSING:
                self._ensure_extraction_is_safe(
                    invoice,
                    allow_review_resolution=False,
                )

            # A NEEDS_REVIEW invoice must have a completed extraction
            # and a reconciliation that shows the human review has
            # resolved all actionable differences.
            elif invoice.status == InvoiceStatus.NEEDS_REVIEW:
                self._ensure_review_is_resolved(
                    invoice,
                    current_version,
                    latest_extraction,
                )

            # Legacy VALIDATED remains supported, but the current
            # deterministic validation still has to pass below.

            validation_result = validate_invoice(
                self.db,
                invoice,
                current_version,
            )

            validation = persist_validation_result(
                self.db,
                invoice=invoice,
                current_version=current_version,
                result=validation_result,
            )
            require_evaluated_version_still_current(
                self.db, invoice=invoice, evaluated_version=current_version
            )

            record_audit_event(
                self.db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                event_type="invoice.validation_executed",
                entity_type="invoice_validation",
                entity_id=validation.id,
                metadata={
                    "invoice_id": str(invoice.id),
                    "passed_count": len(
                        validation_result.passed_checks
                    ),
                    "failed_count": len(
                        validation_result.failed_checks
                    ),
                    "warning_count": len(
                        validation_result.warnings
                    ),
                    "workflow_stage": "ready_for_approval",
                },
            )

            if not validation_result.is_valid:
                if invoice.status == InvoiceStatus.VALIDATED:
                    raise InvalidInvoiceStatusTransition(
                        "Invoice has legacy VALIDATED status "
                        "but current validation failed."
                    )

                self._transition_without_commit(
                    invoice=invoice,
                    target_status=InvoiceStatus.NEEDS_REVIEW,
                    actor_user_id=actor_user_id,
                    reason="deterministic_validation_failed",
                )
            else:
                self._transition_without_commit(
                    invoice=invoice,
                    target_status=InvoiceStatus.READY_FOR_APPROVAL,
                    actor_user_id=actor_user_id,
                    reason="automated_checks_passed",
                )

            self.db.commit()
            self.db.refresh(invoice)

            return invoice

        except Exception:
            self.db.rollback()
            raise

    def approve(
        self,
        *,
        organization_id: UUID,
        invoice_id: UUID,
        actor_user_id: UUID,
    ) -> Invoice:
        invoice = get_invoice(
            self.db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

        try:
            previous_status = transition_invoice_status(
                invoice,
                InvoiceStatus.APPROVED,
            )

            record_audit_event(
                self.db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                event_type="invoice.workflow.transitioned",
                entity_type="invoice",
                entity_id=invoice.id,
                metadata={
                    "previous_status": previous_status.value,
                    "new_status": InvoiceStatus.APPROVED.value,
                    "reason": "human_approved",
                },
            )

            record_audit_event(
                self.db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                event_type="invoice.approved",
                entity_type="invoice",
                entity_id=invoice.id,
                metadata={
                    "previous_status": previous_status.value,
                    "new_status": InvoiceStatus.APPROVED.value,
                    **allowed_human_authorization_metadata(P.APPROVAL_DECIDE),
                },
            )

            self.db.commit()
            self.db.refresh(invoice)

            return invoice

        except Exception:
            self.db.rollback()
            raise

    def complete(
        self,
        *,
        organization_id: UUID,
        invoice_id: UUID,
        actor_user_id: UUID,
    ) -> Invoice:
        invoice = get_invoice(
            self.db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

        try:
            previous_status = transition_invoice_status(
                invoice,
                InvoiceStatus.COMPLETED,
            )

            record_audit_event(
                self.db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                event_type="invoice.workflow.transitioned",
                entity_type="invoice",
                entity_id=invoice.id,
                metadata={
                    "previous_status": previous_status.value,
                    "new_status": InvoiceStatus.COMPLETED.value,
                    "reason": "v1_ap_processing_completed",
                },
            )

            record_audit_event(
                self.db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                event_type="invoice.completed",
                entity_type="invoice",
                entity_id=invoice.id,
                metadata={
                    "previous_status": previous_status.value,
                    "new_status": InvoiceStatus.COMPLETED.value,
                    "financial_posting_performed": False,
                    "payment_performed": False,
                    **allowed_human_authorization_metadata(P.INVOICE_COMPLETE),
                },
            )

            self.db.commit()
            self.db.refresh(invoice)

            return invoice

        except Exception:
            self.db.rollback()
            raise

    def exception(
        self,
        *,
        organization_id: UUID,
        invoice_id: UUID,
        actor_user_id: UUID,
        reason: str,
    ) -> Invoice:
        invoice = get_invoice(
            self.db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

        try:
            previous_status = transition_invoice_status(
                invoice,
                InvoiceStatus.EXCEPTION,
            )

            record_audit_event(
                self.db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                event_type="invoice.workflow.transitioned",
                entity_type="invoice",
                entity_id=invoice.id,
                metadata={
                    "previous_status": previous_status.value,
                    "new_status": InvoiceStatus.EXCEPTION.value,
                    "reason": reason,
                },
            )

            record_audit_event(
                self.db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                event_type="invoice.exceptioned",
                entity_type="invoice",
                entity_id=invoice.id,
                metadata={
                    "reason": reason,
                },
            )

            self.db.commit()
            self.db.refresh(invoice)

            return invoice

        except Exception:
            self.db.rollback()
            raise

    def restart(
        self,
        *,
        organization_id: UUID,
        invoice_id: UUID,
        actor_user_id: UUID,
    ) -> Invoice:
        invoice = get_invoice(
            self.db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

        try:
            previous_status = transition_invoice_status(
                invoice,
                InvoiceStatus.PROCESSING,
            )

            record_audit_event(
                self.db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                event_type="invoice.workflow.transitioned",
                entity_type="invoice",
                entity_id=invoice.id,
                metadata={
                    "previous_status": previous_status.value,
                    "new_status": InvoiceStatus.PROCESSING.value,
                    "reason": "exception_restarted",
                },
            )

            record_audit_event(
                self.db,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                event_type="invoice.exception_restarted",
                entity_type="invoice",
                entity_id=invoice.id,
                metadata={
                    "previous_status": previous_status.value,
                    "new_status": InvoiceStatus.PROCESSING.value,
                },
            )

            self.db.commit()
            self.db.refresh(invoice)

            return invoice

        except Exception:
            self.db.rollback()
            raise

    def _transition_and_commit(
        self,
        *,
        organization_id: UUID,
        invoice_id: UUID,
        actor_user_id: UUID,
        target_status: InvoiceStatus,
        reason: str,
    ) -> Invoice:
        invoice = get_invoice(
            self.db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

        try:
            self._transition_without_commit(
                invoice=invoice,
                target_status=target_status,
                actor_user_id=actor_user_id,
                reason=reason,
            )

            self.db.commit()
            self.db.refresh(invoice)

            return invoice

        except Exception:
            self.db.rollback()
            raise

    def _transition_without_commit(
        self,
        *,
        invoice: Invoice,
        target_status: InvoiceStatus,
        actor_user_id: UUID,
        reason: str,
    ) -> None:
        previous_status = transition_invoice_status(
            invoice,
            target_status,
        )

        record_audit_event(
            self.db,
            organization_id=invoice.organization_id,
            actor_user_id=actor_user_id,
            event_type="invoice.workflow.transitioned",
            entity_type="invoice",
            entity_id=invoice.id,
            metadata={
                "previous_status": previous_status.value,
                "new_status": target_status.value,
                "reason": reason,
            },
        )

    def _get_latest_extraction(
        self,
        invoice: Invoice,
    ) -> InvoiceExtraction | None:
        return get_latest_extraction_attempt(
            self.db,
            organization_id=invoice.organization_id,
            invoice_id=invoice.id,
        )

    def _ensure_extraction_is_safe(
        self,
        invoice: Invoice,
        *,
        allow_review_resolution: bool,
    ) -> None:
        extraction = self._get_latest_extraction(invoice)

        if extraction is None:
            return

        if extraction.status == ExtractionStatus.FAILED:
            raise InvalidInvoiceStatusTransition(
                "The latest invoice extraction failed; "
                "resolve the exception before approval."
            )

        if extraction.status != ExtractionStatus.COMPLETED:
            raise InvalidInvoiceStatusTransition(
                "Invoice extraction is not complete yet."
            )

        validation = extraction.validation_result_json

        if (
            isinstance(validation, dict)
            and validation.get("is_valid") is False
            and not allow_review_resolution
        ):
            raise InvalidInvoiceStatusTransition(
                "The latest invoice extraction has failed "
                "validation checks."
            )

    def _ensure_review_is_resolved(
        self,
        invoice: Invoice,
        current_version: InvoiceVersion,
        extraction: InvoiceExtraction | None,
    ) -> None:
        if extraction is None:
            raise InvalidInvoiceStatusTransition(
                "Invoice review cannot be resolved without "
                "a completed invoice extraction."
            )

        if extraction.status == ExtractionStatus.FAILED:
            raise InvalidInvoiceStatusTransition(
                "The latest invoice extraction failed; "
                "resolve the extraction exception first."
            )

        if extraction.status != ExtractionStatus.COMPLETED:
            raise InvalidInvoiceStatusTransition(
                "Invoice extraction is not complete yet."
            )

        reconciliation = self.db.scalar(
            select(InvoiceReconciliation)
            .where(
                InvoiceReconciliation.organization_id
                == invoice.organization_id,
                InvoiceReconciliation.invoice_id
                == invoice.id,
                InvoiceReconciliation.extraction_id
                == extraction.id,
            )
            .order_by(
                InvoiceReconciliation.performed_at.desc(),
                InvoiceReconciliation.id.desc(),
            )
        )

        if reconciliation is None:
            raise InvalidInvoiceStatusTransition(
                "Invoice review has not been reconciled after "
                "the human correction."
            )

        # Recheck the current vendor name for this decision. Vendor master data
        # is read-only to the runtime role, so this is a read-time observation.
        current_vendor_name = self.db.scalar(
            select(Vendor.name)
            .where(
                Vendor.id == current_version.vendor_id,
                Vendor.organization_id == invoice.organization_id,
            )
        )
        if reconciliation_freshness(
            reconciliation, invoice.current_version_id, current_vendor_name
        ) != FreshnessState.CURRENT:
            raise InvalidInvoiceStatusTransition(
                "Invoice review requires a current reconciliation run."
            )

        if reconciliation.overall_status == "difference":
            raise InvalidInvoiceStatusTransition(
                "Invoice review still contains unresolved "
                "differences."
            )

        if reconciliation.overall_status == "match":
            return

        if reconciliation.overall_status == "incomplete":
            results = reconciliation.results_json or {}

            unresolved_fields: list[str] = []

            for field_name, field_result in results.items():
                if not isinstance(field_result, dict):
                    continue

                outcome = field_result.get("result")

                # A value missing only from the AI extraction is not
                # an unresolved business-data problem after human review.
                #
                # The human has explicitly supplied the stored value,
                # and deterministic invoice validation below will still
                # verify that the stored business record is complete
                # and internally consistent.
                if outcome == "missing_from_extraction":
                    continue

                if outcome in {
                    "difference",
                    "missing_from_record",
                    "unknown",
                    "not_comparable",
                }:
                    unresolved_fields.append(field_name)

            if unresolved_fields:
                raise InvalidInvoiceStatusTransition(
                    "Invoice review still contains unresolved "
                    f"fields: {', '.join(unresolved_fields)}."
                )

            return

        raise InvalidInvoiceStatusTransition(
            "Invoice review has not been fully resolved."
        )
