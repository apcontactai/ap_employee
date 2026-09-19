"""Add PostgreSQL tenant RLS and composite tenant relationships.

Revision ID: 0013_postgresql_tenant_rls
Revises: 0012_legal_entity_authority
"""

from alembic import op


revision = "0013_postgresql_tenant_rls"
down_revision = "0012_legal_entity_authority"
branch_labels = None
depends_on = None


TENANT_SETTING = "app.current_organization_id"

# These are current business/master-data tables that are never needed to
# discover an authenticated human or enumerate that human's memberships.
PROTECTED_TABLES = (
    "vendors",
    "invoices",
    "invoice_documents",
    "invoice_validations",
    "invoice_extractions",
    "invoice_reconciliations",
    "employees",
    "ap_work_items",
    "ap_tasks",
    "employee_actions",
    "ap_exceptions",
    "policies",
    "registrations",
)

PARENT_UNIQUES = (
    ("vendors", "uq_vendors_id_organization"),
    ("invoices", "uq_invoices_id_organization"),
    ("invoice_documents", "uq_invoice_documents_id_organization"),
    ("invoice_extractions", "uq_invoice_extractions_id_organization"),
    ("employees", "uq_employees_id_organization"),
    ("ap_work_items", "uq_ap_work_items_id_organization"),
    ("ap_tasks", "uq_ap_tasks_id_organization"),
)

# Historical migrations let PostgreSQL assign these conventional names.
LEGACY_FOREIGN_KEYS = (
    ("invoices", "invoices_vendor_id_fkey", "vendor_id", "vendors"),
    (
        "invoice_documents",
        "invoice_documents_invoice_id_fkey",
        "invoice_id",
        "invoices",
    ),
    (
        "invoice_validations",
        "invoice_validations_invoice_id_fkey",
        "invoice_id",
        "invoices",
    ),
    (
        "invoice_extractions",
        "invoice_extractions_invoice_id_fkey",
        "invoice_id",
        "invoices",
    ),
    (
        "invoice_extractions",
        "invoice_extractions_document_id_fkey",
        "document_id",
        "invoice_documents",
    ),
    (
        "invoice_reconciliations",
        "invoice_reconciliations_invoice_id_fkey",
        "invoice_id",
        "invoices",
    ),
    (
        "invoice_reconciliations",
        "invoice_reconciliations_extraction_id_fkey",
        "extraction_id",
        "invoice_extractions",
    ),
    (
        "ap_work_items",
        "ap_work_items_employee_id_fkey",
        "employee_id",
        "employees",
    ),
    (
        "ap_work_items",
        "ap_work_items_invoice_id_fkey",
        "invoice_id",
        "invoices",
    ),
    ("ap_tasks", "ap_tasks_work_item_id_fkey", "work_item_id", "ap_work_items"),
    ("ap_tasks", "ap_tasks_employee_id_fkey", "employee_id", "employees"),
    (
        "employee_actions",
        "employee_actions_employee_id_fkey",
        "employee_id",
        "employees",
    ),
    (
        "employee_actions",
        "employee_actions_work_item_id_fkey",
        "work_item_id",
        "ap_work_items",
    ),
    (
        "employee_actions",
        "employee_actions_task_id_fkey",
        "task_id",
        "ap_tasks",
    ),
    (
        "ap_exceptions",
        "ap_exceptions_work_item_id_fkey",
        "work_item_id",
        "ap_work_items",
    ),
    (
        "ap_exceptions",
        "ap_exceptions_invoice_id_fkey",
        "invoice_id",
        "invoices",
    ),
)

COMPOSITE_FOREIGN_KEYS = (
    ("invoices", "fk_invoices_vendor_organization", "vendor_id", "vendors"),
    (
        "invoice_documents",
        "fk_invoice_documents_invoice_organization",
        "invoice_id",
        "invoices",
    ),
    (
        "invoice_validations",
        "fk_invoice_validations_invoice_organization",
        "invoice_id",
        "invoices",
    ),
    (
        "invoice_extractions",
        "fk_invoice_extractions_invoice_organization",
        "invoice_id",
        "invoices",
    ),
    (
        "invoice_extractions",
        "fk_invoice_extractions_document_organization",
        "document_id",
        "invoice_documents",
    ),
    (
        "invoice_reconciliations",
        "fk_invoice_reconciliations_invoice_organization",
        "invoice_id",
        "invoices",
    ),
    (
        "invoice_reconciliations",
        "fk_invoice_reconciliations_extraction_organization",
        "extraction_id",
        "invoice_extractions",
    ),
    (
        "ap_work_items",
        "fk_ap_work_items_employee_organization",
        "employee_id",
        "employees",
    ),
    (
        "ap_work_items",
        "fk_ap_work_items_invoice_organization",
        "invoice_id",
        "invoices",
    ),
    (
        "ap_tasks",
        "fk_ap_tasks_work_item_organization",
        "work_item_id",
        "ap_work_items",
    ),
    (
        "ap_tasks",
        "fk_ap_tasks_employee_organization",
        "employee_id",
        "employees",
    ),
    (
        "employee_actions",
        "fk_employee_actions_employee_organization",
        "employee_id",
        "employees",
    ),
    (
        "employee_actions",
        "fk_employee_actions_work_item_organization",
        "work_item_id",
        "ap_work_items",
    ),
    (
        "employee_actions",
        "fk_employee_actions_task_organization",
        "task_id",
        "ap_tasks",
    ),
    (
        "ap_exceptions",
        "fk_ap_exceptions_work_item_organization",
        "work_item_id",
        "ap_work_items",
    ),
    (
        "ap_exceptions",
        "fk_ap_exceptions_invoice_organization",
        "invoice_id",
        "invoices",
    ),
)


def _require_postgresql() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            "0013_postgresql_tenant_rls must be executed against PostgreSQL."
        )


def _policy_name(table: str) -> str:
    return f"tenant_isolation_{table}"


def upgrade() -> None:
    _require_postgresql()

    # Existing rows are not rewritten. PostgreSQL validates these constraints
    # and aborts the migration if historical cross-tenant relationships exist.
    for table, constraint, _column, _parent in LEGACY_FOREIGN_KEYS:
        op.drop_constraint(constraint, table, type_="foreignkey")

    for table, constraint in PARENT_UNIQUES:
        op.create_unique_constraint(constraint, table, ["id", "organization_id"])

    for table, constraint, column, parent in COMPOSITE_FOREIGN_KEYS:
        op.create_foreign_key(
            constraint,
            table,
            parent,
            [column, "organization_id"],
            ["id", "organization_id"],
            ondelete="RESTRICT",
        )

    tenant_expression = (
        "organization_id = "
        f"NULLIF(current_setting('{TENANT_SETTING}', true), '')::uuid"
    )
    for table in PROTECTED_TABLES:
        op.execute(
            f'CREATE POLICY "{_policy_name(table)}" ON "{table}" '
            f"USING ({tenant_expression}) WITH CHECK ({tenant_expression})"
        )
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        # The current migration/runtime role owns today's tables. FORCE makes
        # RLS effective for that owner without introducing M1.6 role topology.
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')


def downgrade() -> None:
    _require_postgresql()

    for table in reversed(PROTECTED_TABLES):
        op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY "{_policy_name(table)}" ON "{table}"')

    for table, constraint, _column, _parent in reversed(COMPOSITE_FOREIGN_KEYS):
        op.drop_constraint(constraint, table, type_="foreignkey")

    for table, constraint, column, parent in LEGACY_FOREIGN_KEYS:
        op.create_foreign_key(
            constraint,
            table,
            parent,
            [column],
            ["id"],
            ondelete="RESTRICT",
        )

    for table, constraint in reversed(PARENT_UNIQUES):
        op.drop_constraint(constraint, table, type_="unique")
