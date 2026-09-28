"""Add durable candidate-promotion provenance.

Revision ID: 0017_m2_candidate_promotion_provenance
Revises: 0016_m2_immutable_extraction_attempts
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0017_m2_candidate_promotion_provenance"
down_revision = "0016_m2_immutable_extraction_attempts"
branch_labels = None
depends_on = None


TENANT_SETTING = "app.current_organization_id"


def _require_postgresql() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            "0017_m2_candidate_promotion_provenance must be executed against PostgreSQL."
        )


def _organization_ids() -> list[object]:
    return list(
        op.get_bind().scalars(sa.text("SELECT id FROM organizations ORDER BY id"))
    )


def _set_tenant(organization_id: object) -> None:
    op.get_bind().execute(
        sa.text("SELECT set_config(:setting_name, :organization_id, true)"),
        {
            "setting_name": TENANT_SETTING,
            "organization_id": str(organization_id),
        },
    )


def _clear_tenant() -> None:
    op.get_bind().execute(
        sa.text("SELECT set_config(:setting_name, '', true)"),
        {"setting_name": TENANT_SETTING},
    )


def _assert_no_unprovenanced_promotions() -> None:
    bind = op.get_bind()
    try:
        for organization_id in _organization_ids():
            _set_tenant(organization_id)
            if bind.scalar(
                sa.text(
                    "SELECT EXISTS ("
                    " SELECT 1 FROM invoice_versions"
                    " WHERE organization_id=:organization_id"
                    " AND origin='PROMOTION'"
                    ")"
                ),
                {"organization_id": organization_id},
            ):
                raise RuntimeError(
                    "Refusing to upgrade 0017_m2_candidate_promotion_provenance "
                    "because an existing PROMOTION version has no provable "
                    "source extraction."
                )
    finally:
        _clear_tenant()


def _assert_downgrade_safe() -> None:
    bind = op.get_bind()
    try:
        for organization_id in _organization_ids():
            _set_tenant(organization_id)
            if bind.scalar(
                sa.text(
                    "SELECT EXISTS ("
                    " SELECT 1 FROM invoice_versions"
                    " WHERE organization_id=:organization_id"
                    " AND (origin='PROMOTION' OR source_extraction_id IS NOT NULL)"
                    ")"
                ),
                {"organization_id": organization_id},
            ):
                raise RuntimeError(
                    "Refusing to downgrade 0017_m2_candidate_promotion_provenance "
                    "because doing so would discard candidate-promotion provenance."
                )
    finally:
        _clear_tenant()


def upgrade() -> None:
    _require_postgresql()
    _assert_no_unprovenanced_promotions()

    op.create_unique_constraint(
        "uq_invoice_extractions_id_invoice_organization",
        "invoice_extractions",
        ["id", "invoice_id", "organization_id"],
    )
    op.add_column(
        "invoice_versions",
        sa.Column("source_extraction_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_invoice_versions_source_extraction_same_invoice",
        "invoice_versions",
        "invoice_extractions",
        ["source_extraction_id", "invoice_id", "organization_id"],
        ["id", "invoice_id", "organization_id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_invoice_versions_source_extraction_id",
        "invoice_versions",
        ["source_extraction_id"],
    )
    op.create_check_constraint(
        "ck_invoice_versions_promotion_provenance",
        "invoice_versions",
        "(origin='PROMOTION' AND source_extraction_id IS NOT NULL "
        "AND supersedes_version_id IS NOT NULL "
        "AND created_by_actor_type='HUMAN' "
        "AND created_by_user_id IS NOT NULL "
        "AND reason IS NOT NULL "
        "AND source_recorded_at IS NULL) "
        "OR (origin<>'PROMOTION' AND source_extraction_id IS NULL)",
    )


def downgrade() -> None:
    _require_postgresql()
    _assert_downgrade_safe()

    op.drop_constraint(
        "ck_invoice_versions_promotion_provenance",
        "invoice_versions",
        type_="check",
    )
    op.drop_constraint(
        "uq_invoice_versions_source_extraction_id",
        "invoice_versions",
        type_="unique",
    )
    op.drop_constraint(
        "fk_invoice_versions_source_extraction_same_invoice",
        "invoice_versions",
        type_="foreignkey",
    )
    op.drop_column("invoice_versions", "source_extraction_id")
    op.drop_constraint(
        "uq_invoice_extractions_id_invoice_organization",
        "invoice_extractions",
        type_="unique",
    )
