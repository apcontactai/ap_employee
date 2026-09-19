"""Add legal entities, registrations, and explicit membership entity scope."""

from alembic import op
import sqlalchemy as sa


revision = "0012_legal_entity_authority"
down_revision = "0011_oidc_login_transactions"
branch_labels = None
depends_on = None


def timestamps():
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "legal_entities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "ACTIVE",
                "INACTIVE",
                name="legal_entity_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        *timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="RESTRICT"
        ),
        sa.UniqueConstraint(
            "id", "organization_id", name="uq_legal_entities_id_organization"
        ),
        sa.UniqueConstraint(
            "organization_id", "name", name="uq_legal_entities_organization_name"
        ),
        sa.CheckConstraint(
            "length(trim(name)) > 0", name="ck_legal_entities_name_nonempty"
        ),
    )
    op.create_index(
        "ix_legal_entities_organization_id", "legal_entities", ["organization_id"]
    )

    op.create_table(
        "registrations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("legal_entity_id", sa.Uuid(), nullable=False),
        sa.Column("registration_type", sa.String(100), nullable=False),
        sa.Column("identifier", sa.String(255), nullable=False),
        sa.Column("jurisdiction_code", sa.String(32), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "ACTIVE",
                "INACTIVE",
                name="registration_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        *timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["legal_entity_id", "organization_id"],
            ["legal_entities.id", "legal_entities.organization_id"],
            ondelete="RESTRICT",
            name="fk_registrations_legal_entity_organization",
        ),
        sa.UniqueConstraint(
            "legal_entity_id",
            "registration_type",
            "identifier",
            name="uq_registrations_entity_type_identifier",
        ),
        sa.CheckConstraint(
            "length(trim(registration_type)) > 0",
            name="ck_registrations_type_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(identifier)) > 0",
            name="ck_registrations_identifier_nonempty",
        ),
        sa.CheckConstraint(
            "jurisdiction_code IS NULL OR length(trim(jurisdiction_code)) > 0",
            name="ck_registrations_jurisdiction_nonempty",
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from",
            name="ck_registrations_valid_period",
        ),
    )
    op.create_index(
        "ix_registrations_organization_id", "registrations", ["organization_id"]
    )
    op.create_index(
        "ix_registrations_legal_entity_id", "registrations", ["legal_entity_id"]
    )

    op.create_table(
        "membership_legal_entity_scopes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("legal_entity_id", sa.Uuid(), nullable=False),
        *timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["membership_id", "organization_id"],
            ["organization_memberships.id", "organization_memberships.organization_id"],
            ondelete="RESTRICT",
            name="fk_legal_entity_scopes_membership_organization",
        ),
        sa.ForeignKeyConstraint(
            ["legal_entity_id", "organization_id"],
            ["legal_entities.id", "legal_entities.organization_id"],
            ondelete="RESTRICT",
            name="fk_legal_entity_scopes_entity_organization",
        ),
        sa.UniqueConstraint(
            "membership_id",
            "legal_entity_id",
            name="uq_legal_entity_scopes_membership_entity",
        ),
    )
    for column in ("organization_id", "membership_id", "legal_entity_id"):
        op.create_index(
            f"ix_membership_legal_entity_scopes_{column}",
            "membership_legal_entity_scopes",
            [column],
        )


def downgrade() -> None:
    # Scope/configuration added in this revision is removed in dependency order.
    # Existing organization, membership, RBAC, identity, and AP records survive.
    op.drop_table("membership_legal_entity_scopes")
    op.drop_table("registrations")
    op.drop_table("legal_entities")
