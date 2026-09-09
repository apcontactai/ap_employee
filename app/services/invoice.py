from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.domain.enums import InvoiceStatus
from app.domain.models import Invoice, InvoiceDocument, InvoiceValidation, Vendor
from app.services.errors import InvalidInvoiceStatusTransition, ResourceNotFoundError
from app.services.invoice_status import transition_invoice_status
from app.storage.base import DocumentStorage
from app.validation.invoice import InvoiceValidationResult, persist_validation_result, validate_invoice


def create_invoice(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    vendor_id: UUID,
    invoice_number: str | None,
    invoice_date: date | None,
    currency: str | None,
    subtotal: Decimal | None,
    tax: Decimal | None,
    total: Decimal | None,
) -> Invoice:
    _require_vendor(db, organization_id=organization_id, vendor_id=vendor_id)
    invoice = Invoice(
        organization_id=organization_id,
        vendor_id=vendor_id,
        invoice_number=invoice_number.strip() if invoice_number else None,
        invoice_date=invoice_date,
        currency=currency.strip().upper() if currency else None,
        subtotal=subtotal,
        tax=tax,
        total=total,
        status=InvoiceStatus.RECEIVED,
    )
    db.add(invoice)
    db.flush()
    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="invoice.created",
        entity_type="invoice",
        entity_id=invoice.id,
    )
    db.commit()
    db.refresh(invoice)
    return invoice


def list_invoices(db: Session, *, organization_id: UUID, limit: int) -> list[Invoice]:
    return list(
        db.scalars(
            select(Invoice)
            .where(Invoice.organization_id == organization_id)
            .order_by(Invoice.created_at.desc(), Invoice.id)
            .limit(limit)
        )
    )


def get_invoice(db: Session, *, organization_id: UUID, invoice_id: UUID) -> Invoice:
    invoice = db.scalar(
        select(Invoice).where(
            Invoice.id == invoice_id,
            Invoice.organization_id == organization_id,
        )
    )
    if invoice is None:
        raise ResourceNotFoundError("Invoice not found in this organization.")
    return invoice


def attach_document(
    db: Session,
    *,
    storage: DocumentStorage,
    organization_id: UUID,
    actor_user_id: UUID,
    invoice_id: UUID,
    original_filename: str,
    content_type: str | None,
    source: BinaryIO,
) -> InvoiceDocument:
    invoice = get_invoice(db, organization_id=organization_id, invoice_id=invoice_id)
    document_id = uuid4()
    safe_filename = _safe_filename(original_filename)
    stored = storage.store(
        organization_id=organization_id,
        invoice_id=invoice.id,
        document_id=document_id,
        original_filename=safe_filename,
        source=source,
    )

    try:
        document = InvoiceDocument(
            id=document_id,
            organization_id=organization_id,
            invoice_id=invoice.id,
            original_filename=safe_filename,
            content_type=content_type,
            size_bytes=stored.size_bytes,
            storage_reference=stored.storage_reference,
        )
        db.add(document)
        db.flush()
        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            event_type="invoice_document.attached",
            entity_type="invoice_document",
            entity_id=document.id,
            metadata={"invoice_id": str(invoice.id), "size_bytes": document.size_bytes},
        )
        db.commit()
        db.refresh(document)
        return document
    except Exception:
        db.rollback()
        storage.delete(stored.storage_reference)
        raise


def get_invoice_document(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
    document_id: UUID,
) -> InvoiceDocument:
    document = db.scalar(
        select(InvoiceDocument).where(
            InvoiceDocument.id == document_id,
            InvoiceDocument.invoice_id == invoice_id,
            InvoiceDocument.organization_id == organization_id,
        )
    )
    if document is None:
        raise ResourceNotFoundError("Invoice document not found in this organization.")
    return document


def validate_and_persist_invoice(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    invoice_id: UUID,
) -> tuple[InvoiceValidation, InvoiceValidationResult]:
    invoice = get_invoice(db, organization_id=organization_id, invoice_id=invoice_id)

    try:
        _advance_to_validation_required(db, invoice=invoice, actor_user_id=actor_user_id)
        result = validate_invoice(db, invoice)
        validation = persist_validation_result(db, invoice=invoice, result=result)
        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            event_type="invoice.validation_executed",
            entity_type="invoice_validation",
            entity_id=validation.id,
            metadata={
                "invoice_id": str(invoice.id),
                "passed_count": len(result.passed_checks),
                "failed_count": len(result.failed_checks),
                "warning_count": len(result.warnings),
            },
        )

        target_status = InvoiceStatus.VALIDATED if result.is_valid else InvoiceStatus.EXCEPTION
        _transition_with_audit(
            db,
            invoice=invoice,
            target_status=target_status,
            actor_user_id=actor_user_id,
            reason="deterministic_validation",
        )
        db.commit()
        db.refresh(validation)
        return validation, result
    except Exception:
        db.rollback()
        raise


def _advance_to_validation_required(db: Session, *, invoice: Invoice, actor_user_id: UUID) -> None:
    if invoice.status == InvoiceStatus.RECEIVED:
        _transition_with_audit(
            db,
            invoice=invoice,
            target_status=InvoiceStatus.PROCESSING,
            actor_user_id=actor_user_id,
            reason="validation_started",
        )
    if invoice.status == InvoiceStatus.PROCESSING:
        _transition_with_audit(
            db,
            invoice=invoice,
            target_status=InvoiceStatus.VALIDATION_REQUIRED,
            actor_user_id=actor_user_id,
            reason="validation_started",
        )
    if invoice.status != InvoiceStatus.VALIDATION_REQUIRED:
        raise InvalidInvoiceStatusTransition(
            f"Invoice validation cannot run from {invoice.status.value}."
        )


def _transition_with_audit(
    db: Session,
    *,
    invoice: Invoice,
    target_status: InvoiceStatus,
    actor_user_id: UUID,
    reason: str,
) -> None:
    previous_status = transition_invoice_status(invoice, target_status)
    record_audit_event(
        db,
        organization_id=invoice.organization_id,
        actor_user_id=actor_user_id,
        event_type="invoice.status_changed",
        entity_type="invoice",
        entity_id=invoice.id,
        metadata={
            "from_status": previous_status.value,
            "to_status": target_status.value,
            "reason": reason,
        },
    )


def _require_vendor(db: Session, *, organization_id: UUID, vendor_id: UUID) -> Vendor:
    vendor = db.scalar(
        select(Vendor).where(
            Vendor.id == vendor_id,
            Vendor.organization_id == organization_id,
        )
    )
    if vendor is None:
        raise ResourceNotFoundError("Vendor not found in this organization.")
    return vendor


def _safe_filename(filename: str) -> str:
    candidate = Path(filename.replace("\\", "/")).name.strip()
    return (candidate or "document")[:255]

