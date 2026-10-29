"""Private channel provenance; attachment evidence remains canonical intake."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class EmailIntakeRoute(Base):
    __tablename__ = "email_intake_routes"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    processor_service_identity_id: Mapped[UUID] = mapped_column(Uuid)
    provider: Mapped[str] = mapped_column(String(80))
    adapter: Mapped[str] = mapped_column(String(20), default="IMAP")
    mailbox_identity: Mapped[str] = mapped_column(String(255), unique=True)
    inbound_address: Mapped[str] = mapped_column(String(320), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE")
    discovery_epoch: Mapped[str | None] = mapped_column(String(64))
    discovery_cursor: Mapped[int] = mapped_column(BigInteger, default=0)
    reconciliation_required: Mapped[bool] = mapped_column(Boolean, default=False)
    source_retention_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_email_route_tenant"),
        ForeignKeyConstraint(
            ["processor_service_identity_id", "organization_id"],
            ["service_identities.id", "service_identities.organization_id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('ACTIVE','DRAINING','INACTIVE')", name="ck_email_route_status"
        ),
        CheckConstraint(
            "adapter='IMAP' AND length(trim(provider))>0 AND length(trim(mailbox_identity))>0 AND length(trim(inbound_address))>0 AND discovery_cursor BETWEEN 0 AND 4294967295",
            name="ck_email_route_identity",
        ),
    )


class InboundMessage(Base):
    __tablename__ = "inbound_messages"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    route_id: Mapped[UUID] = mapped_column(Uuid)
    transport_epoch: Mapped[str] = mapped_column(String(64))
    provider_message_id: Mapped[str] = mapped_column(String(64))
    correlation_id: Mapped[UUID] = mapped_column(Uuid, default=uuid4)
    received_service_identity_id: Mapped[UUID] = mapped_column(Uuid)
    provider_received_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    source_reference: Mapped[str] = mapped_column(String(255))
    context: Mapped[dict | None] = mapped_column(JSON)
    plan_sha256: Mapped[str | None] = mapped_column(String(64))
    parsed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    initial_job_id: Mapped[UUID] = mapped_column(Uuid)
    current_job_id: Mapped[UUID] = mapped_column(Uuid)
    recovery_generation: Mapped[int] = mapped_column(Integer, default=0)
    outcome_code: Mapped[str | None] = mapped_column(String(48))
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_inbound_message_tenant"),
        UniqueConstraint(
            "route_id",
            "transport_epoch",
            "provider_message_id",
            name="uq_email_transport",
        ),
        ForeignKeyConstraint(
            ["route_id", "organization_id"],
            ["email_intake_routes.id", "email_intake_routes.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["received_service_identity_id", "organization_id"],
            ["service_identities.id", "service_identities.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["initial_job_id", "organization_id"],
            ["background_jobs.id", "background_jobs.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["current_job_id", "organization_id"],
            ["background_jobs.id", "background_jobs.organization_id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "recovery_generation BETWEEN 0 AND 100 AND length(transport_epoch) BETWEEN 1 AND 64 AND length(provider_message_id) BETWEEN 1 AND 64",
            name="ck_inbound_identity",
        ),
        CheckConstraint(
            "(parsed_at IS NULL AND plan_sha256 IS NULL AND context IS NULL) OR (parsed_at IS NOT NULL AND length(plan_sha256)=64 AND context IS NOT NULL)",
            name="ck_inbound_plan",
        ),
        Index("ix_inbound_recent", "organization_id", "received_at", "id"),
    )


class InboundMessagePart(Base):
    __tablename__ = "inbound_message_parts"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    inbound_message_id: Mapped[UUID] = mapped_column(Uuid)
    part_path: Mapped[str] = mapped_column(String(128))
    part_order: Mapped[int] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(String(255))
    claimed_content_type: Mapped[str] = mapped_column(String(100))
    content_disposition: Mapped[str | None] = mapped_column(String(40))
    content_id: Mapped[str | None] = mapped_column(String(255))
    provider_part_id: Mapped[str | None] = mapped_column(String(128))
    size_bytes: Mapped[int] = mapped_column(Integer)
    disposition: Mapped[str] = mapped_column(String(48))
    candidate_ordinal: Mapped[int | None] = mapped_column(Integer)
    intake_attachment_id: Mapped[UUID | None] = mapped_column(Uuid, unique=True)
    __table_args__ = (
        UniqueConstraint(
            "inbound_message_id", "part_path", name="uq_inbound_part_path"
        ),
        UniqueConstraint(
            "inbound_message_id", "part_order", name="uq_inbound_part_order"
        ),
        ForeignKeyConstraint(
            ["inbound_message_id", "organization_id"],
            ["inbound_messages.id", "inbound_messages.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["intake_attachment_id", "organization_id"],
            ["intake_attachments.id", "intake_attachments.organization_id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "part_order BETWEEN 1 AND 100 AND size_bytes BETWEEN 0 AND 75497472 AND length(part_path) BETWEEN 1 AND 128",
            name="ck_inbound_part_bounds",
        ),
        CheckConstraint(
            "candidate_ordinal IS NULL OR candidate_ordinal BETWEEN 1 AND 10",
            name="ck_inbound_candidate",
        ),
    )
