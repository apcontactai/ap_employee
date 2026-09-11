"""Add invoice extraction table.

Revision ID: 0002_add_invoice_extraction
Revises: 0001_initial_ap_foundation
Create Date: 2026-09-09
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "0002_add_invoice_extraction"
down_revision: str | None = "0001_initial_ap_foundation"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


extraction_status = sa.Enum(
    "PENDING",
    "PROCESSING",
    "COMPLETED",
    "FAILED",
    name="extraction_status",
)


def upgrade() -> None:
    op.create_table(
        "invoice_extractions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("status", extraction_status, nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=True),
        sa.Column("model_name", sa.String(length=100), nullable=True),
        sa.Column("extracted_data", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.String(length=1024), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["invoice_documents.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_invoice_extractions_organization_id", "invoice_extractions", ["organization_id"], unique=False)
    op.create_index("ix_invoice_extractions_invoice_id", "invoice_extractions", ["invoice_id"], unique=False)
    op.create_index("ix_invoice_extractions_document_id", "invoice_extractions", ["document_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_invoice_extractions_document_id", table_name="invoice_extractions")
    op.drop_index("ix_invoice_extractions_invoice_id", table_name="invoice_extractions")
    op.drop_index("ix_invoice_extractions_organization_id", table_name="invoice_extractions")
    op.drop_table("invoice_extractions")
    extraction_status.drop(op.get_bind(), checkfirst=True)
