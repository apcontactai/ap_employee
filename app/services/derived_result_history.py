"""Tenant-scoped reads of preserved derived-result history."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.models import (
    Invoice,
    InvoiceReconciliation,
    InvoiceValidation,
    InvoiceVersion,
    Vendor,
)
from app.services.errors import ResourceNotFoundError


def lock_invoice_for_freshness_read(db: Session, invoice: Invoice) -> Invoice:
    """Keep the current pointer stable while a read claims freshness."""
    locked = db.scalar(
        select(Invoice)
        .where(
            Invoice.id == invoice.id,
            Invoice.organization_id == invoice.organization_id,
        )
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise ResourceNotFoundError("Invoice not found in this organization.")
    return locked


def current_vendor_name(db: Session, invoice: Invoice) -> str | None:
    """Resolve the current version's vendor once for an entire history read."""
    if invoice.current_version_id is None:
        return None
    return db.scalar(
        select(Vendor.name)
        .join(
            InvoiceVersion,
            (InvoiceVersion.vendor_id == Vendor.id)
            & (InvoiceVersion.organization_id == Vendor.organization_id),
        )
        .where(
            InvoiceVersion.id == invoice.current_version_id,
            InvoiceVersion.invoice_id == invoice.id,
            InvoiceVersion.organization_id == invoice.organization_id,
        )
    )


def list_validations(
    db: Session, *, organization_id: UUID, invoice_id: UUID, limit: int,
    offset: int = 0,
) -> list[InvoiceValidation]:
    return list(
        db.scalars(
            select(InvoiceValidation)
            .where(
                InvoiceValidation.organization_id == organization_id,
                InvoiceValidation.invoice_id == invoice_id,
            )
            .order_by(
                InvoiceValidation.performed_at.desc(), InvoiceValidation.id.desc()
            )
            .limit(limit)
            .offset(offset)
        )
    )


def list_reconciliations(
    db: Session, *, organization_id: UUID, invoice_id: UUID, limit: int,
    offset: int = 0,
) -> list[InvoiceReconciliation]:
    return list(
        db.scalars(
            select(InvoiceReconciliation)
            .where(
                InvoiceReconciliation.organization_id == organization_id,
                InvoiceReconciliation.invoice_id == invoice_id,
            )
            .order_by(
                InvoiceReconciliation.performed_at.desc(),
                InvoiceReconciliation.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    )
