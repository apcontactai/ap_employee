"""Add unique constraint for invoice reconciliation.

Revision ID: 0005_recon_unique
Revises: 0004_add_invoice_reconciliation
Create Date: 2026-09-15
"""

from collections.abc import Sequence

from alembic import op


revision: str = "0005_recon_unique"
down_revision: str | None = "0004_add_invoice_reconciliation"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    # Reconciliation was introduced before the uniqueness constraint.
    # Clean up any duplicate records that may have been created during
    # development/testing, keeping the most recent reconciliation for
    # each organization + invoice + extraction combination.
    op.execute(
        """
        DELETE FROM invoice_reconciliations
        WHERE id IN (
            SELECT id
            FROM (
                SELECT
                    id,
                    ROW_NUMBER() OVER (
                        PARTITION BY
                            organization_id,
                            invoice_id,
                            extraction_id
                        ORDER BY
                            performed_at DESC,
                            id DESC
                    ) AS row_number
                FROM invoice_reconciliations
            ) ranked
            WHERE row_number > 1
        )
        """
    )

    op.create_unique_constraint(
        "uq_invoice_reconciliations_org_invoice_extraction",
        "invoice_reconciliations",
        [
            "organization_id",
            "invoice_id",
            "extraction_id",
        ],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_invoice_reconciliations_org_invoice_extraction",
        "invoice_reconciliations",
        type_="unique",
    )