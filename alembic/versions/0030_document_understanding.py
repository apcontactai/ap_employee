"""Document-level machine candidates; no Invoice or promotion authority."""
from pathlib import Path
from alembic import op
import sqlalchemy as sa

revision='0030_document_understanding'
down_revision='0029_document_security'
branch_labels=depends_on=None


def _frozen_function(name):
    frozen=Path(__file__).with_name('sql').joinpath('0029_document_security.sql').read_text(encoding='utf-8')
    start=frozen.index('CREATE FUNCTION ap_execution.'+name+'(')
    end=frozen.index('END $$;',start)+len('END $$;')
    return frozen[start:end]


def _legacy_guard(name):
    # Exact accepted M2 function, restored on downgrade and delegated for the
    # original Invoice-linked path. No human or Invoice is invented for OCR.
    import ast
    module=ast.parse(Path(__file__).with_name('0016_m2_immutable_extraction_attempts.py').read_text())
    for node in ast.walk(module):
        if isinstance(node,ast.Constant) and isinstance(node.value,str) and 'CREATE FUNCTION '+name+'()' in node.value:
            return node.value.replace('CREATE FUNCTION','CREATE OR REPLACE FUNCTION',1)
    raise RuntimeError('M2 evidence guard missing')


def upgrade():
    bind=op.get_bind()
    if bind.dialect.name!='postgresql' or bind.scalar(sa.text('SELECT session_user'))!='ap_employee_migration':
        raise RuntimeError('0030 requires established migration authority')
    if bind.scalar(sa.text("SELECT EXISTS(SELECT 1 FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace AND proname LIKE 'understanding_%')")):
        raise RuntimeError('0030 naming collision')
    # Reuse the accepted catalog/ServiceIdentity authentication algorithm, with
    # a distinct purpose. The accepted scan/AP identity functions are untouched.
    op.execute(_frozen_function('scan_identity').replace('scan_identity','understanding_identity').replace('DOCUMENT_SECURITY_SCAN','DOCUMENT_UNDERSTANDING').replace('SCAN_','UNDERSTANDING_'))
    op.execute(_frozen_function('scan_audit').replace('scan_audit','understanding_audit').replace("'document_security'","'document_understanding'"))
    op.execute(Path(__file__).with_name('sql').joinpath('0030_document_understanding.sql').read_text(encoding='utf-8'))
    # Preserve each legacy path byte-for-byte within the additive guard branch.
    for name in ('enforce_extraction_field_history','enforce_evidence_anchor_history'):
        old=_legacy_guard(name)
        if name=='enforce_extraction_field_history':
            condition='NEW.understanding_run_id IS NOT NULL'
            check='PERFORM ap_execution.understanding_field_guard(NEW.understanding_run_id,NEW.organization_id);'
        else:
            condition='EXISTS(SELECT 1 FROM public.extraction_fields f WHERE f.id=NEW.extraction_field_id AND f.organization_id=NEW.organization_id AND f.understanding_run_id IS NOT NULL)'
            check='PERFORM ap_execution.understanding_field_guard(f.understanding_run_id,f.organization_id) FROM public.extraction_fields f WHERE f.id=NEW.extraction_field_id AND f.organization_id=NEW.organization_id;'
        marker='BEGIN'
        branch=f"""BEGIN
            IF TG_OP='INSERT' AND ({condition}) THEN
                {check}
                RETURN NEW;
            END IF;"""
        op.execute(old.replace(marker,branch,1))
    op.execute("SET LOCAL ROLE ap_employee_execution_owner")
    op.execute('GRANT EXECUTE ON FUNCTION ap_execution.enqueue_document_understanding(uuid) TO ap_employee_migration')
    op.execute('RESET ROLE')
    op.execute("""DO $backfill$ DECLARE org uuid; doc uuid; BEGIN
      FOR org IN SELECT id FROM public.organizations LOOP
        PERFORM set_config('app.current_organization_id',org::text,true);
        FOR doc IN SELECT document_id FROM public.document_security_state WHERE organization_id=org AND status='RELEASED' LOOP
          PERFORM ap_execution.enqueue_document_understanding(doc);
        END LOOP;
      END LOOP;
      PERFORM set_config('app.current_organization_id','',true);
    END $backfill$;""")
    op.execute('SET LOCAL ROLE ap_employee_execution_owner')
    op.execute('REVOKE EXECUTE ON FUNCTION ap_execution.enqueue_document_understanding(uuid) FROM ap_employee_migration')
    op.execute('RESET ROLE')


def downgrade():
    op.execute('LOCK TABLE public.document_understanding_requests,public.document_understanding_attempts,public.document_understanding_state,public.extraction_fields,public.evidence_anchors,public.document_security_state IN ACCESS EXCLUSIVE MODE')
    for table in ('document_understanding_requests','document_understanding_attempts','document_understanding_state'):
        op.execute('ALTER TABLE public.'+table+' NO FORCE ROW LEVEL SECURITY')
        if op.get_bind().scalar(sa.text('SELECT EXISTS(SELECT 1 FROM public.'+table+')')):
            raise RuntimeError('Refusing 0030 downgrade with understanding intent/evidence')
    for name in ('enforce_extraction_field_history','enforce_evidence_anchor_history'):op.execute(_legacy_guard(name))
    frozen=Path(__file__).with_name('sql').joinpath('0029_document_security.sql').read_text(encoding='utf-8')
    start=frozen.index('DO $policies$')
    end=frozen.index(" FOREACH t IN ARRAY ARRAY['document_scan_requests'",start)
    op.execute(frozen[start:end]+'END $policies$;')
    op.execute(Path(__file__).with_name('sql').joinpath('0030_document_understanding_down.sql').read_text(encoding='utf-8'))
