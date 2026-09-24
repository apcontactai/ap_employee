"""Evolve legacy invoice attachments into immutable document evidence.

Revision ID: 0015_m2_document_evidence
Revises: 0014_m2_invoice_versions
"""

from __future__ import annotations

from uuid import uuid4

from alembic import op
import sqlalchemy as sa


revision = "0015_m2_document_evidence"
down_revision = "0014_m2_invoice_versions"
branch_labels = None
depends_on = None


TENANT_SETTING = "app.current_organization_id"
MIGRATION_ROLE = "ap_employee_migration"
RUNTIME_ROLE = "ap_employee_user"


def _require_postgresql() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            "0015_m2_document_evidence must be executed against PostgreSQL."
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


def _organization_ids() -> list[object]:
    return list(
        op.get_bind().scalars(sa.text("SELECT id FROM organizations ORDER BY id"))
    )


def _assert_legacy_integrity() -> None:
    bind = op.get_bind()
    for organization_id in _organization_ids():
        _set_tenant(organization_id)
        invalid_document = bind.scalar(
            sa.text(
                "SELECT EXISTS ("
                " SELECT 1 FROM documents d "
                " WHERE d.organization_id=:organization_id "
                " AND (d.size_bytes < 0 "
                " OR length(trim(d.original_filename)) = 0 "
                " OR length(trim(d.storage_reference)) = 0)"
                ")"
            ),
            {"organization_id": organization_id},
        )
        mismatched_extraction = bind.scalar(
            sa.text(
                "SELECT EXISTS ("
                " SELECT 1 FROM invoice_extractions e "
                " JOIN documents d ON d.id=e.document_id "
                " AND d.organization_id=e.organization_id "
                " WHERE e.organization_id=:organization_id "
                " AND e.invoice_id IS DISTINCT FROM d.invoice_id"
                ")"
            ),
            {"organization_id": organization_id},
        )
        if invalid_document or mismatched_extraction:
            raise RuntimeError(
                "Legacy document evidence is structurally inconsistent; "
                "refusing to migrate it."
            )
    _clear_tenant()


def _backfill_document_links() -> None:
    bind = op.get_bind()
    for organization_id in _organization_ids():
        _set_tenant(organization_id)
        rows = bind.execute(
            sa.text(
                "SELECT id, invoice_id, organization_id, created_at "
                "FROM documents WHERE organization_id=:organization_id "
                "ORDER BY id"
            ),
            {"organization_id": organization_id},
        ).mappings()
        source_count = 0
        for row in rows:
            source_count += 1
            bind.execute(
                sa.text(
                    "INSERT INTO document_links ("
                    "id, organization_id, document_id, invoice_id, "
                    "created_by_actor_type, created_by_user_id, created_at"
                    ") VALUES ("
                    ":id, :organization_id, :document_id, :invoice_id, "
                    "NULL, NULL, :created_at)"
                ),
                {
                    "id": uuid4(),
                    "organization_id": row["organization_id"],
                    "document_id": row["id"],
                    "invoice_id": row["invoice_id"],
                    "created_at": row["created_at"],
                },
            )

        link_count = bind.scalar(
            sa.text(
                "SELECT count(*) FROM document_links "
                "WHERE organization_id=:organization_id"
            ),
            {"organization_id": organization_id},
        )
        exact_count = bind.scalar(
            sa.text(
                "SELECT count(*) FROM documents d "
                "JOIN document_links l ON l.document_id=d.id "
                "AND l.invoice_id=d.invoice_id "
                "AND l.organization_id=d.organization_id "
                "WHERE d.organization_id=:organization_id"
            ),
            {"organization_id": organization_id},
        )
        if source_count != link_count or source_count != exact_count:
            raise RuntimeError("Legacy document-link backfill verification failed.")
    _clear_tenant()


def _assert_downgrade_safe() -> None:
    bind = op.get_bind()
    for organization_id in _organization_ids():
        _set_tenant(organization_id)
        unsafe = bind.scalar(
            sa.text(
                "SELECT EXISTS ("
                " SELECT 1 FROM documents d "
                " WHERE d.organization_id=:organization_id "
                " AND (d.source <> 'LEGACY_UNKNOWN' "
                " OR d.security_status <> 'UNASSESSED' "
                " OR d.content_sha256 IS NOT NULL "
                " OR d.created_by_actor_type IS NOT NULL "
                " OR d.created_by_user_id IS NOT NULL)"
                ") OR EXISTS ("
                " SELECT 1 FROM document_links l "
                " JOIN documents d ON d.id=l.document_id "
                " AND d.organization_id=l.organization_id "
                " WHERE l.organization_id=:organization_id "
                " AND (l.created_by_actor_type IS NOT NULL "
                " OR l.created_by_user_id IS NOT NULL "
                " OR l.created_at IS DISTINCT FROM d.created_at)"
                ") OR EXISTS ("
                " SELECT 1 FROM documents d "
                " LEFT JOIN document_links l ON l.document_id=d.id "
                " AND l.organization_id=d.organization_id "
                " WHERE d.organization_id=:organization_id "
                " GROUP BY d.id HAVING count(l.id) <> 1"
                ")"
            ),
            {"organization_id": organization_id},
        )
        if unsafe:
            raise RuntimeError(
                "Refusing to downgrade 0015_m2_document_evidence because "
                "doing so would discard document evidence, provenance, "
                "integrity metadata, or association history."
            )
    _clear_tenant()


def _restore_direct_invoice_links() -> None:
    bind = op.get_bind()
    op.add_column("documents", sa.Column("invoice_id", sa.Uuid(), nullable=True))
    for organization_id in _organization_ids():
        _set_tenant(organization_id)
        bind.execute(
            sa.text(
                "UPDATE documents d SET invoice_id=l.invoice_id "
                "FROM document_links l "
                "WHERE d.id=l.document_id "
                "AND d.organization_id=l.organization_id "
                "AND d.organization_id=:organization_id"
            ),
            {"organization_id": organization_id},
        )
        missing = bind.scalar(
            sa.text(
                "SELECT count(*) FROM documents "
                "WHERE organization_id=:organization_id AND invoice_id IS NULL"
            ),
            {"organization_id": organization_id},
        )
        if missing:
            raise RuntimeError("Document downgrade link restoration failed.")
    _clear_tenant()
    op.alter_column("documents", "invoice_id", nullable=False)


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

    op.rename_table("invoice_documents", "documents")
    op.execute(
        "ALTER TABLE documents RENAME CONSTRAINT invoice_documents_pkey "
        "TO documents_pkey"
    )
    op.execute(
        "ALTER TABLE documents RENAME CONSTRAINT "
        "uq_invoice_documents_id_organization TO uq_documents_id_organization"
    )
    op.execute(
        "ALTER TABLE documents RENAME CONSTRAINT "
        "invoice_documents_storage_reference_key "
        "TO documents_storage_reference_key"
    )
    op.execute(
        "ALTER TABLE documents RENAME CONSTRAINT "
        "invoice_documents_organization_id_fkey "
        "TO documents_organization_id_fkey"
    )
    op.execute(
        "ALTER INDEX ix_invoice_documents_organization_id "
        "RENAME TO ix_documents_organization_id"
    )

    _assert_legacy_integrity()

    op.add_column("documents", sa.Column("content_sha256", sa.String(64)))
    op.add_column(
        "documents",
        sa.Column(
            "source",
            sa.String(32),
            server_default=sa.text("'LEGACY_UNKNOWN'"),
            nullable=False,
        ),
    )
    op.add_column(
        "documents",
        sa.Column(
            "security_status",
            sa.String(32),
            server_default=sa.text("'UNASSESSED'"),
            nullable=False,
        ),
    )
    op.add_column("documents", sa.Column("created_by_actor_type", sa.String(32)))
    op.add_column("documents", sa.Column("created_by_user_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_documents_created_by_user",
        "documents",
        "users",
        ["created_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_documents_size_nonnegative", "documents", "size_bytes >= 0"
    )
    op.create_check_constraint(
        "ck_documents_filename_nonempty",
        "documents",
        "length(trim(original_filename)) > 0",
    )
    op.create_check_constraint(
        "ck_documents_storage_reference_nonempty",
        "documents",
        "length(trim(storage_reference)) > 0",
    )
    op.create_check_constraint(
        "ck_documents_sha256_length_lowercase",
        "documents",
        "content_sha256 IS NULL OR "
        "(length(content_sha256) = 64 AND content_sha256 = lower(content_sha256))",
    )
    op.create_check_constraint(
        "ck_documents_sha256_hex",
        "documents",
        "content_sha256 IS NULL OR content_sha256 ~ '^[0-9a-f]{64}$'",
    )
    op.create_check_constraint(
        "ck_documents_source",
        "documents",
        "source IN ('MANUAL_UPLOAD', 'EMAIL', 'API_INTEGRATION', "
        "'LEGACY_UNKNOWN')",
    )
    op.create_check_constraint(
        "ck_documents_nonlegacy_hash",
        "documents",
        "source = 'LEGACY_UNKNOWN' OR content_sha256 IS NOT NULL",
    )
    op.create_check_constraint(
        "ck_documents_security_status",
        "documents",
        "security_status = 'UNASSESSED'",
    )
    op.create_check_constraint(
        "ck_documents_actor_type",
        "documents",
        "created_by_actor_type IS NULL OR created_by_actor_type IN "
        "('HUMAN', 'DETERMINISTIC_ENGINE', 'INTEGRATION', 'SYSTEM')",
    )
    op.create_check_constraint(
        "ck_documents_actor_user",
        "documents",
        "(created_by_actor_type = 'HUMAN' AND created_by_user_id IS NOT NULL) "
        "OR (created_by_actor_type IS DISTINCT FROM 'HUMAN' "
        "AND created_by_user_id IS NULL)",
    )
    op.create_index(
        "ix_documents_organization_sha256",
        "documents",
        ["organization_id", "content_sha256"],
    )

    op.create_table(
        "document_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_actor_type", sa.String(32)),
        sa.Column("created_by_user_id", sa.Uuid()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "id", "organization_id", name="uq_document_links_id_organization"
        ),
        sa.UniqueConstraint(
            "document_id",
            "invoice_id",
            "organization_id",
            name="uq_document_links_document_invoice_organization",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "organization_id"],
            ["documents.id", "documents.organization_id"],
            ondelete="RESTRICT",
            name="fk_document_links_document_organization",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id", "organization_id"],
            ["invoices.id", "invoices.organization_id"],
            ondelete="RESTRICT",
            name="fk_document_links_invoice_organization",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_document_links_created_by_user",
        ),
        sa.CheckConstraint(
            "created_by_actor_type IS NULL OR created_by_actor_type IN "
            "('HUMAN', 'DETERMINISTIC_ENGINE', 'INTEGRATION', 'SYSTEM')",
            name="ck_document_links_actor_type",
        ),
        sa.CheckConstraint(
            "(created_by_actor_type = 'HUMAN' AND created_by_user_id IS NOT NULL) "
            "OR (created_by_actor_type IS DISTINCT FROM 'HUMAN' "
            "AND created_by_user_id IS NULL)",
            name="ck_document_links_actor_user",
        ),
    )
    op.create_index(
        "ix_document_links_organization_invoice",
        "document_links",
        ["organization_id", "invoice_id"],
    )
    op.create_index(
        "ix_document_links_organization_document",
        "document_links",
        ["organization_id", "document_id"],
    )

    _backfill_document_links()

    op.drop_constraint(
        "fk_invoice_extractions_document_organization",
        "invoice_extractions",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_invoice_extractions_document_link",
        "invoice_extractions",
        "document_links",
        ["document_id", "invoice_id", "organization_id"],
        ["document_id", "invoice_id", "organization_id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint(
        "fk_invoice_documents_invoice_organization",
        "documents",
        type_="foreignkey",
    )
    op.drop_index("ix_invoice_documents_org_invoice", table_name="documents")
    op.drop_index("ix_invoice_documents_invoice_id", table_name="documents")
    op.drop_column("documents", "invoice_id")

    op.alter_column("documents", "source", server_default=None)
    op.alter_column("documents", "security_status", server_default=None)

    op.execute(
        'DROP POLICY "tenant_isolation_invoice_documents" ON "documents"'
    )
    _enable_tenant_rls("documents")
    op.execute(f'ALTER TABLE "documents" OWNER TO {MIGRATION_ROLE}')
    op.execute(f'ALTER TABLE "document_links" OWNER TO {MIGRATION_ROLE}')
    _enable_tenant_rls("document_links")

    op.execute(
        "REVOKE ALL PRIVILEGES ON TABLE documents, document_links "
        f"FROM {RUNTIME_ROLE}"
    )
    op.execute(
        "GRANT SELECT, INSERT ON TABLE documents, document_links "
        f"TO {RUNTIME_ROLE}"
    )


def downgrade() -> None:
    _require_postgresql()
    _assert_downgrade_safe()
    _restore_direct_invoice_links()

    op.drop_constraint(
        "fk_invoice_extractions_document_link",
        "invoice_extractions",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_invoice_extractions_document_organization",
        "invoice_extractions",
        "documents",
        ["document_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_invoice_documents_invoice_organization",
        "documents",
        "invoices",
        ["invoice_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_invoice_documents_invoice_id", "documents", ["invoice_id"]
    )
    op.create_index(
        "ix_invoice_documents_org_invoice",
        "documents",
        ["organization_id", "invoice_id"],
    )

    op.execute('ALTER TABLE "document_links" NO FORCE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "document_links" DISABLE ROW LEVEL SECURITY')
    op.execute(
        'DROP POLICY "tenant_isolation_document_links" ON "document_links"'
    )
    op.drop_table("document_links")

    op.drop_index("ix_documents_organization_sha256", table_name="documents")
    for constraint in (
        "ck_documents_actor_user",
        "ck_documents_actor_type",
        "ck_documents_security_status",
        "ck_documents_nonlegacy_hash",
        "ck_documents_source",
        "ck_documents_sha256_hex",
        "ck_documents_sha256_length_lowercase",
        "ck_documents_storage_reference_nonempty",
        "ck_documents_filename_nonempty",
        "ck_documents_size_nonnegative",
    ):
        op.drop_constraint(constraint, "documents", type_="check")
    op.drop_constraint(
        "fk_documents_created_by_user", "documents", type_="foreignkey"
    )
    op.drop_column("documents", "created_by_user_id")
    op.drop_column("documents", "created_by_actor_type")
    op.drop_column("documents", "security_status")
    op.drop_column("documents", "source")
    op.drop_column("documents", "content_sha256")

    op.execute(
        "ALTER POLICY tenant_isolation_documents ON documents "
        "RENAME TO tenant_isolation_invoice_documents"
    )
    op.execute(
        "ALTER INDEX ix_documents_organization_id "
        "RENAME TO ix_invoice_documents_organization_id"
    )
    op.execute(
        "ALTER TABLE documents RENAME CONSTRAINT documents_organization_id_fkey "
        "TO invoice_documents_organization_id_fkey"
    )
    op.execute(
        "ALTER TABLE documents RENAME CONSTRAINT documents_storage_reference_key "
        "TO invoice_documents_storage_reference_key"
    )
    op.execute(
        "ALTER TABLE documents RENAME CONSTRAINT uq_documents_id_organization "
        "TO uq_invoice_documents_id_organization"
    )
    op.execute(
        "ALTER TABLE documents RENAME CONSTRAINT documents_pkey "
        "TO invoice_documents_pkey"
    )
    op.rename_table("documents", "invoice_documents")
