"""Reference-only internal delivery; AP authority remains in protected failure history."""
from sqlalchemy import (
    Table, Column, String, Integer, DateTime, Uuid, CheckConstraint,
    ForeignKey, ForeignKeyConstraint, UniqueConstraint, Index,
)
from app.db.base import Base
from app.db.transaction_id import FullTransactionId


controlled_outbox = Table(
    "controlled_outbox", Base.metadata,
    Column("id", Uuid, primary_key=True),
    Column("organization_id", Uuid, nullable=False),
    Column("event_kind", String(60), nullable=False),
    Column("event_version", Integer, nullable=False),
    Column("source_run_id", Uuid, nullable=False),
    Column("job_id", Uuid, nullable=False),
    Column("correlation_id", Uuid, nullable=False),
    Column("causation_audit_event_id", Uuid, ForeignKey("audit_events.id", ondelete="RESTRICT"), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("status", String(20), nullable=False),
    Column("next_attempt_at", DateTime(timezone=True), nullable=False),
    Column("delivery_attempts", Integer, nullable=False),
    Column("claim_service_identity_id", Uuid),
    Column("claim_transaction_id", FullTransactionId()),
    Column("lease_token", Uuid),
    Column("lease_expires_at", DateTime(timezone=True)),
    Column("acknowledged_run_id", Uuid, ForeignKey("controlled_failure_dispositions.run_id", ondelete="RESTRICT")),
    Column("acknowledged_at", DateTime(timezone=True)),
    Column("failure_code", String(40)),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("source_run_id", name="uq_controlled_outbox_source"),
    ForeignKeyConstraint(["source_run_id", "organization_id"], ["controlled_failure_observations.run_id", "controlled_failure_observations.organization_id"], ondelete="RESTRICT"),
    ForeignKeyConstraint(["job_id", "organization_id"], ["background_jobs.id", "background_jobs.organization_id"], ondelete="RESTRICT"),
    ForeignKeyConstraint(["claim_service_identity_id", "organization_id"], ["service_identities.id", "service_identities.organization_id"], ondelete="RESTRICT"),
    CheckConstraint("event_kind='CONTROLLED_FAILURE_DISPOSITION_REQUIRED' AND event_version=1", name="ck_outbox_kind"),
    CheckConstraint("delivery_attempts BETWEEN 0 AND 3", name="ck_outbox_budget"),
    CheckConstraint("failure_code IS NULL OR failure_code IN ('DELIVERY_LEASE_EXPIRED','SOURCE_INTEGRITY')", name="ck_outbox_failure"),
    CheckConstraint("((status='PENDING' AND ((delivery_attempts=0 AND failure_code IS NULL) OR (delivery_attempts IN (1,2) AND failure_code='DELIVERY_LEASE_EXPIRED'))) OR (status='CLAIMED' AND ((delivery_attempts=1 AND failure_code IS NULL) OR (delivery_attempts IN (2,3) AND failure_code='DELIVERY_LEASE_EXPIRED'))) OR status='DELIVERED' OR (status='QUARANTINED' AND (failure_code='SOURCE_INTEGRITY' OR (delivery_attempts=3 AND failure_code='DELIVERY_LEASE_EXPIRED')))) IS TRUE", name="ck_outbox_retry_state"),
    CheckConstraint("((status='PENDING' AND delivery_attempts<3 AND claim_service_identity_id IS NULL AND claim_transaction_id IS NULL AND lease_token IS NULL AND lease_expires_at IS NULL AND acknowledged_run_id IS NULL AND acknowledged_at IS NULL) OR (status='CLAIMED' AND delivery_attempts BETWEEN 1 AND 3 AND claim_service_identity_id IS NOT NULL AND claim_transaction_id IS NOT NULL AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL AND acknowledged_run_id IS NULL AND acknowledged_at IS NULL) OR (status='DELIVERED' AND delivery_attempts BETWEEN 1 AND 3 AND claim_service_identity_id IS NOT NULL AND claim_transaction_id IS NOT NULL AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL AND acknowledged_run_id=source_run_id AND acknowledged_run_id IS NOT NULL AND acknowledged_at IS NOT NULL AND failure_code IS NULL) OR (status='QUARANTINED' AND delivery_attempts BETWEEN 1 AND 3 AND claim_service_identity_id IS NULL AND claim_transaction_id IS NULL AND lease_token IS NULL AND lease_expires_at IS NULL AND acknowledged_run_id IS NULL AND acknowledged_at IS NULL AND failure_code IS NOT NULL)) IS TRUE", name="ck_outbox_delivery"),
)
Index("ix_outbox_due", controlled_outbox.c.organization_id, controlled_outbox.c.status, controlled_outbox.c.next_attempt_at, controlled_outbox.c.id)
Index("ix_outbox_expired", controlled_outbox.c.organization_id, controlled_outbox.c.lease_expires_at, controlled_outbox.c.id, postgresql_where=controlled_outbox.c.status == "CLAIMED")
