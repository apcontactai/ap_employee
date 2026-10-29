-- Restricted intake persistence. Canonical algorithms remain in submit_intake.
ALTER TABLE public.service_identities ADD COLUMN machine_issuer varchar(512), ADD COLUMN machine_subject varchar(255), ADD COLUMN machine_audience varchar(255),
 ADD CONSTRAINT uq_machine_subject UNIQUE(machine_issuer,machine_subject),
 ADD CONSTRAINT ck_machine_binding CHECK((purpose='MACHINE_INTAKE' AND machine_issuer IS NOT NULL AND machine_subject IS NOT NULL AND machine_audience IS NOT NULL AND length(trim(machine_issuer))>0 AND length(trim(machine_subject))>0 AND length(trim(machine_audience))>0)
 OR (purpose<>'MACHINE_INTAKE' AND machine_issuer IS NULL AND machine_subject IS NULL AND machine_audience IS NULL));
ALTER TABLE public.intake_submissions ALTER COLUMN user_id DROP NOT NULL,
 ADD COLUMN service_identity_id uuid, ADD COLUMN inbound_message_id uuid,
 ADD COLUMN source_system varchar(80), ADD COLUMN external_reference varchar(128),
 ADD CONSTRAINT fk_intake_service FOREIGN KEY(service_identity_id,organization_id) REFERENCES public.service_identities(id,organization_id) ON DELETE RESTRICT,
 ADD CONSTRAINT fk_intake_message FOREIGN KEY(inbound_message_id,organization_id) REFERENCES public.inbound_messages(id,organization_id) ON DELETE RESTRICT,
 ADD CONSTRAINT uq_intake_email_message UNIQUE(inbound_message_id,organization_id),
 ADD CONSTRAINT uq_intake_machine_transport UNIQUE(organization_id,service_identity_id,channel,idempotency_key);
ALTER TABLE public.intake_submissions DROP CONSTRAINT ck_intake_origin;
ALTER TABLE public.intake_submissions ADD CONSTRAINT ck_intake_origin CHECK(
 (origin='HUMAN' AND channel IN ('WEB','API') AND user_id IS NOT NULL AND service_identity_id IS NULL AND inbound_message_id IS NULL AND source_system IS NULL AND external_reference IS NULL)
 OR (origin='INTEGRATION' AND user_id IS NULL AND service_identity_id IS NOT NULL AND
 ((channel='EMAIL' AND inbound_message_id IS NOT NULL AND source_system IS NULL AND external_reference IS NULL) OR (channel='API' AND inbound_message_id IS NULL))));

ALTER POLICY worker_own_service_identity ON public.service_identities USING(database_role_name=session_user AND status='ACTIVE' AND purpose IN ('AP_WORK_ITEM_STEP','DOCUMENT_SECURITY_SCAN','DOCUMENT_UNDERSTANDING','EMAIL_INTAKE','MACHINE_INTAKE'));

CREATE FUNCTION ap_execution.intake_identity() RETURNS public.service_identities
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; restriction text:=NULLIF(current_setting('app.current_organization_id',true),'');
BEGIN
 SELECT * INTO s FROM public.service_identities WHERE database_role_name=session_user;
 IF s.id IS NULL OR s.status<>'ACTIVE' OR s.purpose NOT IN ('EMAIL_INTAKE','MACHINE_INTAKE')
 OR current_setting('transaction_isolation')<>'read committed'
 OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolcanlogin AND rolinherit AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls)
 OR (SELECT count(*) FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=session_user))<>1
 OR NOT EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles g ON g.oid=m.roleid WHERE m.member=(SELECT oid FROM pg_roles WHERE rolname=session_user) AND g.rolname='ap_employee_worker' AND NOT m.admin_option AND m.inherit_option AND m.set_option)
 OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN ('ap_employee_worker','ap_employee_execution_owner') AND (rolcanlogin OR rolinherit OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls))
 OR EXISTS(SELECT 1 FROM pg_auth_members WHERE member IN (SELECT oid FROM pg_roles WHERE rolname IN ('ap_employee_worker','ap_employee_execution_owner')))
 OR EXISTS(SELECT 1 FROM pg_class WHERE relowner=(SELECT oid FROM pg_roles WHERE rolname=session_user))
 OR has_schema_privilege(session_user,'public','CREATE') OR has_schema_privilege(session_user,'ap_execution','CREATE') OR has_database_privilege(session_user,current_database(),'CREATE')
 OR EXISTS(SELECT 1 FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind IN ('r','p') AND (has_table_privilege(session_user,oid,'INSERT,UPDATE,DELETE,TRUNCATE') OR has_any_column_privilege(session_user,oid,'INSERT,UPDATE')))
 OR (restriction IS NOT NULL AND restriction<>s.organization_id::text)
 THEN RAISE EXCEPTION 'INTAKE_SERVICE_AUTHORITY'; END IF;
 PERFORM set_config('app.current_organization_id',s.organization_id::text,true);
 RETURN s;
END $$;

-- Every write validates an objectively committed/live claim for email. The
-- principal's organization and service ID are never accepted as input authority.
CREATE FUNCTION ap_execution.intake_context(p_receipt uuid DEFAULT NULL,p_job uuid DEFAULT NULL,p_run uuid DEFAULT NULL,p_attempt integer DEFAULT NULL) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.intake_identity(); j public.background_jobs; r public.background_job_runs;
BEGIN
 IF s.purpose='EMAIL_INTAKE' AND p_receipt IS NOT NULL THEN
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=s.organization_id;
  SELECT * INTO r FROM public.background_job_runs WHERE id=p_run AND organization_id=s.organization_id;
  IF NOT EXISTS(SELECT 1 FROM public.inbound_messages m JOIN public.email_intake_routes route ON route.id=m.route_id AND route.organization_id=m.organization_id
    WHERE m.id=p_receipt AND m.organization_id=s.organization_id AND m.current_job_id=p_job AND route.processor_service_identity_id=s.id AND route.status IN ('ACTIVE','DRAINING') AND route.source_retention_confirmed)
   OR j.id IS NULL OR r.id IS NULL OR j.job_type<>'EMAIL_INTAKE' OR j.status<>'RUNNING' OR j.attempt_count IS DISTINCT FROM p_attempt OR r.attempt_number IS DISTINCT FROM p_attempt
   OR r.job_id<>j.id OR r.finished_at IS NOT NULL OR r.claim_service_identity_id IS DISTINCT FROM s.id OR j.lease_owner IS DISTINCT FROM r.lease_owner
   OR j.lease_expires_at<=clock_timestamp() OR r.claim_transaction_id IS NULL OR r.claim_transaction_id=pg_current_xact_id() OR pg_xact_status(r.claim_transaction_id) IS DISTINCT FROM 'committed'
  THEN RAISE EXCEPTION 'EMAIL_FENCE'; END IF;
 ELSIF p_receipt IS NOT NULL OR p_job IS NOT NULL OR p_run IS NOT NULL OR p_attempt IS NOT NULL THEN
  RAISE EXCEPTION 'INTAKE_PRINCIPAL_SHAPE';
 END IF;
 RETURN jsonb_build_object('organization_id',s.organization_id,'service_identity_id',s.id,'purpose',s.purpose,
 'machine_issuer',s.machine_issuer,'machine_subject',s.machine_subject,'machine_audience',s.machine_audience);
END $$;

-- RLS ceilings are session-identity-derived, never just a writable tenant GUC.
DO $policies$ DECLARE t text; e text; scope text; old text;
BEGIN
 e:='organization_id=(SELECT organization_id FROM public.service_identities WHERE database_role_name=session_user AND status=''ACTIVE'' AND purpose IN (''EMAIL_INTAKE'',''MACHINE_INTAKE'')) AND (NULLIF(current_setting(''app.current_organization_id'',true),'''') IS NULL OR organization_id::text=current_setting(''app.current_organization_id'',true))';
 FOREACH t IN ARRAY ARRAY['email_intake_routes','inbound_messages','inbound_message_parts'] LOOP
  EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC,ap_employee_user,ap_employee_worker,ap_employee_execution_owner',t);
  EXECUTE format('CREATE POLICY ingress_migration ON public.%I TO ap_employee_migration USING(true) WITH CHECK(true)',t);
  EXECUTE format('CREATE POLICY ingress_human ON public.%I FOR SELECT TO ap_employee_user USING(organization_id::text=current_setting(''app.current_organization_id'',true))',t);
  scope:='('||e||') AND EXISTS(SELECT 1 FROM public.service_identities WHERE database_role_name=session_user AND purpose=''EMAIL_INTAKE'')';
  EXECUTE format('CREATE POLICY ingress_owner ON public.%I TO ap_employee_execution_owner USING(%s) WITH CHECK(%s)',t,scope,scope);
  EXECUTE format('CREATE POLICY ingress_owner_ceiling ON public.%I AS RESTRICTIVE TO ap_employee_execution_owner USING(%s) WITH CHECK(%s)',t,scope,scope);
  EXECUTE format('CREATE POLICY ingress_worker ON public.%I FOR SELECT TO ap_employee_worker USING(%s)',t,scope);
  EXECUTE format('GRANT SELECT ON public.%I TO ap_employee_user,ap_employee_worker,ap_employee_execution_owner',t);
  EXECUTE format('GRANT INSERT,UPDATE ON public.%I TO ap_employee_execution_owner',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['intake_submissions','intake_attachments','intake_stored_objects','document_content_identities','documents'] LOOP
  scope:=e;
  IF t='intake_submissions' THEN
   scope:='('||e||') AND (service_identity_id=(SELECT id FROM public.service_identities WHERE database_role_name=session_user) OR (channel=''EMAIL'' AND EXISTS(SELECT 1 FROM public.service_identities WHERE database_role_name=session_user AND purpose=''EMAIL_INTAKE'')))';
  ELSIF t='intake_attachments' THEN
   scope:='('||e||') AND EXISTS(SELECT 1 FROM public.intake_submissions parent WHERE parent.id=submission_id AND parent.organization_id=intake_attachments.organization_id)';
  ELSIF t='intake_stored_objects' THEN
   scope:='('||e||') AND EXISTS(SELECT 1 FROM public.intake_attachments parent WHERE parent.id=attachment_id AND parent.organization_id=intake_stored_objects.organization_id)';
  END IF;
  EXECUTE format('CREATE POLICY intake_service_read ON public.%I FOR SELECT TO ap_employee_worker USING(%s)',t,scope);
  EXECUTE format('CREATE POLICY intake_service_owner ON public.%I TO ap_employee_execution_owner USING(%s) WITH CHECK(%s)',t,scope,scope);
  EXECUTE format('GRANT SELECT ON public.%I TO ap_employee_worker,ap_employee_execution_owner',t);
  EXECUTE format('GRANT INSERT ON public.%I TO ap_employee_execution_owner',t);
 END LOOP;
END $policies$;
GRANT UPDATE(document_id) ON public.intake_attachments TO ap_employee_execution_owner;
GRANT UPDATE(state,lease_token,lease_expires_at,failure_code,finished_at,cleanup_checked_at) ON public.intake_stored_objects TO ap_employee_execution_owner;
GRANT SELECT ON public.document_links TO ap_employee_execution_owner;
CREATE POLICY intake_service_links ON public.document_links FOR SELECT TO ap_employee_execution_owner USING(organization_id=(SELECT organization_id FROM public.service_identities WHERE database_role_name=session_user AND status='ACTIVE' AND purpose IN ('EMAIL_INTAKE','MACHINE_INTAKE')));

-- Broaden only the existing internal canonical scan producer, never scanner
-- attestation. No grant on enqueue_document_scan is given to an intake LOGIN.
GRANT CREATE ON SCHEMA ap_execution TO ap_employee_execution_owner;
SET LOCAL ROLE ap_employee_execution_owner;
CREATE OR REPLACE FUNCTION ap_execution.enqueue_document_scan(p_document uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE job uuid:=gen_random_uuid(); prior text:=current_setting('app.current_organization_id',true); source public.document_content_identities;
BEGIN
 IF session_user NOT IN ('ap_employee_user','ap_employee_migration') THEN PERFORM ap_execution.intake_identity(); END IF;
 SELECT * INTO source FROM public.document_content_identities WHERE document_id=p_document AND organization_id=NULLIF(prior,'')::uuid;
 IF source.document_id IS NULL THEN RAISE EXCEPTION 'SCAN_SOURCE'; END IF;
 IF EXISTS(SELECT 1 FROM public.document_scan_requests WHERE document_id=source.document_id AND organization_id=source.organization_id AND policy_version=1) THEN RETURN; END IF;
 IF NOT EXISTS(SELECT 1 FROM public.documents d WHERE d.id=source.document_id AND d.organization_id=source.organization_id AND d.content_sha256=source.content_sha256 AND d.size_bytes=source.size_bytes AND d.security_status='UNASSESSED') THEN RAISE EXCEPTION 'SCAN_SOURCE'; END IF;
 INSERT INTO public.background_jobs(id,organization_id,job_type,payload_version,payload,correlation_id,idempotency_key,status,attempt_count,max_attempts,run_after,timeout_seconds,created_at,updated_at)
 VALUES(job,source.organization_id,'DOCUMENT_SECURITY_SCAN',1,jsonb_build_object('document_id',source.document_id,'policy_version',1),gen_random_uuid(),'document-scan:v1:'||source.document_id::text,'PENDING',0,3,clock_timestamp(),60,clock_timestamp(),clock_timestamp());
 INSERT INTO public.document_scan_requests(job_id,organization_id,document_id,content_sha256,size_bytes) VALUES(job,source.organization_id,source.document_id,source.content_sha256,source.size_bytes);
 PERFORM ap_execution.scan_audit('document.scan_scheduled',source.document_id,NULL,jsonb_build_object('origin','SYSTEM','job_id',job,'policy_version',1));
END $$;
RESET ROLE;
REVOKE CREATE ON SCHEMA ap_execution FROM ap_employee_execution_owner;

-- Extend existing restrictive owner ceilings explicitly; no review-table ACLs.
DO $owner_policies$ DECLARE t text; p text; old text; old_check text; extra text;
BEGIN
 FOREACH t IN ARRAY ARRAY['background_jobs','background_job_runs','audit_events','document_scan_requests','document_security_state'] LOOP
  extra:='organization_id=(SELECT organization_id FROM public.service_identities WHERE database_role_name=session_user AND status=''ACTIVE'' AND purpose IN (''EMAIL_INTAKE'',''MACHINE_INTAKE'')) AND organization_id::text=current_setting(''app.current_organization_id'',true)';
  IF t='background_jobs' THEN extra:='('||extra||') AND job_type IN (''EMAIL_INTAKE'',''DOCUMENT_SECURITY_SCAN'')';
  ELSIF t='background_job_runs' THEN extra:='('||extra||') AND EXISTS(SELECT 1 FROM public.background_jobs j WHERE j.id=job_id AND j.organization_id=background_job_runs.organization_id AND j.job_type=''EMAIL_INTAKE'')'; END IF;
  IF t IN ('document_scan_requests','document_security_state') THEN
   SELECT qual,with_check INTO old,old_check FROM pg_policies WHERE schemaname='public' AND tablename=t AND policyname='scan_owner_ceiling';
   EXECUTE format('ALTER POLICY scan_owner_ceiling ON public.%I USING((%s) OR (%s)) WITH CHECK((%s) OR (%s))',t,old,extra,coalesce(old_check,old),extra);
  ELSE
   FOREACH p IN ARRAY ARRAY['execution_owner_'||t,'execution_owner_ceiling_'||t] LOOP
    SELECT qual,with_check INTO old,old_check FROM pg_policies WHERE schemaname='public' AND tablename=t AND policyname=p;
    EXECUTE format('ALTER POLICY %I ON public.%I USING((%s) OR (%s)) WITH CHECK((%s) OR (%s))',p,t,old,extra,coalesce(old_check,old),extra);
   END LOOP;
  END IF;
  EXECUTE format('CREATE POLICY ingress_owner_extension ON public.%I TO ap_employee_execution_owner USING(%s) WITH CHECK(%s)',t,extra,extra);
 END LOOP;
END $owner_policies$;

CREATE FUNCTION ap_execution.intake_write(p_operation text,p_values jsonb,p_receipt uuid DEFAULT NULL,p_job uuid DEFAULT NULL,p_run uuid DEFAULT NULL,p_attempt integer DEFAULT NULL) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE ctx jsonb:=ap_execution.intake_context(p_receipt,p_job,p_run,p_attempt); org uuid:=(ctx->>'organization_id')::uuid; sid uuid:=(ctx->>'service_identity_id')::uuid;
 sub public.intake_submissions; att public.intake_attachments; obj public.intake_stored_objects; doc public.documents; ident public.document_content_identities;
 identity uuid:=(p_values->>'id')::uuid; found_id uuid; meta jsonb; code text;
BEGIN
 IF jsonb_typeof(p_values) IS DISTINCT FROM 'object' OR octet_length(p_values::text)>20000 OR (ctx->>'purpose'='EMAIL_INTAKE' AND p_receipt IS NULL) THEN RAISE EXCEPTION 'INTAKE_WRITE_SHAPE'; END IF;
 IF p_operation='read_status' THEN
  SELECT * INTO sub FROM public.intake_submissions WHERE id=identity AND organization_id=org;
  IF sub.id IS NULL OR NOT ((ctx->>'purpose'='MACHINE_INTAKE' AND sub.service_identity_id=sid AND sub.channel='API') OR (ctx->>'purpose'='EMAIL_INTAKE' AND sub.inbound_message_id=p_receipt AND sub.channel='EMAIL')) THEN RETURN NULL; END IF;
  RETURN jsonb_build_object('submission',jsonb_build_object('id',sub.id,'correlation_id',sub.correlation_id,'channel',sub.channel,'attachment_count',sub.attachment_count),
   'attachments',(SELECT coalesce(jsonb_agg(jsonb_build_object('id',a.id,'ordinal',a.ordinal,'filename',a.filename,'detected_content_type',a.detected_content_type,'size_bytes',a.size_bytes,'document_id',a.document_id) ORDER BY a.ordinal),'[]') FROM public.intake_attachments a WHERE a.submission_id=sub.id AND a.organization_id=org),
   'latest',(SELECT coalesce(jsonb_agg(to_jsonb(x)),'[]') FROM (SELECT DISTINCT ON (o.attachment_id) o.attachment_id,o.state,o.failure_code FROM public.intake_stored_objects o JOIN public.intake_attachments a ON a.id=o.attachment_id AND a.organization_id=o.organization_id WHERE a.submission_id=sub.id AND a.organization_id=org ORDER BY o.attachment_id,o.created_at DESC,o.id DESC) x),
   'security',(SELECT coalesce(jsonb_agg(to_jsonb(x)),'[]') FROM (SELECT st.document_id,st.status,j.status AS job_status,j.attempt_count,j.run_after FROM public.document_security_state st JOIN public.intake_attachments a ON a.document_id=st.document_id AND a.organization_id=st.organization_id LEFT JOIN public.background_jobs j ON j.id=st.job_id AND j.organization_id=st.organization_id WHERE a.submission_id=sub.id AND a.organization_id=org) x));
 ELSIF p_operation='intake_submissions' THEN
  sub:=jsonb_populate_record(NULL::public.intake_submissions,p_values);
  IF sub.organization_id IS DISTINCT FROM org OR sub.service_identity_id IS DISTINCT FROM sid OR sub.user_id IS NOT NULL OR sub.origin<>'INTEGRATION'
   OR sub.idempotency_key !~ '^[A-Za-z0-9._:-]{1,128}$' OR sub.request_sha256 !~ '^[0-9a-f]{64}$'
   OR (ctx->>'purpose'='EMAIL_INTAKE' AND (sub.channel<>'EMAIL' OR sub.inbound_message_id IS DISTINCT FROM p_receipt OR sub.idempotency_key<>'email:'||p_receipt::text))
   OR (ctx->>'purpose'='MACHINE_INTAKE' AND (sub.channel<>'API' OR sub.inbound_message_id IS NOT NULL))
  THEN RAISE EXCEPTION 'INTAKE_SUBMISSION_AUTHORITY'; END IF;
  INSERT INTO public.intake_submissions(id,organization_id,user_id,service_identity_id,inbound_message_id,source_system,external_reference,channel,origin,idempotency_key,request_sha256,correlation_id,attachment_count)
  VALUES(sub.id,org,NULL,sid,sub.inbound_message_id,sub.source_system,sub.external_reference,sub.channel,'INTEGRATION',sub.idempotency_key,sub.request_sha256,sub.correlation_id,sub.attachment_count);
 ELSIF p_operation='document_linked' THEN
  RETURN to_jsonb(EXISTS(SELECT 1 FROM public.document_links WHERE organization_id=org AND document_id=identity));
 ELSIF p_operation='document_content_identities' THEN
  ident:=jsonb_populate_record(NULL::public.document_content_identities,p_values);
  IF ident.organization_id IS DISTINCT FROM org OR NOT EXISTS(SELECT 1 FROM public.documents d WHERE d.id=ident.document_id AND d.organization_id=org AND d.content_sha256=ident.content_sha256 AND d.size_bytes=ident.size_bytes) OR NOT EXISTS(SELECT 1 FROM public.intake_attachments a JOIN public.intake_submissions s ON s.id=a.submission_id AND s.organization_id=a.organization_id JOIN public.intake_stored_objects o ON o.attachment_id=a.id AND o.organization_id=a.organization_id
   WHERE a.organization_id=org AND a.content_sha256=ident.content_sha256 AND a.size_bytes=ident.size_bytes AND o.state='UPLOADING' AND o.lease_expires_at>clock_timestamp()
   AND ((s.service_identity_id=sid AND s.channel='API') OR (s.inbound_message_id=p_receipt AND s.channel='EMAIL'))) THEN RAISE EXCEPTION 'INTAKE_CONTENT_AUTHORITY'; END IF;
  INSERT INTO public.document_content_identities(id,organization_id,content_sha256,size_bytes,document_id) VALUES(ident.id,org,ident.content_sha256,ident.size_bytes,ident.document_id);
 ELSIF p_operation='audit' THEN
  code:=p_values->>'code'; meta:=p_values->'metadata';
  IF NOT ((code='authorization_denied' AND identity=sid) OR EXISTS(SELECT 1 FROM public.intake_submissions ss LEFT JOIN public.intake_attachments aa ON aa.submission_id=ss.id AND aa.organization_id=ss.organization_id LEFT JOIN public.intake_stored_objects oo ON oo.attachment_id=aa.id AND oo.organization_id=aa.organization_id WHERE ss.organization_id=org AND ((ctx->>'purpose'='MACHINE_INTAKE' AND ss.service_identity_id=sid AND ss.channel='API') OR (ctx->>'purpose'='EMAIL_INTAKE' AND ss.inbound_message_id=p_receipt AND ss.channel='EMAIL')) AND identity IN (ss.id,aa.id,oo.id))) THEN RAISE EXCEPTION 'INTAKE_AUDIT_SCOPE'; END IF;
  IF code NOT IN ('reserved','attachment_finalized','write_incomplete','cleanup_required','upload_expired','late_publication_observed','orphan_cleaned','replayed','conflict','authorization_denied')
   OR jsonb_typeof(meta) IS DISTINCT FROM 'object' OR octet_length(meta::text)>1024 OR EXISTS(SELECT 1 FROM jsonb_object_keys(meta) k WHERE k NOT IN ('attachment_count','channel','document_id','reused','security_status','failure_code'))
  THEN RAISE EXCEPTION 'INTAKE_AUDIT_SHAPE'; END IF;
  IF code NOT IN ('replayed','conflict','authorization_denied') OR NOT EXISTS(SELECT 1 FROM public.audit_events WHERE organization_id=org AND entity_id=identity AND event_type='intake.'||code) THEN
   INSERT INTO public.audit_events(id,organization_id,actor_service_identity_id,event_type,entity_type,entity_id,metadata,occurred_at)
   VALUES(gen_random_uuid(),org,sid,'intake.'||code,'intake',identity,meta||jsonb_build_object('actor_type','INTEGRATION'),clock_timestamp());
  END IF;
 ELSE
  IF p_operation='intake_attachments' THEN
   att:=jsonb_populate_record(NULL::public.intake_attachments,p_values);
   SELECT * INTO sub FROM public.intake_submissions WHERE id=att.submission_id AND organization_id=org;
  ELSIF p_operation IN ('bind_attachment') OR (p_operation='lock' AND p_values->>'table'='intake_attachments') THEN
   SELECT * INTO att FROM public.intake_attachments WHERE id=identity AND organization_id=org;
   SELECT * INTO sub FROM public.intake_submissions WHERE id=att.submission_id AND organization_id=org;
  ELSIF p_operation='documents' THEN
   doc:=jsonb_populate_record(NULL::public.documents,p_values);
   SELECT * INTO obj FROM public.intake_stored_objects WHERE org::text||'/'||id::text=doc.storage_reference AND organization_id=org;
   SELECT * INTO att FROM public.intake_attachments WHERE id=obj.attachment_id AND organization_id=org;
   SELECT * INTO sub FROM public.intake_submissions WHERE id=att.submission_id AND organization_id=org;
  ELSE
   IF p_operation='intake_stored_objects' THEN obj:=jsonb_populate_record(NULL::public.intake_stored_objects,p_values);
   ELSE SELECT * INTO obj FROM public.intake_stored_objects WHERE id=identity AND organization_id=org; END IF;
   SELECT * INTO att FROM public.intake_attachments WHERE id=obj.attachment_id AND organization_id=org;
   SELECT * INTO sub FROM public.intake_submissions WHERE id=att.submission_id AND organization_id=org;
  END IF;
  IF sub.id IS NULL OR NOT ((ctx->>'purpose'='MACHINE_INTAKE' AND sub.service_identity_id=sid AND sub.channel='API') OR (ctx->>'purpose'='EMAIL_INTAKE' AND sub.inbound_message_id=p_receipt AND sub.channel='EMAIL')) THEN RAISE EXCEPTION 'INTAKE_SCOPE'; END IF;
  CASE p_operation
  WHEN 'intake_attachments' THEN
   IF att.organization_id IS DISTINCT FROM org OR att.document_id IS NOT NULL THEN RAISE EXCEPTION 'INTAKE_SCOPE'; END IF;
   INSERT INTO public.intake_attachments(id,organization_id,submission_id,ordinal,filename,claimed_content_type,detected_content_type,content_sha256,size_bytes) VALUES(att.id,org,sub.id,att.ordinal,att.filename,att.claimed_content_type,att.detected_content_type,att.content_sha256,att.size_bytes);
  WHEN 'intake_stored_objects' THEN
   IF obj.organization_id IS DISTINCT FROM org OR obj.lease_token IS NULL OR obj.lease_expires_at IS NULL OR obj.lease_expires_at<=clock_timestamp() OR obj.lease_expires_at>clock_timestamp()+interval '5 minutes' THEN RAISE EXCEPTION 'INTAKE_OBJECT_AUTHORITY'; END IF;
   INSERT INTO public.intake_stored_objects(id,organization_id,attachment_id,state,lease_token,lease_expires_at) VALUES(obj.id,org,att.id,'UPLOADING',obj.lease_token,obj.lease_expires_at);
  WHEN 'documents' THEN
   IF obj.state IS DISTINCT FROM 'UPLOADING' OR obj.lease_expires_at<=clock_timestamp() OR doc.content_sha256 IS DISTINCT FROM att.content_sha256 OR doc.size_bytes IS DISTINCT FROM att.size_bytes OR doc.original_filename IS DISTINCT FROM att.filename OR doc.content_type IS DISTINCT FROM att.detected_content_type THEN RAISE EXCEPTION 'INTAKE_DOCUMENT_SOURCE'; END IF;
   IF doc.organization_id IS DISTINCT FROM org OR doc.source IS DISTINCT FROM (CASE WHEN ctx->>'purpose'='EMAIL_INTAKE' THEN 'EMAIL' ELSE 'API_INTEGRATION' END) OR doc.created_by_actor_type IS DISTINCT FROM 'INTEGRATION' OR doc.created_by_user_id IS NOT NULL THEN RAISE EXCEPTION 'INTAKE_DOCUMENT_ACTOR'; END IF;
   INSERT INTO public.documents(id,organization_id,original_filename,content_type,size_bytes,storage_reference,content_sha256,source,security_status,created_by_actor_type)
   VALUES(doc.id,org,doc.original_filename,doc.content_type,doc.size_bytes,doc.storage_reference,doc.content_sha256,doc.source,'UNASSESSED','INTEGRATION');
  WHEN 'bind_attachment' THEN
   IF NOT EXISTS(SELECT 1 FROM public.document_content_identities i WHERE i.organization_id=org AND i.document_id=(p_values->>'document_id')::uuid AND i.content_sha256=att.content_sha256 AND i.size_bytes=att.size_bytes) THEN RAISE EXCEPTION 'INTAKE_ATTACHMENT_IDENTITY'; END IF;
   UPDATE public.intake_attachments SET document_id=(p_values->>'document_id')::uuid WHERE id=identity AND organization_id=org;
  WHEN 'finish_object' THEN
   IF p_values->>'state' NOT IN ('REFERENCED','ORPHAN','CLEANED') OR obj.state='REFERENCED' THEN RAISE EXCEPTION 'INTAKE_OBJECT_STATE'; END IF;
   IF p_values->>'state'='CLEANED' AND EXISTS(SELECT 1 FROM public.documents WHERE organization_id=org AND storage_reference=org::text||'/'||identity::text) THEN RAISE EXCEPTION 'INTAKE_REFERENCED_OBJECT'; END IF;
   UPDATE public.intake_stored_objects SET state=p_values->>'state',lease_token=NULL,lease_expires_at=NULL,failure_code=p_values->>'failure_code',finished_at=clock_timestamp(),cleanup_checked_at=CASE WHEN p_values->>'state'='CLEANED' THEN clock_timestamp() END WHERE id=identity AND organization_id=org;
  WHEN 'watch_object' THEN UPDATE public.intake_stored_objects SET cleanup_checked_at=clock_timestamp() WHERE id=identity AND organization_id=org AND state='CLEANED';
  WHEN 'lock' THEN
   IF p_values->>'table'='intake_attachments' THEN
    SELECT id INTO found_id FROM public.intake_attachments WHERE id=identity AND organization_id=org FOR UPDATE;
   ELSIF p_values->>'table'='intake_stored_objects' THEN
    IF (p_values->>'skip')::boolean THEN SELECT id INTO found_id FROM public.intake_stored_objects WHERE id=identity AND organization_id=org FOR UPDATE SKIP LOCKED;
    ELSE SELECT id INTO found_id FROM public.intake_stored_objects WHERE id=identity AND organization_id=org FOR UPDATE; END IF;
   ELSE RAISE EXCEPTION 'INTAKE_LOCK_SHAPE'; END IF;
   RETURN to_jsonb(found_id IS NOT NULL);
  ELSE RAISE EXCEPTION 'INTAKE_WRITE_OPERATION';
  END CASE;
 END IF;
 PERFORM ap_execution.intake_context(p_receipt,p_job,p_run,p_attempt);
 RETURN 'true'::jsonb;
END $$;

-- Operator-visible service evidence makes downgrade refusal global under FORCE RLS.
CREATE POLICY ingress_operator_evidence ON public.intake_submissions FOR SELECT TO ap_employee_migration USING(origin='INTEGRATION');
