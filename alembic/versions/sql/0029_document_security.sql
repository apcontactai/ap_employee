-- The database authenticates purpose, content identity, policy and fencing.
-- Only the designated scanner principal may attest external scanner observations.
-- AP workers and API callers cannot manufacture this evidence or its projection.
ALTER TABLE public.document_content_identities ADD CONSTRAINT uq_content_scan_source
 UNIQUE(document_id,organization_id,content_sha256,size_bytes);

CREATE TABLE public.document_scan_requests (
 job_id uuid PRIMARY KEY, organization_id uuid NOT NULL, document_id uuid NOT NULL,
 content_sha256 varchar(64) NOT NULL, size_bytes integer NOT NULL,
 policy_version integer NOT NULL DEFAULT 1 CHECK(policy_version=1),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(document_id,organization_id,policy_version),
 UNIQUE(job_id,organization_id,document_id,content_sha256,size_bytes),
 FOREIGN KEY(job_id,organization_id) REFERENCES public.background_jobs(id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(document_id,organization_id,content_sha256,size_bytes)
 REFERENCES public.document_content_identities(document_id,organization_id,content_sha256,size_bytes) ON DELETE RESTRICT
);
CREATE TABLE public.document_security_assessments (
 run_id uuid PRIMARY KEY, job_id uuid NOT NULL, organization_id uuid NOT NULL, document_id uuid NOT NULL,
 content_sha256 varchar(64) NOT NULL, size_bytes integer NOT NULL,
 policy_version integer NOT NULL CHECK(policy_version=1),
 service_identity_id uuid NOT NULL, observer_service_identity_id uuid NOT NULL,
 outcome varchar(24) NOT NULL CHECK(outcome IN ('CLEAN','PROHIBITED','INCONCLUSIVE','TECHNICAL_ERROR','LEASE_EXPIRED')),
 code varchar(40) NOT NULL CHECK(code IN ('POLICY_ACCEPTED','PROHIBITED_CONTENT','SCANNER_PROVENANCE_INVALID',
 'SCANNER_RESOURCE_LIMIT','SCANNER_SIZE_LIMIT','SCANNER_EMPTY_CONTENT','SCANNER_RESPONSE_INVALID',
 'SCANNER_DEFINITIONS_CHANGED','SCANNER_TIMEOUT','SCANNER_UNAVAILABLE','SCANNER_PROTOCOL_ERROR',
 'STORAGE_UNAVAILABLE','STORAGE_INTEGRITY','LEASE_EXPIRED','SCANNER_DEFINITIONS_STALE','SCANNER_ENGINE_FAILURE')),
 provider varchar(16) NOT NULL CHECK(provider IN ('CLAMAV','SYSTEM')),
 engine_version varchar(32), definition_version varchar(20), definition_time timestamptz,
 started_at timestamptz NOT NULL, observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 audit_event_id uuid NOT NULL UNIQUE REFERENCES public.audit_events(id) ON DELETE RESTRICT,
 UNIQUE(run_id,organization_id,document_id,job_id),
 FOREIGN KEY(job_id,organization_id,document_id,content_sha256,size_bytes)
 REFERENCES public.document_scan_requests(job_id,organization_id,document_id,content_sha256,size_bytes) ON DELETE RESTRICT,
 FOREIGN KEY(run_id,organization_id) REFERENCES public.background_job_runs(id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(service_identity_id,organization_id) REFERENCES public.service_identities(id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(observer_service_identity_id,organization_id) REFERENCES public.service_identities(id,organization_id) ON DELETE RESTRICT,
 CHECK(observed_at>=started_at),
 CHECK((outcome='CLEAN' AND code='POLICY_ACCEPTED' AND provider='CLAMAV'
 AND engine_version IS NOT NULL AND definition_version IS NOT NULL AND definition_time IS NOT NULL)
 OR (outcome='PROHIBITED' AND code='PROHIBITED_CONTENT' AND provider='CLAMAV'
 AND engine_version IS NOT NULL AND definition_version IS NOT NULL)
 OR (outcome='INCONCLUSIVE' AND code IN ('SCANNER_PROVENANCE_INVALID','SCANNER_RESOURCE_LIMIT','SCANNER_SIZE_LIMIT',
 'SCANNER_EMPTY_CONTENT','SCANNER_RESPONSE_INVALID','SCANNER_DEFINITIONS_CHANGED','SCANNER_DEFINITIONS_STALE'))
 OR (outcome='TECHNICAL_ERROR' AND code IN ('SCANNER_TIMEOUT','SCANNER_UNAVAILABLE','SCANNER_PROTOCOL_ERROR','STORAGE_UNAVAILABLE','STORAGE_INTEGRITY','SCANNER_ENGINE_FAILURE','SCANNER_DEFINITIONS_CHANGED'))
 OR (outcome='LEASE_EXPIRED' AND code='LEASE_EXPIRED' AND provider='SYSTEM')),
 CHECK(engine_version IS NULL OR engine_version ~ '^[0-9]{1,3}(\.[0-9]{1,3}){1,3}[-a-zA-Z0-9.]{0,12}$'),
 CHECK(definition_version IS NULL OR definition_version ~ '^[0-9]{1,20}$')
);
CREATE TABLE public.document_security_state (
 document_id uuid NOT NULL, organization_id uuid NOT NULL, job_id uuid NOT NULL, assessment_run_id uuid NOT NULL,
 status varchar(24) NOT NULL CHECK(status IN ('RELEASED','REJECTED','REVIEW_REQUIRED','SECURITY_ERROR')),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(document_id,organization_id),
 FOREIGN KEY(assessment_run_id,organization_id,document_id,job_id)
 REFERENCES public.document_security_assessments(run_id,organization_id,document_id,job_id) ON DELETE RESTRICT
);

-- Preserve the existing AP ceiling; extend only the execution owner's job/run
-- and audit policies for purpose-isolated scan work and the atomic intake producer.
ALTER POLICY worker_own_service_identity ON public.service_identities USING
 (database_role_name=session_user AND status='ACTIVE' AND purpose IN ('AP_WORK_ITEM_STEP','DOCUMENT_SECURITY_SCAN'));

CREATE FUNCTION ap_execution.scan_identity() RETURNS public.service_identities
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; restriction text:=current_setting('app.current_organization_id',true); narrowed uuid;
BEGIN
 IF current_setting('transaction_isolation')<>'read committed' THEN RAISE EXCEPTION 'SCAN_ISOLATION'; END IF;
 SELECT * INTO s FROM public.service_identities WHERE database_role_name=session_user;
 IF s.id IS NULL OR s.status<>'ACTIVE' OR s.purpose<>'DOCUMENT_SECURITY_SCAN'
 OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolcanlogin AND rolinherit
 AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls)
 OR (SELECT count(*) FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=session_user))<>1
 OR NOT EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles g ON g.oid=m.roleid
 WHERE m.member=(SELECT oid FROM pg_roles WHERE rolname=session_user) AND g.rolname='ap_employee_worker'
 AND NOT g.rolcanlogin AND NOT g.rolinherit AND NOT g.rolsuper AND NOT g.rolcreatedb AND NOT g.rolcreaterole AND NOT g.rolreplication AND NOT g.rolbypassrls
 AND NOT m.admin_option AND m.inherit_option AND m.set_option)
 OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='ap_employee_execution_owner' AND NOT rolcanlogin AND NOT rolinherit
 AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls)
 OR EXISTS(SELECT 1 FROM pg_auth_members WHERE member IN
   (SELECT oid FROM pg_roles WHERE rolname IN ('ap_employee_worker','ap_employee_execution_owner')))
 OR (SELECT count(*) FROM pg_auth_members WHERE roleid=(SELECT oid FROM pg_roles WHERE rolname='ap_employee_execution_owner'))<>1
 OR NOT EXISTS(SELECT 1 FROM pg_auth_members WHERE roleid=(SELECT oid FROM pg_roles WHERE rolname='ap_employee_execution_owner')
   AND member=(SELECT oid FROM pg_roles WHERE rolname='ap_employee_migration') AND NOT admin_option AND NOT inherit_option AND set_option)
 OR EXISTS(SELECT 1 FROM pg_database WHERE datdba IN (SELECT oid FROM pg_roles WHERE rolname IN (session_user,'ap_employee_worker','ap_employee_execution_owner')))
 OR EXISTS(SELECT 1 FROM pg_namespace WHERE nspowner IN (SELECT oid FROM pg_roles WHERE rolname IN (session_user,'ap_employee_worker','ap_employee_execution_owner')))
 OR EXISTS(SELECT 1 FROM pg_class WHERE relowner IN (SELECT oid FROM pg_roles WHERE rolname IN (session_user,'ap_employee_worker','ap_employee_execution_owner')))
 OR EXISTS(SELECT 1 FROM pg_proc WHERE proowner IN (SELECT oid FROM pg_roles WHERE rolname IN (session_user,'ap_employee_worker')))
 OR has_schema_privilege(session_user,'public','CREATE') OR has_schema_privilege(session_user,'ap_execution','CREATE')
 OR has_schema_privilege('ap_employee_execution_owner','public','CREATE') OR has_schema_privilege('ap_employee_execution_owner','ap_execution','CREATE')
 THEN RAISE EXCEPTION 'SCAN_IDENTITY'; END IF;
 IF NULLIF(restriction,'') IS NOT NULL THEN
  BEGIN narrowed:=restriction::uuid;
  EXCEPTION WHEN invalid_text_representation THEN RAISE EXCEPTION 'SCAN_TENANT_RESTRICTION'; END;
  IF narrowed<>s.organization_id THEN RAISE EXCEPTION 'SCAN_TENANT_RESTRICTION'; END IF;
 END IF;
 PERFORM set_config('app.current_organization_id',s.organization_id::text,true);
 RETURN s;
END $$;

-- The migration substitutes exact static policy expressions below, not caller SQL.
DO $policies$
DECLARE t text; expression text; suffix text;
BEGIN
 FOREACH t IN ARRAY ARRAY['background_jobs','background_job_runs','audit_events'] LOOP
  expression:='organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status=''ACTIVE'' AND s.purpose IN (''AP_WORK_ITEM_STEP'',''DOCUMENT_SECURITY_SCAN''))';
  IF t='background_jobs' THEN
   expression:='('||expression||') AND ((job_type=''AP_WORK_ITEM_STEP'' AND EXISTS(SELECT 1 FROM public.service_identities s WHERE s.database_role_name=session_user AND s.purpose=''AP_WORK_ITEM_STEP'')) OR (job_type=''DOCUMENT_SECURITY_SCAN'' AND EXISTS(SELECT 1 FROM public.service_identities s WHERE s.database_role_name=session_user AND s.purpose=''DOCUMENT_SECURITY_SCAN'')))';
  ELSIF t='background_job_runs' THEN
   expression:='('||expression||') AND EXISTS(SELECT 1 FROM public.background_jobs j WHERE j.id=job_id AND j.organization_id=background_job_runs.organization_id)';
  END IF;
  IF t IN ('background_jobs','audit_events') THEN
   expression:='('||expression||') OR (session_user IN (''ap_employee_user'',''ap_employee_migration'') AND organization_id=NULLIF(current_setting(''app.current_organization_id'',true),'''')::uuid'||CASE WHEN t='background_jobs' THEN ' AND job_type=''DOCUMENT_SECURITY_SCAN''' ELSE '' END||')';
  END IF;
  FOREACH suffix IN ARRAY ARRAY['','ceiling_'] LOOP
   EXECUTE format('ALTER POLICY %I ON public.%I USING (%s) WITH CHECK (%s)','execution_owner_'||suffix||t,t,expression,expression);
  END LOOP;
 END LOOP;
 FOREACH t IN ARRAY ARRAY['document_scan_requests','document_security_assessments','document_security_state'] LOOP
  EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC,ap_employee_worker,ap_employee_user',t);
  EXECUTE format('CREATE POLICY scan_migration ON public.%I TO ap_employee_migration USING(true) WITH CHECK(true)',t);
  EXECUTE format('CREATE POLICY scan_tenant ON public.%I FOR SELECT TO ap_employee_user USING(organization_id=NULLIF(current_setting(''app.current_organization_id'',true),'''')::uuid)',t);
  expression:='organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status=''ACTIVE'' AND s.purpose=''DOCUMENT_SECURITY_SCAN'') AND (NULLIF(current_setting(''app.current_organization_id'',true),'''') IS NULL OR organization_id::text=current_setting(''app.current_organization_id'',true))';
  EXECUTE format('CREATE POLICY scan_worker ON public.%I FOR SELECT TO ap_employee_worker USING(%s)',t,expression);
  EXECUTE format('CREATE POLICY scan_worker_ceiling ON public.%I AS RESTRICTIVE TO ap_employee_worker USING(%s)',t,expression);
  expression:='('||expression||') OR (session_user IN (''ap_employee_user'',''ap_employee_migration'') AND organization_id=NULLIF(current_setting(''app.current_organization_id'',true),'''')::uuid)';
  EXECUTE format('CREATE POLICY scan_owner ON public.%I TO ap_employee_execution_owner USING(%s) WITH CHECK(%s)',t,expression,expression);
  EXECUTE format('CREATE POLICY scan_owner_ceiling ON public.%I AS RESTRICTIVE TO ap_employee_execution_owner USING(%s) WITH CHECK(%s)',t,expression,expression);
  EXECUTE format('GRANT SELECT ON public.%I TO ap_employee_user,ap_employee_worker',t);
  EXECUTE format('GRANT SELECT,INSERT ON public.%I TO ap_employee_execution_owner',t);
 END LOOP;
END $policies$;
GRANT UPDATE(status,assessment_run_id,job_id,updated_at) ON public.document_security_state TO ap_employee_execution_owner;
GRANT INSERT(id,organization_id,job_type,payload_version,payload,correlation_id,idempotency_key,status,attempt_count,max_attempts,run_after,timeout_seconds,created_at,updated_at)
 ON public.background_jobs TO ap_employee_execution_owner;
GRANT SELECT ON public.documents,public.document_content_identities TO ap_employee_execution_owner;
CREATE POLICY scan_owner_documents ON public.documents TO ap_employee_execution_owner USING
 (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid);
CREATE POLICY scan_owner_content ON public.document_content_identities TO ap_employee_execution_owner USING
 (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid);
CREATE POLICY scan_worker_jobs_narrowing ON public.background_jobs AS RESTRICTIVE TO ap_employee_worker USING(job_type='AP_WORK_ITEM_STEP');

CREATE FUNCTION ap_execution.scan_audit(p_type text,p_entity uuid,p_identity uuid,p_metadata jsonb DEFAULT '{}') RETURNS uuid
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE result uuid:=gen_random_uuid();
BEGIN
 INSERT INTO public.audit_events(id,organization_id,actor_user_id,actor_service_identity_id,actor_employee_id,event_type,entity_type,entity_id,metadata,occurred_at)
 VALUES(result,NULLIF(current_setting('app.current_organization_id',true),'')::uuid,NULL,p_identity,NULL,p_type,'document_security',p_entity,p_metadata,clock_timestamp());
 RETURN result;
END $$;

CREATE FUNCTION ap_execution.enqueue_document_scan(p_document uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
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
END $$;
CREATE FUNCTION ap_execution.schedule_document_scan() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
 IF TG_TABLE_NAME<>'document_content_identities' OR TG_OP<>'INSERT'
 OR NEW.organization_id::text IS DISTINCT FROM current_setting('app.current_organization_id',true)
 THEN RAISE EXCEPTION 'SCAN_SOURCE'; END IF;
 PERFORM ap_execution.enqueue_document_scan(NEW.document_id);
 RETURN NEW;
END $$;
CREATE TRIGGER document_scan_required AFTER INSERT ON public.document_content_identities
FOR EACH ROW EXECUTE FUNCTION ap_execution.schedule_document_scan();

CREATE FUNCTION ap_execution.guard_scan_history() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; r public.background_job_runs; j public.background_jobs; a public.document_security_assessments;
BEGIN
 IF current_user<>'ap_employee_execution_owner' OR TG_OP='DELETE' THEN RAISE EXCEPTION 'SCAN_HISTORY_AUTHORITY'; END IF;
 IF TG_OP='UPDATE' AND TG_TABLE_NAME<>'document_security_state' THEN RAISE EXCEPTION 'SCAN_HISTORY_IMMUTABLE'; END IF;
 IF TG_TABLE_NAME='document_security_assessments' THEN
  s:=ap_execution.scan_identity();
  SELECT * INTO r FROM public.background_job_runs WHERE id=NEW.run_id AND organization_id=s.organization_id;
  SELECT * INTO j FROM public.background_jobs WHERE id=NEW.job_id AND organization_id=s.organization_id;
  IF r.id IS NULL OR j.id IS NULL OR j.job_type<>'DOCUMENT_SECURITY_SCAN' OR r.job_id<>j.id OR j.status<>'RUNNING'
   OR r.finished_at IS NOT NULL OR r.attempt_number<>j.attempt_count OR r.lease_owner IS DISTINCT FROM j.lease_owner
   OR NEW.organization_id<>s.organization_id OR NEW.observer_service_identity_id<>s.id
   OR NEW.service_identity_id IS DISTINCT FROM r.claim_service_identity_id OR NEW.started_at IS DISTINCT FROM r.started_at
   OR (NEW.outcome='LEASE_EXPIRED' AND j.lease_expires_at>clock_timestamp())
   OR (NEW.outcome<>'LEASE_EXPIRED' AND (j.lease_expires_at<=clock_timestamp() OR r.claim_service_identity_id<>s.id))
   OR (NEW.outcome='CLEAN' AND (NEW.definition_time IS NULL OR NEW.definition_time<clock_timestamp()-interval '7 days' OR NEW.definition_time>clock_timestamp()+interval '1 day'))
   THEN RAISE EXCEPTION 'SCAN_HISTORY_FENCE'; END IF;
 ELSIF TG_TABLE_NAME='document_security_state' THEN
  s:=ap_execution.scan_identity();
  SELECT * INTO a FROM public.document_security_assessments WHERE run_id=NEW.assessment_run_id AND organization_id=s.organization_id;
  IF a.run_id IS NULL OR NEW.organization_id<>s.organization_id OR NEW.document_id<>a.document_id OR NEW.job_id<>a.job_id
   OR NEW.status IS DISTINCT FROM (CASE a.outcome WHEN 'CLEAN' THEN 'RELEASED' WHEN 'PROHIBITED' THEN 'REJECTED'
       WHEN 'INCONCLUSIVE' THEN 'REVIEW_REQUIRED' ELSE 'SECURITY_ERROR' END)
   THEN RAISE EXCEPTION 'SCAN_PROJECTION_INTEGRITY'; END IF;
  IF TG_OP='UPDATE' AND ((NEW.document_id,NEW.organization_id,NEW.job_id) IS DISTINCT FROM (OLD.document_id,OLD.organization_id,OLD.job_id))
   THEN RAISE EXCEPTION 'SCAN_PROJECTION_IDENTITY'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER scan_immutable BEFORE INSERT OR UPDATE OR DELETE ON public.document_scan_requests FOR EACH ROW EXECUTE FUNCTION ap_execution.guard_scan_history();
CREATE TRIGGER scan_immutable BEFORE INSERT OR UPDATE OR DELETE ON public.document_security_assessments FOR EACH ROW EXECUTE FUNCTION ap_execution.guard_scan_history();
CREATE TRIGGER scan_projection BEFORE INSERT OR UPDATE OR DELETE ON public.document_security_state FOR EACH ROW EXECUTE FUNCTION ap_execution.guard_scan_history();

CREATE FUNCTION ap_execution.guard_scan_job() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
 IF TG_TABLE_NAME='background_jobs' THEN
  IF (NEW.job_type='DOCUMENT_SECURITY_SCAN' OR NEW.idempotency_key LIKE 'document-scan:%'
   OR (TG_OP='UPDATE' AND (OLD.job_type='DOCUMENT_SECURITY_SCAN' OR OLD.idempotency_key LIKE 'document-scan:%')))
   AND current_user<>'ap_employee_execution_owner' THEN RAISE EXCEPTION 'SCAN_JOB_AUTHORITY'; END IF;
 ELSIF TG_TABLE_NAME='background_job_runs' THEN
  IF EXISTS(SELECT 1 FROM public.background_jobs j WHERE j.id=NEW.job_id AND j.job_type='DOCUMENT_SECURITY_SCAN')
   AND current_user<>'ap_employee_execution_owner' THEN RAISE EXCEPTION 'SCAN_JOB_AUTHORITY'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER scan_job_guard BEFORE INSERT OR UPDATE ON public.background_jobs FOR EACH ROW EXECUTE FUNCTION ap_execution.guard_scan_job();
CREATE TRIGGER scan_run_guard BEFORE INSERT OR UPDATE ON public.background_job_runs FOR EACH ROW EXECUTE FUNCTION ap_execution.guard_scan_job();

CREATE FUNCTION ap_execution.scan_claim() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.scan_identity(); j public.background_jobs; q public.document_scan_requests;
 r uuid:=gen_random_uuid(); now timestamptz:=clock_timestamp(); d public.documents;
BEGIN
 SELECT * INTO j FROM public.background_jobs WHERE organization_id=s.organization_id AND job_type='DOCUMENT_SECURITY_SCAN'
 AND status IN ('PENDING','RETRY') AND run_after<=clock_timestamp() AND attempt_count<max_attempts
 ORDER BY run_after,id LIMIT 1 FOR UPDATE SKIP LOCKED;
 IF j.id IS NULL THEN RETURN NULL; END IF;
 SELECT * INTO q FROM public.document_scan_requests WHERE job_id=j.id AND organization_id=s.organization_id;
 SELECT * INTO d FROM public.documents WHERE id=q.document_id AND organization_id=s.organization_id;
 IF q.job_id IS NULL OR d.id IS NULL OR d.content_sha256 IS DISTINCT FROM q.content_sha256 OR d.size_bytes<>q.size_bytes
 OR j.payload::jsonb<>jsonb_build_object('document_id',d.id,'policy_version',1) OR j.payload_version<>1 OR j.max_attempts<>3
 OR j.timeout_seconds<>60 OR j.idempotency_key<>'document-scan:v1:'||d.id::text
 OR EXISTS(SELECT 1 FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL)
 THEN RAISE EXCEPTION 'SCAN_INTEGRITY'; END IF;
 UPDATE public.background_jobs SET status='RUNNING',attempt_count=attempt_count+1,lease_owner=r::text,
 lease_expires_at=now+interval '120 seconds',last_failure=NULL,updated_at=now WHERE id=j.id RETURNING * INTO j;
 INSERT INTO public.background_job_runs(id,organization_id,job_id,attempt_number,lease_owner,started_at,claim_service_identity_id,claim_transaction_id)
 VALUES(r,s.organization_id,j.id,j.attempt_count,r::text,now,s.id,pg_current_xact_id());
 PERFORM ap_execution.scan_audit('document.scan_claimed',d.id,s.id,jsonb_build_object('job_id',j.id,'run_id',r,'attempt',j.attempt_count));
 RETURN jsonb_build_object('organization_id',s.organization_id,'service_identity_id',s.id,'job_id',j.id,'run_id',r,
 'attempt_number',j.attempt_count,'lease_owner',r::text,'lease_expires_at',j.lease_expires_at,
 'document_id',d.id,'content_sha256',q.content_sha256,'size_bytes',q.size_bytes,'storage_reference',d.storage_reference,'policy_version',1);
END $$;

CREATE FUNCTION ap_execution.scan_finish(p_job uuid,p_run uuid,p_attempt integer,p_hash text,p_size integer,
 p_outcome text,p_code text,p_engine text,p_definitions text,p_definition_time timestamptz) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.scan_identity(); j public.background_jobs; r public.background_job_runs;
 q public.document_scan_requests; prior public.document_security_assessments; now timestamptz; status text; audit uuid; failure_payload jsonb;
BEGIN
 SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=s.organization_id AND job_type='DOCUMENT_SECURITY_SCAN' FOR UPDATE;
 SELECT * INTO r FROM public.background_job_runs WHERE id=p_run AND job_id=j.id AND organization_id=s.organization_id FOR UPDATE;
 SELECT * INTO q FROM public.document_scan_requests WHERE job_id=j.id AND organization_id=s.organization_id;
 IF j.id IS NULL OR r.id IS NULL OR q.job_id IS NULL OR r.attempt_number IS DISTINCT FROM p_attempt
 OR r.claim_service_identity_id IS DISTINCT FROM s.id THEN RAISE EXCEPTION 'SCAN_FENCE'; END IF;
 SELECT * INTO prior FROM public.document_security_assessments WHERE run_id=r.id AND organization_id=s.organization_id;
 IF prior.outcome='LEASE_EXPIRED' THEN RAISE EXCEPTION 'SCAN_FENCE'; END IF;
 IF prior.run_id IS NOT NULL THEN RETURN jsonb_build_object('result_kind','RECORDED','run_id',prior.run_id,'outcome',prior.outcome); END IF;
 IF j.id IS NULL OR r.id IS NULL OR q.job_id IS NULL OR j.status<>'RUNNING' OR j.attempt_count IS DISTINCT FROM p_attempt
 OR r.attempt_number IS DISTINCT FROM p_attempt OR j.lease_owner IS DISTINCT FROM r.id::text OR r.lease_owner IS DISTINCT FROM j.lease_owner
 OR r.claim_service_identity_id IS DISTINCT FROM s.id OR r.claim_transaction_id IS NULL OR r.claim_transaction_id=pg_current_xact_id()
 OR r.finished_at IS NOT NULL OR j.lease_expires_at<=clock_timestamp() OR p_hash IS DISTINCT FROM q.content_sha256 OR p_size IS DISTINCT FROM q.size_bytes
 OR j.payload::jsonb<>jsonb_build_object('document_id',q.document_id,'policy_version',1) OR j.max_attempts<>3 OR j.timeout_seconds<>60
 THEN RAISE EXCEPTION 'SCAN_FENCE'; END IF;
 IF p_outcome IS NULL OR p_code IS NULL THEN RAISE EXCEPTION 'SCAN_RESULT'; END IF;
 now:=clock_timestamp();
 -- Version 1 policy: a CLEAN engine observation releases only with complete
 -- provenance and definitions no older than seven days (one-day clock skew).
 IF p_outcome='CLEAN' AND (p_definition_time IS NULL OR p_definition_time<now-interval '7 days' OR p_definition_time>now+interval '1 day') THEN
  p_outcome:='INCONCLUSIVE';p_code:='SCANNER_DEFINITIONS_STALE';
 END IF;
 audit:=ap_execution.scan_audit('document.security_assessed',q.document_id,s.id,
 jsonb_build_object('run_id',r.id,'outcome',p_outcome,'code',p_code,'policy_version',1));
 INSERT INTO public.document_security_assessments(run_id,job_id,organization_id,document_id,content_sha256,size_bytes,policy_version,
 service_identity_id,observer_service_identity_id,outcome,code,provider,engine_version,definition_version,definition_time,started_at,observed_at,audit_event_id)
 VALUES(r.id,j.id,s.organization_id,q.document_id,q.content_sha256,q.size_bytes,1,s.id,s.id,p_outcome,p_code,
 CASE WHEN p_code IN ('STORAGE_UNAVAILABLE','STORAGE_INTEGRITY') THEN 'SYSTEM' ELSE 'CLAMAV' END,p_engine,p_definitions,p_definition_time,r.started_at,now,audit);
 status:=CASE p_outcome WHEN 'CLEAN' THEN 'RELEASED' WHEN 'PROHIBITED' THEN 'REJECTED'
 WHEN 'INCONCLUSIVE' THEN 'REVIEW_REQUIRED' ELSE 'SECURITY_ERROR' END;
 INSERT INTO public.document_security_state(document_id,organization_id,job_id,assessment_run_id,status,updated_at)
 VALUES(q.document_id,s.organization_id,j.id,r.id,status,now)
 ON CONFLICT(document_id,organization_id) DO UPDATE SET assessment_run_id=excluded.assessment_run_id,
 job_id=excluded.job_id,status=excluded.status,updated_at=excluded.updated_at;
 failure_payload:=CASE WHEN p_outcome='TECHNICAL_ERROR' THEN '{"kind":"TECHNICAL","code":"EXECUTION_ERROR"}'::jsonb ELSE NULL END;
 UPDATE public.background_job_runs SET finished_at=now,outcome=CASE WHEN failure_payload IS NULL THEN 'COMPLETED' ELSE 'FAILED_TECHNICAL' END,failure=failure_payload WHERE id=r.id;
 UPDATE public.background_jobs SET status=CASE WHEN failure_payload IS NULL THEN 'COMPLETED' WHEN attempt_count<3 THEN 'RETRY' ELSE 'DEAD_LETTER' END,
 last_failure=failure_payload,run_after=CASE WHEN failure_payload IS NOT NULL AND attempt_count<3 THEN now+make_interval(secs=>30*attempt_count) ELSE run_after END,
 lease_owner=NULL,lease_expires_at=NULL,updated_at=now WHERE id=j.id;
 PERFORM ap_execution.scan_audit(CASE WHEN failure_payload IS NULL THEN 'document.'||lower(status) ELSE 'document.scan_technical_failure' END,
 q.document_id,s.id,jsonb_build_object('job_id',j.id,'run_id',r.id,'attempt',j.attempt_count));
 PERFORM ap_execution.scan_identity();
 IF j.lease_expires_at<=clock_timestamp() THEN RAISE EXCEPTION 'SCAN_FENCE'; END IF;
 RETURN jsonb_build_object('result_kind','RECORDED','run_id',r.id,'outcome',p_outcome);
END $$;

CREATE FUNCTION ap_execution.scan_reconcile(p_job uuid,p_run uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.scan_identity(); j public.background_jobs; r public.background_job_runs; a public.document_security_assessments;
BEGIN
 SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=s.organization_id AND job_type='DOCUMENT_SECURITY_SCAN' FOR UPDATE;
 SELECT * INTO r FROM public.background_job_runs WHERE id=p_run AND job_id=j.id AND organization_id=s.organization_id FOR UPDATE;
 IF j.id IS NULL THEN RAISE EXCEPTION 'SCAN_FENCE'; END IF;
 IF r.id IS NULL THEN RETURN jsonb_build_object('result_kind','NOT_COMMITTED','run_id',p_run); END IF;
 IF r.claim_service_identity_id IS DISTINCT FROM s.id THEN RAISE EXCEPTION 'SCAN_FENCE'; END IF;
 SELECT * INTO a FROM public.document_security_assessments WHERE run_id=r.id AND organization_id=s.organization_id;
 IF a.run_id IS NOT NULL THEN RETURN jsonb_build_object('result_kind','RECORDED','run_id',r.id,'outcome',a.outcome); END IF;
 IF j.status='RUNNING' AND j.attempt_count=r.attempt_number AND r.finished_at IS NULL AND j.lease_owner=r.lease_owner
 THEN RETURN jsonb_build_object('result_kind',CASE WHEN j.lease_expires_at>clock_timestamp() THEN 'LIVE_CLAIM' ELSE 'EXPIRED_CLAIM' END,'run_id',r.id); END IF;
 RAISE EXCEPTION 'SCAN_INTEGRITY';
END $$;

CREATE FUNCTION ap_execution.scan_context() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.scan_identity();
BEGIN
 RETURN jsonb_build_object('service_identity_id',s.id,'organization_id',s.organization_id,'purpose',s.purpose,'policy_version',1);
END $$;

CREATE FUNCTION ap_execution.scan_recover() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.scan_identity(); j public.background_jobs; r public.background_job_runs;
 q public.document_scan_requests; now timestamptz; audit uuid;
BEGIN
 SELECT * INTO j FROM public.background_jobs WHERE organization_id=s.organization_id AND job_type='DOCUMENT_SECURITY_SCAN'
 AND status='RUNNING' AND lease_expires_at<=clock_timestamp() ORDER BY lease_expires_at,id LIMIT 1 FOR UPDATE SKIP LOCKED;
 IF j.id IS NULL THEN RETURN NULL; END IF;
 SELECT * INTO r FROM public.background_job_runs WHERE job_id=j.id AND organization_id=s.organization_id AND attempt_number=j.attempt_count FOR UPDATE;
 SELECT * INTO q FROM public.document_scan_requests WHERE job_id=j.id AND organization_id=s.organization_id;
 IF r.id IS NULL OR q.job_id IS NULL OR r.finished_at IS NOT NULL OR r.claim_service_identity_id IS NULL OR r.lease_owner IS DISTINCT FROM j.lease_owner
 OR EXISTS(SELECT 1 FROM public.document_security_assessments WHERE run_id=r.id) OR j.lease_expires_at>clock_timestamp()
 THEN RAISE EXCEPTION 'SCAN_INTEGRITY'; END IF;
 now:=clock_timestamp();
 audit:=ap_execution.scan_audit('document.scan_expired',q.document_id,s.id,jsonb_build_object('job_id',j.id,'run_id',r.id,'claimant',r.claim_service_identity_id));
 INSERT INTO public.document_security_assessments(run_id,job_id,organization_id,document_id,content_sha256,size_bytes,policy_version,
 service_identity_id,observer_service_identity_id,outcome,code,provider,started_at,observed_at,audit_event_id)
 VALUES(r.id,j.id,s.organization_id,q.document_id,q.content_sha256,q.size_bytes,1,r.claim_service_identity_id,s.id,'LEASE_EXPIRED','LEASE_EXPIRED','SYSTEM',r.started_at,now,audit);
 INSERT INTO public.document_security_state(document_id,organization_id,job_id,assessment_run_id,status,updated_at)
 VALUES(q.document_id,s.organization_id,j.id,r.id,'SECURITY_ERROR',now)
 ON CONFLICT(document_id,organization_id) DO UPDATE SET assessment_run_id=excluded.assessment_run_id,job_id=excluded.job_id,status=excluded.status,updated_at=excluded.updated_at;
 UPDATE public.background_job_runs SET finished_at=now,outcome='LEASE_EXPIRED',failure='{"kind":"TECHNICAL","code":"TIMEOUT"}' WHERE id=r.id;
 UPDATE public.background_jobs SET status=CASE WHEN attempt_count<3 THEN 'RETRY' ELSE 'DEAD_LETTER' END,
 last_failure='{"kind":"TECHNICAL","code":"TIMEOUT"}',run_after=now+make_interval(secs=>30*attempt_count),lease_owner=NULL,lease_expires_at=NULL,updated_at=now WHERE id=j.id;
 PERFORM ap_execution.scan_identity();
 RETURN jsonb_build_object('run_id',r.id,'result_kind','RECOVERED');
END $$;

-- Install functions under the existing restricted owner, with exact public APIs.
GRANT CREATE ON SCHEMA ap_execution TO ap_employee_execution_owner;
GRANT EXECUTE ON FUNCTION ap_execution.scan_context(),ap_execution.scan_claim(),ap_execution.scan_finish(uuid,uuid,integer,text,integer,text,text,text,text,timestamptz),
 ap_execution.scan_reconcile(uuid,uuid),ap_execution.scan_recover() TO ap_employee_worker;
DO $owners$ DECLARE p regprocedure;
BEGIN
 FOR p IN SELECT oid::regprocedure FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace
 AND proname IN ('scan_identity','scan_audit','enqueue_document_scan','schedule_document_scan','guard_scan_history','guard_scan_job','scan_claim','scan_finish','scan_reconcile','scan_recover','scan_context') LOOP
  EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',p);
  EXECUTE format('ALTER FUNCTION %s OWNER TO ap_employee_execution_owner',p);
 END LOOP;
END $owners$;
REVOKE CREATE ON SCHEMA ap_execution FROM ap_employee_execution_owner;
