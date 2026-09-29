"""Permit open job attempts and grant only the job columns needed to claim.

Revision ID: 0020_background_job_claim_attempts
Revises: 0019_background_job_foundation
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0020_background_job_claim_attempts"
down_revision = "0019_background_job_foundation"
branch_labels = None
depends_on = None

RUNTIME_ROLE = "ap_employee_user"
TENANT_SETTING = "app.current_organization_id"
CLAIM_COLUMNS = (
    "status", "attempt_count", "lease_owner", "lease_expires_at", "updated_at",
)


def _require_postgresql() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError("0020_background_job_claim_attempts requires PostgreSQL.")


def upgrade() -> None:
    _require_postgresql()
    op.alter_column(
        "background_job_runs", "finished_at",
        existing_type=sa.DateTime(timezone=True), nullable=True,
    )
    op.alter_column(
        "background_job_runs", "outcome",
        existing_type=sa.String(length=30), nullable=True,
    )
    op.create_check_constraint(
        "ck_background_job_runs_open_or_closed", "background_job_runs",
        "(finished_at IS NULL AND outcome IS NULL AND failure IS NULL) "
        "OR (finished_at IS NOT NULL AND outcome IS NOT NULL)",
    )
    op.execute(
        "GRANT UPDATE (" + ", ".join(CLAIM_COLUMNS) + ") "
        f"ON TABLE background_jobs TO {RUNTIME_ROLE}"
    )


def downgrade() -> None:
    _require_postgresql()
    bind = op.get_bind()
    try:
        for organization_id in bind.scalars(sa.text("SELECT id FROM organizations")):
            bind.execute(
                sa.text("SELECT set_config(:setting_name, :organization_id, true)"),
                {"setting_name": TENANT_SETTING, "organization_id": str(organization_id)},
            )
            if bind.scalar(sa.text(
                "SELECT EXISTS (SELECT 1 FROM background_job_runs "
                "WHERE finished_at IS NULL OR outcome IS NULL)"
            )):
                raise RuntimeError(
                    "Refusing to downgrade 0020_background_job_claim_attempts "
                    "while open job runs exist."
                )
    finally:
        bind.execute(
            sa.text("SELECT set_config(:setting_name, '', true)"),
            {"setting_name": TENANT_SETTING},
        )

    op.execute(
        "REVOKE UPDATE (" + ", ".join(CLAIM_COLUMNS) + ") "
        f"ON TABLE background_jobs FROM {RUNTIME_ROLE}"
    )
    op.drop_constraint(
        "ck_background_job_runs_open_or_closed", "background_job_runs", type_="check",
    )
    op.alter_column(
        "background_job_runs", "outcome",
        existing_type=sa.String(length=30), nullable=False,
    )
    op.alter_column(
        "background_job_runs", "finished_at",
        existing_type=sa.DateTime(timezone=True), nullable=False,
    )
