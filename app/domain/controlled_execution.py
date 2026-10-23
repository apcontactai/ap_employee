"""Protected execution evidence is history, never a bearer authorization token."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Integer, JSON, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from app.db.base import Base
from app.db.transaction_id import FullTransactionId


class ControlledStepExecution(Base):
    __tablename__ = "controlled_step_executions"

    run_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    action_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, unique=True)
    plan_revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    work_item_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    invoice_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_invoice_version_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    service_identity_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    expected_row_version: Mapped[int] = mapped_column(BigInteger, nullable=False)
    execution_transaction_id: Mapped[str] = mapped_column(FullTransactionId(), nullable=False)
    gate_decision: Mapped[str] = mapped_column(String(20), nullable=False)
    gate_reason: Mapped[str] = mapped_column(String(100), nullable=False)
    gate_version: Mapped[int] = mapped_column(Integer, nullable=False)
    gate_checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    action_type: Mapped[str] = mapped_column(String(100), nullable=False)
    action_version: Mapped[int] = mapped_column(Integer, nullable=False)
    handler_version: Mapped[int] = mapped_column(Integer, nullable=False)
    business_outcome: Mapped[str | None] = mapped_column(String(50))
    canonical_result: Mapped[dict | None] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    validation_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("invoice_validations.id", ondelete="RESTRICT"))
    exception_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("ap_exceptions.id", ondelete="RESTRICT"))
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("run_id", "organization_id", "work_item_id", "invoice_id", name="uq_execution_prerequisite_reference"),
        ForeignKeyConstraint(["run_id", "organization_id"], ["background_job_runs.id", "background_job_runs.organization_id"], ondelete="RESTRICT", name="fk_execution_run"),
        ForeignKeyConstraint(["action_id", "organization_id"], ["employee_actions.id", "employee_actions.organization_id"], ondelete="RESTRICT", name="fk_execution_action"),
        ForeignKeyConstraint(["plan_revision_id", "organization_id", "work_item_id"], ["work_plan_revisions.id", "work_plan_revisions.organization_id", "work_plan_revisions.work_item_id"], ondelete="RESTRICT", name="fk_execution_plan"),
        ForeignKeyConstraint(["work_item_id", "organization_id", "invoice_id"], ["ap_work_items.id", "ap_work_items.organization_id", "ap_work_items.invoice_id"], ondelete="RESTRICT", name="fk_execution_work"),
        ForeignKeyConstraint(["source_invoice_version_id", "invoice_id", "organization_id"], ["invoice_versions.id", "invoice_versions.invoice_id", "invoice_versions.organization_id"], ondelete="RESTRICT", name="fk_execution_version"),
        ForeignKeyConstraint(["service_identity_id", "organization_id"], ["service_identities.id", "service_identities.organization_id"], ondelete="RESTRICT", name="fk_execution_identity"),
        CheckConstraint("gate_decision IN ('ALLOWED','DENIED','STALE') AND gate_version=1 AND action_version=1 AND handler_version=1 AND expected_row_version>=1", name="ck_execution_versions_gate"),
        CheckConstraint("action_type IN ('CHECK_DUPLICATE','VALIDATE_INVOICE')", name="ck_execution_action"),
        CheckConstraint("((gate_decision IN ('DENIED','STALE') AND business_outcome IS NULL AND canonical_result IS NULL AND validation_id IS NULL AND exception_id IS NULL) OR (gate_decision='ALLOWED' AND business_outcome IS NOT NULL AND canonical_result IS NOT NULL AND ((action_type='CHECK_DUPLICATE' AND business_outcome IN ('DUPLICATE_CLEAR','DUPLICATE_FOUND','MISSING_INVOICE_NUMBER') AND validation_id IS NULL) OR (action_type='VALIDATE_INVOICE' AND business_outcome IN ('VALIDATION_PASSED','VALIDATION_FAILED') AND validation_id IS NOT NULL)))) IS TRUE", name="ck_execution_outcome"),
    )
