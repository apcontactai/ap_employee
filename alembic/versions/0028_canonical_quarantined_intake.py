"""Canonical quarantined intake; no historical certification or processing."""
from pathlib import Path

from alembic import op
import sqlalchemy as sa

revision = "0028_canonical_quarantined_intake"
down_revision = "0027_controlled_internal_outbox"
branch_labels = None
depends_on = None

TABLES = ("intake_submissions", "intake_attachments", "intake_stored_objects", "document_content_identities")


def upgrade():
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError("0028 requires PostgreSQL")
    if op.get_bind().scalar(sa.text("SELECT current_user")) != "ap_employee_migration":
        raise RuntimeError("0028 requires the established migration authority")
    # Frozen SQL, not live ORM metadata: later model changes cannot rewrite history.
    op.execute((Path(__file__).parent / "sql/0028_canonical_intake.sql").read_text(encoding="utf-8"))


def downgrade():
    # Row security must not hide another tenant's protected evidence.
    for table in TABLES:
        op.execute(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY")
    if any(op.get_bind().scalar(sa.text(f"SELECT EXISTS(SELECT 1 FROM public.{t})")) for t in TABLES):
        raise RuntimeError("Refusing downgrade: protected M4 intake evidence exists")
    op.execute("DROP TRIGGER intake_quarantine_link ON public.document_links")
    op.execute("DROP TRIGGER intake_document_guard ON public.documents")
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE public.{table}")
    op.execute("DROP FUNCTION public.guard_intake_history()")
