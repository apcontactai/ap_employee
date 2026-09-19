"""Add short-lived OIDC browser login transactions."""

from alembic import op
import sqlalchemy as sa


revision = "0011_oidc_login_transactions"
down_revision = "0010_browser_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "oidc_login_transactions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("state_digest", sa.String(64), nullable=False),
        sa.Column("browser_correlation_digest", sa.String(64), nullable=False),
        sa.Column("nonce_digest", sa.String(64), nullable=False),
        sa.Column("pkce_verifier_ciphertext", sa.String(512), nullable=False),
        sa.Column("return_path", sa.String(2048), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("state_digest"),
        sa.CheckConstraint(
            "length(state_digest) = 64", name="ck_oidc_login_state_digest_length"
        ),
        sa.CheckConstraint(
            "length(browser_correlation_digest) = 64",
            name="ck_oidc_login_correlation_digest_length",
        ),
        sa.CheckConstraint(
            "length(nonce_digest) = 64", name="ck_oidc_login_nonce_digest_length"
        ),
        sa.CheckConstraint(
            "length(pkce_verifier_ciphertext) > 0",
            name="ck_oidc_login_pkce_ciphertext_nonempty",
        ),
        sa.CheckConstraint(
            "length(return_path) > 0", name="ck_oidc_login_return_path_nonempty"
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name="ck_oidc_login_expiry_after_creation"
        ),
        sa.CheckConstraint(
            "consumed_at IS NULL OR consumed_at >= created_at",
            name="ck_oidc_login_consumption_after_creation",
        ),
    )
    op.create_index(
        "ix_oidc_login_transactions_expires_at",
        "oidc_login_transactions",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_table("oidc_login_transactions")
