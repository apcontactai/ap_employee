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
from app.domain.enums import DocumentSecurityStatus, DocumentSource, InvoiceStatus
from app.domain.models import (
    Document,
    DocumentLink,
    Invoice,
    InvoiceLineVersion,
    InvoiceValidation,
    InvoiceVersion,
    Vendor,
)
from app.domain.permissions import PermissionCode as P
from app.services.errors import (
    AuthoritativeInvoiceStateError,
    InvalidInvoiceStatusTransition,
    NoInvoiceCorrectionChangesError,
    ResourceNotFoundError,
    StaleInvoiceVersionError,
)
from app.services.authorization import TenantContext, require_legal_entity_scope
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


@dataclass(frozen=True)
class InvoiceDocumentReadProjection:
    """Invoice-scoped compatibility view of a stable evidence document."""

    id: UUID
    organization_id: UUID
    invoice_id: UUID
    original_filename: str
    content_type: str | None
    size_bytes: int
    created_at: datetime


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
    reason: str,
    expected_row_version: int,
) -> InvoiceReadProjection:
    """Append one complete human correction to authoritative history.

    The supplied values become authoritative only because the authenticated
    human explicitly submitted them. The function does not:
    - read values from AI extraction;
    - mutate historical invoice versions;
    - write the legacy invoice business-fact columns;
    - approve the invoice;
    - complete the invoice;
    - perform payment;
    - perform accounting posting.

    The invoice remains in its current workflow state. A later
    validation/workflow operation decides whether it can progress.
    """

    try:
        invoice = db.scalar(
            select(Invoice)
            .where(
                Invoice.id == invoice_id,
                Invoice.organization_id == organization_id,
            )
            .with_for_update()
        )
        if invoice is None:
            raise ResourceNotFoundError(
                "Invoice not found in this organization."
            )

        # A NULL legal entity is an intentional transitional organization-level
        # state. A real legal entity always requires explicit active scope.
        if invoice.legal_entity_id is not None:
            require_legal_entity_scope(
                db,
                TenantContext(
                    organization_id=organization_id,
                    user_id=actor_user_id,
                ),
                invoice.legal_entity_id,
            )

        current_version = None
        if invoice.current_version_id is not None:
            current_version = db.scalar(
                select(InvoiceVersion).where(
                    InvoiceVersion.id == invoice.current_version_id,
                    InvoiceVersion.invoice_id == invoice.id,
                    InvoiceVersion.organization_id == organization_id,
                )
            )
        current_version = _require_current_invoice_version(
            invoice,
            current_version,
        )

        if invoice.row_version != expected_row_version:
            raise StaleInvoiceVersionError(
                "Invoice has changed since the supplied version was read."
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

        normalized_invoice_number = (
            invoice_number.strip() if invoice_number else None
        )
        normalized_currency = currency.strip().upper() if currency else None
        normalized_reason = reason.strip()
        proposed_values = {
            "vendor_id": vendor_id,
            "invoice_number": normalized_invoice_number,
            "invoice_date": invoice_date,
            "currency": normalized_currency,
            "subtotal": subtotal,
            "tax": tax,
            "total": total,
        }
        changed_fields = sorted(
            field_name
            for field_name, proposed_value in proposed_values.items()
            if getattr(current_version, field_name) != proposed_value
        )
        if not changed_fields:
            raise NoInvoiceCorrectionChangesError(
                "Correction does not change authoritative invoice facts."
            )

        current_lines = list(
            db.scalars(
                select(InvoiceLineVersion)
                .where(
                    InvoiceLineVersion.organization_id == organization_id,
                    InvoiceLineVersion.invoice_version_id == current_version.id,
                )
                .order_by(
                    InvoiceLineVersion.line_position,
                    InvoiceLineVersion.id,
                )
            )
        )

        previous_row_version = invoice.row_version
        new_version = InvoiceVersion(
            organization_id=organization_id,
            invoice_id=invoice.id,
            version_number=current_version.version_number + 1,
            supersedes_version_id=current_version.id,
            origin="HUMAN_CORRECTION",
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
            reason=normalized_reason,
        )
        db.add(new_version)
        db.flush()

        for line in current_lines:
            db.add(
                InvoiceLineVersion(
                    organization_id=organization_id,
                    invoice_version_id=new_version.id,
                    line_position=line.line_position,
                    description=line.description,
                    item_reference=line.item_reference,
                    hsn_sac=line.hsn_sac,
                    quantity=line.quantity,
                    unit=line.unit,
                    unit_price=line.unit_price,
                    discount_amount=line.discount_amount,
                    taxable_amount=line.taxable_amount,
                    tax_amount=line.tax_amount,
                    line_total=line.line_total,
                )
            )

        invoice.current_version_id = new_version.id
        invoice.row_version = previous_row_version + 1

        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            event_type="invoice.updated_after_review",
            entity_type="invoice",
            entity_id=invoice.id,
            metadata={
                "previous_version_id": str(current_version.id),
                "new_version_id": str(new_version.id),
                "previous_version_number": current_version.version_number,
                "new_version_number": new_version.version_number,
                "previous_row_version": previous_row_version,
                "new_row_version": invoice.row_version,
                "changed_fields": changed_fields,
                "copied_line_count": len(current_lines),
                "reason": normalized_reason,
                "legal_entity_id": (
                    str(invoice.legal_entity_id)
                    if invoice.legal_entity_id is not None
                    else None
                ),
                **allowed_human_authorization_metadata(P.INVOICE_CORRECT),
            },
        )

        db.flush()
        result = _to_invoice_read_projection(invoice, new_version)
        db.commit()
        return result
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
) -> InvoiceDocumentReadProjection:
    invoice = authorize_invoice_evidence_access(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        invoice_id=invoice_id,
    )

    document_id = uuid4()
    safe_filename = _safe_filename(original_filename)

    stored = storage.store(
        organization_id=organization_id,
        document_id=document_id,
        source=source,
    )

    try:
        document = Document(
            id=document_id,
            organization_id=organization_id,
            original_filename=safe_filename,
            content_type=content_type,
            size_bytes=stored.size_bytes,
            storage_reference=stored.storage_reference,
            content_sha256=stored.content_sha256,
            source=DocumentSource.MANUAL_UPLOAD,
            security_status=DocumentSecurityStatus.UNASSESSED,
            created_by_actor_type="HUMAN",
            created_by_user_id=actor_user_id,
        )

        db.add(document)
        db.flush()
        link = DocumentLink(
            organization_id=organization_id,
            document_id=document.id,
            invoice_id=invoice.id,
            created_by_actor_type="HUMAN",
            created_by_user_id=actor_user_id,
        )
        db.add(link)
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
                "document_link_id": str(link.id),
                "size_bytes": document.size_bytes,
                "content_sha256": document.content_sha256,
                "source": document.source.value,
                "security_status": document.security_status.value,
            },
        )

        db.flush()
        result = _to_invoice_document_projection(document, link)
        db.commit()
        return result

    except Exception:
        db.rollback()
        storage.delete(stored.storage_reference)
        raise


def get_invoice_document(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    invoice_id: UUID,
    document_id: UUID,
) -> InvoiceDocumentReadProjection:
    authorize_invoice_evidence_access(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        invoice_id=invoice_id,
    )
    row = db.execute(
        select(Document, DocumentLink)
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
    ).one_or_none()

    if row is None:
        raise ResourceNotFoundError(
            "Invoice document not found in this organization."
        )

    document, link = row
    return _to_invoice_document_projection(document, link)


def authorize_invoice_evidence_access(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    invoice_id: UUID,
) -> Invoice:
    """Resolve invoice ownership and enforce any explicit legal-entity scope."""

    invoice = get_invoice(
        db,
        organization_id=organization_id,
        invoice_id=invoice_id,
    )
    if invoice.legal_entity_id is not None:
        require_legal_entity_scope(
            db,
            TenantContext(
                organization_id=organization_id,
                user_id=actor_user_id,
            ),
            invoice.legal_entity_id,
        )
    return invoice


def get_latest_invoice_document(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> tuple[Document, DocumentLink]:
    row = db.execute(
        select(Document, DocumentLink)
        .join(
            DocumentLink,
            (DocumentLink.document_id == Document.id)
            & (DocumentLink.organization_id == Document.organization_id),
        )
        .where(
            DocumentLink.invoice_id == invoice_id,
            Document.organization_id == organization_id,
            DocumentLink.organization_id == organization_id,
        )
        .order_by(DocumentLink.created_at.desc(), DocumentLink.id.desc())
        .limit(1)
    ).one_or_none()

    if row is None:
        raise ResourceNotFoundError(
            "No invoice document is attached to this invoice."
        )
    return row


def _to_invoice_document_projection(
    document: Document,
    link: DocumentLink,
) -> InvoiceDocumentReadProjection:
    return InvoiceDocumentReadProjection(
        id=document.id,
        organization_id=document.organization_id,
        invoice_id=link.invoice_id,
        original_filename=document.original_filename,
        content_type=document.content_type,
        size_bytes=document.size_bytes,
        created_at=document.created_at,
    )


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
