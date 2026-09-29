"""Add tenant-owned durable job state and append-only attempt history.

Revision ID: 0019_background_job_foundation
Revises: 0018_m2_derived_result_provenance
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0019_background_job_foundation"
down_revision = "0018_m2_derived_result_provenance"
branch_labels = None
depends_on = None

MIGRATION_ROLE = "ap_employee_migration"
RUNTIME_ROLE = "ap_employee_user"
TENANT_SETTING = "app.current_organization_id"
TABLES = ("background_jobs", "background_job_runs")


def _require_postgresql() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError("0019_background_job_foundation requires PostgreSQL.")


def _enable_tenant_rls(table: str) -> None:
    tenant_expression = (
        "organization_id = "
        f"NULLIF(current_setting('{TENANT_SETTING}', true), '')::uuid"
    )
    op.execute(
        f'CREATE POLICY "tenant_isolation_{table}" ON "{table}" '
        f"USING ({tenant_expression}) WITH CHECK ({tenant_expression})"
    )
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')


def upgrade() -> None:
    _require_postgresql()
    op.create_table(
        "background_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("job_type", sa.String(100), nullable=False),
        sa.Column("payload_version", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("correlation_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(256), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="PENDING"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("run_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("lease_owner", sa.String(128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failure", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"],
                                ondelete="RESTRICT"),
        sa.UniqueConstraint("id", "organization_id",
                            name="uq_background_jobs_id_organization"),
        sa.UniqueConstraint("organization_id", "job_type", "idempotency_key",
                            name="uq_background_jobs_org_type_idempotency"),
        sa.CheckConstraint("payload_version >= 1", name="ck_background_jobs_payload_version"),
        sa.CheckConstraint("length(trim(idempotency_key)) > 0",
                           name="ck_background_jobs_idempotency_key"),
        sa.CheckConstraint("attempt_count >= 0 AND max_attempts >= 1 "
                           "AND attempt_count <= max_attempts",
                           name="ck_background_jobs_attempts"),
        sa.CheckConstraint("timeout_seconds > 0", name="ck_background_jobs_timeout"),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'RETRY', 'COMPLETED', "
            "'DEAD_LETTER', 'CANCELLED')", name="ck_background_jobs_status"
        ),
        sa.CheckConstraint(
            "(status = 'RUNNING' AND lease_owner IS NOT NULL "
            "AND lease_expires_at IS NOT NULL AND attempt_count >= 1) "
            "OR (status <> 'RUNNING' AND lease_owner IS NULL "
            "AND lease_expires_at IS NULL)", name="ck_background_jobs_lease_state"
        ),
        sa.CheckConstraint("status <> 'PENDING' OR attempt_count = 0",
                           name="ck_background_jobs_pending_attempts"),
        sa.CheckConstraint(
            "status NOT IN ('RETRY', 'COMPLETED', 'DEAD_LETTER') "
            "OR attempt_count >= 1", name="ck_background_jobs_terminal_attempts"
        ),
    )
    op.create_index("ix_background_jobs_due", "background_jobs",
                    ["organization_id", "status", "run_after", "id"])

    op.create_table(
        "background_job_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("lease_owner", sa.String(128), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(30), nullable=False),
        sa.Column("failure", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"],
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["job_id", "organization_id"],
            ["background_jobs.id", "background_jobs.organization_id"],
            ondelete="RESTRICT", name="fk_background_job_runs_job_organization",
        ),
        sa.UniqueConstraint("job_id", "attempt_number",
                            name="uq_background_job_runs_job_attempt"),
        sa.CheckConstraint("attempt_number >= 1", name="ck_background_job_runs_attempt"),
        sa.CheckConstraint("finished_at >= started_at", name="ck_background_job_runs_time"),
        sa.CheckConstraint("length(trim(lease_owner)) > 0",
                           name="ck_background_job_runs_owner"),
        sa.CheckConstraint(
            "outcome IN ('COMPLETED', 'RETRY', 'DEAD_LETTER', "
            "'LEASE_EXPIRED', 'CANCELLED')", name="ck_background_job_runs_outcome"
        ),
    )
    op.create_index("ix_background_job_runs_history", "background_job_runs",
                    ["organization_id", "job_id", sa.text("attempt_number DESC")])

    for table in TABLES:
        op.execute(f'ALTER TABLE "{table}" OWNER TO {MIGRATION_ROLE}')
        _enable_tenant_rls(table)
        op.execute(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM {RUNTIME_ROLE}")
        op.execute(f"GRANT SELECT, INSERT ON TABLE {table} TO {RUNTIME_ROLE}")


def downgrade() -> None:
    _require_postgresql()
    bind = op.get_bind()
    try:
        for organization_id in bind.scalars(sa.text("SELECT id FROM organizations")):
            bind.execute(
                sa.text("SELECT set_config(:setting_name, :organization_id, true)"),
                {"setting_name": TENANT_SETTING, "organization_id": str(organization_id)},
            )
            for table in TABLES:
                if bind.scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")):
                    raise RuntimeError(
                        "Refusing to downgrade 0019_background_job_foundation "
                        "because durable jobs or run history exist."
                    )
    finally:
        bind.execute(
            sa.text("SELECT set_config(:setting_name, '', true)"),
            {"setting_name": TENANT_SETTING},
        )

    for table in reversed(TABLES):
        op.execute(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM {RUNTIME_ROLE}")
        op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY "tenant_isolation_{table}" ON "{table}"')
        op.drop_table(table)
