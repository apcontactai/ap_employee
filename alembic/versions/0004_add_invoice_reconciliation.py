"""Add invoice reconciliation.

Revision ID: 0004_add_invoice_reconciliation
Revises: 0003_v1_workflow
Create Date: 2026-09-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0004_add_invoice_reconciliation"
down_revision: str | None = "0003_v1_workflow"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "invoice_reconciliations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("extraction_id", sa.Uuid(), nullable=False),
        sa.Column("overall_status", sa.String(length=50), nullable=False),
        sa.Column("results_json", sa.JSON(), nullable=False),
        sa.Column(
            "performed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["extraction_id"],
            ["invoice_extractions.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_invoice_reconciliations_organization_id",
        "invoice_reconciliations",
        ["organization_id"],
    )
    op.create_index(
        "ix_invoice_reconciliations_invoice_id",
        "invoice_reconciliations",
        ["invoice_id"],
    )
    op.create_index(
        "ix_invoice_reconciliations_extraction_id",
        "invoice_reconciliations",
        ["extraction_id"],
    )
    op.create_index(
        "ix_invoice_reconciliations_org_invoice",
        "invoice_reconciliations",
        ["organization_id", "invoice_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_invoice_reconciliations_org_invoice",
        table_name="invoice_reconciliations",
    )
    op.drop_index(
        "ix_invoice_reconciliations_extraction_id",
        table_name="invoice_reconciliations",
    )
    op.drop_index(
        "ix_invoice_reconciliations_invoice_id",
        table_name="invoice_reconciliations",
    )
    op.drop_index(
        "ix_invoice_reconciliations_organization_id",
        table_name="invoice_reconciliations",
    )
    op.drop_table("invoice_reconciliations")