from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import allowed_human_authorization_metadata, record_audit_event
from app.domain.enums import InvoiceStatus
from app.domain.models import (
    Invoice,
    InvoiceDocument,
    InvoiceValidation,
    InvoiceVersion,
    Vendor,
)
from app.domain.permissions import PermissionCode as P
from app.services.errors import (
    AuthoritativeInvoiceStateError,
    InvalidInvoiceStatusTransition,
    ResourceNotFoundError,
)
from app.services.invoice_status import transition_invoice_status
from app.storage.base import DocumentStorage
from app.validation.invoice import (
    InvoiceValidationResult,
    persist_validation_result,
    validate_invoice,
)


@dataclass(frozen=True)
class InvoiceReadProjection:
    """Stable invoice facts combined with its authoritative current version."""

    id: UUID
    organization_id: UUID
    legal_entity_id: UUID | None
    current_version_id: UUID
    current_version_number: int
    row_version: int
    vendor_id: UUID
    invoice_number: str | None
    invoice_date: date | None
    currency: str | None
    subtotal: Decimal | None
    tax: Decimal | None
    total: Decimal | None
    status: InvoiceStatus
    created_at: datetime
    updated_at: datetime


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
    _require_vendor(
        db,
        organization_id=organization_id,
        vendor_id=vendor_id,
    )

    normalized_invoice_number = invoice_number.strip() if invoice_number else None
    normalized_currency = currency.strip().upper() if currency else None

    try:
        # The legacy business-fact columns are populated only because the
        # current physical schema still requires/supports them. Version 1 is
        # the authoritative application record from this point onward.
        invoice = Invoice(
            organization_id=organization_id,
            vendor_id=vendor_id,
            invoice_number=normalized_invoice_number,
            invoice_date=invoice_date,
            currency=normalized_currency,
            subtotal=subtotal,
            tax=tax,
            total=total,
            status=InvoiceStatus.RECEIVED,
        )

        db.add(invoice)
        db.flush()

        initial_version = InvoiceVersion(
            organization_id=organization_id,
            invoice_id=invoice.id,
            version_number=1,
            supersedes_version_id=None,
            origin="DIRECT_ENTRY",
            vendor_id=vendor_id,
            invoice_number=normalized_invoice_number,
            invoice_date=invoice_date,
            currency=normalized_currency,
            subtotal=subtotal,
            tax=tax,
            total=total,
            source_recorded_at=None,
            created_by_actor_type="HUMAN",
            created_by_user_id=actor_user_id,
            reason=None,
        )
        db.add(initial_version)
        db.flush()

        invoice.current_version_id = initial_version.id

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
    except Exception:
        db.rollback()
        raise


def list_invoices(
    db: Session,
    *,
    organization_id: UUID,
    limit: int,
) -> list[InvoiceReadProjection]:
    rows = db.execute(
        _invoice_read_statement(organization_id=organization_id)
        .order_by(
            Invoice.created_at.desc(),
            Invoice.id,
        )
        .limit(limit)
    ).all()

    return [
        _to_invoice_read_projection(invoice, version)
        for invoice, version in rows
    ]


def get_invoice_read(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> InvoiceReadProjection:
    invoice, version = get_invoice_with_current_version(
        db,
        organization_id=organization_id,
        invoice_id=invoice_id,
    )
    return _to_invoice_read_projection(invoice, version)


def get_invoice_with_current_version(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> tuple[Invoice, InvoiceVersion]:
    """Load one stable invoice and its authoritative current version."""

    row = db.execute(
        _invoice_read_statement(organization_id=organization_id).where(
            Invoice.id == invoice_id
        )
    ).one_or_none()

    if row is None:
        raise ResourceNotFoundError(
            "Invoice not found in this organization."
        )

    invoice, version = row
    return invoice, _require_current_invoice_version(invoice, version)


def _invoice_read_statement(*, organization_id: UUID):
    return (
        select(Invoice, InvoiceVersion)
        .outerjoin(
            InvoiceVersion,
            (InvoiceVersion.id == Invoice.current_version_id)
            & (InvoiceVersion.invoice_id == Invoice.id)
            & (InvoiceVersion.organization_id == Invoice.organization_id),
        )
        .where(Invoice.organization_id == organization_id)
    )


def _to_invoice_read_projection(
    invoice: Invoice,
    version: InvoiceVersion | None,
) -> InvoiceReadProjection:
    version = _require_current_invoice_version(invoice, version)

    return InvoiceReadProjection(
        id=invoice.id,
        organization_id=invoice.organization_id,
        legal_entity_id=invoice.legal_entity_id,
        current_version_id=version.id,
        current_version_number=version.version_number,
        row_version=invoice.row_version,
        vendor_id=version.vendor_id,
        invoice_number=version.invoice_number,
        invoice_date=version.invoice_date,
        currency=version.currency,
        subtotal=version.subtotal,
        tax=version.tax,
        total=version.total,
        status=invoice.status,
        created_at=invoice.created_at,
        updated_at=invoice.updated_at,
    )


def _require_current_invoice_version(
    invoice: Invoice,
    version: InvoiceVersion | None,
) -> InvoiceVersion:
    if version is None or invoice.current_version_id is None:
        raise AuthoritativeInvoiceStateError(
            "Invoice has no valid authoritative current version."
        )

    return version


def get_invoice(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> Invoice:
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

    return invoice


def update_invoice_after_review(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    invoice_id: UUID,
    vendor_id: UUID,
    invoice_number: str | None,
    invoice_date: date | None,
    currency: str | None,
    subtotal: Decimal | None,
    tax: Decimal | None,
    total: Decimal | None,
) -> Invoice:
    """Apply an explicit human correction to an invoice record.

    This function is intentionally separate from AI extraction.

    The supplied values become the stored business record only because
    a human actor explicitly submitted them. The function does not:
    - read values from AI extraction;
    - approve the invoice;
    - complete the invoice;
    - perform payment;
    - perform accounting posting.

    The invoice remains in its current workflow state. A later
    validation/workflow operation decides whether it can progress.
    """

    invoice = get_invoice(
        db,
        organization_id=organization_id,
        invoice_id=invoice_id,
    )

    if invoice.status not in {
        InvoiceStatus.NEEDS_REVIEW,
        InvoiceStatus.VALIDATION_REQUIRED,
        InvoiceStatus.VALIDATED,
    }:
        raise InvalidInvoiceStatusTransition(
            "Invoice data can only be corrected during review or "
            "validation states."
        )

    _require_vendor(
        db,
        organization_id=organization_id,
        vendor_id=vendor_id,
    )

    previous_values = {
        "vendor_id": str(invoice.vendor_id),
        "invoice_number": invoice.invoice_number,
        "invoice_date": (
            invoice.invoice_date.isoformat()
            if invoice.invoice_date is not None
            else None
        ),
        "currency": invoice.currency,
        "subtotal": (
            format(invoice.subtotal, "f")
            if invoice.subtotal is not None
            else None
        ),
        "tax": (
            format(invoice.tax, "f")
            if invoice.tax is not None
            else None
        ),
        "total": (
            format(invoice.total, "f")
            if invoice.total is not None
            else None
        ),
    }

    invoice.vendor_id = vendor_id

    invoice.invoice_number = (
        invoice_number.strip()
        if invoice_number
        else None
    )

    invoice.invoice_date = invoice_date

    invoice.currency = (
        currency.strip().upper()
        if currency
        else None
    )

    invoice.subtotal = subtotal
    invoice.tax = tax
    invoice.total = total

    db.flush()

    new_values = {
        "vendor_id": str(invoice.vendor_id),
        "invoice_number": invoice.invoice_number,
        "invoice_date": (
            invoice.invoice_date.isoformat()
            if invoice.invoice_date is not None
            else None
        ),
        "currency": invoice.currency,
        "subtotal": (
            format(invoice.subtotal, "f")
            if invoice.subtotal is not None
            else None
        ),
        "tax": (
            format(invoice.tax, "f")
            if invoice.tax is not None
            else None
        ),
        "total": (
            format(invoice.total, "f")
            if invoice.total is not None
            else None
        ),
    }

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="invoice.updated_after_review",
        entity_type="invoice",
        entity_id=invoice.id,
        metadata={
            "previous_values": previous_values,
            "new_values": new_values,
            "reason": "human_review_correction",
            **allowed_human_authorization_metadata(P.INVOICE_CORRECT),
        },
    )

    try:
        db.commit()
        db.refresh(invoice)
        return invoice
    except Exception:
        db.rollback()
        raise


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
    invoice = get_invoice(
        db,
        organization_id=organization_id,
        invoice_id=invoice_id,
    )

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
            metadata={
                "invoice_id": str(invoice.id),
                "size_bytes": document.size_bytes,
            },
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
        raise ResourceNotFoundError(
            "Invoice document not found in this organization."
        )

    return document


def validate_and_persist_invoice(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    invoice_id: UUID,
) -> tuple[InvoiceValidation, InvoiceValidationResult]:
    invoice, current_version = get_invoice_with_current_version(
        db,
        organization_id=organization_id,
        invoice_id=invoice_id,
    )

    try:
        _advance_to_validation_required(
            db,
            invoice=invoice,
            actor_user_id=actor_user_id,
        )

        result = validate_invoice(
            db,
            invoice,
            current_version,
        )

        validation = persist_validation_result(
            db,
            invoice=invoice,
            result=result,
        )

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

        target_status = (
            InvoiceStatus.VALIDATED
            if result.is_valid
            else InvoiceStatus.EXCEPTION
        )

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


def _advance_to_validation_required(
    db: Session,
    *,
    invoice: Invoice,
    actor_user_id: UUID,
) -> None:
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
            f"Invoice validation cannot run from "
            f"{invoice.status.value}."
        )


def _transition_with_audit(
    db: Session,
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


def _require_vendor(
    db: Session,
    *,
    organization_id: UUID,
    vendor_id: UUID,
) -> Vendor:
    vendor = db.scalar(
        select(Vendor).where(
            Vendor.id == vendor_id,
            Vendor.organization_id == organization_id,
        )
    )

    if vendor is None:
        raise ResourceNotFoundError(
            "Vendor not found in this organization."
        )

    return vendor


def _safe_filename(filename: str) -> str:
    candidate = Path(
        filename.replace("\\", "/")
    ).name.strip()

    return (
        candidate or "document"
    )[:255]
