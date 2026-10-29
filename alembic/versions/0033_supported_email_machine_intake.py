"""Tenant-bound email and machine ingress; no financial authority."""

from pathlib import Path
import runpy

from alembic import op
import sqlalchemy as sa

revision = "0033_supported_email_machine_intake"
down_revision = "0032_review_runtime_authority"
branch_labels = depends_on = None


def upgrade():
    bind = op.get_bind()
    if (
        bind.dialect.name != "postgresql"
        or bind.scalar(sa.text("SELECT session_user")) != "ap_employee_migration"
    ):
        raise RuntimeError("0033 requires established PostgreSQL migration authority")
    accepted = runpy.run_path(
        str(Path(__file__).with_name("0032_review_runtime_authority.py"))
    )
    accepted["_surrounding_authority"](bind)
    accepted["_function"](bind, accepted["REPAIRED_BODY_SHA256"])
    for name in (
        "0033_supported_email_machine_intake.sql",
        "0033_ingress_authority.sql",
        "0033_email_jobs.sql",
    ):
        # Literal SQL contains transport keys such as ':0', not bind parameters.
        # This is Alembic's already-guarded physical connection, never a new engine.
        bind.exec_driver_sql(
            Path(__file__).with_name("sql").joinpath(name).read_text(encoding="utf-8"),
            execution_options={"no_parameters": True},
        )

    accepted["_function"](bind, accepted["REPAIRED_BODY_SHA256"])
    rows = bind.execute(
        sa.text(
            "SELECT relname,pg_get_userbyid(relowner),relrowsecurity,relforcerowsecurity FROM pg_class WHERE relnamespace='public'::regnamespace AND relname IN ('email_intake_routes','inbound_messages','inbound_message_parts')"
        )
    ).all()
    if len(rows) != 3 or any(
        tuple(row[1:]) != ("ap_employee_migration", True, True) for row in rows
    ):
        raise RuntimeError("0033 ingress ownership/RLS postcondition")


def downgrade():
    op.get_bind().exec_driver_sql(
        Path(__file__)
        .with_name("sql")
        .joinpath("0033_supported_email_machine_intake_down.sql")
        .read_text(encoding="utf-8"),
        execution_options={"no_parameters": True},
    )
