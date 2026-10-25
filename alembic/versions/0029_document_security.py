"""Purpose-isolated durable document security; no historical release evidence."""
from pathlib import Path

from alembic import op
import sqlalchemy as sa

revision = "0029_document_security"
down_revision = "0028_canonical_quarantined_intake"
branch_labels = depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql" or bind.scalar(sa.text("SELECT session_user")) != "ap_employee_migration":
        raise RuntimeError("0029 requires the established PostgreSQL migration authority")
    if bind.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace AND (proname LIKE 'scan_%' OR proname IN ('enqueue_document_scan','schedule_document_scan','guard_scan_history','guard_scan_job')))")):
        raise RuntimeError("0029 document security function naming collision")
    op.execute(Path(__file__).with_name("sql").joinpath("0029_document_security.sql").read_text(encoding="utf-8"))
    original = _intake_guard()
    predicate = "IF EXISTS(SELECT 1 FROM public.document_content_identities i WHERE i.document_id=NEW.document_id AND i.organization_id=NEW.organization_id) THEN"
    released = """IF EXISTS(SELECT 1 FROM public.document_content_identities i WHERE i.document_id=NEW.document_id AND i.organization_id=NEW.organization_id)
    AND NOT EXISTS(SELECT 1 FROM public.document_security_state s
      JOIN public.document_security_assessments a ON a.run_id=s.assessment_run_id AND a.organization_id=s.organization_id
      JOIN public.background_jobs j ON j.id=s.job_id AND j.organization_id=s.organization_id
      JOIN public.documents d ON d.id=s.document_id AND d.organization_id=s.organization_id
      WHERE s.document_id=NEW.document_id AND s.organization_id=NEW.organization_id AND s.status='RELEASED'
      AND a.outcome='CLEAN' AND a.code='POLICY_ACCEPTED' AND a.policy_version=1 AND j.status='COMPLETED'
      AND a.document_id=d.id AND a.content_sha256=d.content_sha256 AND a.size_bytes=d.size_bytes) THEN"""
    assert original.count(predicate) == 1
    op.execute(original.replace(predicate, released))
    op.execute("SET LOCAL ROLE ap_employee_execution_owner")
    op.execute("GRANT EXECUTE ON FUNCTION ap_execution.enqueue_document_scan(uuid) TO ap_employee_migration")
    op.execute("RESET ROLE")
    op.execute("""DO $backfill$ DECLARE org uuid; doc uuid;
    BEGIN
      FOR org IN SELECT id FROM public.organizations LOOP
        PERFORM set_config('app.current_organization_id',org::text,true);
        FOR doc IN SELECT document_id FROM public.document_content_identities WHERE organization_id=org LOOP
          PERFORM ap_execution.enqueue_document_scan(doc);
        END LOOP;
      END LOOP;
      PERFORM set_config('app.current_organization_id','',true);
    END $backfill$;""")
    op.execute("SET LOCAL ROLE ap_employee_execution_owner")
    op.execute("REVOKE EXECUTE ON FUNCTION ap_execution.enqueue_document_scan(uuid) FROM ap_employee_migration")
    op.execute("RESET ROLE")


def downgrade():
    # Never let FORCE RLS hide protected evidence during a downgrade decision.
    op.execute("LOCK TABLE public.document_content_identities,public.background_jobs,public.background_job_runs,public.document_scan_requests,public.document_security_assessments,public.document_security_state IN ACCESS EXCLUSIVE MODE")
    for table in ("document_security_state", "document_security_assessments", "document_scan_requests"):
        op.execute(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY")
    if any(op.get_bind().scalar(sa.text(f"SELECT EXISTS(SELECT 1 FROM public.{t})")) for t in
           ("document_security_state", "document_security_assessments", "document_scan_requests")):
        raise RuntimeError("Refusing 0029 downgrade with document security intent/evidence")
    op.execute(_intake_guard())
    op.execute(Path(__file__).with_name("sql").joinpath("0029_document_security_down.sql").read_text(encoding="utf-8"))


def _intake_guard():
    frozen = Path(__file__).with_name("sql").joinpath("0028_canonical_intake.sql").read_text(encoding="utf-8")
    start = frozen.index("CREATE FUNCTION public.guard_intake_history()")
    end = frozen.index("REVOKE ALL ON FUNCTION public.guard_intake_history()", start)
    return frozen[start:end].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
