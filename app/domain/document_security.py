"""Security evidence/projection; Document identity and financial facts stay immutable."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DocumentScanRequest(Base):
    __tablename__ = "document_scan_requests"
    job_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(Uuid)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    content_sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    policy_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        UniqueConstraint("document_id", "organization_id", "policy_version"),
        UniqueConstraint("job_id", "organization_id", "document_id", "content_sha256", "size_bytes"),
        CheckConstraint("policy_version=1"),
        ForeignKeyConstraint(["job_id", "organization_id"], ["background_jobs.id", "background_jobs.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["document_id", "organization_id", "content_sha256", "size_bytes"],
            ["document_content_identities.document_id", "document_content_identities.organization_id", "document_content_identities.content_sha256", "document_content_identities.size_bytes"], ondelete="RESTRICT"),
    )


class DocumentSecurityAssessment(Base):
    __tablename__ = "document_security_assessments"
    run_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    job_id: Mapped[UUID] = mapped_column(Uuid)
    organization_id: Mapped[UUID] = mapped_column(Uuid)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    content_sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    policy_version: Mapped[int] = mapped_column(Integer)
    service_identity_id: Mapped[UUID] = mapped_column(Uuid)
    observer_service_identity_id: Mapped[UUID] = mapped_column(Uuid)
    outcome: Mapped[str] = mapped_column(String(24))
    code: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(16))
    engine_version: Mapped[str | None] = mapped_column(String(32))
    definition_version: Mapped[str | None] = mapped_column(String(20))
    definition_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    audit_event_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("audit_events.id", ondelete="RESTRICT"), unique=True)
    __table_args__ = (
        UniqueConstraint("run_id", "organization_id", "document_id", "job_id"),
        ForeignKeyConstraint(["job_id", "organization_id", "document_id", "content_sha256", "size_bytes"],
            ["document_scan_requests.job_id", "document_scan_requests.organization_id", "document_scan_requests.document_id", "document_scan_requests.content_sha256", "document_scan_requests.size_bytes"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["run_id", "organization_id"], ["background_job_runs.id", "background_job_runs.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["service_identity_id", "organization_id"], ["service_identities.id", "service_identities.organization_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["observer_service_identity_id", "organization_id"], ["service_identities.id", "service_identities.organization_id"], ondelete="RESTRICT"),
        CheckConstraint("policy_version=1 AND observed_at>=started_at"),
        CheckConstraint("outcome IN ('CLEAN','PROHIBITED','INCONCLUSIVE','TECHNICAL_ERROR','LEASE_EXPIRED')"),
        CheckConstraint("provider IN ('CLAMAV','SYSTEM')"),
    )


class DocumentSecurityState(Base):
    __tablename__ = "document_security_state"
    document_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    job_id: Mapped[UUID] = mapped_column(Uuid)
    assessment_run_id: Mapped[UUID] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(24))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        ForeignKeyConstraint(["assessment_run_id", "organization_id", "document_id", "job_id"],
            ["document_security_assessments.run_id", "document_security_assessments.organization_id", "document_security_assessments.document_id", "document_security_assessments.job_id"], ondelete="RESTRICT"),
        CheckConstraint("status IN ('RELEASED','REJECTED','REVIEW_REQUIRED','SECURITY_ERROR')"),
    )
