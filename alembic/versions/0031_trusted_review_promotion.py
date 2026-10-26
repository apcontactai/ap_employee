"""Human review, atomic document promotion and sealed authoritative snapshots."""
from pathlib import Path

from alembic import op
import sqlalchemy as sa

revision = "0031_trusted_review_promotion"
down_revision = "0030_document_understanding"
branch_labels = depends_on = None

TEXT_COLUMNS = {
    "supplier_printed_name": 400, "supplier_printed_gstin": 128,
    "buyer_printed_name": 400, "buyer_printed_gstin": 128,
    "printed_document_type": 400, "po_reference": 400, "payment_terms": 400,
    "printed_hsn_sac": 400, "printed_irn": 400, "place_of_supply": 400,
}
MONEY_COLUMNS = ("discount_amount", "freight_amount", "other_charges_amount", "taxable_amount",
                 "cgst_amount", "sgst_amount", "igst_amount", "cess_amount", "rounding_amount")
TABLES = ("document_reviews", "document_review_revisions", "document_promotions")


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql" or bind.scalar(sa.text("SELECT session_user")) != "ap_employee_migration":
        raise RuntimeError("0031 requires established PostgreSQL migration authority")
    for name, length in TEXT_COLUMNS.items():
        op.add_column("invoice_versions", sa.Column(name, sa.String(length), nullable=True))
    for name in MONEY_COLUMNS:
        op.add_column("invoice_versions", sa.Column(name, sa.Numeric(18, 2), nullable=True))
    op.add_column("invoice_versions", sa.Column("due_date", sa.Date(), nullable=True))
    op.execute("ALTER TABLE public.invoice_versions ADD COLUMN creation_transaction_id xid8, ADD COLUMN source_review_revision_id uuid UNIQUE")
    op.add_column("invoice_line_versions", sa.Column("tax_rate", sa.Numeric(20, 6), nullable=True))
    op.add_column("invoice_line_versions", sa.Column("po_reference", sa.String(400), nullable=True))
    op.execute(Path(__file__).with_name("sql").joinpath("0031_trusted_review_promotion.sql").read_text(encoding="utf-8"))


def downgrade():
    # Refuse atomically: owner visibility is temporarily enabled only inside
    # this DDL transaction, never as a runtime or test authorization shortcut.
    bind = op.get_bind()
    for table in (*TABLES, "invoice_versions", "invoice_line_versions"):
        op.execute("LOCK TABLE public." + table + " IN ACCESS EXCLUSIVE MODE")
        op.execute("ALTER TABLE public." + table + " NO FORCE ROW LEVEL SECURITY")
    if any(bind.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM public." + table + ")")) for table in TABLES):
        raise RuntimeError("Refusing 0031 downgrade with protected human review/promotion history")
    columns = (*TEXT_COLUMNS, *MONEY_COLUMNS, "due_date", "creation_transaction_id", "source_review_revision_id")
    if bind.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM public.invoice_versions WHERE " + " OR ".join(name + " IS NOT NULL" for name in columns) + ")")):
        raise RuntimeError("Refusing 0031 downgrade with protected authoritative facts/history")
    if bind.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM public.invoice_line_versions WHERE tax_rate IS NOT NULL OR po_reference IS NOT NULL)")):
        raise RuntimeError("Refusing 0031 downgrade with protected authoritative line facts")
    op.execute("ALTER TABLE public.invoice_versions FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.invoice_line_versions FORCE ROW LEVEL SECURITY")
    op.execute(Path(__file__).with_name("sql").joinpath("0031_trusted_review_promotion_down.sql").read_text(encoding="utf-8"))
    for name in columns:
        op.drop_column("invoice_versions", name)
    op.drop_column("invoice_line_versions", "tax_rate")
    op.drop_column("invoice_line_versions", "po_reference")
