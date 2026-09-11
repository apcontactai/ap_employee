from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.domain.enums import ExtractionStatus, InvoiceStatus
from app.domain.models import Invoice, InvoiceExtraction
from app.services.errors import InvalidInvoiceStatusTransition
from app.services.invoice import get_invoice
from app.services.invoice_status import transition_invoice_status
from app.validation.invoice import persist_validation_result, validate_invoice


class InvoiceWorkflowService:
    """Application service for the V1 invoice work lifecycle."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def process(self, *, organization_id: UUID, invoice_id: UUID, actor_user_id: UUID) -> Invoice:
        return self._transition_and_commit(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=actor_user_id,
            target_status=InvoiceStatus.PROCESSING,
            reason="processing_started",
        )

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
        invoice = get_invoice(
            self.db, organization_id=organization_id, invoice_id=invoice_id
        )
        try:
            if invoice.status not in {
                InvoiceStatus.PROCESSING,
                InvoiceStatus.NEEDS_REVIEW,
                InvoiceStatus.VALIDATED,
            }:
                raise InvalidInvoiceStatusTransition(
                    f"Invoice cannot be prepared for approval from {invoice.status.value}."
                )

            self._ensure_extraction_is_safe(invoice)
            validation_result = validate_invoice(self.db, invoice)
            validation = persist_validation_result(
                self.db, invoice=invoice, result=validation_result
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
                    "passed_count": len(validation_result.passed_checks),
                    "failed_count": len(validation_result.failed_checks),
                    "warning_count": len(validation_result.warnings),
                    "workflow_stage": "ready_for_approval",
                },
            )

            if not validation_result.is_valid:
                if invoice.status == InvoiceStatus.VALIDATED:
                    raise InvalidInvoiceStatusTransition(
                        "Invoice has legacy VALIDATED status but current validation failed."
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
            self.db, organization_id=organization_id, invoice_id=invoice_id
        )
        try:
            previous_status = transition_invoice_status(
                invoice, InvoiceStatus.APPROVED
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
            self.db, organization_id=organization_id, invoice_id=invoice_id
        )
        try:
            previous_status = transition_invoice_status(
                invoice, InvoiceStatus.COMPLETED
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
            self.db, organization_id=organization_id, invoice_id=invoice_id
        )
        try:
            previous_status = transition_invoice_status(
                invoice, InvoiceStatus.EXCEPTION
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
                metadata={"reason": reason},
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
            self.db, organization_id=organization_id, invoice_id=invoice_id
        )
        try:
            previous_status = transition_invoice_status(
                invoice, InvoiceStatus.PROCESSING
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
            self.db, organization_id=organization_id, invoice_id=invoice_id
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
        previous_status = transition_invoice_status(invoice, target_status)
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

    def _ensure_extraction_is_safe(self, invoice: Invoice) -> None:
        extraction = self.db.scalar(
            select(InvoiceExtraction)
            .where(
                InvoiceExtraction.organization_id == invoice.organization_id,
                InvoiceExtraction.invoice_id == invoice.id,
            )
            .order_by(InvoiceExtraction.created_at.desc(), InvoiceExtraction.id.desc())
        )
        if extraction is None:
            return
        if extraction.status == ExtractionStatus.FAILED:
            raise InvalidInvoiceStatusTransition(
                "The latest invoice extraction failed; resolve the exception before approval."
            )
        if extraction.status != ExtractionStatus.COMPLETED:
            raise InvalidInvoiceStatusTransition(
                "Invoice extraction is not complete yet."
            )
        validation = (extraction.metadata_json or {}).get("validation")
        if isinstance(validation, dict) and validation.get("is_valid") is False:
            raise InvalidInvoiceStatusTransition(
                "The latest invoice extraction has failed validation checks."
            )
