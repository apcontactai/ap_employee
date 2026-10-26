"""Human review history; none of these objects is an Invoice draft."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, FetchedValue, ForeignKeyConstraint, Index, Integer, JSON, String, UniqueConstraint, Uuid, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.transaction_id import FullTransactionId


class DocumentReview(Base):
    __tablename__ = "document_reviews"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(Uuid)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    current_revision_id: Mapped[UUID] = mapped_column(Uuid)
    row_version: Mapped[int] = mapped_column(BigInteger, default=1)
    invoice_id: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        CheckConstraint("row_version>=1"),
        Index("ix_document_reviews_queue", "organization_id", "updated_at", "id"),
        UniqueConstraint("organization_id", "document_id", name="uq_document_review_document"),
        UniqueConstraint("id", "organization_id", "document_id", name="uq_document_review_scope"),
        ForeignKeyConstraint(["document_id", "organization_id"], ["documents.id", "documents.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["invoice_id", "organization_id"], ["invoices.id", "invoices.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["current_revision_id", "id", "organization_id", "document_id"],
            ["document_review_revisions.id", "document_review_revisions.review_id", "document_review_revisions.organization_id", "document_review_revisions.document_id"],
            deferrable=True, initially="DEFERRED", use_alter=True, name="fk_review_current_revision"),
    )


class DocumentReviewRevision(Base):
    __tablename__ = "document_review_revisions"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(Uuid)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    review_id: Mapped[UUID] = mapped_column(Uuid)
    revision_number: Mapped[int] = mapped_column(Integer)
    predecessor_id: Mapped[UUID | None] = mapped_column(Uuid)
    source_attempt_id: Mapped[UUID] = mapped_column(Uuid)
    baseline_version_id: Mapped[UUID | None] = mapped_column(Uuid)
    actor_user_id: Mapped[UUID] = mapped_column(Uuid)
    membership_id: Mapped[UUID] = mapped_column(Uuid)
    operation: Mapped[str] = mapped_column(String(16))
    expected_row_version: Mapped[int | None] = mapped_column(BigInteger)
    expected_invoice_row_version: Mapped[int | None] = mapped_column(BigInteger)
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_sha256: Mapped[str] = mapped_column(String(64), server_default=FetchedValue())
    snapshot_sha256: Mapped[str] = mapped_column(String(64), server_default=FetchedValue())
    snapshot: Mapped[dict] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    creation_transaction_id: Mapped[str | None] = mapped_column(FullTransactionId(), server_default=FetchedValue())
    audit_event_id: Mapped[UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        CheckConstraint("revision_number>=1"),
        CheckConstraint("operation IN ('INITIALIZE','SAVE','REOPEN')"),
        CheckConstraint("length(trim(idempotency_key)) BETWEEN 1 AND 128"),
        UniqueConstraint("id", "organization_id", name="uq_review_revision_organization"),
        UniqueConstraint("id", "review_id", "organization_id", "document_id", name="uq_review_revision_scope"),
        UniqueConstraint("review_id", "revision_number", name="uq_review_revision_number"),
        UniqueConstraint("organization_id", "actor_user_id", "operation", "idempotency_key", name="uq_review_command"),
        ForeignKeyConstraint(["review_id", "organization_id", "document_id"], ["document_reviews.id", "document_reviews.organization_id", "document_reviews.document_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["predecessor_id", "review_id", "organization_id", "document_id"], ["document_review_revisions.id", "document_review_revisions.review_id", "document_review_revisions.organization_id", "document_review_revisions.document_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["source_attempt_id", "organization_id"], ["document_understanding_attempts.run_id", "document_understanding_attempts.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["baseline_version_id", "organization_id"], ["invoice_versions.id", "invoice_versions.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["membership_id", "organization_id"], ["organization_memberships.id", "organization_memberships.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["audit_event_id", "organization_id"], ["audit_events.id", "audit_events.organization_id"], ondelete="RESTRICT"),
    )


class DocumentPromotion(Base):
    __tablename__ = "document_promotions"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(Uuid)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    review_id: Mapped[UUID] = mapped_column(Uuid)
    review_revision_id: Mapped[UUID] = mapped_column(Uuid, unique=True)
    actor_user_id: Mapped[UUID] = mapped_column(Uuid)
    membership_id: Mapped[UUID] = mapped_column(Uuid)
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_sha256: Mapped[str] = mapped_column(String(64), server_default=FetchedValue())
    expected_row_version: Mapped[int] = mapped_column(BigInteger)
    expected_invoice_row_version: Mapped[int | None] = mapped_column(BigInteger)
    invoice_id: Mapped[UUID] = mapped_column(Uuid)
    invoice_version_id: Mapped[UUID] = mapped_column(Uuid, unique=True)
    predecessor_version_id: Mapped[UUID | None] = mapped_column(Uuid)
    reason: Mapped[str] = mapped_column(String(2000))
    line_mapping: Mapped[list] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    initial_association: Mapped[bool] = mapped_column(Boolean, server_default=FetchedValue())
    creation_transaction_id: Mapped[str | None] = mapped_column(FullTransactionId(), server_default=FetchedValue())
    audit_event_id: Mapped[UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        CheckConstraint("expected_row_version>=1"),
        CheckConstraint("length(trim(reason))>0"),
        CheckConstraint("length(trim(idempotency_key)) BETWEEN 1 AND 128"),
        Index("uq_document_initial_promotion", "organization_id", "document_id", unique=True,
              postgresql_where=text("initial_association"), sqlite_where=text("initial_association")),
        Index("ix_document_promotions_invoice", "organization_id", "invoice_id", "created_at"),
        UniqueConstraint("organization_id", "actor_user_id", "idempotency_key", name="uq_document_promotion_command"),
        ForeignKeyConstraint(["review_revision_id", "review_id", "organization_id", "document_id"], ["document_review_revisions.id", "document_review_revisions.review_id", "document_review_revisions.organization_id", "document_review_revisions.document_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["invoice_version_id", "invoice_id", "organization_id"], ["invoice_versions.id", "invoice_versions.invoice_id", "invoice_versions.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["predecessor_version_id", "invoice_id", "organization_id"], ["invoice_versions.id", "invoice_versions.invoice_id", "invoice_versions.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["document_id", "invoice_id", "organization_id"], ["document_links.document_id", "document_links.invoice_id", "document_links.organization_id"], deferrable=True, initially="DEFERRED", name="fk_promotion_source_link"),
        ForeignKeyConstraint(["membership_id", "organization_id"], ["organization_memberships.id", "organization_memberships.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["audit_event_id", "organization_id"], ["audit_events.id", "audit_events.organization_id"], ondelete="RESTRICT"),
    )
