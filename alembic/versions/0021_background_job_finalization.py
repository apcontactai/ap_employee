"""Fence claimed attempt finalization and grant narrow history closure authority.

Revision ID: 0021_background_job_finalization
Revises: 0020_background_job_claim_attempts
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0021_background_job_finalization"
down_revision = "0020_background_job_claim_attempts"
branch_labels = None
depends_on = None

RUNTIME_ROLE = "ap_employee_user"
TENANT_SETTING = "app.current_organization_id"

_FAILURE_OBJECT = (
    "{field} IN ("
    "'{{\"kind\":\"TECHNICAL\",\"code\":\"EXECUTION_ERROR\"}}'::jsonb, "
    "'{{\"kind\":\"TECHNICAL\",\"code\":\"TIMEOUT\"}}'::jsonb)"
)


def _require_postgresql() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError("0021_background_job_finalization requires PostgreSQL.")


def _replace_check(table: str, name: str, expression: str) -> None:
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, expression)


def upgrade() -> None:
    _require_postgresql()
    # JSONB canonicalizes duplicate keys before storage. Historical valid JSON
    # objects keep their values; no hidden duplicate-key text can survive.
    op.alter_column(
        "background_jobs", "last_failure", existing_type=sa.JSON(),
        type_=postgresql.JSONB(), postgresql_using="last_failure::jsonb",
    )
    op.alter_column(
        "background_job_runs", "failure", existing_type=sa.JSON(),
        type_=postgresql.JSONB(), postgresql_using="failure::jsonb",
    )
    _replace_check(
        "background_jobs", "ck_background_jobs_status",
        "status IN ('PENDING', 'RUNNING', 'RETRY', 'COMPLETED', "
        "'DEAD_LETTER', 'CANCELLED', 'FAILED_TECHNICAL')",
    )
    _replace_check(
        "background_jobs", "ck_background_jobs_terminal_attempts",
        "status NOT IN ('RETRY', 'COMPLETED', 'DEAD_LETTER', 'FAILED_TECHNICAL') "
        "OR attempt_count >= 1",
    )
    op.create_check_constraint(
        "ck_background_jobs_technical_failure", "background_jobs",
        "status <> 'FAILED_TECHNICAL' OR COALESCE(("
        + _FAILURE_OBJECT.format(field="last_failure") + "), false)",
    )
    _replace_check(
        "background_job_runs", "ck_background_job_runs_outcome",
        "outcome IN ('COMPLETED', 'RETRY', 'DEAD_LETTER', "
        "'LEASE_EXPIRED', 'CANCELLED', 'FAILED_TECHNICAL')",
    )
    op.create_check_constraint(
        "ck_background_job_runs_technical_failure", "background_job_runs",
        "outcome <> 'FAILED_TECHNICAL' OR COALESCE(("
        + _FAILURE_OBJECT.format(field="failure") + "), false)",
    )
    # 0020 allowed closed COMPLETED rows with failure. Keep any historical rows
    # intact; PostgreSQL enforces this NOT VALID check on all new/updated rows.
    op.execute(
        "ALTER TABLE background_job_runs ADD CONSTRAINT "
        "ck_background_job_runs_completed_no_failure "
        "CHECK (outcome <> 'COMPLETED' OR failure IS NULL) NOT VALID"
    )

    op.execute(
        f"GRANT UPDATE (last_failure) ON TABLE background_jobs TO {RUNTIME_ROLE}"
    )
    op.execute(
        "GRANT UPDATE (finished_at, outcome, failure) "
        f"ON TABLE background_job_runs TO {RUNTIME_ROLE}"
    )
    op.execute(
        "CREATE POLICY runtime_open_job_run_insert ON background_job_runs "
        f"AS RESTRICTIVE FOR INSERT TO {RUNTIME_ROLE} "
        "WITH CHECK (finished_at IS NULL AND outcome IS NULL AND failure IS NULL)"
    )
    op.execute(
        "CREATE POLICY runtime_close_job_run_once ON background_job_runs "
        f"AS RESTRICTIVE FOR UPDATE TO {RUNTIME_ROLE} "
        "USING (finished_at IS NULL AND outcome IS NULL AND failure IS NULL) "
        "WITH CHECK (finished_at IS NOT NULL AND outcome IN "
        "('COMPLETED', 'FAILED_TECHNICAL') AND "
        "(outcome <> 'COMPLETED' OR failure IS NULL) AND "
        "(outcome <> 'FAILED_TECHNICAL' OR ("
        + _FAILURE_OBJECT.format(field="failure") + ")))"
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
                "SELECT EXISTS (SELECT 1 FROM background_jobs "
                "WHERE status = 'FAILED_TECHNICAL')"
            )) or bind.scalar(sa.text(
                "SELECT EXISTS (SELECT 1 FROM background_job_runs "
                "WHERE outcome = 'FAILED_TECHNICAL')"
            )):
                raise RuntimeError(
                    "Refusing to downgrade 0021_background_job_finalization "
                    "while FAILED_TECHNICAL job or run history exists."
                )
    finally:
        bind.execute(
            sa.text("SELECT set_config(:setting_name, '', true)"),
            {"setting_name": TENANT_SETTING},
        )

    op.execute("DROP POLICY runtime_close_job_run_once ON background_job_runs")
    op.execute("DROP POLICY runtime_open_job_run_insert ON background_job_runs")
    op.execute(
        "REVOKE UPDATE (finished_at, outcome, failure) "
        f"ON TABLE background_job_runs FROM {RUNTIME_ROLE}"
    )
    op.execute(
        f"REVOKE UPDATE (last_failure) ON TABLE background_jobs FROM {RUNTIME_ROLE}"
    )
    op.drop_constraint(
        "ck_background_job_runs_completed_no_failure", "background_job_runs", type_="check",
    )
    op.drop_constraint(
        "ck_background_job_runs_technical_failure", "background_job_runs", type_="check",
    )
    op.drop_constraint(
        "ck_background_jobs_technical_failure", "background_jobs", type_="check",
    )
    op.alter_column(
        "background_job_runs", "failure", existing_type=postgresql.JSONB(),
        type_=sa.JSON(), postgresql_using="failure::json",
    )
    op.alter_column(
        "background_jobs", "last_failure", existing_type=postgresql.JSONB(),
        type_=sa.JSON(), postgresql_using="last_failure::json",
    )
    _replace_check(
        "background_job_runs", "ck_background_job_runs_outcome",
        "outcome IN ('COMPLETED', 'RETRY', 'DEAD_LETTER', "
        "'LEASE_EXPIRED', 'CANCELLED')",
    )
    _replace_check(
        "background_jobs", "ck_background_jobs_terminal_attempts",
        "status NOT IN ('RETRY', 'COMPLETED', 'DEAD_LETTER') "
        "OR attempt_count >= 1",
    )
    _replace_check(
        "background_jobs", "ck_background_jobs_status",
        "status IN ('PENDING', 'RUNNING', 'RETRY', 'COMPLETED', "
        "'DEAD_LETTER', 'CANCELLED')",
    )
