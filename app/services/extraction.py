from __future__ import annotations

from datetime import datetime, timezone
from typing import Mapping
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.extraction import InvoiceExtractionRequest, InvoiceExtractionService
from app.audit.service import record_audit_event
from app.domain.enums import ExtractionStatus, InvoiceStatus
from app.domain.models import Document, DocumentLink, InvoiceExtraction
from app.services.errors import InvalidInvoiceStatusTransition, ResourceNotFoundError
from app.services.invoice import authorize_invoice_evidence_access
from app.services.workflow import InvoiceWorkflowService
from app.storage.base import DocumentStorage
from app.validation.extraction import validate_extraction_candidate


async def extract_invoice_document(
    db: Session,
    *,
    storage: DocumentStorage,
    extraction_service: InvoiceExtractionService,
    organization_id: UUID,
    actor_user_id: UUID,
    invoice_id: UUID,
    document_id: UUID,
) -> InvoiceExtraction:
    """Extract structured data from an invoice document and persist the result.

    AI extraction is kept separate from the Invoice record. The extracted
    candidate is stored as untrusted data and does not directly modify
    accounting fields, vendor records, approvals, or payments.
    """

    invoice = authorize_invoice_evidence_access(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        invoice_id=invoice_id,
    )

    document = db.scalar(
        select(Document)
        .join(
            DocumentLink,
            (DocumentLink.document_id == Document.id)
            & (DocumentLink.organization_id == Document.organization_id),
        )
        .where(
            Document.id == document_id,
            DocumentLink.invoice_id == invoice_id,
            Document.organization_id == organization_id,
            DocumentLink.organization_id == organization_id,
        )
    )

    if document is None:
        raise ResourceNotFoundError(
            "Invoice document not found in this organization."
        )

    if invoice.status in {InvoiceStatus.RECEIVED, InvoiceStatus.NEEDS_REVIEW}:
        InvoiceWorkflowService(db).process(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=actor_user_id,
        )
    elif invoice.status != InvoiceStatus.PROCESSING:
        raise InvalidInvoiceStatusTransition(
            f"Invoice extraction cannot run from {invoice.status.value}."
        )

    extraction = InvoiceExtraction(
        organization_id=organization_id,
        invoice_id=invoice_id,
        document_id=document.id,
        status=ExtractionStatus.PROCESSING,
        provider=_provider_name(extraction_service),
        started_at=datetime.now(timezone.utc),
    )

    db.add(extraction)
    db.flush()

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="invoice_extraction.started",
        entity_type="invoice_extraction",
        entity_id=extraction.id,
        metadata={
            "invoice_id": str(invoice_id),
            "document_id": str(document_id),
            "provider": extraction.provider,
        },
    )

    db.commit()
    db.refresh(extraction)

    try:
        content = storage.read_verified(
            document.storage_reference,
            expected_size_bytes=document.size_bytes,
            expected_sha256=document.content_sha256,
        )

        if not content:
            raise ValueError("Invoice document is empty.")

        request = InvoiceExtractionRequest(
            organization_id=organization_id,
            invoice_id=invoice_id,
            document_id=document.id,
        )

        candidate = await extraction_service.extract(
            request,
            content,
            document.content_type,
        )

        if candidate.document_id != document.id:
            raise ValueError(
                "Extraction provider returned a result for the wrong document."
            )

        validation_result = validate_extraction_candidate(candidate.fields)

        provider_metadata = (
            dict(candidate.provider_metadata)
            if candidate.provider_metadata
            else {}
        )

        provider_metadata["validation"] = validation_result.as_dict()

        extraction.status = ExtractionStatus.COMPLETED
        extraction.extracted_data = dict(candidate.fields)
        extraction.metadata_json = provider_metadata
        extraction.model_name = _model_name(candidate.provider_metadata)
        extraction.completed_at = datetime.now(timezone.utc)
        extraction.error_message = None

        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            event_type="invoice_extraction.completed",
            entity_type="invoice_extraction",
            entity_id=extraction.id,
            metadata={
                "invoice_id": str(invoice_id),
                "document_id": str(document_id),
                "provider": extraction.provider,
                "model": extraction.model_name,
                "validation_passed": validation_result.is_valid,
                "validation_failed_checks": len(
                    validation_result.failed_checks
                ),
                "validation_warnings": len(
                    validation_result.warnings
                ),
            },
        )

        db.commit()
        db.refresh(extraction)

        if not validation_result.is_valid:
            InvoiceWorkflowService(db).move_to_review(
                organization_id=organization_id,
                invoice_id=invoice_id,
                actor_user_id=actor_user_id,
                reason="extraction_validation_failed",
            )

        return extraction

    except Exception as exc:
        db.rollback()

        failed_extraction = db.scalar(
            select(InvoiceExtraction).where(
                InvoiceExtraction.id == extraction.id,
                InvoiceExtraction.organization_id == organization_id,
            )
        )

        if failed_extraction is None:
            raise

        failed_extraction.status = ExtractionStatus.FAILED
        failed_extraction.error_message = str(exc)[:1024]
        failed_extraction.completed_at = datetime.now(timezone.utc)

        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            event_type="invoice_extraction.failed",
            entity_type="invoice_extraction",
            entity_id=failed_extraction.id,
            metadata={
                "invoice_id": str(invoice_id),
                "document_id": str(document_id),
                "provider": failed_extraction.provider,
                "error": str(exc)[:500],
            },
        )

        db.commit()
        db.refresh(failed_extraction)

        try:
            InvoiceWorkflowService(db).exception(
                organization_id=organization_id,
                invoice_id=invoice_id,
                actor_user_id=actor_user_id,
                reason="invoice_extraction_failed",
            )
        except InvalidInvoiceStatusTransition:
            # Preserve the failed extraction even if the invoice has moved to
            # a terminal/non-extractable workflow state concurrently.
            db.rollback()

        return failed_extraction


def get_invoice_extraction(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
    extraction_id: UUID,
) -> InvoiceExtraction:
    """Return one extraction scoped to the organization and invoice."""

    extraction = db.scalar(
        select(InvoiceExtraction).where(
            InvoiceExtraction.id == extraction_id,
            InvoiceExtraction.invoice_id == invoice_id,
            InvoiceExtraction.organization_id == organization_id,
        )
    )

    if extraction is None:
        raise ResourceNotFoundError(
            "Invoice extraction not found in this organization."
        )

    return extraction


def _provider_name(extraction_service: InvoiceExtractionService) -> str:
    """Return a stable provider name for persistence and audit."""

    provider_name = getattr(extraction_service, "provider_name", None)

    if isinstance(provider_name, str) and provider_name.strip():
        return provider_name.strip().lower()

    return extraction_service.__class__.__name__.removesuffix(
        "ExtractionService"
    ).lower()


def _model_name(metadata: Mapping[str, object] | None) -> str | None:
    """Extract the provider model name from provider metadata."""

    if not metadata:
        return None

    model = metadata.get("model")

    return model if isinstance(model, str) else None
