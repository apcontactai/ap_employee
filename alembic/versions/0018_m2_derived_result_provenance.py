"""Bind derived results to invoice versions and preserve reconciliation runs.

Revision ID: 0018_m2_derived_result_provenance
Revises: 0017_m2_candidate_promotion_provenance
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0018_m2_derived_result_provenance"
down_revision = "0017_m2_candidate_promotion_provenance"
branch_labels = None
depends_on = None


TENANT_SETTING = "app.current_organization_id"
RUNTIME_ROLE = "ap_employee_user"


def _require_postgresql() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            "0018_m2_derived_result_provenance must be executed against PostgreSQL."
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


def _assert_existing_reconciliations_link_to_same_invoice() -> None:
    bind = op.get_bind()
    try:
        for organization_id in _organization_ids():
            _set_tenant(organization_id)
            if bind.scalar(
                sa.text(
                    "SELECT EXISTS ("
                    " SELECT 1 FROM invoice_reconciliations r"
                    " LEFT JOIN invoice_extractions e"
                    " ON e.id=r.extraction_id"
                    " AND e.invoice_id=r.invoice_id"
                    " AND e.organization_id=r.organization_id"
                    " WHERE r.organization_id=:organization_id AND e.id IS NULL"
                    ")"
                ),
                {"organization_id": organization_id},
            ):
                raise RuntimeError(
                    "Refusing to upgrade 0018_m2_derived_result_provenance "
                    "because an existing reconciliation links to an extraction "
                    "outside its invoice."
                )
    finally:
        _clear_tenant()


def _assert_downgrade_safe() -> None:
    bind = op.get_bind()
    try:
        for organization_id in _organization_ids():
            _set_tenant(organization_id)
            parameters = {"organization_id": organization_id}
            for table in ("invoice_validations", "invoice_reconciliations"):
                if bind.scalar(
                    sa.text(
                        f"SELECT EXISTS (SELECT 1 FROM {table} "
                        "WHERE organization_id=:organization_id "
                        "AND source_invoice_version_id IS NOT NULL)"
                    ),
                    parameters,
                ):
                    raise RuntimeError(
                        "Refusing to downgrade 0018_m2_derived_result_provenance "
                        "because doing so would discard derived-result provenance."
                    )
            if bind.scalar(
                sa.text(
                    "SELECT EXISTS ("
                    " SELECT 1 FROM invoice_reconciliations"
                    " WHERE organization_id=:organization_id"
                    " GROUP BY invoice_id, extraction_id HAVING count(*) > 1"
                    ")"
                ),
                parameters,
            ):
                raise RuntimeError(
                    "Refusing to downgrade 0018_m2_derived_result_provenance "
                    "because multiple reconciliation runs cannot map to the "
                    "old one-row-per-extraction constraint."
                )
    finally:
        _clear_tenant()


def upgrade() -> None:
    _require_postgresql()
    _assert_existing_reconciliations_link_to_same_invoice()

    op.add_column(
        "invoice_validations",
        sa.Column("source_invoice_version_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "invoice_reconciliations",
        sa.Column("source_invoice_version_id", sa.Uuid(), nullable=True),
    )
    for table in ("invoice_validations", "invoice_reconciliations"):
        op.create_foreign_key(
            f"fk_{table}_source_version_same_invoice",
            table,
            "invoice_versions",
            ["source_invoice_version_id", "invoice_id", "organization_id"],
            ["id", "invoice_id", "organization_id"],
            ondelete="RESTRICT",
        )

    op.drop_constraint(
        "fk_invoice_reconciliations_extraction_organization",
        "invoice_reconciliations",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_invoice_reconciliations_extraction_same_invoice",
        "invoice_reconciliations",
        "invoice_extractions",
        ["extraction_id", "invoice_id", "organization_id"],
        ["id", "invoice_id", "organization_id"],
        ondelete="RESTRICT",
    )
    op.drop_constraint(
        "uq_invoice_reconciliations_org_invoice_extraction",
        "invoice_reconciliations",
        type_="unique",
    )
    op.create_index(
        "ix_invoice_reconciliations_org_invoice_extraction_latest",
        "invoice_reconciliations",
        [
            "organization_id",
            "invoice_id",
            "extraction_id",
            sa.text("performed_at DESC"),
            sa.text("id DESC"),
        ],
    )
    op.execute(
        f"REVOKE UPDATE ON TABLE invoice_reconciliations FROM {RUNTIME_ROLE}"
    )


def downgrade() -> None:
    _require_postgresql()
    _assert_downgrade_safe()

    op.drop_index(
        "ix_invoice_reconciliations_org_invoice_extraction_latest",
        table_name="invoice_reconciliations",
    )
    op.create_unique_constraint(
        "uq_invoice_reconciliations_org_invoice_extraction",
        "invoice_reconciliations",
        ["organization_id", "invoice_id", "extraction_id"],
    )
    op.drop_constraint(
        "fk_invoice_reconciliations_extraction_same_invoice",
        "invoice_reconciliations",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_invoice_reconciliations_extraction_organization",
        "invoice_reconciliations",
        "invoice_extractions",
        ["extraction_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )
    for table in ("invoice_reconciliations", "invoice_validations"):
        op.drop_constraint(
            f"fk_{table}_source_version_same_invoice",
            table,
            type_="foreignkey",
        )
        op.drop_column(table, "source_invoice_version_id")
