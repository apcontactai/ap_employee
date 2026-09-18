"""Organization RBAC; seed the application catalog without assigning authority."""
from uuid import NAMESPACE_URL, uuid5

from alembic import op
import sqlalchemy as sa

revision = "0009_rbac_foundation"
down_revision = "0008_identity_membership"
branch_labels = None
depends_on = None

# Historical snapshot: future catalog changes require their own migration.
PERMISSION_CODES = (
    "vendor.read", "vendor.create", "invoice.read", "invoice.create", "invoice.correct",
    "invoice.process", "invoice.review", "invoice.complete", "document.read",
    "document.upload", "approval.decide",
)


def timestamps():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    with op.batch_alter_table("organization_memberships") as batch:
        batch.create_unique_constraint("uq_memberships_id_organization", ["id", "organization_id"])
    op.create_table(
        "permissions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(100), nullable=False),
        *timestamps(), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_permissions_code"),
        sa.CheckConstraint("length(trim(code)) > 0", name="ck_permissions_code_nonempty"),
    )
    op.create_table(
        "roles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(100), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        *timestamps(), sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("organization_id", "key", name="uq_roles_organization_key"),
        sa.UniqueConstraint("id", "organization_id", name="uq_roles_id_organization"),
        sa.CheckConstraint("length(trim(key)) > 0", name="ck_roles_key_nonempty"),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_roles_name_nonempty"),
    )
    op.create_index("ix_roles_organization_id", "roles", ["organization_id"])
    op.create_table(
        "role_permissions",
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("permission_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("role_id", "permission_id"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["permission_id"], ["permissions.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_role_permissions_permission_id", "role_permissions", ["permission_id"])
    op.create_table(
        "membership_role_assignments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        *timestamps(), sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["membership_id", "organization_id"],
            ["organization_memberships.id", "organization_memberships.organization_id"],
            ondelete="RESTRICT", name="fk_assignments_membership_organization"),
        sa.ForeignKeyConstraint(["role_id", "organization_id"], ["roles.id", "roles.organization_id"],
            ondelete="RESTRICT", name="fk_assignments_role_organization"),
        sa.UniqueConstraint("membership_id", "role_id", name="uq_assignments_membership_role"),
    )
    for column in ("organization_id", "membership_id", "role_id"):
        op.create_index(f"ix_membership_role_assignments_{column}", "membership_role_assignments", [column])
    permissions = sa.table("permissions", sa.column("id", sa.Uuid()), sa.column("code", sa.String(100)))
    op.bulk_insert(permissions, [
        {"id": uuid5(NAMESPACE_URL, f"ap_employee.permission:{code}"), "code": code}
        for code in PERMISSION_CODES
    ])


def downgrade() -> None:
    # RBAC configuration is deleted; export grants before downgrade. Existing
    # users, memberships, external identities and business/audit data survive.
    op.drop_table("membership_role_assignments")
    op.drop_table("role_permissions")
    op.drop_table("roles")
    op.drop_table("permissions")
    with op.batch_alter_table("organization_memberships") as batch:
        batch.drop_constraint("uq_memberships_id_organization", type_="unique")
