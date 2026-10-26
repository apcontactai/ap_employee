from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import allowed_human_authorization_metadata, record_audit_event
from app.domain.enums import (
    DocumentSecurityStatus,
    DocumentSource,
    ExtractionFieldValueState,
    ExtractionInputIntegrityStatus,
    ExtractionRecordOrigin,
    ExtractionStatus,
    InvoiceStatus,
)
from app.domain.models import (
    Document,
    DocumentLink,
    ExtractionField,
    Invoice,
    InvoiceExtraction,
    InvoiceLineVersion,
    InvoiceValidation,
    InvoiceVersion,
    Vendor,
)
from app.domain.permissions import PermissionCode as P
from app.domain.review_facts import PRINTED_HEADER_COLUMNS
from app.services.errors import (
    AuthoritativeInvoiceStateError,
    CandidatePromotionError,
    InvalidInvoiceStatusTransition,
    NoCandidatePromotionChangesError,
    NoInvoiceCorrectionChangesError,
    ResourceNotFoundError,
    StaleInvoiceVersionError,
)
from app.services.authorization import TenantContext, require_legal_entity_scope
from app.services.extraction_history import get_extraction_attempt
from app.services.invoice_status import transition_invoice_status
from app.storage.base import DocumentStorage
from app.validation.invoice import (
    InvoiceValidationResult,
    persist_validation_result,
    validate_invoice,
)
from app.validation.extraction import validate_extraction_candidate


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
    try:
        invoice = _create_invoice_records(db, organization_id=organization_id,
            actor_user_id=actor_user_id, vendor_id=vendor_id, invoice_number=invoice_number,
            invoice_date=invoice_date, currency=currency, subtotal=subtotal, tax=tax, total=total)
        db.commit()
        db.refresh(invoice)
        return invoice
    except Exception:
        db.rollback()
        raise


def _create_invoice_records(
    db: Session, *, organization_id: UUID, actor_user_id: UUID, vendor_id: UUID,
    invoice_number: str | None, invoice_date: date | None, currency: str | None,
    subtotal: Decimal | None, tax: Decimal | None, total: Decimal | None,
) -> Invoice:
    """Build direct-entry Version 1 without committing its line snapshot.

    The public use case retains commit/rollback ownership. Callers assembling
    initial lines must finish that same transaction before the version seals.
    Document promotion has its own human consequence and does not call this.
    """
    _require_vendor(
        db,
        organization_id=organization_id,
        vendor_id=vendor_id,
    )

    normalized_invoice_number = invoice_number.strip() if invoice_number else None
    normalized_currency = currency.strip().upper() if currency else None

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

    return invoice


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


def _lock_invoice_for_authority_change(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> Invoice:
    invoice = db.scalar(
        select(Invoice)
        .where(
            Invoice.id == invoice_id,
            Invoice.organization_id == organization_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if invoice is None:
        raise ResourceNotFoundError(
            "Invoice not found in this organization."
        )
    return invoice


def lock_invoice_with_current_version(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> tuple[Invoice, InvoiceVersion]:
    """Use the authority-change row lock through a current-state decision."""
    invoice = _lock_invoice_for_authority_change(
        db, organization_id=organization_id, invoice_id=invoice_id
    )
    return invoice, _load_current_invoice_version(
        db, invoice=invoice, organization_id=organization_id
    )


def require_evaluated_version_still_current(
    db: Session, *, invoice: Invoice, evaluated_version: InvoiceVersion
) -> None:
    """Reject a workflow decision if its evaluated authority has moved."""
    current_id = db.scalar(
        select(Invoice.current_version_id).where(
            Invoice.id == invoice.id,
            Invoice.organization_id == invoice.organization_id,
        )
    )
    if current_id != evaluated_version.id:
        raise InvalidInvoiceStatusTransition(
            "Invoice authority changed during validation; validate again."
        )


def _require_invoice_legal_entity_scope(
    db: Session,
    *,
    invoice: Invoice,
    organization_id: UUID,
    actor_user_id: UUID,
) -> None:
    # NULL remains the accepted transitional organization-level state. A real
    # legal entity always requires explicit active scope.
    if invoice.legal_entity_id is not None:
        require_legal_entity_scope(
            db,
            TenantContext(
                organization_id=organization_id,
                user_id=actor_user_id,
            ),
            invoice.legal_entity_id,
        )


def _load_current_invoice_version(
    db: Session,
    *,
    invoice: Invoice,
    organization_id: UUID,
) -> InvoiceVersion:
    current_version = None
    if invoice.current_version_id is not None:
        current_version = db.scalar(
            select(InvoiceVersion).where(
                InvoiceVersion.id == invoice.current_version_id,
                InvoiceVersion.invoice_id == invoice.id,
                InvoiceVersion.organization_id == organization_id,
            )
        )
    return _require_current_invoice_version(invoice, current_version)


def _load_invoice_version_lines(
    db: Session,
    *,
    organization_id: UUID,
    invoice_version_id: UUID,
) -> list[InvoiceLineVersion]:
    return list(
        db.scalars(
            select(InvoiceLineVersion)
            .where(
                InvoiceLineVersion.organization_id == organization_id,
                InvoiceLineVersion.invoice_version_id == invoice_version_id,
            )
            .order_by(
                InvoiceLineVersion.line_position,
                InvoiceLineVersion.id,
            )
        )
    )


def _copy_invoice_version_lines(
    db: Session,
    *,
    organization_id: UUID,
    target_version_id: UUID,
    source_lines: list[InvoiceLineVersion],
) -> None:
    for line in source_lines:
        db.add(
            InvoiceLineVersion(
                organization_id=organization_id,
                invoice_version_id=target_version_id,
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
                tax_rate=line.tax_rate,
                po_reference=line.po_reference,
            )
        )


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
        invoice = _lock_invoice_for_authority_change(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )
        _require_invoice_legal_entity_scope(
            db,
            invoice=invoice,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
        )
        current_version = _load_current_invoice_version(
            db,
            invoice=invoice,
            organization_id=organization_id,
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

        current_lines = _load_invoice_version_lines(
            db,
            organization_id=organization_id,
            invoice_version_id=current_version.id,
        )

        previous_row_version = invoice.row_version
        new_version = InvoiceVersion(
            organization_id=organization_id,
            invoice_id=invoice.id,
            version_number=current_version.version_number + 1,
            supersedes_version_id=current_version.id,
            origin="HUMAN_CORRECTION",
            **{name: getattr(current_version, name) for name in PRINTED_HEADER_COLUMNS},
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

        _copy_invoice_version_lines(
            db,
            organization_id=organization_id,
            target_version_id=new_version.id,
            source_lines=current_lines,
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


_PROMOTION_FIELD_NAMES = frozenset({
    "vendor_name",
    "invoice_number",
    "invoice_date",
    "currency",
    "subtotal",
    "tax",
    "total",
})
_PROMOTION_REQUIRED_PRESENT_FIELDS = frozenset({
    "vendor_name",
    "invoice_number",
    "invoice_date",
    "currency",
    "total",
})
_PROMOTION_NULLABLE_NOT_OBSERVED_FIELDS = frozenset({"subtotal", "tax"})
_PROMOTION_ALLOWED_STATUSES = frozenset({
    InvoiceStatus.PROCESSING,
    InvoiceStatus.NEEDS_REVIEW,
    InvoiceStatus.VALIDATION_REQUIRED,
    InvoiceStatus.VALIDATED,
})
_PROMOTION_INTEGRITY_STATUSES = frozenset({
    ExtractionInputIntegrityStatus.HASH_VERIFIED,
    ExtractionInputIntegrityStatus.LEGACY_SIZE_VERIFIED,
})
_MAX_NUMERIC_18_2 = Decimal("9999999999999999.99")


def promote_extraction_candidate(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    invoice_id: UUID,
    extraction_id: UUID,
    reason: str,
    expected_row_version: int,
) -> InvoiceReadProjection:
    """Accept one immutable extraction candidate as authoritative N+1.

    This records a human authority decision. It does not assert that the AI or
    evidence was automatically proven correct, and it never mutates the source
    attempt, historical invoice versions, or legacy Invoice business columns.
    """

    try:
        invoice = _lock_invoice_for_authority_change(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

        # Scope denial precedes current-authority, concurrency, and candidate
        # inspection so those facts are not disclosed outside legal scope.
        _require_invoice_legal_entity_scope(
            db,
            invoice=invoice,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
        )

        current_version = _load_current_invoice_version(
            db,
            invoice=invoice,
            organization_id=organization_id,
        )
        if invoice.row_version != expected_row_version:
            raise StaleInvoiceVersionError(
                "Invoice has changed since the supplied version was read."
            )
        if invoice.status not in _PROMOTION_ALLOWED_STATUSES:
            raise InvalidInvoiceStatusTransition(
                "An extraction candidate can only be promoted during "
                "processing, review, or validation states."
            )

        extraction = get_extraction_attempt(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
            extraction_id=extraction_id,
        )
        if (
            extraction.record_origin != ExtractionRecordOrigin.LIVE_EXTRACTION
            or extraction.status != ExtractionStatus.COMPLETED
            or extraction.input_integrity_status not in _PROMOTION_INTEGRITY_STATUSES
        ):
            raise CandidatePromotionError(
                "Extraction attempt is not eligible for authoritative promotion."
            )
        link_exists = db.scalar(
            select(DocumentLink.id).where(
                DocumentLink.organization_id == organization_id,
                DocumentLink.invoice_id == invoice_id,
                DocumentLink.document_id == extraction.document_id,
            )
        )
        if link_exists is None:
            raise CandidatePromotionError(
                "Extraction evidence is not linked to the target invoice."
            )

        already_promoted = db.scalar(
            select(InvoiceVersion.id).where(
                InvoiceVersion.source_extraction_id == extraction.id,
            )
        )
        if already_promoted is not None:
            raise CandidatePromotionError(
                "Extraction candidate has already caused an authoritative version."
            )

        candidate_values = _candidate_values_for_promotion(extraction.fields)
        validation = validate_extraction_candidate(candidate_values)
        if not validation.is_valid:
            raise CandidatePromotionError(
                "Extraction candidate failed deterministic validation."
            )
        proposed_values = _authoritative_values_from_candidate(candidate_values)

        changed_fields = sorted(
            field_name
            for field_name, proposed_value in proposed_values.items()
            if getattr(current_version, field_name) != proposed_value
        )
        if not changed_fields:
            raise NoCandidatePromotionChangesError(
                "Promotion does not change authoritative invoice facts."
            )

        current_lines = _load_invoice_version_lines(
            db,
            organization_id=organization_id,
            invoice_version_id=current_version.id,
        )
        normalized_reason = reason.strip()
        previous_row_version = invoice.row_version
        new_version = InvoiceVersion(
            organization_id=organization_id,
            invoice_id=invoice.id,
            version_number=current_version.version_number + 1,
            supersedes_version_id=current_version.id,
            origin="PROMOTION",
            **{name: getattr(current_version, name) for name in PRINTED_HEADER_COLUMNS},
            vendor_id=current_version.vendor_id,
            invoice_number=proposed_values["invoice_number"],
            invoice_date=proposed_values["invoice_date"],
            currency=proposed_values["currency"],
            subtotal=proposed_values["subtotal"],
            tax=proposed_values["tax"],
            total=proposed_values["total"],
            source_recorded_at=None,
            source_extraction_id=extraction.id,
            created_by_actor_type="HUMAN",
            created_by_user_id=actor_user_id,
            reason=normalized_reason,
        )
        db.add(new_version)
        db.flush()

        _copy_invoice_version_lines(
            db,
            organization_id=organization_id,
            target_version_id=new_version.id,
            source_lines=current_lines,
        )

        invoice.current_version_id = new_version.id
        invoice.row_version = previous_row_version + 1

        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            event_type="invoice.extraction_candidate_promoted",
            entity_type="invoice",
            entity_id=invoice.id,
            metadata={
                "source_extraction_id": str(extraction.id),
                "source_document_id": str(extraction.document_id),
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
                **allowed_human_authorization_metadata(
                    P.INVOICE_CORRECT,
                    P.DOCUMENT_READ,
                ),
            },
        )

        db.flush()
        result = _to_invoice_read_projection(invoice, new_version)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def _candidate_values_for_promotion(
    fields: list[ExtractionField],
) -> dict[str, object]:
    by_name = {field.field_name: field for field in fields}
    if set(by_name) != _PROMOTION_FIELD_NAMES or len(fields) != len(by_name):
        raise CandidatePromotionError(
            "Extraction candidate does not contain the complete field contract."
        )

    values: dict[str, object] = {}
    for field_name in sorted(_PROMOTION_FIELD_NAMES):
        field = by_name[field_name]
        if field.value_state == ExtractionFieldValueState.LEGACY_UNKNOWN:
            raise CandidatePromotionError(
                "Legacy-unknown candidate fields cannot be promoted."
            )
        if field.value_state == ExtractionFieldValueState.NOT_OBSERVED:
            if field_name not in _PROMOTION_NULLABLE_NOT_OBSERVED_FIELDS:
                raise CandidatePromotionError(
                    "Required candidate fields must be present for promotion."
                )
            values[field_name] = None
            continue
        if (
            field.value_state != ExtractionFieldValueState.PRESENT
            or field.normalized_value_json is None
        ):
            raise CandidatePromotionError(
                "Extraction candidate field state is not promotable."
            )
        values[field_name] = field.normalized_value_json

    if any(values[name] is None for name in _PROMOTION_REQUIRED_PRESENT_FIELDS):
        raise CandidatePromotionError(
            "Required candidate fields must be present for promotion."
        )
    return values


def _authoritative_values_from_candidate(
    values: dict[str, object],
) -> dict[str, object]:
    invoice_number = values["invoice_number"]
    invoice_date_value = values["invoice_date"]
    currency = values["currency"]
    if not isinstance(invoice_number, str) or not isinstance(invoice_date_value, str):
        raise CandidatePromotionError(
            "Extraction candidate values cannot be represented authoritatively."
        )
    if not isinstance(currency, str):
        raise CandidatePromotionError(
            "Extraction candidate values cannot be represented authoritatively."
        )

    normalized_invoice_number = invoice_number.strip()
    normalized_currency = currency.strip().upper()
    if not normalized_invoice_number or len(normalized_invoice_number) > 128:
        raise CandidatePromotionError(
            "Candidate invoice number exceeds authoritative storage bounds."
        )
    if len(normalized_currency) != 3:
        raise CandidatePromotionError(
            "Candidate currency cannot be represented authoritatively."
        )
    try:
        normalized_invoice_date = date.fromisoformat(invoice_date_value)
    except ValueError as error:
        raise CandidatePromotionError(
            "Candidate invoice date cannot be represented authoritatively."
        ) from error

    return {
        "invoice_number": normalized_invoice_number,
        "invoice_date": normalized_invoice_date,
        "currency": normalized_currency,
        "subtotal": _numeric_18_2(values["subtotal"], field_name="subtotal"),
        "tax": _numeric_18_2(values["tax"], field_name="tax"),
        "total": _numeric_18_2(values["total"], field_name="total"),
    }


def _numeric_18_2(value: object, *, field_name: str) -> Decimal | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise CandidatePromotionError(
            f"Candidate {field_name} cannot be represented authoritatively."
        )
    try:
        amount = Decimal(value.strip())
        with localcontext() as context:
            context.prec = 40
            stored = amount.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as error:
        raise CandidatePromotionError(
            f"Candidate {field_name} cannot be represented authoritatively."
        ) from error
    if (
        not amount.is_finite()
        or amount < 0
        or amount > _MAX_NUMERIC_18_2
        or amount != stored
    ):
        raise CandidatePromotionError(
            f"Candidate {field_name} cannot be represented exactly as NUMERIC(18,2)."
        )
    return stored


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
    invoice, current_version = lock_invoice_with_current_version(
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
            current_version=current_version,
            result=result,
        )
        require_evaluated_version_still_current(
            db, invoice=invoice, evaluated_version=current_version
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
