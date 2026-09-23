"""Add the first M2 immutable invoice-version foundation.

Revision ID: 0014_m2_invoice_versions
Revises: 0013_postgresql_tenant_rls
"""

from __future__ import annotations

from uuid import uuid4

from alembic import op
import sqlalchemy as sa


revision = "0014_m2_invoice_versions"
down_revision = "0013_postgresql_tenant_rls"
branch_labels = None
depends_on = None


TENANT_SETTING = "app.current_organization_id"
MIGRATION_ROLE = "ap_employee_migration"
RUNTIME_ROLE = "ap_employee_user"
NEW_TABLES = ("invoice_versions", "invoice_line_versions")


def _require_postgresql() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            "0014_m2_invoice_versions must be executed against PostgreSQL."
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


def _backfill_initial_versions() -> None:
    bind = op.get_bind()
    organization_ids = list(
        bind.scalars(sa.text("SELECT id FROM organizations ORDER BY id"))
    )

    for organization_id in organization_ids:
        _set_tenant(organization_id)
        invoices = bind.execute(
            sa.text(
                "SELECT id, organization_id, vendor_id, invoice_number, "
                "invoice_date, currency, subtotal, tax, total, created_at "
                "FROM invoices "
                "WHERE organization_id = :organization_id "
                "ORDER BY id"
            ),
            {"organization_id": organization_id},
        ).mappings()

        source_count = 0
        for invoice in invoices:
            source_count += 1
            version_id = uuid4()
            bind.execute(
                sa.text(
                    "INSERT INTO invoice_versions ("
                    "id, organization_id, invoice_id, version_number, "
                    "supersedes_version_id, origin, vendor_id, invoice_number, "
                    "invoice_date, currency, subtotal, tax, total, "
                    "source_recorded_at, created_by_actor_type, "
                    "created_by_user_id, reason"
                    ") VALUES ("
                    ":id, :organization_id, :invoice_id, 1, NULL, "
                    "'LEGACY_BACKFILL', :vendor_id, :invoice_number, "
                    ":invoice_date, :currency, :subtotal, :tax, :total, "
                    ":source_recorded_at, 'SYSTEM', NULL, NULL"
                    ")"
                ),
                {
                    "id": version_id,
                    "organization_id": invoice["organization_id"],
                    "invoice_id": invoice["id"],
                    "vendor_id": invoice["vendor_id"],
                    "invoice_number": invoice["invoice_number"],
                    "invoice_date": invoice["invoice_date"],
                    "currency": invoice["currency"],
                    "subtotal": invoice["subtotal"],
                    "tax": invoice["tax"],
                    "total": invoice["total"],
                    "source_recorded_at": invoice["created_at"],
                },
            )
            updated = bind.execute(
                sa.text(
                    "UPDATE invoices SET current_version_id = :version_id "
                    "WHERE id = :invoice_id "
                    "AND organization_id = :organization_id "
                    "AND current_version_id IS NULL"
                ),
                {
                    "version_id": version_id,
                    "invoice_id": invoice["id"],
                    "organization_id": invoice["organization_id"],
                },
            )
            if updated.rowcount != 1:
                raise RuntimeError(
                    "Initial invoice-version backfill could not set exactly one "
                    "same-tenant current-version pointer."
                )

        version_count = bind.scalar(
            sa.text(
                "SELECT count(*) FROM invoice_versions "
                "WHERE organization_id = :organization_id "
                "AND origin = 'LEGACY_BACKFILL' "
                "AND version_number = 1"
            ),
            {"organization_id": organization_id},
        )
        pointer_count = bind.scalar(
            sa.text(
                "SELECT count(*) FROM invoices "
                "WHERE organization_id = :organization_id "
                "AND current_version_id IS NOT NULL"
            ),
            {"organization_id": organization_id},
        )
        if source_count != version_count or source_count != pointer_count:
            raise RuntimeError(
                "Initial invoice-version backfill count verification failed."
            )

    _clear_tenant()


def _assert_downgrade_safe() -> None:
    bind = op.get_bind()
    organization_ids = list(
        bind.scalars(sa.text("SELECT id FROM organizations ORDER BY id"))
    )

    for organization_id in organization_ids:
        _set_tenant(organization_id)
        unsafe = bind.scalar(
            sa.text(
                "SELECT EXISTS ("
                "  SELECT 1 FROM invoices i "
                "  WHERE i.organization_id = :organization_id "
                "    AND (i.legal_entity_id IS NOT NULL OR i.row_version <> 1)"
                ") OR EXISTS ("
                "  SELECT 1 FROM invoice_line_versions l "
                "  WHERE l.organization_id = :organization_id"
                ") OR EXISTS ("
                "  SELECT 1 FROM invoice_versions v "
                "  JOIN invoices i "
                "    ON i.id = v.invoice_id "
                "   AND i.organization_id = v.organization_id "
                "  WHERE v.organization_id = :organization_id "
                "    AND (v.version_number <> 1 "
                "      OR v.origin <> 'LEGACY_BACKFILL' "
                "      OR v.supersedes_version_id IS NOT NULL "
                "      OR v.created_by_actor_type <> 'SYSTEM' "
                "      OR v.created_by_user_id IS NOT NULL "
                "      OR v.reason IS NOT NULL "
                "      OR v.source_recorded_at IS DISTINCT FROM i.created_at "
                "      OR v.vendor_id IS DISTINCT FROM i.vendor_id "
                "      OR v.invoice_number IS DISTINCT FROM i.invoice_number "
                "      OR v.invoice_date IS DISTINCT FROM i.invoice_date "
                "      OR v.currency IS DISTINCT FROM i.currency "
                "      OR v.subtotal IS DISTINCT FROM i.subtotal "
                "      OR v.tax IS DISTINCT FROM i.tax "
                "      OR v.total IS DISTINCT FROM i.total "
                "      OR i.current_version_id IS DISTINCT FROM v.id)"
                ") OR EXISTS ("
                "  SELECT 1 FROM invoice_versions v "
                "  WHERE v.organization_id = :organization_id "
                "  GROUP BY v.invoice_id "
                "  HAVING count(*) <> 1"
                ")"
            ),
            {"organization_id": organization_id},
        )
        if unsafe:
            raise RuntimeError(
                "Refusing to downgrade 0014_m2_invoice_versions because doing "
                "so would discard authoritative invoice-version, line, "
                "legal-entity, or concurrency history."
            )

    _clear_tenant()


def _enable_tenant_rls(table: str) -> None:
    tenant_expression = (
        "organization_id = "
        f"NULLIF(current_setting('{TENANT_SETTING}', true), '')::uuid"
    )
    op.execute(
        f'CREATE POLICY "tenant_isolation_{table}" ON "{table}" '
        f"USING ({tenant_expression}) WITH CHECK ({tenant_expression})"
    )
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')


def upgrade() -> None:
    _require_postgresql()

    op.add_column("invoices", sa.Column("legal_entity_id", sa.Uuid(), nullable=True))
    op.add_column("invoices", sa.Column("current_version_id", sa.Uuid(), nullable=True))
    op.add_column(
        "invoices",
        sa.Column(
            "row_version",
            sa.BigInteger(),
            server_default=sa.text("1"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_invoices_row_version_positive", "invoices", "row_version >= 1"
    )
    op.create_foreign_key(
        "fk_invoices_legal_entity_organization",
        "invoices",
        "legal_entities",
        ["legal_entity_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_invoices_organization_legal_entity",
        "invoices",
        ["organization_id", "legal_entity_id"],
    )

    op.create_table(
        "invoice_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("supersedes_version_id", sa.Uuid(), nullable=True),
        sa.Column("origin", sa.String(32), nullable=False),
        sa.Column("vendor_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_number", sa.String(128), nullable=True),
        sa.Column("invoice_date", sa.Date(), nullable=True),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("subtotal", sa.Numeric(18, 2), nullable=True),
        sa.Column("tax", sa.Numeric(18, 2), nullable=True),
        sa.Column("total", sa.Numeric(18, 2), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("source_recorded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_actor_type", sa.String(32), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(2000), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "id", "organization_id", name="uq_invoice_versions_id_organization"
        ),
        sa.UniqueConstraint(
            "id",
            "invoice_id",
            "organization_id",
            name="uq_invoice_versions_id_invoice_organization",
        ),
        sa.UniqueConstraint(
            "invoice_id",
            "organization_id",
            "version_number",
            name="uq_invoice_versions_invoice_organization_number",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id", "organization_id"],
            ["invoices.id", "invoices.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_versions_invoice_organization",
        ),
        sa.ForeignKeyConstraint(
            ["vendor_id", "organization_id"],
            ["vendors.id", "vendors.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_versions_vendor_organization",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_version_id", "invoice_id", "organization_id"],
            [
                "invoice_versions.id",
                "invoice_versions.invoice_id",
                "invoice_versions.organization_id",
            ],
            ondelete="RESTRICT",
            name="fk_invoice_versions_supersedes_same_invoice",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "version_number >= 1", name="ck_invoice_versions_number_positive"
        ),
        sa.CheckConstraint(
            "origin IN ('LEGACY_BACKFILL', 'DIRECT_ENTRY', "
            "'HUMAN_CORRECTION', 'PROMOTION')",
            name="ck_invoice_versions_origin",
        ),
        sa.CheckConstraint(
            "created_by_actor_type IN ('HUMAN', 'DETERMINISTIC_ENGINE', "
            "'INTEGRATION', 'SYSTEM')",
            name="ck_invoice_versions_actor_type",
        ),
        sa.CheckConstraint(
            "currency IS NULL OR length(trim(currency)) > 0",
            name="ck_invoice_versions_currency_nonempty",
        ),
        sa.CheckConstraint(
            "reason IS NULL OR length(trim(reason)) > 0",
            name="ck_invoice_versions_reason_nonempty",
        ),
        sa.CheckConstraint(
            "origin <> 'HUMAN_CORRECTION' OR "
            "(created_by_actor_type = 'HUMAN' "
            "AND created_by_user_id IS NOT NULL "
            "AND reason IS NOT NULL)",
            name="ck_invoice_versions_human_correction_attribution",
        ),
        sa.CheckConstraint(
            "origin <> 'LEGACY_BACKFILL' OR "
            "(created_by_actor_type = 'SYSTEM' "
            "AND created_by_user_id IS NULL "
            "AND supersedes_version_id IS NULL)",
            name="ck_invoice_versions_legacy_backfill_provenance",
        ),
    )
    op.create_index(
        "ix_invoice_versions_organization_id",
        "invoice_versions",
        ["organization_id"],
    )
    op.create_index(
        "ix_invoice_versions_organization_vendor",
        "invoice_versions",
        ["organization_id", "vendor_id"],
    )
    op.create_index(
        "ix_invoice_versions_supersedes_version_id",
        "invoice_versions",
        ["supersedes_version_id"],
    )

    op.create_table(
        "invoice_line_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_version_id", sa.Uuid(), nullable=False),
        sa.Column("line_position", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(2000), nullable=True),
        sa.Column("item_reference", sa.String(255), nullable=True),
        sa.Column("hsn_sac", sa.String(32), nullable=True),
        sa.Column("quantity", sa.Numeric(20, 6), nullable=True),
        sa.Column("unit", sa.String(64), nullable=True),
        sa.Column("unit_price", sa.Numeric(20, 6), nullable=True),
        sa.Column("discount_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("taxable_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("tax_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("line_total", sa.Numeric(18, 2), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "id",
            "organization_id",
            name="uq_invoice_line_versions_id_organization",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "invoice_version_id",
            "line_position",
            name="uq_invoice_line_versions_version_position",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_version_id", "organization_id"],
            ["invoice_versions.id", "invoice_versions.organization_id"],
            ondelete="RESTRICT",
            name="fk_invoice_line_versions_version_organization",
        ),
        sa.CheckConstraint(
            "line_position >= 1",
            name="ck_invoice_line_versions_position_positive",
        ),
        sa.CheckConstraint(
            "description IS NULL OR length(trim(description)) > 0",
            name="ck_invoice_line_versions_description_nonempty",
        ),
        sa.CheckConstraint(
            "item_reference IS NULL OR length(trim(item_reference)) > 0",
            name="ck_invoice_line_versions_item_reference_nonempty",
        ),
        sa.CheckConstraint(
            "hsn_sac IS NULL OR length(trim(hsn_sac)) > 0",
            name="ck_invoice_line_versions_hsn_sac_nonempty",
        ),
        sa.CheckConstraint(
            "unit IS NULL OR length(trim(unit)) > 0",
            name="ck_invoice_line_versions_unit_nonempty",
        ),
    )

    _backfill_initial_versions()

    op.create_foreign_key(
        "fk_invoices_current_version_same_invoice",
        "invoices",
        "invoice_versions",
        ["current_version_id", "id", "organization_id"],
        ["id", "invoice_id", "organization_id"],
        ondelete="RESTRICT",
    )

    for table in NEW_TABLES:
        op.execute(f'ALTER TABLE "{table}" OWNER TO {MIGRATION_ROLE}')
        _enable_tenant_rls(table)

    op.execute(
        "REVOKE ALL PRIVILEGES ON TABLE "
        "invoice_versions, invoice_line_versions FROM ap_employee_user"
    )
    op.execute(
        "GRANT SELECT, INSERT ON TABLE "
        "invoice_versions, invoice_line_versions TO ap_employee_user"
    )


def downgrade() -> None:
    _require_postgresql()
    _assert_downgrade_safe()

    op.drop_constraint(
        "fk_invoices_current_version_same_invoice",
        "invoices",
        type_="foreignkey",
    )
    for table in reversed(NEW_TABLES):
        op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY "tenant_isolation_{table}" ON "{table}"')

    op.drop_table("invoice_line_versions")
    op.drop_table("invoice_versions")
    op.drop_index("ix_invoices_organization_legal_entity", table_name="invoices")
    op.drop_constraint(
        "fk_invoices_legal_entity_organization",
        "invoices",
        type_="foreignkey",
    )
    op.drop_constraint(
        "ck_invoices_row_version_positive", "invoices", type_="check"
    )
    op.drop_column("invoices", "row_version")
    op.drop_column("invoices", "current_version_id")
    op.drop_column("invoices", "legal_entity_id")
