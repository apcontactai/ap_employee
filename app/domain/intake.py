"""M4 receipt/lifecycle records; Document remains the canonical evidence model."""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, FetchedValue, ForeignKey, ForeignKeyConstraint, Index, Integer, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class IntakeSubmission(Base):
    __tablename__ = "intake_submissions"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"))
    user_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"))
    service_identity_id: Mapped[UUID | None] = mapped_column(Uuid, deferred=True, server_default=FetchedValue())
    inbound_message_id: Mapped[UUID | None] = mapped_column(Uuid, deferred=True, server_default=FetchedValue())
    source_system: Mapped[str | None] = mapped_column(String(80), deferred=True, server_default=FetchedValue())
    external_reference: Mapped[str | None] = mapped_column(String(128), deferred=True, server_default=FetchedValue())
    __mapper_args__ = {"eager_defaults": False}
    channel: Mapped[str] = mapped_column(String(16))
    origin: Mapped[str] = mapped_column(String(16), default="HUMAN")
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_sha256: Mapped[str] = mapped_column(String(64))
    correlation_id: Mapped[UUID] = mapped_column(Uuid, default=uuid4)
    attachment_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_intake_submission_tenant"),
        UniqueConstraint("organization_id", "user_id", "channel", "idempotency_key", name="uq_intake_transport"),
        ForeignKeyConstraint(["service_identity_id", "organization_id"], ["service_identities.id", "service_identities.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["inbound_message_id", "organization_id"], ["inbound_messages.id", "inbound_messages.organization_id"], ondelete="RESTRICT"),
        UniqueConstraint("inbound_message_id", "organization_id", name="uq_intake_email_message"),
        UniqueConstraint("organization_id", "service_identity_id", "channel", "idempotency_key", name="uq_intake_machine_transport"),
        CheckConstraint("(origin='HUMAN' AND channel IN ('WEB','API') AND user_id IS NOT NULL AND service_identity_id IS NULL AND inbound_message_id IS NULL AND source_system IS NULL AND external_reference IS NULL) OR (origin='INTEGRATION' AND user_id IS NULL AND service_identity_id IS NOT NULL AND ((channel='EMAIL' AND inbound_message_id IS NOT NULL AND source_system IS NULL AND external_reference IS NULL) OR (channel='API' AND inbound_message_id IS NULL)))", name="ck_intake_origin"),
        CheckConstraint("length(trim(idempotency_key)) BETWEEN 1 AND 128 AND length(request_sha256)=64", name="ck_intake_request"),
        CheckConstraint("attachment_count BETWEEN 1 AND 10", name="ck_intake_count"),
    )


class IntakeAttachment(Base):
    __tablename__ = "intake_attachments"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"))
    submission_id: Mapped[UUID] = mapped_column(Uuid)
    ordinal: Mapped[int] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(String(255))
    claimed_content_type: Mapped[str | None] = mapped_column(String(100))
    detected_content_type: Mapped[str] = mapped_column(String(100))
    content_sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    document_id: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_intake_attachment_tenant"),
        UniqueConstraint("submission_id", "ordinal", name="uq_intake_attachment_order"),
        ForeignKeyConstraint(["submission_id", "organization_id"], ["intake_submissions.id", "intake_submissions.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["document_id", "organization_id"], ["documents.id", "documents.organization_id"], ondelete="RESTRICT"),
        CheckConstraint("ordinal BETWEEN 1 AND 10 AND size_bytes BETWEEN 1 AND 20971520", name="ck_intake_attachment_bounds"),
        CheckConstraint("length(filename) BETWEEN 1 AND 255 AND length(content_sha256)=64", name="ck_intake_attachment_identity"),
        CheckConstraint("detected_content_type IN ('application/pdf','image/png','image/jpeg')", name="ck_intake_content_type"),
    )


class IntakeStoredObject(Base):
    """One exclusive staging write. Its UUID is also its opaque storage key."""
    __tablename__ = "intake_stored_objects"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"))
    attachment_id: Mapped[UUID] = mapped_column(Uuid)
    state: Mapped[str] = mapped_column(String(16), default="UPLOADING")
    lease_token: Mapped[UUID | None] = mapped_column(Uuid)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_code: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cleanup_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        ForeignKeyConstraint(["attachment_id", "organization_id"], ["intake_attachments.id", "intake_attachments.organization_id"], ondelete="RESTRICT"),
        CheckConstraint("state IN ('UPLOADING','REFERENCED','ORPHAN','CLEANED')", name="ck_intake_object_state"),
        CheckConstraint("(state='UPLOADING' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL AND finished_at IS NULL) OR (state<>'UPLOADING' AND lease_token IS NULL AND lease_expires_at IS NULL AND finished_at IS NOT NULL)", name="ck_intake_object_lease"),
        CheckConstraint("failure_code IS NULL OR failure_code IN ('STORAGE_FAILED','FINALIZATION_FAILED','LEASE_EXPIRED','DUPLICATE_OBJECT','HISTORICAL_REVIEW','STORAGE_INTEGRITY','LATE_WRITE')", name="ck_intake_object_failure"),
        CheckConstraint("state<>'CLEANED' OR cleanup_checked_at IS NOT NULL", name="ck_intake_cleanup_observation"),
        CheckConstraint("state NOT IN ('UPLOADING','REFERENCED') OR cleanup_checked_at IS NULL", name="ck_intake_cleanup_not_active"),
        Index("uq_intake_active_upload", "attachment_id", unique=True, postgresql_where=state == "UPLOADING", sqlite_where=state == "UPLOADING"),
        Index("ix_intake_object_recovery", "organization_id", "state", "lease_expires_at"),
        Index("ix_intake_object_history", "attachment_id", "created_at", "id"),
        Index("ix_intake_cleanup_watch", "attachment_id", func.coalesce(cleanup_checked_at, created_at), "id"),
    )


class DocumentContentIdentity(Base):
    """Tenant-local arbitration only; never a second Document or scan certificate."""
    __tablename__ = "document_content_identities"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"))
    content_sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        UniqueConstraint("organization_id", "content_sha256", "size_bytes", name="uq_document_exact_content"),
        UniqueConstraint("document_id", "organization_id", name="uq_content_document"),
        UniqueConstraint("document_id", "organization_id", "content_sha256", "size_bytes", name="uq_content_scan_source"),
        ForeignKeyConstraint(["document_id", "organization_id"], ["documents.id", "documents.organization_id"], ondelete="RESTRICT"),
        CheckConstraint("size_bytes BETWEEN 1 AND 20971520 AND length(content_sha256)=64", name="ck_content_identity"),
    )
