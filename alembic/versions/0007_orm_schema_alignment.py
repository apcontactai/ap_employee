"""Align the audit column name without discarding financial evidence.

ORM enum lengths and JSON defaults now match the existing 0006 schema.
The organization/entity audit index is already created by historical 0001.
"""

from alembic import op
import sqlalchemy as sa


revision = "0007_orm_schema_alignment"
down_revision = "0006_employee_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "audit_events", "event_metadata", new_column_name="metadata",
        existing_type=sa.JSON(), existing_nullable=False,
    )


def downgrade() -> None:
    # Restore the old column name, retaining every row and historical index.
    op.alter_column(
        "audit_events", "metadata", new_column_name="event_metadata",
        existing_type=sa.JSON(), existing_nullable=False,
    )
