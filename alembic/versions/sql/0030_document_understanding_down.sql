DROP TRIGGER understanding_required ON public.document_security_state;
DROP TRIGGER understanding_job ON public.background_jobs;
DROP TRIGGER understanding_run ON public.background_job_runs;
DROP POLICY understanding_scan_proof ON public.background_jobs;
DROP POLICY understanding_scan_proof ON public.background_job_runs;
DROP POLICY understanding_candidate_owner ON public.extraction_fields;
DROP POLICY understanding_candidate_owner ON public.evidence_anchors;
REVOKE SELECT,INSERT ON public.extraction_fields,public.evidence_anchors FROM ap_employee_execution_owner;
DROP INDEX public.uq_understanding_field;
ALTER TABLE public.extraction_fields DROP CONSTRAINT ck_extraction_fields_supported_name,
 DROP CONSTRAINT ck_field_parent,DROP CONSTRAINT ck_field_candidate,DROP CONSTRAINT fk_field_understanding,
 DROP COLUMN understanding_run_id,DROP COLUMN line_position,DROP COLUMN candidate_status,
 ALTER COLUMN extraction_id SET NOT NULL,
 ADD CONSTRAINT ck_extraction_fields_supported_name CHECK(field_name IN ('vendor_name','invoice_number','invoice_date','currency','subtotal','tax','total'));
DROP TABLE public.document_understanding_state;
DROP TABLE public.document_understanding_attempts;
DROP TABLE public.document_understanding_requests;
ALTER POLICY worker_own_service_identity ON public.service_identities USING(database_role_name=session_user AND status='ACTIVE' AND purpose IN ('AP_WORK_ITEM_STEP','DOCUMENT_SECURITY_SCAN'));
DO $release$ DECLARE t text; expression text;
BEGIN
 expression:='(organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status=''ACTIVE'' AND s.purpose=''DOCUMENT_SECURITY_SCAN'') AND (NULLIF(current_setting(''app.current_organization_id'',true),'''') IS NULL OR organization_id::text=current_setting(''app.current_organization_id'',true))) OR (session_user IN (''ap_employee_user'',''ap_employee_migration'') AND organization_id=NULLIF(current_setting(''app.current_organization_id'',true),'''')::uuid)';
 FOREACH t IN ARRAY ARRAY['document_scan_requests','document_security_assessments','document_security_state'] LOOP
  EXECUTE format('DROP POLICY understanding_release_read ON public.%I',t);
  EXECUTE format('ALTER POLICY scan_owner_ceiling ON public.%I USING(%s) WITH CHECK(%s)',t,expression,expression);
 END LOOP;
END $release$;
SET LOCAL ROLE ap_employee_execution_owner;
DROP FUNCTION ap_execution.understanding_context();
DROP FUNCTION ap_execution.understanding_claim();
DROP FUNCTION ap_execution.understanding_finish(uuid,uuid,integer,text,integer,jsonb);
DROP FUNCTION ap_execution.understanding_reconcile(uuid,uuid);
DROP FUNCTION ap_execution.understanding_recover();
DROP FUNCTION ap_execution.understanding_schedule();
DROP FUNCTION ap_execution.enqueue_document_understanding(uuid);
DROP FUNCTION ap_execution.understanding_history_guard();
DROP FUNCTION ap_execution.understanding_job_guard();
DROP FUNCTION ap_execution.understanding_field_guard(uuid,uuid);
DROP FUNCTION ap_execution.understanding_release(uuid,uuid,uuid);
DROP FUNCTION ap_execution.understanding_audit(text,uuid,uuid,jsonb);
DROP FUNCTION ap_execution.understanding_identity();
RESET ROLE;
