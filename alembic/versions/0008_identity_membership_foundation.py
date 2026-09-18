"""Add explicit human memberships and provider-neutral identity bindings."""

from alembic import op
import sqlalchemy as sa

# Keep the revision identifier within Alembic's VARCHAR(32) version column.
revision = "0008_identity_membership"
down_revision = "0007_orm_schema_alignment"
branch_labels = None
depends_on = None


def timestamps():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "organization_memberships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Enum("ACTIVE", "INACTIVE", name="membership_status",
                                  native_enum=False, create_constraint=True, length=20), nullable=False),
        *timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("user_id", "organization_id", name="uq_memberships_user_organization"),
    )
    op.create_index("ix_organization_memberships_organization_id", "organization_memberships", ["organization_id"])
    op.create_index("ix_organization_memberships_user_id", "organization_memberships", ["user_id"])
    op.create_table(
        "external_human_identities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("issuer", sa.String(512), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        *timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("issuer", "subject", name="uq_external_human_identity_issuer_subject"),
    )
    op.create_index("ix_external_human_identities_user_id", "external_human_identities", ["user_id"])
    # One membership per existing user. Reusing its UUID in a separate table
    # avoids extension/provider dependencies and leaves every user untouched.
    users = sa.table("users", sa.column("id", sa.Uuid()), sa.column("organization_id", sa.Uuid()))
    memberships = sa.table("organization_memberships", sa.column("id", sa.Uuid()),
                           sa.column("user_id", sa.Uuid()), sa.column("organization_id", sa.Uuid()),
                           sa.column("status", sa.String(20)))
    op.execute(memberships.insert().from_select(
        ["id", "user_id", "organization_id", "status"],
        sa.select(users.c.id, users.c.id, users.c.organization_id, sa.literal("ACTIVE")),
    ))


def downgrade() -> None:
    # Removes only the structures/data introduced by this revision. Operators
    # must export later identity/membership additions before downgrading.
    op.drop_table("external_human_identities")
    op.drop_table("organization_memberships")
