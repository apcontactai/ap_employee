DROP TRIGGER document_scan_required ON public.document_content_identities;
DROP TRIGGER scan_job_guard ON public.background_jobs;
DROP TRIGGER scan_run_guard ON public.background_job_runs;
DROP POLICY scan_worker_jobs_narrowing ON public.background_jobs;
DROP POLICY scan_owner_documents ON public.documents;
DROP POLICY scan_owner_content ON public.document_content_identities;
DROP TABLE public.document_security_state;
DROP TABLE public.document_security_assessments;
DROP TABLE public.document_scan_requests;
ALTER TABLE public.document_content_identities DROP CONSTRAINT uq_content_scan_source;
REVOKE SELECT ON public.documents,public.document_content_identities FROM ap_employee_execution_owner;
REVOKE INSERT(id,organization_id,job_type,payload_version,payload,correlation_id,idempotency_key,status,attempt_count,max_attempts,run_after,timeout_seconds,created_at,updated_at)
 ON public.background_jobs FROM ap_employee_execution_owner;
ALTER POLICY worker_own_service_identity ON public.service_identities USING
 (database_role_name=session_user AND status='ACTIVE' AND purpose='AP_WORK_ITEM_STEP');
DO $policies$ DECLARE t text; suffix text; expression text;
BEGIN
 FOREACH t IN ARRAY ARRAY['background_jobs','background_job_runs','audit_events'] LOOP
  expression:='organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status=''ACTIVE'' AND s.purpose=''AP_WORK_ITEM_STEP'')';
  FOREACH suffix IN ARRAY ARRAY['','ceiling_'] LOOP
   EXECUTE format('ALTER POLICY %I ON public.%I USING (%s) WITH CHECK (%s)','execution_owner_'||suffix||t,t,expression,expression);
  END LOOP;
 END LOOP;
END $policies$;
SET LOCAL ROLE ap_employee_execution_owner;
DROP FUNCTION ap_execution.scan_context();
DROP FUNCTION ap_execution.scan_claim();
DROP FUNCTION ap_execution.scan_finish(uuid,uuid,integer,text,integer,text,text,text,text,timestamptz);
DROP FUNCTION ap_execution.scan_reconcile(uuid,uuid);
DROP FUNCTION ap_execution.scan_recover();
DROP FUNCTION ap_execution.schedule_document_scan();
DROP FUNCTION ap_execution.enqueue_document_scan(uuid);
DROP FUNCTION ap_execution.scan_audit(text,uuid,uuid,jsonb);
DROP FUNCTION ap_execution.guard_scan_history();
DROP FUNCTION ap_execution.guard_scan_job();
DROP FUNCTION ap_execution.scan_identity();
RESET ROLE;
