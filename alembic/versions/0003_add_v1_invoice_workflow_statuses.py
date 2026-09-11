"""Add V1 invoice workflow statuses.

Revision ID: 0003_v1_workflow
Revises: 0002_add_invoice_extraction
Create Date: 2026-09-11
"""

from collections.abc import Sequence

from alembic import op


revision: str = "0003_v1_workflow"
down_revision: str | None = "0002_add_invoice_extraction"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


V1_STATUSES = (
    "NEEDS_REVIEW",
    "READY_FOR_APPROVAL",
    "APPROVED",
    "COMPLETED",
)


def upgrade() -> None:
    bind = op.get_bind()

    for value in V1_STATUSES:
        bind.exec_driver_sql(
            f"ALTER TYPE invoice_status ADD VALUE IF NOT EXISTS '{value}'"
        )


def downgrade() -> None:
    # PostgreSQL does not safely support removing individual enum values.
    # The migration is intentionally non-destructive. Existing V1 enum
    # values are therefore retained during downgrade.
    pass