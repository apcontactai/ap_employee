from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from app.db.base import Base
from app.domain.enums import ExtractionStatus, InvoiceStatus


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class Organization(TimestampMixin, Base):
    __tablename__ = "organizations"

    id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid4,
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True,
    )

    users: Mapped[list[User]] = relationship(
        back_populates="organization"
    )
    vendors: Mapped[list[Vendor]] = relationship(
        back_populates="organization"
    )
    invoices: Mapped[list[Invoice]] = relationship(
        back_populates="organization"
    )
    documents: Mapped[list[InvoiceDocument]] = relationship(
        back_populates="organization"
    )
    validations: Mapped[list[InvoiceValidation]] = relationship(
        back_populates="organization"
    )
    extractions: Mapped[list[InvoiceExtraction]] = relationship(
        back_populates="organization"
    )
    reconciliations: Mapped[list[InvoiceReconciliation]] = relationship(
        back_populates="organization"
    )
    audit_events: Mapped[list[AuditEvent]] = relationship(
        back_populates="organization"
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid4,
    )
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(
        String(320),
        nullable=False,
    )
    display_name: Mapped[str | None] = mapped_column(
        String(255)
    )

    organization: Mapped[Organization] = relationship(
        back_populates="users"
    )

    __table_args__ = (
        Index(
            "uq_users_organization_email",
            "organization_id",
            "email",
            unique=True,
        ),
    )


class Vendor(TimestampMixin, Base):
    __tablename__ = "vendors"

    id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid4,
    )
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    tax_identifier: Mapped[str | None] = mapped_column(
        String(128)
    )

    organization: Mapped[Organization] = relationship(
        back_populates="vendors"
    )
    invoices: Mapped[list[Invoice]] = relationship(
        back_populates="vendor"
    )

    __table_args__ = (
        Index(
            "uq_vendors_organization_name",
            "organization_id",
            "name",
            unique=True,
        ),
    )


class Invoice(TimestampMixin, Base):
    __tablename__ = "invoices"

    id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid4,
    )
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    vendor_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("vendors.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_number: Mapped[str | None] = mapped_column(
        String(128)
    )
    invoice_date: Mapped[date | None] = mapped_column(
        Date
    )
    currency: Mapped[str | None] = mapped_column(
        String(3)
    )
    subtotal: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2)
    )
    tax: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2)
    )
    total: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2)
    )
    status: Mapped[InvoiceStatus] = mapped_column(
        Enum(InvoiceStatus, name="invoice_status"),
        nullable=False,
        default=InvoiceStatus.RECEIVED,
    )

    organization: Mapped[Organization] = relationship(
        back_populates="invoices"
    )
    vendor: Mapped[Vendor] = relationship(
        back_populates="invoices"
    )
    documents: Mapped[list[InvoiceDocument]] = relationship(
        back_populates="invoice"
    )
    validations: Mapped[list[InvoiceValidation]] = relationship(
        back_populates="invoice"
    )
    extractions: Mapped[list[InvoiceExtraction]] = relationship(
        back_populates="invoice"
    )
    reconciliations: Mapped[list[InvoiceReconciliation]] = relationship(
        back_populates="invoice"
    )

    __table_args__ = (
        Index(
            "ix_invoices_organization_vendor_number",
            "organization_id",
            "vendor_id",
            "invoice_number",
        ),
    )


class InvoiceDocument(TimestampMixin, Base):
    __tablename__ = "invoice_documents"

    id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid4,
    )
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    original_filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    content_type: Mapped[str | None] = mapped_column(
        String(255)
    )
    size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    storage_reference: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        unique=True,
    )

    organization: Mapped[Organization] = relationship(
        back_populates="documents"
    )
    invoice: Mapped[Invoice] = relationship(
        back_populates="documents"
    )
    extractions: Mapped[list[InvoiceExtraction]] = relationship(
        back_populates="document"
    )

    __table_args__ = (
        Index(
            "ix_invoice_documents_org_invoice",
            "organization_id",
            "invoice_id",
        ),
    )


class InvoiceValidation(Base):
    __tablename__ = "invoice_validations"

    id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid4,
    )
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    passed_checks: Mapped[list[dict[str, str]]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    failed_checks: Mapped[list[dict[str, str]]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    warnings: Mapped[list[dict[str, str]]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    performed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    organization: Mapped[Organization] = relationship(
        back_populates="validations"
    )
    invoice: Mapped[Invoice] = relationship(
        back_populates="validations"
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid4,
    )
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    actor_user_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
    )
    event_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )
    entity_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    entity_id: Mapped[UUID] = mapped_column(
        Uuid,
        nullable=False,
        index=True,
    )
    event_metadata: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    organization: Mapped[Organization] = relationship(
        back_populates="audit_events"
    )

    __table_args__ = (
        Index(
            "ix_audit_events_organization_entity",
            "organization_id",
            "entity_type",
            "entity_id",
        ),
    )


class InvoiceExtraction(TimestampMixin, Base):
    __tablename__ = "invoice_extractions"

    id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid4,
    )
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    document_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("invoice_documents.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[ExtractionStatus] = mapped_column(
        Enum(ExtractionStatus, name="extraction_status"),
        nullable=False,
        default=ExtractionStatus.PENDING,
    )
    provider: Mapped[str | None] = mapped_column(
        String(100)
    )
    model_name: Mapped[str | None] = mapped_column(
        String(100)
    )
    extracted_data: Mapped[dict[str, object] | None] = mapped_column(
        JSON
    )
    error_message: Mapped[str | None] = mapped_column(
        String(1024)
    )
    metadata_json: Mapped[dict[str, object] | None] = mapped_column(
        JSON
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    organization: Mapped[Organization] = relationship(
        back_populates="extractions"
    )
    invoice: Mapped[Invoice] = relationship(
        back_populates="extractions"
    )
    document: Mapped[InvoiceDocument] = relationship(
        back_populates="extractions"
    )


class InvoiceReconciliation(Base):
    __tablename__ = "invoice_reconciliations"

    id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid4,
    )
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    extraction_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("invoice_extractions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    overall_status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )
    results_json: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    performed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    organization: Mapped[Organization] = relationship(
        back_populates="reconciliations"
    )
    invoice: Mapped[Invoice] = relationship(
        back_populates="reconciliations"
    )

    __table_args__ = (
        Index(
            "ix_invoice_reconciliations_org_invoice",
            "organization_id",
            "invoice_id",
        ),
        UniqueConstraint(
            "organization_id",
            "invoice_id",
            "extraction_id",
            name="uq_invoice_reconciliations_org_invoice_extraction",
        ),
    )