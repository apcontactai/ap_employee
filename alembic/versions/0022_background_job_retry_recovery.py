"""Bounded technical retry and expired-lease recovery authority.

Revision ID: 0022_background_job_retry_recovery
Revises: 0021_background_job_finalization
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0022_background_job_retry_recovery"
down_revision = "0021_background_job_finalization"
branch_labels = None
depends_on = None

RUNTIME_ROLE = "ap_employee_user"
TENANT_SETTING = "app.current_organization_id"

_OLD_FAILURE = (
    "{field} IN ("
    "'{{\"kind\":\"TECHNICAL\",\"code\":\"EXECUTION_ERROR\"}}'::jsonb, "
    "'{{\"kind\":\"TECHNICAL\",\"code\":\"TIMEOUT\"}}'::jsonb)"
)
_NEW_FAILURE = (
    "{field} IN ("
    "'{{\"kind\":\"TECHNICAL\",\"code\":\"EXECUTION_ERROR\"}}'::jsonb, "
    "'{{\"kind\":\"TECHNICAL\",\"code\":\"TIMEOUT\"}}'::jsonb, "
    "'{{\"kind\":\"TECHNICAL\",\"code\":\"TRANSIENT_PRE_EXECUTION_FAILURE\"}}'::jsonb)"
)
_TIMEOUT_FAILURE = (
    "failure = '{\"kind\":\"TECHNICAL\",\"code\":\"TIMEOUT\"}'::jsonb"
)


def _require_postgresql() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError("0022_background_job_retry_recovery requires PostgreSQL.")


def _replace_failure_checks(failure_expression: str) -> None:
    op.drop_constraint(
        "ck_background_jobs_technical_failure", "background_jobs", type_="check"
    )
    op.create_check_constraint(
        "ck_background_jobs_technical_failure", "background_jobs",
        "status <> 'FAILED_TECHNICAL' OR COALESCE(("
        + failure_expression.format(field="last_failure") + "), false)",
    )
    op.drop_constraint(
        "ck_background_job_runs_technical_failure", "background_job_runs", type_="check"
    )
    op.create_check_constraint(
        "ck_background_job_runs_technical_failure", "background_job_runs",
        "outcome <> 'FAILED_TECHNICAL' OR COALESCE(("
        + failure_expression.format(field="failure") + "), false)",
    )


def _create_run_close_policy(*, lease_expired: bool) -> None:
    allowed_outcomes = "'COMPLETED', 'FAILED_TECHNICAL'"
    lease_condition = ""
    if lease_expired:
        allowed_outcomes += ", 'LEASE_EXPIRED'"
        lease_condition = (
            " AND (outcome <> 'LEASE_EXPIRED' OR COALESCE(("
            + _TIMEOUT_FAILURE + "), false))"
        )
    op.execute(
        "CREATE POLICY runtime_close_job_run_once ON background_job_runs "
        f"AS RESTRICTIVE FOR UPDATE TO {RUNTIME_ROLE} "
        "USING (finished_at IS NULL AND outcome IS NULL AND failure IS NULL) "
        "WITH CHECK (finished_at IS NOT NULL AND outcome IN ("
        + allowed_outcomes + ") AND "
        "(outcome <> 'COMPLETED' OR failure IS NULL) AND "
        "(outcome <> 'FAILED_TECHNICAL' OR ("
        + (_NEW_FAILURE if lease_expired else _OLD_FAILURE).format(field="failure")
        + "))" + lease_condition + ")"
    )


def upgrade() -> None:
    _require_postgresql()
    _replace_failure_checks(_NEW_FAILURE)
    # 0021 permitted closed LEASE_EXPIRED history without a TIMEOUT payload.
    # Keep that evidence unchanged. PostgreSQL enforces a NOT VALID CHECK on
    # every subsequent INSERT/UPDATE without scanning historical rows.
    op.execute(
        "ALTER TABLE background_job_runs ADD CONSTRAINT "
        "ck_background_job_runs_lease_expired_failure CHECK "
        "(outcome <> 'LEASE_EXPIRED' OR COALESCE(("
        + _TIMEOUT_FAILURE + "), false)) NOT VALID"
    )
    op.create_index(
        "ix_background_jobs_expired_lease", "background_jobs",
        ["organization_id", "lease_expires_at", "id"],
        postgresql_where=sa.text("status = 'RUNNING'"),
    )
    op.execute(
        f"GRANT UPDATE (run_after) ON TABLE background_jobs TO {RUNTIME_ROLE}"
    )
    op.execute("DROP POLICY runtime_close_job_run_once ON background_job_runs")
    _create_run_close_policy(lease_expired=True)


def downgrade() -> None:
    _require_postgresql()
    bind = op.get_bind()
    try:
        for organization_id in bind.scalars(sa.text("SELECT id FROM organizations")):
            bind.execute(
                sa.text("SELECT set_config(:setting_name, :organization_id, true)"),
                {"setting_name": TENANT_SETTING, "organization_id": str(organization_id)},
            )
            if (
                bind.scalar(sa.text(
                    "SELECT EXISTS (SELECT 1 FROM background_jobs "
                    "WHERE status = 'RETRY' OR "
                    "last_failure = '{\"kind\":\"TECHNICAL\","
                    "\"code\":\"TRANSIENT_PRE_EXECUTION_FAILURE\"}'::jsonb)"
                ))
                or bind.scalar(sa.text(
                    "SELECT EXISTS (SELECT 1 FROM background_job_runs "
                    "WHERE outcome = 'LEASE_EXPIRED' OR "
                    "failure = '{\"kind\":\"TECHNICAL\","
                    "\"code\":\"TRANSIENT_PRE_EXECUTION_FAILURE\"}'::jsonb)"
                ))
            ):
                raise RuntimeError(
                    "Refusing to downgrade 0022_background_job_retry_recovery "
                    "while RETRY jobs, new technical failures, or recovered run history exist."
                )
    finally:
        bind.execute(
            sa.text("SELECT set_config(:setting_name, '', true)"),
            {"setting_name": TENANT_SETTING},
        )

    op.execute("DROP POLICY runtime_close_job_run_once ON background_job_runs")
    _create_run_close_policy(lease_expired=False)
    op.execute(
        f"REVOKE UPDATE (run_after) ON TABLE background_jobs FROM {RUNTIME_ROLE}"
    )
    op.drop_index("ix_background_jobs_expired_lease", table_name="background_jobs")
    op.drop_constraint(
        "ck_background_job_runs_lease_expired_failure", "background_job_runs", type_="check"
    )
    _replace_failure_checks(_OLD_FAILURE)
