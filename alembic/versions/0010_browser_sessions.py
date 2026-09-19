"""Add durable server-managed browser sessions."""

from alembic import op
import sqlalchemy as sa


revision = "0010_browser_sessions"
down_revision = "0009_rbac_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "browser_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_digest", sa.String(64), nullable=False),
        sa.Column("csrf_token_digest", sa.String(64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("token_digest"),
        sa.CheckConstraint(
            "length(token_digest) = 64",
            name="ck_browser_sessions_token_digest_length",
        ),
        sa.CheckConstraint(
            "csrf_token_digest IS NULL OR length(csrf_token_digest) = 64",
            name="ck_browser_sessions_csrf_digest_length",
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_browser_sessions_expiry_after_creation",
        ),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= created_at",
            name="ck_browser_sessions_revocation_after_creation",
        ),
    )
    op.create_index(
        "ix_browser_sessions_user_id", "browser_sessions", ["user_id"]
    )
    op.create_index(
        "ix_browser_sessions_expires_at", "browser_sessions", ["expires_at"]
    )


def downgrade() -> None:
    # Downgrade removes only server-managed sessions introduced here. Existing
    # users, identities, memberships, RBAC grants and business data survive.
    op.drop_table("browser_sessions")
