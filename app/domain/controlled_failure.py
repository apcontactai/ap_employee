"""Protected failure facts; reports are explicitly not execution authority."""
from sqlalchemy import (Table, Column, String, Integer, BigInteger, DateTime,
                        CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint)
from sqlalchemy.types import Uuid
from app.db.base import Base
from app.db.transaction_id import FullTransactionId


controlled_failure_observations = Table(
    "controlled_failure_observations", Base.metadata,
    Column("run_id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("job_id", Uuid, nullable=False),
    Column("attempt_number", Integer, nullable=False),
    Column("claim_service_identity_id", Uuid),
    Column("observer_service_identity_id", Uuid, nullable=False),
    Column("claim_transaction_id", FullTransactionId()),
    Column("observation_transaction_id", FullTransactionId(), nullable=False),
    Column("observed_at", DateTime(timezone=True), nullable=False),
    Column("lease_expires_at", DateTime(timezone=True), nullable=False),
    Column("lease_owner", String(128), nullable=False),
    Column("origin", String(30), nullable=False),
    Column("execution_stage", String(30), nullable=False),
    Column("classification", String(50), nullable=False),
    Column("classification_version", Integer, nullable=False),
    Column("executor_entry", String(10), nullable=False),
    Column("target_binding", String(30), nullable=False),
    *[Column(c, Uuid) for c in ("action_id", "task_id", "plan_revision_id", "work_item_id", "invoice_id", "source_invoice_version_id")],
    Column("expected_row_version", BigInteger),
    Column("audit_event_id", Uuid, ForeignKey("audit_events.id", ondelete="RESTRICT"), nullable=False),
    UniqueConstraint("run_id", "organization_id", name="uq_failure_observation_run_org"),
    ForeignKeyConstraint(["run_id", "organization_id"], ["background_job_runs.id", "background_job_runs.organization_id"], ondelete="RESTRICT"),
    ForeignKeyConstraint(["job_id", "organization_id"], ["background_jobs.id", "background_jobs.organization_id"], ondelete="RESTRICT"),
    ForeignKeyConstraint(["observer_service_identity_id", "organization_id"], ["service_identities.id", "service_identities.organization_id"], ondelete="RESTRICT"),
    ForeignKeyConstraint(["claim_service_identity_id", "organization_id"], ["service_identities.id", "service_identities.organization_id"], ondelete="RESTRICT"),
    ForeignKeyConstraint(["action_id", "organization_id"], ["employee_actions.id", "employee_actions.organization_id"], ondelete="RESTRICT", name="fk_failure_observation_action"),
    ForeignKeyConstraint(["task_id", "organization_id"], ["ap_tasks.id", "ap_tasks.organization_id"], ondelete="RESTRICT", name="fk_failure_observation_task"),
    ForeignKeyConstraint(["plan_revision_id", "organization_id", "work_item_id"], ["work_plan_revisions.id", "work_plan_revisions.organization_id", "work_plan_revisions.work_item_id"], ondelete="RESTRICT", name="fk_failure_observation_plan"),
    ForeignKeyConstraint(["work_item_id", "organization_id", "invoice_id"], ["ap_work_items.id", "ap_work_items.organization_id", "ap_work_items.invoice_id"], ondelete="RESTRICT", name="fk_failure_observation_work"),
    ForeignKeyConstraint(["source_invoice_version_id", "invoice_id", "organization_id"], ["invoice_versions.id", "invoice_versions.invoice_id", "invoice_versions.organization_id"], ondelete="RESTRICT", name="fk_failure_observation_version"),
    CheckConstraint("attempt_number BETWEEN 1 AND 3 AND classification_version=1", name="ck_failure_observation_version"),
    CheckConstraint("(claim_service_identity_id IS NULL)=(claim_transaction_id IS NULL)", name="ck_failure_claim_pair"),
    CheckConstraint("((origin='DATABASE_OBSERVED' AND executor_entry='KNOWN' AND execution_stage IN ('PREPARATION','EXECUTION') AND classification IN ('PREPARATION_DEADLOCK','EXECUTION_DEADLOCK','INTEGRITY','COMPUTATION','DATA_EXCEPTION','CONSTRAINT_VIOLATION') AND claim_service_identity_id=observer_service_identity_id AND claim_transaction_id IS NOT NULL AND claim_transaction_id<>observation_transaction_id) OR (origin='RECOVERY_OBSERVED' AND executor_entry='UNKNOWN' AND execution_stage='RECOVERY' AND classification='LEASE_EXPIRED')) IS TRUE", name="ck_failure_observation_origin"),
    CheckConstraint("classification<>'PREPARATION_DEADLOCK' OR execution_stage='PREPARATION'", name="ck_failure_retry_stage"),
    CheckConstraint("((target_binding='VERIFIED' AND action_id IS NOT NULL AND task_id IS NOT NULL AND plan_revision_id IS NOT NULL AND work_item_id IS NOT NULL AND invoice_id IS NOT NULL AND source_invoice_version_id IS NOT NULL AND expected_row_version>=1) OR (target_binding='WITHHELD_INTEGRITY' AND action_id IS NULL AND task_id IS NULL AND plan_revision_id IS NULL AND work_item_id IS NULL AND invoice_id IS NULL AND source_invoice_version_id IS NULL AND expected_row_version IS NULL)) IS TRUE", name="ck_failure_target_binding"),
)

controlled_failure_dispositions = Table(
    "controlled_failure_dispositions", Base.metadata,
    Column("run_id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("service_identity_id", Uuid, nullable=False),
    Column("transaction_id", FullTransactionId(), nullable=False),
    Column("decided_at", DateTime(timezone=True), nullable=False),
    Column("policy_version", Integer, nullable=False),
    Column("decision", String(20), nullable=False),
    Column("retry_at", DateTime(timezone=True)),
    Column("projection_status", String(30), nullable=False),
    Column("reason", String(50), nullable=False),
    Column("projected_action_id", Uuid),
    Column("audit_event_id", Uuid, ForeignKey("audit_events.id", ondelete="RESTRICT"), nullable=False),
    Column("projection_audit_event_id", Uuid, ForeignKey("audit_events.id", ondelete="RESTRICT")),
    ForeignKeyConstraint(["service_identity_id", "organization_id"], ["service_identities.id", "service_identities.organization_id"], ondelete="RESTRICT"),
    ForeignKeyConstraint(["run_id", "organization_id"], ["controlled_failure_observations.run_id", "controlled_failure_observations.organization_id"], ondelete="RESTRICT", name="fk_failure_disposition_observation"),
    ForeignKeyConstraint(["projected_action_id", "organization_id"], ["employee_actions.id", "employee_actions.organization_id"], ondelete="RESTRICT", name="fk_failure_disposition_action"),
    CheckConstraint("policy_version=1 AND reason IN ('PREPARATION_DEADLOCK','RETRY_BUDGET_EXHAUSTED','TERMINAL_DATABASE_FAILURE','LEASE_EXPIRED')", name="ck_failure_disposition_policy"),
    CheckConstraint("((decision='RETRY' AND retry_at IS NOT NULL AND projection_status='NOT_APPLICABLE' AND projected_action_id IS NULL AND projection_audit_event_id IS NULL) OR (decision='DEAD_LETTER' AND retry_at IS NULL AND ((projection_status='APPLIED' AND projected_action_id IS NOT NULL AND projection_audit_event_id IS NOT NULL) OR (projection_status='WITHHELD_INTEGRITY' AND projected_action_id IS NULL AND projection_audit_event_id IS NOT NULL)))) IS TRUE", name="ck_failure_disposition_result"),
)
Index("uq_controlled_terminal_projection", controlled_failure_dispositions.c.projected_action_id, unique=True)

controlled_worker_reports = Table(
    "controlled_worker_reports", Base.metadata,
    Column("run_id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("service_identity_id", Uuid, nullable=False),
    Column("origin", String(30), nullable=False),
    Column("code", String(50), nullable=False),
    Column("reported_at", DateTime(timezone=True), nullable=False),
    Column("transaction_id", FullTransactionId(), nullable=False),
    Column("audit_event_id", Uuid, ForeignKey("audit_events.id", ondelete="RESTRICT"), nullable=False),
    ForeignKeyConstraint(["run_id", "organization_id"], ["background_job_runs.id", "background_job_runs.organization_id"], ondelete="RESTRICT"),
    ForeignKeyConstraint(["service_identity_id", "organization_id"], ["service_identities.id", "service_identities.organization_id"], ondelete="RESTRICT"),
    CheckConstraint("origin='WORKER_REPORTED' AND code IN ('EXECUTION_ERROR','TIMEOUT','TRANSIENT_PRE_EXECUTION_FAILURE','CONNECTION_UNCERTAIN')", name="ck_worker_report_diagnostic"),
)
