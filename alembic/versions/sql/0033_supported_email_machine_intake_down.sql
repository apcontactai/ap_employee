-- Frozen accepted 0032 restoration; refuse any protected service evidence first.
-- Transaction-local migration visibility: FORCE RLS otherwise hides job-only
-- evidence without a tenant GUC. No runtime/worker grant, write policy, owner
-- change or global RLS bypass. Refusal rolls back this policy with the migration.
DO $authority$ BEGIN
 IF session_user <> 'ap_employee_migration' OR current_user <> 'ap_employee_migration'
 THEN RAISE EXCEPTION 'INGRESS_DOWNGRADE_AUTHORITY'; END IF;
END $authority$;
CREATE POLICY ingress_downgrade_job_evidence ON public.background_jobs
 FOR SELECT TO ap_employee_migration
 USING (session_user='ap_employee_migration' AND current_user='ap_employee_migration'
        AND job_type='EMAIL_INTAKE');
DO $refuse$ BEGIN
 IF EXISTS(SELECT 1 FROM public.email_intake_routes) OR EXISTS(SELECT 1 FROM public.inbound_messages)
 OR EXISTS(SELECT 1 FROM public.inbound_message_parts)
 OR EXISTS(SELECT 1 FROM public.intake_submissions WHERE origin='INTEGRATION')
 OR EXISTS(SELECT 1 FROM public.service_identities WHERE purpose IN ('EMAIL_INTAKE','MACHINE_INTAKE') OR machine_issuer IS NOT NULL OR machine_subject IS NOT NULL OR machine_audience IS NOT NULL)
 OR EXISTS(SELECT 1 FROM public.background_jobs WHERE job_type='EMAIL_INTAKE')
 THEN RAISE EXCEPTION 'INGRESS_DOWNGRADE_PROTECTED_EVIDENCE'; END IF;
END $refuse$;
DROP POLICY ingress_downgrade_job_evidence ON public.background_jobs;
DROP TRIGGER email_binding_guard ON public.service_identities;
DROP TRIGGER email_actor_guard ON public.intake_submissions;
DROP TRIGGER email_history ON public.email_intake_routes;
DROP TRIGGER email_history ON public.inbound_messages;
DROP TRIGGER email_history ON public.inbound_message_parts;
DROP TRIGGER email_job_guard ON public.background_jobs;
DROP TRIGGER email_run_guard ON public.background_job_runs;
DROP POLICY ingress_operator_evidence ON public.intake_submissions;
DROP POLICY intake_service_read ON public.intake_submissions;
DROP POLICY intake_service_owner ON public.intake_submissions;
DROP POLICY intake_service_read ON public.intake_attachments;
DROP POLICY intake_service_owner ON public.intake_attachments;
DROP POLICY intake_service_read ON public.intake_stored_objects;
DROP POLICY intake_service_owner ON public.intake_stored_objects;
DROP POLICY intake_service_read ON public.document_content_identities;
DROP POLICY intake_service_owner ON public.document_content_identities;
DROP POLICY intake_service_read ON public.documents;
DROP POLICY intake_service_owner ON public.documents;
DROP POLICY intake_service_links ON public.document_links;
DROP POLICY ingress_owner_extension ON public.background_jobs;
DROP POLICY ingress_owner_extension ON public.background_job_runs;
DROP POLICY ingress_owner_extension ON public.audit_events;
DROP POLICY ingress_owner_extension ON public.document_scan_requests;
DROP POLICY ingress_owner_extension ON public.document_security_state;
DROP POLICY execution_owner_audit_events ON public.audit_events;
CREATE POLICY execution_owner_audit_events ON public.audit_events AS PERMISSIVE FOR ALL TO ap_employee_execution_owner USING (((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY ((ARRAY['AP_WORK_ITEM_STEP'::character varying, 'DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid)))) WITH CHECK (((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY ((ARRAY['AP_WORK_ITEM_STEP'::character varying, 'DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid))));
DROP POLICY execution_owner_ceiling_audit_events ON public.audit_events;
CREATE POLICY execution_owner_ceiling_audit_events ON public.audit_events AS RESTRICTIVE FOR ALL TO ap_employee_execution_owner USING (((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY ((ARRAY['AP_WORK_ITEM_STEP'::character varying, 'DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid)))) WITH CHECK (((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY ((ARRAY['AP_WORK_ITEM_STEP'::character varying, 'DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid))));
DROP POLICY execution_owner_background_job_runs ON public.background_job_runs;
CREATE POLICY execution_owner_background_job_runs ON public.background_job_runs AS PERMISSIVE FOR ALL TO ap_employee_execution_owner USING (((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY ((ARRAY['AP_WORK_ITEM_STEP'::character varying, 'DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))))) AND (EXISTS ( SELECT 1
   FROM background_jobs j
  WHERE ((j.id = background_job_runs.job_id) AND (j.organization_id = background_job_runs.organization_id) AND ((j.job_type)::text = (( SELECT s.purpose
           FROM service_identities s
          WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text))))::text)))))) WITH CHECK (((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY ((ARRAY['AP_WORK_ITEM_STEP'::character varying, 'DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))))) AND (EXISTS ( SELECT 1
   FROM background_jobs j
  WHERE ((j.id = background_job_runs.job_id) AND (j.organization_id = background_job_runs.organization_id) AND ((j.job_type)::text = (( SELECT s.purpose
           FROM service_identities s
          WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text))))::text))))));
DROP POLICY execution_owner_ceiling_background_job_runs ON public.background_job_runs;
CREATE POLICY execution_owner_ceiling_background_job_runs ON public.background_job_runs AS RESTRICTIVE FOR ALL TO ap_employee_execution_owner USING ((((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY (ARRAY[('AP_WORK_ITEM_STEP'::character varying)::text, ('DOCUMENT_SECURITY_SCAN'::character varying)::text, ('DOCUMENT_UNDERSTANDING'::character varying)::text]))))) AND (EXISTS ( SELECT 1
   FROM background_jobs j
  WHERE ((j.id = background_job_runs.job_id) AND (j.organization_id = background_job_runs.organization_id) AND ((j.job_type)::text = (( SELECT s.purpose
           FROM service_identities s
          WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text))))::text))))) OR (((organization_id = ( SELECT service_identities.organization_id
   FROM service_identities
  WHERE (((service_identities.database_role_name)::text = SESSION_USER) AND ((service_identities.status)::text = 'ACTIVE'::text) AND ((service_identities.purpose)::text = 'DOCUMENT_UNDERSTANDING'::text)))) OR ((SESSION_USER = 'ap_employee_migration'::name) AND ((organization_id)::text = current_setting('app.current_organization_id'::text, true)))) AND (EXISTS ( SELECT 1
   FROM background_jobs j
  WHERE ((j.id = background_job_runs.job_id) AND (j.organization_id = background_job_runs.organization_id) AND ((j.job_type)::text = 'DOCUMENT_SECURITY_SCAN'::text))))))) WITH CHECK (((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY ((ARRAY['AP_WORK_ITEM_STEP'::character varying, 'DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))))) AND (EXISTS ( SELECT 1
   FROM background_jobs j
  WHERE ((j.id = background_job_runs.job_id) AND (j.organization_id = background_job_runs.organization_id) AND ((j.job_type)::text = (( SELECT s.purpose
           FROM service_identities s
          WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text))))::text))))));
DROP POLICY execution_owner_background_jobs ON public.background_jobs;
CREATE POLICY execution_owner_background_jobs ON public.background_jobs AS PERMISSIVE FOR ALL TO ap_employee_execution_owner USING ((((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY ((ARRAY['AP_WORK_ITEM_STEP'::character varying, 'DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))))) AND ((((job_type)::text = 'AP_WORK_ITEM_STEP'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = 'AP_WORK_ITEM_STEP'::text))))) OR (((job_type)::text = 'DOCUMENT_SECURITY_SCAN'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = 'DOCUMENT_SECURITY_SCAN'::text))))) OR (((job_type)::text = 'DOCUMENT_UNDERSTANDING'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = ANY ((ARRAY['DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[])))))))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid) AND ((job_type)::text = ANY ((ARRAY['DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))))) WITH CHECK ((((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY ((ARRAY['AP_WORK_ITEM_STEP'::character varying, 'DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))))) AND ((((job_type)::text = 'AP_WORK_ITEM_STEP'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = 'AP_WORK_ITEM_STEP'::text))))) OR (((job_type)::text = 'DOCUMENT_SECURITY_SCAN'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = 'DOCUMENT_SECURITY_SCAN'::text))))) OR (((job_type)::text = 'DOCUMENT_UNDERSTANDING'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = ANY ((ARRAY['DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[])))))))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid) AND ((job_type)::text = ANY ((ARRAY['DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[])))));
DROP POLICY execution_owner_ceiling_background_jobs ON public.background_jobs;
CREATE POLICY execution_owner_ceiling_background_jobs ON public.background_jobs AS RESTRICTIVE FOR ALL TO ap_employee_execution_owner USING ((((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY (ARRAY[('AP_WORK_ITEM_STEP'::character varying)::text, ('DOCUMENT_SECURITY_SCAN'::character varying)::text, ('DOCUMENT_UNDERSTANDING'::character varying)::text]))))) AND ((((job_type)::text = 'AP_WORK_ITEM_STEP'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = 'AP_WORK_ITEM_STEP'::text))))) OR (((job_type)::text = 'DOCUMENT_SECURITY_SCAN'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = 'DOCUMENT_SECURITY_SCAN'::text))))) OR (((job_type)::text = 'DOCUMENT_UNDERSTANDING'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = ANY (ARRAY[('DOCUMENT_SECURITY_SCAN'::character varying)::text, ('DOCUMENT_UNDERSTANDING'::character varying)::text])))))))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid) AND ((job_type)::text = ANY (ARRAY[('DOCUMENT_SECURITY_SCAN'::character varying)::text, ('DOCUMENT_UNDERSTANDING'::character varying)::text]))) OR (((organization_id = ( SELECT service_identities.organization_id
   FROM service_identities
  WHERE (((service_identities.database_role_name)::text = SESSION_USER) AND ((service_identities.status)::text = 'ACTIVE'::text) AND ((service_identities.purpose)::text = 'DOCUMENT_UNDERSTANDING'::text)))) OR ((SESSION_USER = 'ap_employee_migration'::name) AND ((organization_id)::text = current_setting('app.current_organization_id'::text, true)))) AND ((job_type)::text = 'DOCUMENT_SECURITY_SCAN'::text)))) WITH CHECK ((((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = ANY ((ARRAY['AP_WORK_ITEM_STEP'::character varying, 'DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))))) AND ((((job_type)::text = 'AP_WORK_ITEM_STEP'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = 'AP_WORK_ITEM_STEP'::text))))) OR (((job_type)::text = 'DOCUMENT_SECURITY_SCAN'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = 'DOCUMENT_SECURITY_SCAN'::text))))) OR (((job_type)::text = 'DOCUMENT_UNDERSTANDING'::text) AND (EXISTS ( SELECT 1
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.purpose)::text = ANY ((ARRAY['DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[])))))))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid) AND ((job_type)::text = ANY ((ARRAY['DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[])))));
DROP POLICY scan_owner_ceiling ON public.document_scan_requests;
CREATE POLICY scan_owner_ceiling ON public.document_scan_requests AS RESTRICTIVE FOR ALL TO ap_employee_execution_owner USING ((((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = 'DOCUMENT_SECURITY_SCAN'::text)))) AND ((NULLIF(current_setting('app.current_organization_id'::text, true), ''::text) IS NULL) OR ((organization_id)::text = current_setting('app.current_organization_id'::text, true)))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid)) OR ((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = 'DOCUMENT_UNDERSTANDING'::text)))) AND ((organization_id)::text = current_setting('app.current_organization_id'::text, true))))) WITH CHECK ((((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = 'DOCUMENT_SECURITY_SCAN'::text)))) AND ((NULLIF(current_setting('app.current_organization_id'::text, true), ''::text) IS NULL) OR ((organization_id)::text = current_setting('app.current_organization_id'::text, true)))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid))));
DROP POLICY scan_owner_ceiling ON public.document_security_state;
CREATE POLICY scan_owner_ceiling ON public.document_security_state AS RESTRICTIVE FOR ALL TO ap_employee_execution_owner USING ((((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = 'DOCUMENT_SECURITY_SCAN'::text)))) AND ((NULLIF(current_setting('app.current_organization_id'::text, true), ''::text) IS NULL) OR ((organization_id)::text = current_setting('app.current_organization_id'::text, true)))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid)) OR ((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = 'DOCUMENT_UNDERSTANDING'::text)))) AND ((organization_id)::text = current_setting('app.current_organization_id'::text, true))))) WITH CHECK ((((organization_id = ( SELECT s.organization_id
   FROM service_identities s
  WHERE (((s.database_role_name)::text = SESSION_USER) AND ((s.status)::text = 'ACTIVE'::text) AND ((s.purpose)::text = 'DOCUMENT_SECURITY_SCAN'::text)))) AND ((NULLIF(current_setting('app.current_organization_id'::text, true), ''::text) IS NULL) OR ((organization_id)::text = current_setting('app.current_organization_id'::text, true)))) OR ((SESSION_USER = ANY (ARRAY['ap_employee_user'::name, 'ap_employee_migration'::name])) AND (organization_id = (NULLIF(current_setting('app.current_organization_id'::text, true), ''::text))::uuid))));
DROP POLICY worker_own_service_identity ON public.service_identities;
CREATE POLICY worker_own_service_identity ON public.service_identities AS PERMISSIVE FOR SELECT TO ap_employee_worker USING ((((database_role_name)::text = SESSION_USER) AND ((status)::text = 'ACTIVE'::text) AND ((purpose)::text = ANY ((ARRAY['AP_WORK_ITEM_STEP'::character varying, 'DOCUMENT_SECURITY_SCAN'::character varying, 'DOCUMENT_UNDERSTANDING'::character varying])::text[]))));
REVOKE UPDATE(document_id) ON public.intake_attachments FROM ap_employee_execution_owner;
REVOKE UPDATE(state,lease_token,lease_expires_at,failure_code,finished_at,cleanup_checked_at) ON public.intake_stored_objects FROM ap_employee_execution_owner;
REVOKE ALL ON public.intake_submissions FROM ap_employee_worker,ap_employee_execution_owner;
REVOKE ALL ON public.intake_attachments FROM ap_employee_worker,ap_employee_execution_owner;
REVOKE ALL ON public.intake_stored_objects FROM ap_employee_worker,ap_employee_execution_owner;
REVOKE ALL ON public.document_content_identities FROM ap_employee_worker,ap_employee_execution_owner;
GRANT SELECT ON public.document_content_identities TO ap_employee_execution_owner;
REVOKE ALL ON public.documents FROM ap_employee_worker,ap_employee_execution_owner;
GRANT SELECT ON public.documents TO ap_employee_execution_owner;
REVOKE ALL ON public.document_links FROM ap_employee_worker,ap_employee_execution_owner;
GRANT CREATE ON SCHEMA ap_execution TO ap_employee_execution_owner;
SET LOCAL ROLE ap_employee_execution_owner;
CREATE OR REPLACE FUNCTION ap_execution.enqueue_document_scan(p_document uuid)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'ap_execution', 'pg_temp'
AS $function$
DECLARE job uuid:=gen_random_uuid(); prior text:=current_setting('app.current_organization_id',true); source public.document_content_identities;
BEGIN
 IF session_user NOT IN ('ap_employee_user','ap_employee_migration') THEN RAISE EXCEPTION 'SCAN_SOURCE'; END IF;
 SELECT * INTO source FROM public.document_content_identities WHERE document_id=p_document
 AND organization_id=NULLIF(prior,'')::uuid;
 IF source.document_id IS NULL THEN RAISE EXCEPTION 'SCAN_SOURCE'; END IF;
 IF EXISTS(SELECT 1 FROM public.document_scan_requests WHERE document_id=source.document_id AND organization_id=source.organization_id AND policy_version=1) THEN RETURN; END IF;
 IF NOT EXISTS(SELECT 1 FROM public.documents d WHERE d.id=source.document_id AND d.organization_id=source.organization_id
 AND d.content_sha256=source.content_sha256 AND d.size_bytes=source.size_bytes AND d.security_status='UNASSESSED') THEN RAISE EXCEPTION 'SCAN_SOURCE'; END IF;
 INSERT INTO public.background_jobs(id,organization_id,job_type,payload_version,payload,correlation_id,idempotency_key,status,attempt_count,max_attempts,run_after,timeout_seconds,created_at,updated_at)
 VALUES(job,source.organization_id,'DOCUMENT_SECURITY_SCAN',1,jsonb_build_object('document_id',source.document_id,'policy_version',1),gen_random_uuid(),
 'document-scan:v1:'||source.document_id::text,'PENDING',0,3,clock_timestamp(),60,clock_timestamp(),clock_timestamp());
 INSERT INTO public.document_scan_requests(job_id,organization_id,document_id,content_sha256,size_bytes)
 VALUES(job,source.organization_id,source.document_id,source.content_sha256,source.size_bytes);
 PERFORM ap_execution.scan_audit('document.scan_scheduled',source.document_id,NULL,jsonb_build_object('origin','SYSTEM','job_id',job,'policy_version',1));
END $function$;

DROP FUNCTION ap_execution.email_guard();
DROP FUNCTION ap_execution.email_recover();
DROP FUNCTION ap_execution.email_reconcile(uuid,uuid,uuid);
DROP FUNCTION ap_execution.email_finish(uuid,uuid,uuid,integer,text,boolean);
DROP FUNCTION ap_execution.email_plan(uuid,uuid,uuid,integer,jsonb);
DROP FUNCTION ap_execution.email_claim();
DROP FUNCTION ap_execution.email_discover(uuid,text,jsonb,bigint);
DROP FUNCTION ap_execution.email_route();
DROP FUNCTION ap_execution.email_audit(text,uuid,jsonb);
DROP FUNCTION ap_execution.intake_write(text,jsonb,uuid,uuid,uuid,integer);
DROP FUNCTION ap_execution.intake_context(uuid,uuid,uuid,integer);
DROP FUNCTION ap_execution.intake_identity();
RESET ROLE;
REVOKE CREATE ON SCHEMA ap_execution FROM ap_employee_execution_owner;
DROP FUNCTION ap_execution.email_requeue(uuid);
ALTER TABLE public.intake_submissions DROP CONSTRAINT ck_intake_origin,
 DROP CONSTRAINT uq_intake_machine_transport,DROP CONSTRAINT uq_intake_email_message,
 DROP COLUMN inbound_message_id,DROP COLUMN service_identity_id,DROP COLUMN source_system,DROP COLUMN external_reference,
 ALTER COLUMN user_id SET NOT NULL,
 ADD CONSTRAINT ck_intake_origin CHECK(channel IN ('WEB','API') AND origin='HUMAN');
ALTER TABLE public.service_identities DROP CONSTRAINT ck_machine_binding,DROP CONSTRAINT uq_machine_subject,
 DROP COLUMN machine_issuer,DROP COLUMN machine_subject,DROP COLUMN machine_audience;
DROP TABLE public.inbound_message_parts;
DROP TABLE public.inbound_messages;
DROP TABLE public.email_intake_routes;
