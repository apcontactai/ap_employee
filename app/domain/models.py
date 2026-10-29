from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    FetchedValue,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    desc,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from app.db.base import Base
from app.db.transaction_id import FullTransactionId
from app.domain.enums import (
    ActionStatus,
    BackgroundJobRunOutcome,
    BackgroundJobStatus,
    DocumentSecurityStatus,
    DocumentSource,
    EmployeeStatus,
    EmployeeType,
    ExtractionFailureStage,
    ExtractionFieldValueState,
    ExtractionInputIntegrityStatus,
    ExtractionRecordOrigin,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    ExtractionStatus,
    InvoiceStatus,
    LegalEntityStatus,
    MembershipStatus,
    PolicyStatus,
    PolicyType,
    RegistrationStatus,
    TaskStatus,
    WorkItemStatus,
    WorkItemType,
)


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
    documents: Mapped[list[Document]] = relationship(
        back_populates="organization"
    )
    document_links: Mapped[list[DocumentLink]] = relationship(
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
    legal_entities: Mapped[list[LegalEntity]] = relationship(
        back_populates="organization"
    )

    employees: Mapped[list[Employee]] = relationship(
        back_populates="organization"
    )
    work_items: Mapped[list[APWorkItem]] = relationship(
        back_populates="organization"
    )
    tasks: Mapped[list[APTask]] = relationship(
        back_populates="organization"
    )
    employee_actions: Mapped[list[EmployeeAction]] = relationship(
        back_populates="organization"
    )
    exceptions: Mapped[list[APException]] = relationship(
        back_populates="organization"
    )
    policies: Mapped[list[Policy]] = relationship(
        back_populates="organization"
    )


class User(TimestampMixin, Base):
    """Platform human; organization_id is retained only as a legacy association."""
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


class OrganizationMembership(TimestampMixin, Base):
    __tablename__ = "organization_memberships"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[MembershipStatus] = mapped_column(
        Enum(MembershipStatus, name="membership_status", native_enum=False,
             create_constraint=True, length=20), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("user_id", "organization_id", name="uq_memberships_user_organization"),
        UniqueConstraint("id", "organization_id", name="uq_memberships_id_organization"),
    )


class ServiceIdentity(TimestampMixin, Base):
    """Deployment-assigned, non-human worker identity; no business authority."""

    __tablename__ = "service_identities"
    __mapper_args__ = {"eager_defaults": False}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    database_role_name: Mapped[str] = mapped_column(String(63), nullable=False, unique=True)
    purpose: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    machine_issuer: Mapped[str | None] = mapped_column(String(512), deferred=True, server_default=FetchedValue())
    machine_subject: Mapped[str | None] = mapped_column(String(255), deferred=True, server_default=FetchedValue())
    machine_audience: Mapped[str | None] = mapped_column(String(255), deferred=True, server_default=FetchedValue())

    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_service_identities_id_organization"),
        UniqueConstraint("machine_issuer", "machine_subject", name="uq_machine_subject"),
        CheckConstraint("(purpose='MACHINE_INTAKE' AND length(trim(machine_issuer))>0 AND length(trim(machine_subject))>0 AND length(trim(machine_audience))>0 AND machine_issuer IS NOT NULL AND machine_subject IS NOT NULL AND machine_audience IS NOT NULL) OR (purpose<>'MACHINE_INTAKE' AND machine_issuer IS NULL AND machine_subject IS NULL AND machine_audience IS NULL)", name="ck_machine_binding"),
        CheckConstraint("length(trim(purpose)) > 0", name="ck_service_identities_purpose"),
        CheckConstraint("length(trim(database_role_name)) > 0",
                        name="ck_service_identities_database_role_name"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="ck_service_identities_status"),
    )


class LegalEntity(TimestampMixin, Base):
    """Organization-owned legal identity; it does not grant authority itself."""

    __tablename__ = "legal_entities"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[LegalEntityStatus] = mapped_column(
        Enum(
            LegalEntityStatus,
            name="legal_entity_status",
            native_enum=False,
            create_constraint=True,
            length=20,
        ),
        nullable=False,
    )

    organization: Mapped[Organization] = relationship(back_populates="legal_entities")
    registrations: Mapped[list[Registration]] = relationship(back_populates="legal_entity")

    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_legal_entities_id_organization"),
        UniqueConstraint("organization_id", "name", name="uq_legal_entities_organization_name"),
        CheckConstraint("length(trim(name)) > 0", name="ck_legal_entities_name_nonempty"),
    )


class Registration(TimestampMixin, Base):
    """Durable legal-entity registration identity, not compliance authority."""

    __tablename__ = "registrations"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)
    legal_entity_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)
    registration_type: Mapped[str] = mapped_column(String(100), nullable=False)
    identifier: Mapped[str] = mapped_column(String(255), nullable=False)
    jurisdiction_code: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[RegistrationStatus] = mapped_column(
        Enum(
            RegistrationStatus,
            name="registration_status",
            native_enum=False,
            create_constraint=True,
            length=20,
        ),
        nullable=False,
    )
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)

    legal_entity: Mapped[LegalEntity] = relationship(back_populates="registrations")

    __table_args__ = (
        ForeignKeyConstraint(
            ["legal_entity_id", "organization_id"],
            ["legal_entities.id", "legal_entities.organization_id"],
            ondelete="RESTRICT",
            name="fk_registrations_legal_entity_organization",
        ),
        UniqueConstraint(
            "legal_entity_id",
            "registration_type",
            "identifier",
            name="uq_registrations_entity_type_identifier",
        ),
        CheckConstraint(
            "length(trim(registration_type)) > 0",
            name="ck_registrations_type_nonempty",
        ),
        CheckConstraint(
            "length(trim(identifier)) > 0",
            name="ck_registrations_identifier_nonempty",
        ),
        CheckConstraint(
            "jurisdiction_code IS NULL OR length(trim(jurisdiction_code)) > 0",
            name="ck_registrations_jurisdiction_nonempty",
        ),
        CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from",
            name="ck_registrations_valid_period",
        ),
    )


class MembershipLegalEntityScope(TimestampMixin, Base):
    """Explicit legal-entity authority scope for one organization membership."""

    __tablename__ = "membership_legal_entity_scopes"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)
    membership_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)
    legal_entity_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)

    membership: Mapped[OrganizationMembership] = relationship(viewonly=True)
    legal_entity: Mapped[LegalEntity] = relationship(viewonly=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["membership_id", "organization_id"],
            ["organization_memberships.id", "organization_memberships.organization_id"],
            ondelete="RESTRICT",
            name="fk_legal_entity_scopes_membership_organization",
        ),
        ForeignKeyConstraint(
            ["legal_entity_id", "organization_id"],
            ["legal_entities.id", "legal_entities.organization_id"],
            ondelete="RESTRICT",
            name="fk_legal_entity_scopes_entity_organization",
        ),
        UniqueConstraint(
            "membership_id",
            "legal_entity_id",
            name="uq_legal_entity_scopes_membership_entity",
        ),
    )


class ExternalHumanIdentity(TimestampMixin, Base):
    """Provider-neutral identity binding; email is never a linking key."""

    __tablename__ = "external_human_identities"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    issuer: Mapped[str] = mapped_column(String(512), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        UniqueConstraint("issuer", "subject", name="uq_external_human_identity_issuer_subject"),
    )


class BrowserSession(Base):
    """Server-managed browser session; persisted values are non-reversible digests."""

    __tablename__ = "browser_sessions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    token_digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    csrf_token_digest: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("length(token_digest) = 64", name="ck_browser_sessions_token_digest_length"),
        CheckConstraint(
            "csrf_token_digest IS NULL OR length(csrf_token_digest) = 64",
            name="ck_browser_sessions_csrf_digest_length",
        ),
        CheckConstraint("expires_at > created_at", name="ck_browser_sessions_expiry_after_creation"),
        CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= created_at",
            name="ck_browser_sessions_revocation_after_creation",
        ),
    )


class OidcLoginTransaction(Base):
    """Short-lived, single-use server-side OIDC authorization transaction."""

    __tablename__ = "oidc_login_transactions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    state_digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    browser_correlation_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    nonce_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    pkce_verifier_ciphertext: Mapped[str] = mapped_column(String(512), nullable=False)
    return_path: Mapped[str] = mapped_column(String(2048), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("length(state_digest) = 64", name="ck_oidc_login_state_digest_length"),
        CheckConstraint(
            "length(browser_correlation_digest) = 64",
            name="ck_oidc_login_correlation_digest_length",
        ),
        CheckConstraint("length(nonce_digest) = 64", name="ck_oidc_login_nonce_digest_length"),
        CheckConstraint(
            "length(pkce_verifier_ciphertext) > 0",
            name="ck_oidc_login_pkce_ciphertext_nonempty",
        ),
        CheckConstraint("length(return_path) > 0", name="ck_oidc_login_return_path_nonempty"),
        CheckConstraint("expires_at > created_at", name="ck_oidc_login_expiry_after_creation"),
        CheckConstraint(
            "consumed_at IS NULL OR consumed_at >= created_at",
            name="ck_oidc_login_consumption_after_creation",
        ),
    )


class Permission(TimestampMixin, Base):
    """Application-owned permission catalog; never a user-defined authority key."""

    __tablename__ = "permissions"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    __table_args__ = (
        UniqueConstraint("code", name="uq_permissions_code"),
        CheckConstraint("length(trim(code)) > 0", name="ck_permissions_code_nonempty"),
    )


class Role(TimestampMixin, Base):
    __tablename__ = "roles"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    permission_links: Mapped[list[RolePermission]] = relationship(back_populates="role")
    __table_args__ = (
        UniqueConstraint("organization_id", "key", name="uq_roles_organization_key"),
        UniqueConstraint("id", "organization_id", name="uq_roles_id_organization"),
        CheckConstraint("length(trim(key)) > 0", name="ck_roles_key_nonempty"),
        CheckConstraint("length(trim(name)) > 0", name="ck_roles_name_nonempty"),
    )


class RolePermission(Base):
    __tablename__ = "role_permissions"
    role_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("roles.id", ondelete="RESTRICT"), primary_key=True
    )
    permission_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("permissions.id", ondelete="RESTRICT"), primary_key=True, index=True
    )
    role: Mapped[Role] = relationship(back_populates="permission_links")
    permission: Mapped[Permission] = relationship()


class MembershipRoleAssignment(TimestampMixin, Base):
    __tablename__ = "membership_role_assignments"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)
    membership_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)
    role_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)
    # Read-only navigation avoids competing writes to the shared tenant column.
    membership: Mapped[OrganizationMembership] = relationship(viewonly=True)
    role: Mapped[Role] = relationship(viewonly=True)
    __table_args__ = (
        ForeignKeyConstraint(["membership_id", "organization_id"],
                             ["organization_memberships.id", "organization_memberships.organization_id"],
                             ondelete="RESTRICT", name="fk_assignments_membership_organization"),
        ForeignKeyConstraint(["role_id", "organization_id"], ["roles.id", "roles.organization_id"],
                             ondelete="RESTRICT", name="fk_assignments_role_organization"),
        UniqueConstraint("membership_id", "role_id", name="uq_assignments_membership_role"),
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
        back_populates="vendor",
        viewonly=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_vendors_id_organization",
        ),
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
    legal_entity_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        nullable=True,
    )
    current_version_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        nullable=True,
    )
    row_version: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    vendor_id: Mapped[UUID] = mapped_column(
        Uuid,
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
        back_populates="invoices",
        viewonly=True,
    )
    document_links: Mapped[list[DocumentLink]] = relationship(
        back_populates="invoice",
        viewonly=True,
    )
    validations: Mapped[list[InvoiceValidation]] = relationship(
        back_populates="invoice",
        viewonly=True,
    )
    extractions: Mapped[list[InvoiceExtraction]] = relationship(
        back_populates="invoice",
        viewonly=True,
    )
    reconciliations: Mapped[list[InvoiceReconciliation]] = relationship(
        back_populates="invoice",
        viewonly=True,
    )
    work_items: Mapped[list[APWorkItem]] = relationship(
        back_populates="invoice",
        viewonly=True,
    )
    exceptions: Mapped[list[APException]] = relationship(
        back_populates="invoice",
        viewonly=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_invoices_id_organization",
        ),
        ForeignKeyConstraint(
            ["vendor_id", "organization_id"],
            ["vendors.id", "vendors.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoices_vendor_organization",
        ),
        ForeignKeyConstraint(
            ["legal_entity_id", "organization_id"],
            ["legal_entities.id", "legal_entities.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoices_legal_entity_organization",
        ),
        ForeignKeyConstraint(
            ["current_version_id", "id", "organization_id"],
            [
                "invoice_versions.id",
                "invoice_versions.invoice_id",
                "invoice_versions.organization_id",
            ],
            ondelete="RESTRICT",
            name="fk_invoices_current_version_same_invoice",
            use_alter=True,
        ),
        CheckConstraint(
            "row_version >= 1",
            name="ck_invoices_row_version_positive",
        ),
        Index(
            "ix_invoices_organization_legal_entity",
            "organization_id",
            "legal_entity_id",
        ),
        Index(
            "ix_invoices_organization_vendor_number",
            "organization_id",
            "vendor_id",
            "invoice_number",
        ),
    )


class InvoiceVersion(Base):
    """Immutable authoritative header snapshot for one invoice."""

    __tablename__ = "invoice_versions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    supersedes_version_id: Mapped[UUID | None] = mapped_column(Uuid)
    origin: Mapped[str] = mapped_column(String(32), nullable=False)
    vendor_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    invoice_number: Mapped[str | None] = mapped_column(String(128))
    invoice_date: Mapped[date | None] = mapped_column(Date)
    currency: Mapped[str | None] = mapped_column(String(3))
    subtotal: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    tax: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    total: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    source_recorded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    source_extraction_id: Mapped[UUID | None] = mapped_column(Uuid)
    # Legacy/core readers do not fetch optional document facts they do not use.
    # The complete group is loaded together by review/correction consumers.
    source_review_revision_id: Mapped[UUID | None] = mapped_column(Uuid, unique=True, deferred=True, deferred_group="review_facts")
    creation_transaction_id: Mapped[str | None] = mapped_column(FullTransactionId(), server_default=FetchedValue(), deferred=True, deferred_group="review_facts")
    supplier_printed_name: Mapped[str | None] = mapped_column(String(400), deferred=True, deferred_group="review_facts")
    supplier_printed_gstin: Mapped[str | None] = mapped_column(String(128), deferred=True, deferred_group="review_facts")
    buyer_printed_name: Mapped[str | None] = mapped_column(String(400), deferred=True, deferred_group="review_facts")
    buyer_printed_gstin: Mapped[str | None] = mapped_column(String(128), deferred=True, deferred_group="review_facts")
    printed_document_type: Mapped[str | None] = mapped_column(String(400), deferred=True, deferred_group="review_facts")
    po_reference: Mapped[str | None] = mapped_column(String(400), deferred=True, deferred_group="review_facts")
    discount_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), deferred=True, deferred_group="review_facts")
    freight_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), deferred=True, deferred_group="review_facts")
    other_charges_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), deferred=True, deferred_group="review_facts")
    taxable_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), deferred=True, deferred_group="review_facts")
    cgst_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), deferred=True, deferred_group="review_facts")
    sgst_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), deferred=True, deferred_group="review_facts")
    igst_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), deferred=True, deferred_group="review_facts")
    cess_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), deferred=True, deferred_group="review_facts")
    rounding_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), deferred=True, deferred_group="review_facts")
    payment_terms: Mapped[str | None] = mapped_column(String(400), deferred=True, deferred_group="review_facts")
    due_date: Mapped[date | None] = mapped_column(Date, deferred=True, deferred_group="review_facts")
    printed_hsn_sac: Mapped[str | None] = mapped_column(String(400), deferred=True, deferred_group="review_facts")
    printed_irn: Mapped[str | None] = mapped_column(String(400), deferred=True, deferred_group="review_facts")
    place_of_supply: Mapped[str | None] = mapped_column(String(400), deferred=True, deferred_group="review_facts")
    created_by_actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
    )
    reason: Mapped[str | None] = mapped_column(String(2000))

    source_extraction: Mapped[InvoiceExtraction | None] = relationship(
        "InvoiceExtraction",
        back_populates="promoted_invoice_version",
        foreign_keys=[source_extraction_id],
        viewonly=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_invoice_versions_id_organization",
        ),
        UniqueConstraint(
            "id",
            "invoice_id",
            "organization_id",
            name="uq_invoice_versions_id_invoice_organization",
        ),
        UniqueConstraint(
            "invoice_id",
            "organization_id",
            "version_number",
            name="uq_invoice_versions_invoice_organization_number",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "organization_id"],
            ["invoices.id", "invoices.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_versions_invoice_organization",
        ),
        ForeignKeyConstraint(
            ["vendor_id", "organization_id"],
            ["vendors.id", "vendors.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_versions_vendor_organization",
        ),
        ForeignKeyConstraint(
            ["supersedes_version_id", "invoice_id", "organization_id"],
            [
                "invoice_versions.id",
                "invoice_versions.invoice_id",
                "invoice_versions.organization_id",
            ],
            ondelete="RESTRICT",
            name="fk_invoice_versions_supersedes_same_invoice",
        ),
        ForeignKeyConstraint(
            ["source_extraction_id", "invoice_id", "organization_id"],
            [
                "invoice_extractions.id",
                "invoice_extractions.invoice_id",
                "invoice_extractions.organization_id",
            ],
            ondelete="RESTRICT",
            name="fk_invoice_versions_source_extraction_same_invoice",
        ),
        UniqueConstraint(
            "source_extraction_id",
            name="uq_invoice_versions_source_extraction_id",
        ),
        ForeignKeyConstraint(["source_review_revision_id", "organization_id"],
            ["document_review_revisions.id", "document_review_revisions.organization_id"],
            ondelete="RESTRICT", name="fk_invoice_version_review_revision", use_alter=True),
        CheckConstraint(
            "version_number >= 1",
            name="ck_invoice_versions_number_positive",
        ),
        CheckConstraint(
            "origin IN ('LEGACY_BACKFILL', 'DIRECT_ENTRY', "
            "'HUMAN_CORRECTION', 'PROMOTION')",
            name="ck_invoice_versions_origin",
        ),
        CheckConstraint(
            "created_by_actor_type IN ('HUMAN', 'DETERMINISTIC_ENGINE', "
            "'INTEGRATION', 'SYSTEM')",
            name="ck_invoice_versions_actor_type",
        ),
        CheckConstraint(
            "currency IS NULL OR length(trim(currency)) > 0",
            name="ck_invoice_versions_currency_nonempty",
        ),
        CheckConstraint(
            "reason IS NULL OR length(trim(reason)) > 0",
            name="ck_invoice_versions_reason_nonempty",
        ),
        CheckConstraint(
            "origin <> 'HUMAN_CORRECTION' OR "
            "(created_by_actor_type = 'HUMAN' "
            "AND created_by_user_id IS NOT NULL "
            "AND reason IS NOT NULL)",
            name="ck_invoice_versions_human_correction_attribution",
        ),
        CheckConstraint(
            "origin <> 'LEGACY_BACKFILL' OR "
            "(created_by_actor_type = 'SYSTEM' "
            "AND created_by_user_id IS NULL "
            "AND supersedes_version_id IS NULL)",
            name="ck_invoice_versions_legacy_backfill_provenance",
        ),
        CheckConstraint(
            "(origin = 'PROMOTION' AND ((source_extraction_id IS NOT NULL "
            "AND source_review_revision_id IS NULL AND supersedes_version_id IS NOT NULL) "
            "OR (source_extraction_id IS NULL AND source_review_revision_id IS NOT NULL)) "
            "AND created_by_actor_type = 'HUMAN' "
            "AND created_by_user_id IS NOT NULL "
            "AND reason IS NOT NULL "
            "AND source_recorded_at IS NULL) OR "
            "(origin <> 'PROMOTION' AND source_extraction_id IS NULL AND source_review_revision_id IS NULL)",
            name="ck_invoice_versions_promotion_provenance",
        ),
        Index("ix_invoice_versions_organization_id", "organization_id"),
        Index(
            "ix_invoice_versions_organization_vendor",
            "organization_id",
            "vendor_id",
        ),
        Index(
            "ix_invoice_versions_supersedes_version_id",
            "supersedes_version_id",
        ),
    )


class InvoiceLineVersion(Base):
    """Immutable line snapshot owned by one authoritative invoice version."""

    __tablename__ = "invoice_line_versions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_version_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    line_position: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(String(2000))
    item_reference: Mapped[str | None] = mapped_column(String(255))
    hsn_sac: Mapped[str | None] = mapped_column(String(32))
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    unit: Mapped[str | None] = mapped_column(String(64))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    discount_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    taxable_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    tax_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    line_total: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    po_reference: Mapped[str | None] = mapped_column(String(400))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_invoice_line_versions_id_organization",
        ),
        UniqueConstraint(
            "organization_id",
            "invoice_version_id",
            "line_position",
            name="uq_invoice_line_versions_version_position",
        ),
        ForeignKeyConstraint(
            ["invoice_version_id", "organization_id"],
            ["invoice_versions.id", "invoice_versions.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_line_versions_version_organization",
        ),
        CheckConstraint(
            "line_position >= 1",
            name="ck_invoice_line_versions_position_positive",
        ),
        CheckConstraint(
            "description IS NULL OR length(trim(description)) > 0",
            name="ck_invoice_line_versions_description_nonempty",
        ),
        CheckConstraint(
            "item_reference IS NULL OR length(trim(item_reference)) > 0",
            name="ck_invoice_line_versions_item_reference_nonempty",
        ),
        CheckConstraint(
            "hsn_sac IS NULL OR length(trim(hsn_sac)) > 0",
            name="ck_invoice_line_versions_hsn_sac_nonempty",
        ),
        CheckConstraint(
            "unit IS NULL OR length(trim(unit)) > 0",
            name="ck_invoice_line_versions_unit_nonempty",
        ),
    )


class Document(TimestampMixin, Base):
    """Immutable tenant-owned identity for exact source-evidence bytes."""

    __tablename__ = "documents"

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
    content_sha256: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[DocumentSource] = mapped_column(
        Enum(
            DocumentSource,
            name="document_source",
            native_enum=False,
            create_constraint=False,
            length=32,
        ),
        nullable=False,
    )
    security_status: Mapped[DocumentSecurityStatus] = mapped_column(
        Enum(
            DocumentSecurityStatus,
            name="document_security_status",
            native_enum=False,
            create_constraint=False,
            length=32,
        ),
        nullable=False,
    )
    created_by_actor_type: Mapped[str | None] = mapped_column(String(32))
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
    )

    organization: Mapped[Organization] = relationship(
        back_populates="documents"
    )
    links: Mapped[list[DocumentLink]] = relationship(
        back_populates="document",
        viewonly=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_documents_id_organization",
        ),
        CheckConstraint("size_bytes >= 0", name="ck_documents_size_nonnegative"),
        CheckConstraint(
            "length(trim(original_filename)) > 0",
            name="ck_documents_filename_nonempty",
        ),
        CheckConstraint(
            "length(trim(storage_reference)) > 0",
            name="ck_documents_storage_reference_nonempty",
        ),
        CheckConstraint(
            "content_sha256 IS NULL OR "
            "(length(content_sha256) = 64 AND content_sha256 = lower(content_sha256))",
            name="ck_documents_sha256_length_lowercase",
        ),
        CheckConstraint(
            "content_sha256 IS NULL OR content_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_documents_sha256_hex",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "source IN ('MANUAL_UPLOAD', 'EMAIL', 'API_INTEGRATION', "
            "'LEGACY_UNKNOWN')",
            name="ck_documents_source",
        ),
        CheckConstraint(
            "source = 'LEGACY_UNKNOWN' OR content_sha256 IS NOT NULL",
            name="ck_documents_nonlegacy_hash",
        ),
        CheckConstraint(
            "security_status = 'UNASSESSED'",
            name="ck_documents_security_status",
        ),
        CheckConstraint(
            "created_by_actor_type IS NULL OR created_by_actor_type IN "
            "('HUMAN', 'DETERMINISTIC_ENGINE', 'INTEGRATION', 'SYSTEM')",
            name="ck_documents_actor_type",
        ),
        CheckConstraint(
            "(created_by_actor_type = 'HUMAN' AND created_by_user_id IS NOT NULL) "
            "OR (created_by_actor_type IS DISTINCT FROM 'HUMAN' "
            "AND created_by_user_id IS NULL)",
            name="ck_documents_actor_user",
        ),
        Index(
            "ix_documents_organization_sha256",
            "organization_id",
            "content_sha256",
        ),
    )


class DocumentLink(Base):
    """Append-only tenant-safe association between evidence and an invoice."""

    __tablename__ = "document_links"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    invoice_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    created_by_actor_type: Mapped[str | None] = mapped_column(String(32))
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    organization: Mapped[Organization] = relationship(
        back_populates="document_links"
    )
    document: Mapped[Document] = relationship(back_populates="links", viewonly=True)
    invoice: Mapped[Invoice] = relationship(
        back_populates="document_links",
        viewonly=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "id", "organization_id", name="uq_document_links_id_organization"
        ),
        UniqueConstraint(
            "document_id",
            "invoice_id",
            "organization_id",
            name="uq_document_links_document_invoice_organization",
        ),
        ForeignKeyConstraint(
            ["document_id", "organization_id"],
            ["documents.id", "documents.organization_id"],
            ondelete="RESTRICT",
            name="fk_document_links_document_organization",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "organization_id"],
            ["invoices.id", "invoices.organization_id"],
            ondelete="RESTRICT",
            name="fk_document_links_invoice_organization",
        ),
        CheckConstraint(
            "created_by_actor_type IS NULL OR created_by_actor_type IN "
            "('HUMAN', 'DETERMINISTIC_ENGINE', 'INTEGRATION', 'SYSTEM')",
            name="ck_document_links_actor_type",
        ),
        CheckConstraint(
            "(created_by_actor_type = 'HUMAN' AND created_by_user_id IS NOT NULL) "
            "OR (created_by_actor_type IS DISTINCT FROM 'HUMAN' "
            "AND created_by_user_id IS NULL)",
            name="ck_document_links_actor_user",
        ),
        Index(
            "ix_document_links_organization_invoice",
            "organization_id",
            "invoice_id",
        ),
        Index(
            "ix_document_links_organization_document",
            "organization_id",
            "document_id",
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
        nullable=False,
        index=True,
    )
    source_invoice_version_id: Mapped[UUID | None] = mapped_column(Uuid)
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
        back_populates="validations",
        viewonly=True,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["invoice_id", "organization_id"],
            ["invoices.id", "invoices.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_validations_invoice_organization",
        ),
        ForeignKeyConstraint(
            ["source_invoice_version_id", "invoice_id", "organization_id"],
            ["invoice_versions.id", "invoice_versions.invoice_id", "invoice_versions.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_validations_source_version_same_invoice",
        ),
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
    actor_service_identity_id: Mapped[UUID | None] = mapped_column(Uuid)
    actor_employee_id: Mapped[UUID | None] = mapped_column(Uuid)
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
        "metadata",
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
        UniqueConstraint("id", "organization_id", name="uq_audit_events_id_organization"),
        ForeignKeyConstraint(
            ["actor_service_identity_id", "organization_id"],
            ["service_identities.id", "service_identities.organization_id"],
            ondelete="RESTRICT", name="fk_audit_events_service_identity_organization",
        ),
        ForeignKeyConstraint(
            ["actor_employee_id", "organization_id"],
            ["employees.id", "employees.organization_id"],
            ondelete="RESTRICT", name="fk_audit_events_employee_organization",
        ),
        Index(
            "ix_audit_events_organization_entity",
            "organization_id",
            "entity_type",
            "entity_id",
        ),
    )


class InvoiceExtraction(TimestampMixin, Base):
    """One durable provider invocation against one exact document link."""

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
        nullable=False,
        index=True,
    )
    document_id: Mapped[UUID] = mapped_column(
        Uuid,
        nullable=False,
        index=True,
    )
    status: Mapped[ExtractionStatus] = mapped_column(
        Enum(ExtractionStatus, name="extraction_status"),
        nullable=False,
        default=ExtractionStatus.PROCESSING,
    )
    provider: Mapped[str | None] = mapped_column(
        String(100)
    )
    model_name: Mapped[str | None] = mapped_column(
        String(100)
    )
    legacy_extracted_data: Mapped[dict[str, object] | None] = mapped_column(
        JSON,
    )
    legacy_error_message: Mapped[str | None] = mapped_column(
        String(1024),
    )
    legacy_metadata_json: Mapped[dict[str, object] | None] = mapped_column(
        JSON,
    )
    record_origin: Mapped[ExtractionRecordOrigin] = mapped_column(
        Enum(
            ExtractionRecordOrigin,
            name="extraction_record_origin",
            native_enum=False,
            create_constraint=False,
            length=32,
        ),
        nullable=False,
    )
    requested_by_actor_type: Mapped[str | None] = mapped_column(String(32))
    requested_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
    )
    extractor_version: Mapped[str | None] = mapped_column(String(100))
    input_integrity_status: Mapped[ExtractionInputIntegrityStatus] = mapped_column(
        Enum(
            ExtractionInputIntegrityStatus,
            name="extraction_input_integrity_status",
            native_enum=False,
            create_constraint=False,
            length=32,
        ),
        nullable=False,
    )
    provider_metadata_json: Mapped[dict[str, object] | None] = mapped_column(
        JSON(none_as_null=True).with_variant(
            JSONB(none_as_null=True), "postgresql"
        )
    )
    validation_result_json: Mapped[dict[str, object] | None] = mapped_column(
        JSON(none_as_null=True).with_variant(
            JSONB(none_as_null=True), "postgresql"
        )
    )
    failure_stage: Mapped[ExtractionFailureStage | None] = mapped_column(
        Enum(
            ExtractionFailureStage,
            name="extraction_failure_stage",
            native_enum=False,
            create_constraint=False,
            length=32,
        )
    )
    failure_code: Mapped[str | None] = mapped_column(String(64))
    failure_message: Mapped[str | None] = mapped_column(String(512))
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
        back_populates="extractions",
        viewonly=True,
    )
    document_link: Mapped[DocumentLink] = relationship(
        viewonly=True,
    )
    fields: Mapped[list[ExtractionField]] = relationship(
        back_populates="extraction",
        order_by="ExtractionField.field_name",
    )
    promoted_invoice_version: Mapped[InvoiceVersion | None] = relationship(
        "InvoiceVersion",
        back_populates="source_extraction",
        foreign_keys="InvoiceVersion.source_extraction_id",
        viewonly=True,
        uselist=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_invoice_extractions_id_organization",
        ),
        UniqueConstraint(
            "id",
            "invoice_id",
            "organization_id",
            name="uq_invoice_extractions_id_invoice_organization",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "organization_id"],
            ["invoices.id", "invoices.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_extractions_invoice_organization",
        ),
        ForeignKeyConstraint(
            ["document_id", "invoice_id", "organization_id"],
            [
                "document_links.document_id",
                "document_links.invoice_id",
                "document_links.organization_id",
            ],
            ondelete="RESTRICT",
            name="fk_invoice_extractions_document_link",
        ),
        CheckConstraint(
            "record_origin IN ('LEGACY_MIGRATED', 'LIVE_EXTRACTION')",
            name="ck_invoice_extractions_record_origin",
        ),
        CheckConstraint(
            "input_integrity_status IN ('NOT_RECORDED', 'HASH_VERIFIED', "
            "'LEGACY_SIZE_VERIFIED', 'FAILED', 'LEGACY_UNKNOWN')",
            name="ck_invoice_extractions_input_integrity",
        ),
        CheckConstraint(
            "failure_stage IS NULL OR failure_stage IN ('DOCUMENT_READ', "
            "'DOCUMENT_VALIDATION', 'PROVIDER', 'PROVIDER_RESULT', "
            "'NORMALIZATION', 'LEGACY_UNKNOWN')",
            name="ck_invoice_extractions_failure_stage",
        ),
        CheckConstraint(
            "(requested_by_actor_type = 'HUMAN' AND requested_by_user_id IS NOT NULL) "
            "OR (requested_by_actor_type IS NULL AND requested_by_user_id IS NULL)",
            name="ck_invoice_extractions_actor_user",
        ),
        CheckConstraint(
            "record_origin <> 'LIVE_EXTRACTION' OR ("
            "status <> 'PENDING' AND requested_by_actor_type = 'HUMAN' "
            "AND requested_by_user_id IS NOT NULL "
            "AND provider IS NOT NULL AND length(trim(provider)) > 0 "
            "AND extractor_version IS NOT NULL "
            "AND length(trim(extractor_version)) > 0 "
            "AND started_at IS NOT NULL "
            "AND legacy_extracted_data IS NULL "
            "AND legacy_metadata_json IS NULL "
            "AND legacy_error_message IS NULL)",
            name="ck_invoice_extractions_live_provenance",
        ),
        CheckConstraint(
            "record_origin <> 'LEGACY_MIGRATED' OR ("
            "requested_by_actor_type IS NULL AND requested_by_user_id IS NULL "
            "AND extractor_version IS NULL "
            "AND input_integrity_status = 'LEGACY_UNKNOWN')",
            name="ck_invoice_extractions_legacy_provenance",
        ),
        CheckConstraint(
            "record_origin = 'LEGACY_MIGRATED' OR ("
            "(status IN ('PENDING', 'PROCESSING') AND completed_at IS NULL "
            "AND failure_stage IS NULL AND failure_code IS NULL "
            "AND failure_message IS NULL) OR "
            "(status = 'COMPLETED' AND completed_at IS NOT NULL "
            "AND failure_stage IS NULL AND failure_code IS NULL "
            "AND failure_message IS NULL) OR "
            "(status = 'FAILED' AND completed_at IS NOT NULL "
            "AND failure_stage IS NOT NULL))",
            name="ck_invoice_extractions_terminal_shape",
        ),
        CheckConstraint(
            "record_origin <> 'LIVE_EXTRACTION' OR ("
            "(status = 'PROCESSING' "
            "AND input_integrity_status = 'NOT_RECORDED' "
            "AND validation_result_json IS NULL) OR "
            "(status = 'COMPLETED' "
            "AND input_integrity_status IN ('HASH_VERIFIED', "
            "'LEGACY_SIZE_VERIFIED') "
            "AND validation_result_json IS NOT NULL) OR "
            "(status = 'FAILED' "
            "AND input_integrity_status IN ('FAILED', 'HASH_VERIFIED', "
            "'LEGACY_SIZE_VERIFIED') "
            "AND failure_code IS NOT NULL AND failure_message IS NOT NULL))",
            name="ck_invoice_extractions_live_outcome",
        ),
        CheckConstraint(
            "started_at IS NULL OR completed_at IS NULL "
            "OR completed_at >= started_at",
            name="ck_invoice_extractions_timestamp_order",
        ),
        CheckConstraint(
            "failure_code IS NULL OR length(trim(failure_code)) > 0",
            name="ck_invoice_extractions_failure_code_nonempty",
        ),
        CheckConstraint(
            "failure_message IS NULL OR length(trim(failure_message)) > 0",
            name="ck_invoice_extractions_failure_message_nonempty",
        ),
        Index(
            "ix_invoice_extractions_org_invoice_latest",
            "organization_id",
            "invoice_id",
            desc("created_at"),
            desc("id"),
        ),
    )


class ExtractionField(Base):
    """Immutable normalized candidate observation from one extraction attempt."""

    __tablename__ = "extraction_fields"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    extraction_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    understanding_run_id: Mapped[UUID | None] = mapped_column(Uuid)
    line_position: Mapped[int | None] = mapped_column(Integer)
    candidate_status: Mapped[str | None] = mapped_column(String(24))
    field_name: Mapped[str] = mapped_column(String(128), nullable=False)
    value_state: Mapped[ExtractionFieldValueState] = mapped_column(
        Enum(
            ExtractionFieldValueState,
            name="extraction_field_value_state",
            native_enum=False,
            create_constraint=False,
            length=32,
        ),
        nullable=False,
    )
    raw_value_json: Mapped[object | None] = mapped_column(
        JSON(none_as_null=True).with_variant(
            JSONB(none_as_null=True), "postgresql"
        )
    )
    normalized_value_json: Mapped[object | None] = mapped_column(
        JSON(none_as_null=True).with_variant(
            JSONB(none_as_null=True), "postgresql"
        )
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    extraction: Mapped[InvoiceExtraction] = relationship(back_populates="fields")
    evidence_anchors: Mapped[list[EvidenceAnchor]] = relationship(
        back_populates="field",
        order_by="EvidenceAnchor.anchor_position",
    )

    __table_args__ = (
        UniqueConstraint(
            "id", "organization_id", name="uq_extraction_fields_id_organization"
        ),
        UniqueConstraint(
            "extraction_id",
            "field_name",
            "organization_id",
            name="uq_extraction_fields_attempt_name_organization",
        ),
        ForeignKeyConstraint(
            ["extraction_id", "organization_id"],
            ["invoice_extractions.id", "invoice_extractions.organization_id"],
            ondelete="RESTRICT",
            name="fk_extraction_fields_attempt_organization",
        ),
        ForeignKeyConstraint(["understanding_run_id","organization_id"],
            ["document_understanding_attempts.run_id","document_understanding_attempts.organization_id"],
            ondelete="RESTRICT",name="fk_field_understanding"),
        CheckConstraint("(extraction_id IS NOT NULL AND understanding_run_id IS NULL AND line_position IS NULL AND candidate_status IS NULL) OR (extraction_id IS NULL AND understanding_run_id IS NOT NULL AND candidate_status IS NOT NULL AND (line_position IS NULL OR line_position BETWEEN 1 AND 200))",name="ck_field_parent"),
        Index('uq_understanding_field','understanding_run_id',text('coalesce(line_position,0)'),
            'field_name','organization_id',unique=True,
            postgresql_where=text('understanding_run_id IS NOT NULL'),sqlite_where=text('understanding_run_id IS NOT NULL')),
        CheckConstraint(
            "(extraction_id IS NOT NULL AND field_name IN ('vendor_name','invoice_number','invoice_date','currency','subtotal','tax','total')) OR "
            "(understanding_run_id IS NOT NULL AND ((line_position IS NULL AND field_name IN ('invoice_number','invoice_date','vendor_name','supplier_gstin','buyer_name','buyer_gstin','document_type','po_reference','currency','subtotal','discount','freight','other_charges','taxable_value','cgst','sgst','igst','cess','rounding','tax','total','payment_terms','due_date','bank_details','hsn_sac','irn','place_of_supply')) OR (line_position IS NOT NULL AND field_name IN ('description','item_reference','hsn_sac','quantity','unit','unit_price','discount','taxable_value','tax_rate','tax','total','po_reference'))))",
            name="ck_extraction_fields_supported_name",
        ),
        CheckConstraint(
            "value_state IN ('PRESENT', 'NOT_OBSERVED', 'LEGACY_UNKNOWN')",
            name="ck_extraction_fields_value_state",
        ),
        CheckConstraint(
            "(value_state = 'PRESENT' AND normalized_value_json IS NOT NULL) "
            "OR (value_state IN ('NOT_OBSERVED', 'LEGACY_UNKNOWN') "
            "AND normalized_value_json IS NULL)",
            name="ck_extraction_fields_value_shape",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_extraction_fields_confidence",
        ),
    )


class EvidenceAnchor(Base):
    """Optional immutable provider-neutral evidence for one candidate field."""

    __tablename__ = "evidence_anchors"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    extraction_field_id: Mapped[UUID] = mapped_column(
        Uuid, nullable=False, index=True
    )
    anchor_position: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer)
    source_text: Mapped[str | None] = mapped_column(String(4000))
    location_schema: Mapped[str | None] = mapped_column(String(100))
    location_json: Mapped[dict[str, object] | None] = mapped_column(
        JSON(none_as_null=True).with_variant(
            JSONB(none_as_null=True), "postgresql"
        )
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    field: Mapped[ExtractionField] = relationship(back_populates="evidence_anchors")

    __table_args__ = (
        UniqueConstraint(
            "id", "organization_id", name="uq_evidence_anchors_id_organization"
        ),
        UniqueConstraint(
            "extraction_field_id",
            "anchor_position",
            "organization_id",
            name="uq_evidence_anchors_field_position_organization",
        ),
        ForeignKeyConstraint(
            ["extraction_field_id", "organization_id"],
            ["extraction_fields.id", "extraction_fields.organization_id"],
            ondelete="RESTRICT",
            name="fk_evidence_anchors_field_organization",
        ),
        CheckConstraint(
            "anchor_position > 0", name="ck_evidence_anchors_position_positive"
        ),
        CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_evidence_anchors_page_positive",
        ),
        CheckConstraint(
            "source_text IS NULL OR length(trim(source_text)) > 0",
            name="ck_evidence_anchors_source_text_nonempty",
        ),
        CheckConstraint(
            "(location_schema IS NULL AND location_json IS NULL) OR "
            "(location_schema IS NOT NULL AND length(trim(location_schema)) > 0 "
            "AND location_json IS NOT NULL)",
            name="ck_evidence_anchors_location_pair",
        ),
        CheckConstraint(
            "page_number IS NOT NULL OR source_text IS NOT NULL "
            "OR location_schema IS NOT NULL",
            name="ck_evidence_anchors_meaningful",
        ),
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
        nullable=False,
        index=True,
    )
    extraction_id: Mapped[UUID] = mapped_column(
        Uuid,
        nullable=False,
        index=True,
    )
    source_invoice_version_id: Mapped[UUID | None] = mapped_column(Uuid)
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
        back_populates="reconciliations",
        viewonly=True,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["invoice_id", "organization_id"],
            ["invoices.id", "invoices.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_reconciliations_invoice_organization",
        ),
        ForeignKeyConstraint(
            ["extraction_id", "invoice_id", "organization_id"],
            ["invoice_extractions.id", "invoice_extractions.invoice_id", "invoice_extractions.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_reconciliations_extraction_same_invoice",
        ),
        ForeignKeyConstraint(
            ["source_invoice_version_id", "invoice_id", "organization_id"],
            ["invoice_versions.id", "invoice_versions.invoice_id", "invoice_versions.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_reconciliations_source_version_same_invoice",
        ),
        Index(
            "ix_invoice_reconciliations_org_invoice",
            "organization_id",
            "invoice_id",
        ),
        Index(
            "ix_invoice_reconciliations_org_invoice_extraction_latest",
            "organization_id",
            "invoice_id",
            "extraction_id",
            desc("performed_at"),
            desc("id"),
        ),
    )


class Employee(TimestampMixin, Base):
    __tablename__ = "employees"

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
    employee_type: Mapped[EmployeeType] = mapped_column(
        Enum(
            EmployeeType,
            name="employee_type",
            native_enum=False,
            length=50,
            create_constraint=False,
        ),
        nullable=False,
    )
    status: Mapped[EmployeeStatus] = mapped_column(
        Enum(
            EmployeeStatus,
            name="employee_status",
            native_enum=False,
            length=50,
            create_constraint=False,
        ),
        nullable=False,
        default=EmployeeStatus.ACTIVE,
    )
    configuration: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )

    organization: Mapped[Organization] = relationship(
        back_populates="employees"
    )
    work_items: Mapped[list[APWorkItem]] = relationship(
        back_populates="employee",
        viewonly=True,
    )
    tasks: Mapped[list[APTask]] = relationship(
        back_populates="employee",
        viewonly=True,
    )
    actions: Mapped[list[EmployeeAction]] = relationship(
        back_populates="employee",
        viewonly=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_employees_id_organization",
        ),
        Index(
            "ix_employees_organization_type",
            "organization_id",
            "employee_type",
        ),
    )


class EmployeeCapabilityAssignment(Base):
    """An immutable assignment revision for the built-in AP checks profile."""

    __tablename__ = "employee_capability_assignments"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    employee_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    profile_key: Mapped[str] = mapped_column(String(100), nullable=False)
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    changed_by_membership_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["employee_id", "organization_id"],
            ["employees.id", "employees.organization_id"],
            ondelete="RESTRICT", name="fk_capability_assignments_employee_organization",
        ),
        ForeignKeyConstraint(
            ["changed_by_membership_id", "organization_id"],
            ["organization_memberships.id", "organization_memberships.organization_id"],
            ondelete="RESTRICT", name="fk_capability_assignments_membership_organization",
        ),
        UniqueConstraint("id", "organization_id", "employee_id",
                         name="uq_capability_assignments_id_organization_employee"),
        UniqueConstraint("employee_id", "revision_number",
                         name="uq_capability_assignments_employee_revision"),
        CheckConstraint("revision_number >= 1", name="ck_capability_assignments_revision"),
        CheckConstraint("profile_key = 'AP_DETERMINISTIC_CHECKS' AND profile_version = 1",
                        name="ck_capability_assignments_profile"),
        CheckConstraint("decision IN ('ASSIGNED', 'REVOKED')",
                        name="ck_capability_assignments_decision"),
        Index("ix_capability_assignments_current", "organization_id", "employee_id",
              desc("revision_number")),
    )


class APWorkItem(TimestampMixin, Base):
    __tablename__ = "ap_work_items"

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
    employee_id: Mapped[UUID] = mapped_column(
        Uuid,
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        nullable=True,
        index=True,
    )
    work_type: Mapped[WorkItemType] = mapped_column(
        Enum(
            WorkItemType,
            name="work_item_type",
            native_enum=False,
            length=50,
            create_constraint=False,
        ),
        nullable=False,
    )
    status: Mapped[WorkItemStatus] = mapped_column(
        Enum(
            WorkItemStatus,
            name="work_item_status",
            native_enum=False,
            length=100,
            create_constraint=False,
        ),
        nullable=False,
        default=WorkItemStatus.NEW,
    )
    priority: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=100,
    )
    source_type: Mapped[str | None] = mapped_column(
        String(100)
    )
    source_reference: Mapped[str | None] = mapped_column(
        String(512)
    )
    assigned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    waiting_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    next_action_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    organization: Mapped[Organization] = relationship(
        back_populates="work_items"
    )
    employee: Mapped[Employee] = relationship(
        back_populates="work_items",
        viewonly=True,
    )
    invoice: Mapped[Invoice | None] = relationship(
        back_populates="work_items",
        viewonly=True,
    )
    tasks: Mapped[list[APTask]] = relationship(
        back_populates="work_item",
        viewonly=True,
    )
    actions: Mapped[list[EmployeeAction]] = relationship(
        back_populates="work_item",
        viewonly=True,
    )
    exceptions: Mapped[list[APException]] = relationship(
        back_populates="work_item",
        viewonly=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_ap_work_items_id_organization",
        ),
        UniqueConstraint("id", "organization_id", "invoice_id",
                         name="uq_ap_work_items_id_organization_invoice"),
        ForeignKeyConstraint(
            ["employee_id", "organization_id"],
            ["employees.id", "employees.organization_id"],
            ondelete="RESTRICT",
            name="fk_ap_work_items_employee_organization",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "organization_id"],
            ["invoices.id", "invoices.organization_id"],
            ondelete="RESTRICT",
            name="fk_ap_work_items_invoice_organization",
        ),
        Index(
            "ix_ap_work_items_org_status_priority",
            "organization_id",
            "status",
            "priority",
        ),
        Index(
            "ix_ap_work_items_employee_status",
            "employee_id",
            "status",
        ),
    )


class WorkPlanRevision(Base):
    """Accepted bounded plan history; current means greatest revision number."""

    __tablename__ = "work_plan_revisions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    work_item_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    invoice_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_invoice_version_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    planner_key: Mapped[str] = mapped_column(String(100), nullable=False)
    planner_version: Mapped[int] = mapped_column(Integer, nullable=False)
    intended_action_type: Mapped[str] = mapped_column(String(100), nullable=False)
    intended_action_version: Mapped[int] = mapped_column(Integer, nullable=False)
    initiating_membership_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    authorization_audit_event_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    correlation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    prerequisite_execution_run_id: Mapped[UUID | None] = mapped_column(Uuid, deferred=True, server_default=FetchedValue())
    __mapper_args__ = {"eager_defaults": False}
    accepted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["prerequisite_execution_run_id", "organization_id", "work_item_id", "invoice_id"],
            ["controlled_step_executions.run_id", "controlled_step_executions.organization_id",
             "controlled_step_executions.work_item_id", "controlled_step_executions.invoice_id"],
            ondelete="RESTRICT", name="fk_plan_trusted_prerequisite", use_alter=True,
        ),
        ForeignKeyConstraint(
            ["work_item_id", "organization_id", "invoice_id"],
            ["ap_work_items.id", "ap_work_items.organization_id", "ap_work_items.invoice_id"],
            ondelete="RESTRICT", name="fk_work_plan_revisions_work_item_invoice",
        ),
        ForeignKeyConstraint(
            ["source_invoice_version_id", "invoice_id", "organization_id"],
            ["invoice_versions.id", "invoice_versions.invoice_id", "invoice_versions.organization_id"],
            ondelete="RESTRICT", name="fk_work_plan_revisions_invoice_version",
        ),
        ForeignKeyConstraint(
            ["initiating_membership_id", "organization_id"],
            ["organization_memberships.id", "organization_memberships.organization_id"],
            ondelete="RESTRICT", name="fk_work_plan_revisions_initiating_membership",
        ),
        ForeignKeyConstraint(
            ["authorization_audit_event_id", "organization_id"],
            ["audit_events.id", "audit_events.organization_id"],
            ondelete="RESTRICT", name="fk_work_plan_revisions_authorization_audit",
        ),
        UniqueConstraint("id", "organization_id", "work_item_id",
                         name="uq_work_plan_revisions_id_organization_work_item"),
        UniqueConstraint("work_item_id", "revision_number",
                         name="uq_work_plan_revisions_work_item_revision"),
        CheckConstraint("revision_number >= 1", name="ck_work_plan_revisions_revision"),
        CheckConstraint("planner_key = 'DETERMINISTIC_AP_STEP' AND planner_version = 1",
                        name="ck_work_plan_revisions_planner"),
        CheckConstraint(
            "intended_action_type IN ('CHECK_DUPLICATE', 'VALIDATE_INVOICE') "
            "AND intended_action_version = 1",
            name="ck_work_plan_revisions_action",
        ),
        Index("ix_work_plan_revisions_latest", "organization_id", "work_item_id",
              desc("revision_number")),
    )


class APTask(TimestampMixin, Base):
    __tablename__ = "ap_tasks"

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
    work_item_id: Mapped[UUID] = mapped_column(
        Uuid,
        nullable=False,
        index=True,
    )
    plan_revision_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    employee_id: Mapped[UUID] = mapped_column(
        Uuid,
        nullable=False,
        index=True,
    )
    task_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    status: Mapped[TaskStatus] = mapped_column(
        Enum(
            TaskStatus,
            name="task_status",
            native_enum=False,
            length=50,
            create_constraint=False,
        ),
        nullable=False,
        default=TaskStatus.PENDING,
    )
    priority: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=100,
    )
    description: Mapped[str | None] = mapped_column(
        String(2000)
    )
    input_data: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    result_data: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    assigned_to_user_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    organization: Mapped[Organization] = relationship(
        back_populates="tasks"
    )
    work_item: Mapped[APWorkItem] = relationship(
        back_populates="tasks",
        viewonly=True,
    )
    employee: Mapped[Employee] = relationship(
        back_populates="tasks",
        viewonly=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_ap_tasks_id_organization",
        ),
        ForeignKeyConstraint(
            ["work_item_id", "organization_id"],
            ["ap_work_items.id", "ap_work_items.organization_id"],
            ondelete="RESTRICT",
            name="fk_ap_tasks_work_item_organization",
        ),
        ForeignKeyConstraint(
            ["plan_revision_id", "organization_id", "work_item_id"],
            ["work_plan_revisions.id", "work_plan_revisions.organization_id",
             "work_plan_revisions.work_item_id"],
            ondelete="RESTRICT", name="fk_ap_tasks_plan_revision_work_item",
        ),
        ForeignKeyConstraint(
            ["employee_id", "organization_id"],
            ["employees.id", "employees.organization_id"],
            ondelete="RESTRICT",
            name="fk_ap_tasks_employee_organization",
        ),
    )


class EmployeeAction(TimestampMixin, Base):
    __tablename__ = "employee_actions"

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
    employee_id: Mapped[UUID] = mapped_column(
        Uuid,
        nullable=False,
        index=True,
    )
    work_item_id: Mapped[UUID] = mapped_column(
        Uuid,
        nullable=False,
        index=True,
    )
    task_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        nullable=True,
        index=True,
    )
    plan_revision_id: Mapped[UUID | None] = mapped_column(Uuid)
    action_version: Mapped[int | None] = mapped_column(Integer)
    capability_assignment_id: Mapped[UUID | None] = mapped_column(Uuid)
    background_job_id: Mapped[UUID | None] = mapped_column(Uuid)
    gate_decision: Mapped[str | None] = mapped_column(String(20))
    gate_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    gate_service_identity_id: Mapped[UUID | None] = mapped_column(Uuid)
    action_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    status: Mapped[ActionStatus] = mapped_column(
        Enum(
            ActionStatus,
            name="action_status",
            native_enum=False,
            length=50,
            create_constraint=False,
        ),
        nullable=False,
        default=ActionStatus.PENDING,
    )
    input_data: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    output_data: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    policy_evaluation: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    permission_evaluation: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    error_message: Mapped[str | None] = mapped_column(
        String(2000)
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    organization: Mapped[Organization] = relationship(
        back_populates="employee_actions"
    )
    employee: Mapped[Employee] = relationship(
        back_populates="actions",
        viewonly=True,
    )
    work_item: Mapped[APWorkItem] = relationship(
        back_populates="actions",
        viewonly=True,
    )

    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_employee_action_id_organization"),
        CheckConstraint("action_version IS NULL OR action_version >= 1",
                        name="ck_employee_actions_action_version"),
        CheckConstraint("(plan_revision_id IS NULL AND action_version IS NULL) OR "
                        "(plan_revision_id IS NOT NULL AND action_version IS NOT NULL)",
                        name="ck_employee_actions_plan_version_pair"),
        CheckConstraint("gate_decision IS NULL OR gate_decision IN ('ALLOWED', 'DENIED', 'STALE')",
                        name="ck_employee_actions_gate_decision"),
        CheckConstraint("(gate_decision IS NULL AND gate_checked_at IS NULL) OR "
                        "(gate_decision IS NOT NULL AND gate_checked_at IS NOT NULL)",
                        name="ck_employee_actions_gate_time"),
        ForeignKeyConstraint(
            ["employee_id", "organization_id"],
            ["employees.id", "employees.organization_id"],
            ondelete="RESTRICT",
            name="fk_employee_actions_employee_organization",
        ),
        ForeignKeyConstraint(
            ["work_item_id", "organization_id"],
            ["ap_work_items.id", "ap_work_items.organization_id"],
            ondelete="RESTRICT",
            name="fk_employee_actions_work_item_organization",
        ),
        ForeignKeyConstraint(
            ["task_id", "organization_id"],
            ["ap_tasks.id", "ap_tasks.organization_id"],
            ondelete="RESTRICT",
            name="fk_employee_actions_task_organization",
        ),
        ForeignKeyConstraint(
            ["plan_revision_id", "organization_id", "work_item_id"],
            ["work_plan_revisions.id", "work_plan_revisions.organization_id",
             "work_plan_revisions.work_item_id"],
            ondelete="RESTRICT", name="fk_employee_actions_plan_revision_work_item",
        ),
        ForeignKeyConstraint(
            ["capability_assignment_id", "organization_id", "employee_id"],
            ["employee_capability_assignments.id",
             "employee_capability_assignments.organization_id",
             "employee_capability_assignments.employee_id"],
            ondelete="RESTRICT", name="fk_employee_actions_capability_assignment_employee",
        ),
        ForeignKeyConstraint(
            ["background_job_id", "organization_id"],
            ["background_jobs.id", "background_jobs.organization_id"],
            ondelete="RESTRICT", name="fk_employee_actions_background_job_organization",
        ),
        ForeignKeyConstraint(
            ["gate_service_identity_id", "organization_id"],
            ["service_identities.id", "service_identities.organization_id"],
            ondelete="RESTRICT", name="fk_employee_actions_gate_service_organization",
        ),
    )


class APException(TimestampMixin, Base):
    __tablename__ = "ap_exceptions"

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
    work_item_id: Mapped[UUID] = mapped_column(
        Uuid,
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        nullable=True,
        index=True,
    )
    exception_type: Mapped[ExceptionType] = mapped_column(
        Enum(
            ExceptionType,
            name="exception_type",
            native_enum=False,
            length=50,
            create_constraint=False,
        ),
        nullable=False,
    )
    severity: Mapped[ExceptionSeverity] = mapped_column(
        Enum(
            ExceptionSeverity,
            name="exception_severity",
            native_enum=False,
            length=50,
            create_constraint=False,
        ),
        nullable=False,
        default=ExceptionSeverity.MEDIUM,
    )
    status: Mapped[ExceptionStatus] = mapped_column(
        Enum(
            ExceptionStatus,
            name="exception_status",
            native_enum=False,
            length=50,
            create_constraint=False,
        ),
        nullable=False,
        default=ExceptionStatus.OPEN,
    )
    detected_by: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    description: Mapped[str] = mapped_column(
        String(4000),
        nullable=False,
    )
    evidence: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    recommended_action: Mapped[str | None] = mapped_column(
        String(4000)
    )
    assigned_to_user_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    resolution: Mapped[str | None] = mapped_column(
        String(4000)
    )

    organization: Mapped[Organization] = relationship(
        back_populates="exceptions"
    )
    work_item: Mapped[APWorkItem] = relationship(
        back_populates="exceptions",
        viewonly=True,
    )
    invoice: Mapped[Invoice | None] = relationship(
        back_populates="exceptions",
        viewonly=True,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["work_item_id", "organization_id"],
            ["ap_work_items.id", "ap_work_items.organization_id"],
            ondelete="RESTRICT",
            name="fk_ap_exceptions_work_item_organization",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "organization_id"],
            ["invoices.id", "invoices.organization_id"],
            ondelete="RESTRICT",
            name="fk_ap_exceptions_invoice_organization",
        ),
    )


class Policy(TimestampMixin, Base):
    __tablename__ = "policies"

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
    policy_type: Mapped[PolicyType] = mapped_column(
        Enum(
            PolicyType,
            name="policy_type",
            native_enum=False,
            length=50,
            create_constraint=False,
        ),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
    )
    status: Mapped[PolicyStatus] = mapped_column(
        Enum(
            PolicyStatus,
            name="policy_status",
            native_enum=False,
            length=50,
            create_constraint=False,
        ),
        nullable=False,
        default=PolicyStatus.DRAFT,
    )
    rules: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )

    organization: Mapped[Organization] = relationship(
        back_populates="policies"
    )

    __table_args__ = (
        Index(
            "ix_policies_organization_type_status",
            "organization_id",
            "policy_type",
            "status",
        ),
    )


class BackgroundJob(TimestampMixin, Base):
    """Tenant-owned durable work; execution is introduced in a later slice."""

    __tablename__ = "background_jobs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    job_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload_version: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    correlation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[BackgroundJobStatus] = mapped_column(
        Enum(BackgroundJobStatus, name="background_job_status", native_enum=False,
             length=30, create_constraint=False),
        nullable=False, default=BackgroundJobStatus.PENDING,
        server_default=text("'PENDING'"),
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure: Mapped[dict[str, object] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )

    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_background_jobs_id_organization"),
        UniqueConstraint("organization_id", "job_type", "idempotency_key",
                         name="uq_background_jobs_org_type_idempotency"),
        CheckConstraint("payload_version >= 1", name="ck_background_jobs_payload_version"),
        CheckConstraint("length(trim(idempotency_key)) > 0",
                        name="ck_background_jobs_idempotency_key"),
        CheckConstraint("attempt_count >= 0 AND max_attempts >= 1 "
                        "AND attempt_count <= max_attempts",
                        name="ck_background_jobs_attempts"),
        CheckConstraint("timeout_seconds > 0", name="ck_background_jobs_timeout"),
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'RETRY', 'COMPLETED', "
            "'DEAD_LETTER', 'CANCELLED', 'FAILED_TECHNICAL')", name="ck_background_jobs_status"
        ),
        CheckConstraint(
            "(status = 'RUNNING' AND lease_owner IS NOT NULL "
            "AND lease_expires_at IS NOT NULL AND attempt_count >= 1) "
            "OR (status <> 'RUNNING' AND lease_owner IS NULL "
            "AND lease_expires_at IS NULL)", name="ck_background_jobs_lease_state"
        ),
        CheckConstraint("status <> 'PENDING' OR attempt_count = 0",
                        name="ck_background_jobs_pending_attempts"),
        CheckConstraint(
            "status NOT IN ('RETRY', 'COMPLETED', 'DEAD_LETTER', 'FAILED_TECHNICAL') "
            "OR attempt_count >= 1", name="ck_background_jobs_terminal_attempts"
        ),
        CheckConstraint(
            "status <> 'FAILED_TECHNICAL' OR COALESCE((last_failure IN ("
            "'{\"kind\":\"TECHNICAL\",\"code\":\"EXECUTION_ERROR\"}'::jsonb, "
            "'{\"kind\":\"TECHNICAL\",\"code\":\"TIMEOUT\"}'::jsonb, "
            "'{\"kind\":\"TECHNICAL\",\"code\":\"TRANSIENT_PRE_EXECUTION_FAILURE\"}'::jsonb)), false)",
            name="ck_background_jobs_technical_failure",
        ).ddl_if(dialect="postgresql"),
        Index("ix_background_jobs_due", "organization_id", "status", "run_after", "id"),
        Index("ix_background_jobs_expired_lease", "organization_id", "lease_expires_at", "id",
              postgresql_where=text("status = 'RUNNING'")),
    )


class BackgroundJobRun(Base):
    """Append-oriented attempt history, opened atomically with a job claim."""

    __tablename__ = "background_job_runs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    job_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_owner: Mapped[str] = mapped_column(String(128), nullable=False)
    claim_service_identity_id: Mapped[UUID | None] = mapped_column(Uuid, deferred=True, server_default=FetchedValue())
    claim_transaction_id: Mapped[str | None] = mapped_column(FullTransactionId(), deferred=True, server_default=FetchedValue())
    __mapper_args__ = {"eager_defaults": False}
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[BackgroundJobRunOutcome | None] = mapped_column(
        Enum(BackgroundJobRunOutcome, name="background_job_run_outcome",
             native_enum=False, length=30, create_constraint=False)
    )
    failure: Mapped[dict[str, object] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_job_run_id_organization"),
        ForeignKeyConstraint(["claim_service_identity_id", "organization_id"],
                             ["service_identities.id", "service_identities.organization_id"],
                             ondelete="RESTRICT", name="fk_job_run_claim_identity"),
        CheckConstraint("(claim_service_identity_id IS NULL) = (claim_transaction_id IS NULL)",
                        name="ck_job_run_claim_pair"),
        ForeignKeyConstraint(
            ["job_id", "organization_id"],
            ["background_jobs.id", "background_jobs.organization_id"],
            ondelete="RESTRICT", name="fk_background_job_runs_job_organization",
        ),
        UniqueConstraint("job_id", "attempt_number",
                         name="uq_background_job_runs_job_attempt"),
        CheckConstraint("attempt_number >= 1", name="ck_background_job_runs_attempt"),
        CheckConstraint("finished_at >= started_at", name="ck_background_job_runs_time"),
        CheckConstraint(
            "(finished_at IS NULL AND outcome IS NULL AND failure IS NULL) "
            "OR (finished_at IS NOT NULL AND outcome IS NOT NULL)",
            name="ck_background_job_runs_open_or_closed",
        ),
        CheckConstraint(
            "outcome <> 'COMPLETED' OR failure IS NULL",
            name="ck_background_job_runs_completed_no_failure",
        ),
        CheckConstraint(
            "outcome <> 'FAILED_TECHNICAL' OR COALESCE((failure IN ("
            "'{\"kind\":\"TECHNICAL\",\"code\":\"EXECUTION_ERROR\"}'::jsonb, "
            "'{\"kind\":\"TECHNICAL\",\"code\":\"TIMEOUT\"}'::jsonb, "
            "'{\"kind\":\"TECHNICAL\",\"code\":\"TRANSIENT_PRE_EXECUTION_FAILURE\"}'::jsonb)), false)",
            name="ck_background_job_runs_technical_failure",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "outcome <> 'LEASE_EXPIRED' OR COALESCE((failure = "
            "'{\"kind\":\"TECHNICAL\",\"code\":\"TIMEOUT\"}'::jsonb), false)",
            name="ck_background_job_runs_lease_expired_failure",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint("length(trim(lease_owner)) > 0", name="ck_background_job_runs_owner"),
        CheckConstraint(
            "outcome IN ('COMPLETED', 'RETRY', 'DEAD_LETTER', "
            "'LEASE_EXPIRED', 'CANCELLED', 'FAILED_TECHNICAL')", name="ck_background_job_runs_outcome"
        ),
        Index("ix_background_job_runs_history", "organization_id", "job_id",
              desc("attempt_number")),
    )


# Register the protected table with the same metadata used by migrations/tests.
from app.domain.controlled_execution import ControlledStepExecution  # noqa: E402,F401
from app.domain import controlled_failure  # noqa: E402,F401
from app.domain import controlled_outbox  # noqa: E402,F401
from app.domain import intake  # noqa: E402,F401
from app.domain import document_security  # noqa: E402,F401
from app.domain import document_understanding  # noqa: E402,F401
from app.domain import document_review  # noqa: E402,F401
from app.domain import email_intake  # noqa: E402,F401
