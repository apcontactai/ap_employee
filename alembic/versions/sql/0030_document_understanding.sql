-- Candidate-only purpose: no Invoice, InvoiceVersion, InvoiceLineVersion,
-- scanner release or AP execution grants are added by this migration.
CREATE TABLE public.document_understanding_requests (
 job_id uuid PRIMARY KEY, organization_id uuid NOT NULL, document_id uuid NOT NULL,
 content_sha256 varchar(64) NOT NULL, size_bytes integer NOT NULL,
 release_run_id uuid NOT NULL, release_job_id uuid NOT NULL,
 pipeline_version integer NOT NULL CHECK(pipeline_version=1),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(document_id,organization_id,pipeline_version),
 UNIQUE(job_id,organization_id,document_id,content_sha256,size_bytes,release_run_id,pipeline_version),
 FOREIGN KEY(job_id,organization_id) REFERENCES public.background_jobs(id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(document_id,organization_id,content_sha256,size_bytes) REFERENCES public.document_content_identities(document_id,organization_id,content_sha256,size_bytes) ON DELETE RESTRICT,
 FOREIGN KEY(release_run_id,organization_id,document_id,release_job_id) REFERENCES public.document_security_assessments(run_id,organization_id,document_id,job_id) ON DELETE RESTRICT
);
CREATE TABLE public.document_understanding_attempts (
 run_id uuid PRIMARY KEY, job_id uuid NOT NULL, organization_id uuid NOT NULL, document_id uuid NOT NULL,
 content_sha256 varchar(64) NOT NULL, size_bytes integer NOT NULL, release_run_id uuid NOT NULL,
 pipeline_version integer NOT NULL CHECK(pipeline_version=1),
 service_identity_id uuid NOT NULL, observer_service_identity_id uuid NOT NULL,
 classification varchar(24) NOT NULL CHECK(classification IN ('INVOICE','SUPPORTING_DOCUMENT','OTHER','UNKNOWN')),
 outcome varchar(24) NOT NULL CHECK(outcome IN ('CANDIDATES','NEEDS_REVIEW','UNREADABLE','TECHNICAL_ERROR','LEASE_EXPIRED','BLOCKED')),
 code varchar(40) NOT NULL CHECK(code IN ('CANDIDATES_READY','DOCUMENT_REVIEW_REQUIRED','INSUFFICIENT_DOCUMENT_QUALITY','MULTIPLE_DOCUMENTS','RESOURCE_LIMIT','PROVIDER_TIMEOUT','PROVIDER_UNAVAILABLE','PROVIDER_RATE_LIMIT','PROVIDER_RESPONSE_INVALID','PROVIDER_ERROR','STORAGE_INTEGRITY','STORAGE_UNAVAILABLE','LEASE_EXPIRED','SECURITY_NOT_RELEASED','UNSUPPORTED_DOCUMENT')),
 provider varchar(80) NOT NULL CHECK(provider ~ '^[A-Za-z0-9._:+-]{1,80}$'),
 pages jsonb NOT NULL CHECK(jsonb_typeof(pages)='array' AND jsonb_array_length(pages)<=20 AND octet_length(pages::text)<=10000),
 started_at timestamptz NOT NULL, observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 audit_event_id uuid NOT NULL UNIQUE REFERENCES public.audit_events(id) ON DELETE RESTRICT,
 UNIQUE(run_id,organization_id), UNIQUE(run_id,organization_id,document_id,job_id),
 FOREIGN KEY(job_id,organization_id,document_id,content_sha256,size_bytes,release_run_id,pipeline_version)
 REFERENCES public.document_understanding_requests(job_id,organization_id,document_id,content_sha256,size_bytes,release_run_id,pipeline_version) ON DELETE RESTRICT,
 FOREIGN KEY(run_id,organization_id) REFERENCES public.background_job_runs(id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(service_identity_id,organization_id) REFERENCES public.service_identities(id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(observer_service_identity_id,organization_id) REFERENCES public.service_identities(id,organization_id) ON DELETE RESTRICT,
 CHECK(observed_at>=started_at),
 CHECK((outcome IN ('CANDIDATES','NEEDS_REVIEW') AND code IN ('CANDIDATES_READY','DOCUMENT_REVIEW_REQUIRED','MULTIPLE_DOCUMENTS','RESOURCE_LIMIT','UNSUPPORTED_DOCUMENT'))
 OR (outcome='UNREADABLE' AND code='INSUFFICIENT_DOCUMENT_QUALITY')
 OR (outcome='TECHNICAL_ERROR' AND code IN ('PROVIDER_TIMEOUT','PROVIDER_UNAVAILABLE','PROVIDER_RATE_LIMIT','PROVIDER_RESPONSE_INVALID','PROVIDER_ERROR','STORAGE_INTEGRITY','STORAGE_UNAVAILABLE'))
 OR (outcome='LEASE_EXPIRED' AND code='LEASE_EXPIRED') OR (outcome='BLOCKED' AND code='SECURITY_NOT_RELEASED'))
);
CREATE TABLE public.document_understanding_state (
 document_id uuid NOT NULL, organization_id uuid NOT NULL, job_id uuid NOT NULL, attempt_run_id uuid NOT NULL,
 outcome varchar(24) NOT NULL, updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(document_id,organization_id),
 FOREIGN KEY(attempt_run_id,organization_id,document_id,job_id) REFERENCES public.document_understanding_attempts(run_id,organization_id,document_id,job_id) ON DELETE RESTRICT
);

ALTER TABLE public.extraction_fields ALTER COLUMN extraction_id DROP NOT NULL;
ALTER TABLE public.extraction_fields ADD COLUMN understanding_run_id uuid,
 ADD COLUMN line_position integer, ADD COLUMN candidate_status varchar(24),
 ADD CONSTRAINT fk_field_understanding FOREIGN KEY(understanding_run_id,organization_id) REFERENCES public.document_understanding_attempts(run_id,organization_id) ON DELETE RESTRICT,
 ADD CONSTRAINT ck_field_parent CHECK((extraction_id IS NOT NULL AND understanding_run_id IS NULL AND line_position IS NULL AND candidate_status IS NULL)
 OR (extraction_id IS NULL AND understanding_run_id IS NOT NULL AND candidate_status IS NOT NULL AND (line_position IS NULL OR line_position BETWEEN 1 AND 200))),
 ADD CONSTRAINT ck_field_candidate CHECK(understanding_run_id IS NULL OR (candidate_status IN ('EXTRACTED','MISSING','UNREADABLE','AMBIGUOUS','CONFLICTING','NEEDS_REVIEW')
 AND ((candidate_status='EXTRACTED' AND value_state='PRESENT' AND jsonb_typeof(normalized_value_json::jsonb)='string')
 OR (candidate_status<>'EXTRACTED' AND value_state='NOT_OBSERVED' AND normalized_value_json IS NULL))
 AND (raw_value_json IS NULL OR (jsonb_typeof(raw_value_json::jsonb)='string' AND octet_length(raw_value_json::text)<=2400))));
ALTER TABLE public.extraction_fields DROP CONSTRAINT ck_extraction_fields_supported_name;
ALTER TABLE public.extraction_fields ADD CONSTRAINT ck_extraction_fields_supported_name CHECK(
 (extraction_id IS NOT NULL AND field_name IN ('vendor_name','invoice_number','invoice_date','currency','subtotal','tax','total'))
 OR (understanding_run_id IS NOT NULL AND ((line_position IS NULL AND field_name IN ('invoice_number','invoice_date','vendor_name','supplier_gstin','buyer_name','buyer_gstin','document_type','po_reference','currency','subtotal','discount','freight','other_charges','taxable_value','cgst','sgst','igst','cess','rounding','tax','total','payment_terms','due_date','bank_details','hsn_sac','irn','place_of_supply'))
 OR (line_position IS NOT NULL AND field_name IN ('description','item_reference','hsn_sac','quantity','unit','unit_price','discount','taxable_value','tax_rate','tax','total','po_reference')))));
CREATE UNIQUE INDEX uq_understanding_field ON public.extraction_fields(understanding_run_id,coalesce(line_position,0),field_name,organization_id) WHERE understanding_run_id IS NOT NULL;

ALTER POLICY worker_own_service_identity ON public.service_identities USING(database_role_name=session_user AND status='ACTIVE' AND purpose IN ('AP_WORK_ITEM_STEP','DOCUMENT_SECURITY_SCAN','DOCUMENT_UNDERSTANDING'));
DO $policies$ DECLARE t text; e text; suffix text; old text;
BEGIN
 FOREACH t IN ARRAY ARRAY['background_jobs','background_job_runs','audit_events'] LOOP
  e:='organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status=''ACTIVE'' AND s.purpose IN (''AP_WORK_ITEM_STEP'',''DOCUMENT_SECURITY_SCAN'',''DOCUMENT_UNDERSTANDING''))';
  IF t='background_jobs' THEN
   e:='('||e||') AND ((job_type=''AP_WORK_ITEM_STEP'' AND EXISTS(SELECT 1 FROM public.service_identities s WHERE s.database_role_name=session_user AND s.purpose=''AP_WORK_ITEM_STEP'')) OR (job_type=''DOCUMENT_SECURITY_SCAN'' AND EXISTS(SELECT 1 FROM public.service_identities s WHERE s.database_role_name=session_user AND s.purpose=''DOCUMENT_SECURITY_SCAN'')) OR (job_type=''DOCUMENT_UNDERSTANDING'' AND EXISTS(SELECT 1 FROM public.service_identities s WHERE s.database_role_name=session_user AND s.purpose IN (''DOCUMENT_SECURITY_SCAN'',''DOCUMENT_UNDERSTANDING''))))';
  ELSIF t='background_job_runs' THEN
   e:='('||e||') AND EXISTS(SELECT 1 FROM public.background_jobs j WHERE j.id=job_id AND j.organization_id=background_job_runs.organization_id AND j.job_type=(SELECT s.purpose FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status=''ACTIVE''))';
  END IF;
  IF t IN ('background_jobs','audit_events') THEN
   e:='('||e||') OR (session_user IN (''ap_employee_user'',''ap_employee_migration'') AND organization_id=NULLIF(current_setting(''app.current_organization_id'',true),'''')::uuid'||CASE WHEN t='background_jobs' THEN ' AND job_type IN (''DOCUMENT_SECURITY_SCAN'',''DOCUMENT_UNDERSTANDING'')' ELSE '' END||')';
  END IF;
  FOREACH suffix IN ARRAY ARRAY['','ceiling_'] LOOP
   EXECUTE format('ALTER POLICY %I ON public.%I USING (%s) WITH CHECK (%s)','execution_owner_'||suffix||t,t,e,e);
  END LOOP;
 END LOOP;
 FOREACH t IN ARRAY ARRAY['document_understanding_requests','document_understanding_attempts','document_understanding_state'] LOOP
  EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC,ap_employee_user,ap_employee_worker',t);
  EXECUTE format('CREATE POLICY understanding_migration ON public.%I TO ap_employee_migration USING(true) WITH CHECK(true)',t);
  EXECUTE format('CREATE POLICY understanding_tenant ON public.%I FOR SELECT TO ap_employee_user USING(organization_id::text=current_setting(''app.current_organization_id'',true))',t);
  e:='organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status=''ACTIVE'' AND s.purpose=''DOCUMENT_UNDERSTANDING'') AND (NULLIF(current_setting(''app.current_organization_id'',true),'''') IS NULL OR organization_id::text=current_setting(''app.current_organization_id'',true))';
  EXECUTE format('CREATE POLICY understanding_worker ON public.%I FOR SELECT TO ap_employee_worker USING(%s)',t,e);
  EXECUTE format('CREATE POLICY understanding_worker_ceiling ON public.%I AS RESTRICTIVE TO ap_employee_worker USING(%s)',t,e);
  e:='('||e||') OR (organization_id::text=current_setting(''app.current_organization_id'',true) AND (session_user=''ap_employee_migration'' OR EXISTS(SELECT 1 FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status=''ACTIVE'' AND s.purpose=''DOCUMENT_SECURITY_SCAN'')))';
  EXECUTE format('CREATE POLICY understanding_owner ON public.%I TO ap_employee_execution_owner USING(%s) WITH CHECK(%s)',t,e,e);
  EXECUTE format('CREATE POLICY understanding_owner_ceiling ON public.%I AS RESTRICTIVE TO ap_employee_execution_owner USING(%s) WITH CHECK(%s)',t,e,e);
  EXECUTE format('GRANT SELECT ON public.%I TO ap_employee_user,ap_employee_worker',t);
  EXECUTE format('GRANT SELECT,INSERT ON public.%I TO ap_employee_execution_owner',t);
 END LOOP;
 -- Understanding can READ release evidence, never create/alter assessments.
 FOREACH t IN ARRAY ARRAY['document_scan_requests','document_security_assessments','document_security_state'] LOOP
  SELECT qual INTO old FROM pg_policies WHERE schemaname='public' AND tablename=t AND policyname='scan_owner_ceiling';
  e:='organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status=''ACTIVE'' AND s.purpose=''DOCUMENT_UNDERSTANDING'') AND organization_id::text=current_setting(''app.current_organization_id'',true)';
  EXECUTE format('ALTER POLICY scan_owner_ceiling ON public.%I USING((%s) OR (%s))',t,old,e);
  EXECUTE format('CREATE POLICY understanding_release_read ON public.%I FOR SELECT TO ap_employee_execution_owner USING(%s)',t,e);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['extraction_fields','evidence_anchors'] LOOP
  e:='organization_id=(SELECT s.organization_id FROM public.service_identities s WHERE s.database_role_name=session_user AND s.status=''ACTIVE'' AND s.purpose=''DOCUMENT_UNDERSTANDING'') AND organization_id::text=current_setting(''app.current_organization_id'',true)';
  EXECUTE format('CREATE POLICY understanding_candidate_owner ON public.%I TO ap_employee_execution_owner USING(%s) WITH CHECK(%s)',t,e,e);
  EXECUTE format('GRANT SELECT,INSERT ON public.%I TO ap_employee_execution_owner',t);
 END LOOP;
END $policies$;
GRANT UPDATE(outcome,job_id,attempt_run_id,updated_at) ON public.document_understanding_state TO ap_employee_execution_owner;

CREATE FUNCTION ap_execution.understanding_release(p_doc uuid,p_org uuid,p_run uuid DEFAULT NULL) RETURNS boolean
LANGUAGE sql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
 SELECT EXISTS(SELECT 1 FROM public.document_security_state s JOIN public.document_security_assessments a ON a.run_id=s.assessment_run_id AND a.organization_id=s.organization_id
 JOIN public.document_scan_requests q ON q.job_id=s.job_id AND q.organization_id=s.organization_id
 JOIN public.background_jobs j ON j.id=s.job_id AND j.organization_id=s.organization_id
 JOIN public.background_job_runs r ON r.id=a.run_id AND r.job_id=j.id AND r.organization_id=s.organization_id
 JOIN public.documents d ON d.id=s.document_id AND d.organization_id=s.organization_id
 WHERE s.document_id=p_doc AND s.organization_id=p_org AND (p_run IS NULL OR s.assessment_run_id=p_run)
 AND s.status='RELEASED' AND a.outcome='CLEAN' AND a.code='POLICY_ACCEPTED' AND a.policy_version=1
 AND j.status='COMPLETED' AND j.job_type='DOCUMENT_SECURITY_SCAN' AND r.outcome='COMPLETED'
 AND r.claim_service_identity_id=a.service_identity_id AND a.document_id=d.id AND a.content_sha256=d.content_sha256
 AND a.size_bytes=d.size_bytes AND q.document_id=d.id AND q.content_sha256=d.content_sha256 AND q.size_bytes=d.size_bytes);
$$;

CREATE FUNCTION ap_execution.enqueue_document_understanding(p_doc uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE org uuid:=NULLIF(current_setting('app.current_organization_id',true),'')::uuid; d public.documents;
 state public.document_security_state; job uuid:=gen_random_uuid();
BEGIN
 IF current_user<>'ap_employee_execution_owner' OR NOT (session_user='ap_employee_migration' OR EXISTS(SELECT 1 FROM public.service_identities s WHERE s.database_role_name=session_user AND s.organization_id=org AND s.status='ACTIVE' AND s.purpose='DOCUMENT_SECURITY_SCAN')) THEN RAISE EXCEPTION 'UNDERSTANDING_SOURCE'; END IF;
 SELECT * INTO state FROM public.document_security_state WHERE document_id=p_doc AND organization_id=org;
 IF NOT ap_execution.understanding_release(p_doc,org,state.assessment_run_id) THEN RAISE EXCEPTION 'UNDERSTANDING_RELEASE'; END IF;
 SELECT * INTO d FROM public.documents WHERE id=p_doc AND organization_id=org;
 -- Serialize source-local scheduling, including historical backfill. No active
 -- understanding Job exists at first scheduling; no inverse business locks.
 PERFORM pg_advisory_xact_lock(hashtextextended('understanding:'||org::text||':'||p_doc::text,0));
 IF EXISTS(SELECT 1 FROM public.document_understanding_requests WHERE document_id=p_doc AND organization_id=org AND pipeline_version=1) THEN RETURN; END IF;
 INSERT INTO public.background_jobs(id,organization_id,job_type,payload_version,payload,correlation_id,idempotency_key,status,attempt_count,max_attempts,run_after,timeout_seconds,created_at,updated_at)
 VALUES(job,org,'DOCUMENT_UNDERSTANDING',1,jsonb_build_object('document_id',p_doc,'pipeline_version',1),gen_random_uuid(),'document-understanding:v1:'||p_doc::text,'PENDING',0,3,clock_timestamp(),180,clock_timestamp(),clock_timestamp());
 INSERT INTO public.document_understanding_requests(job_id,organization_id,document_id,content_sha256,size_bytes,release_run_id,release_job_id,pipeline_version)
 VALUES(job,org,p_doc,d.content_sha256,d.size_bytes,state.assessment_run_id,state.job_id,1);
 PERFORM ap_execution.understanding_audit('document.understanding_scheduled',p_doc,NULL,jsonb_build_object('origin','SYSTEM','job_id',job,'pipeline_version',1));
END $$;
CREATE FUNCTION ap_execution.understanding_schedule() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
 IF NEW.status='RELEASED' AND EXISTS(SELECT 1 FROM public.document_security_state s WHERE s.document_id=NEW.document_id AND s.organization_id=NEW.organization_id AND s.status='RELEASED') THEN PERFORM ap_execution.enqueue_document_understanding(NEW.document_id); END IF;
 RETURN NEW;
END $$;
CREATE CONSTRAINT TRIGGER understanding_required AFTER INSERT OR UPDATE ON public.document_security_state
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ap_execution.understanding_schedule();

CREATE FUNCTION ap_execution.understanding_field_guard(p_run uuid,p_org uuid) RETURNS void
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.understanding_identity();
BEGIN
 IF current_user<>'ap_employee_execution_owner' OR p_org<>s.organization_id OR NOT EXISTS(
 SELECT 1 FROM public.document_understanding_attempts a JOIN public.background_job_runs r ON r.id=a.run_id AND r.organization_id=a.organization_id
 JOIN public.background_jobs j ON j.id=a.job_id AND j.organization_id=a.organization_id
 WHERE a.run_id=p_run AND a.organization_id=p_org AND a.classification='INVOICE' AND a.outcome IN ('CANDIDATES','NEEDS_REVIEW')
 AND j.status='RUNNING' AND r.finished_at IS NULL AND j.attempt_count=r.attempt_number AND j.lease_owner=r.lease_owner
 AND r.claim_service_identity_id=s.id AND j.lease_expires_at>clock_timestamp()) THEN RAISE EXCEPTION 'UNDERSTANDING_FIELD_AUTHORITY'; END IF;
END $$;

CREATE FUNCTION ap_execution.understanding_history_guard() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; r public.background_job_runs; j public.background_jobs; a public.document_understanding_attempts;
BEGIN
 IF current_user<>'ap_employee_execution_owner' OR TG_OP='DELETE' THEN RAISE EXCEPTION 'UNDERSTANDING_HISTORY_AUTHORITY'; END IF;
 IF TG_OP='UPDATE' AND TG_TABLE_NAME<>'document_understanding_state' THEN RAISE EXCEPTION 'UNDERSTANDING_HISTORY_IMMUTABLE'; END IF;
 IF TG_TABLE_NAME='document_understanding_attempts' THEN
  s:=ap_execution.understanding_identity();
  SELECT * INTO r FROM public.background_job_runs WHERE id=NEW.run_id AND organization_id=s.organization_id;
  SELECT * INTO j FROM public.background_jobs WHERE id=NEW.job_id AND organization_id=s.organization_id;
  IF r.id IS NULL OR j.id IS NULL OR j.job_type<>'DOCUMENT_UNDERSTANDING' OR r.job_id<>j.id OR j.status<>'RUNNING' OR r.finished_at IS NOT NULL
  OR r.attempt_number<>j.attempt_count OR r.lease_owner IS DISTINCT FROM j.lease_owner OR NEW.organization_id<>s.organization_id
  OR NEW.observer_service_identity_id<>s.id OR NEW.service_identity_id IS DISTINCT FROM r.claim_service_identity_id
  OR NEW.started_at IS DISTINCT FROM r.started_at OR (NEW.outcome='LEASE_EXPIRED' AND j.lease_expires_at>clock_timestamp())
  OR (NEW.outcome<>'LEASE_EXPIRED' AND (r.claim_service_identity_id<>s.id OR j.lease_expires_at<=clock_timestamp()))
  THEN RAISE EXCEPTION 'UNDERSTANDING_HISTORY_FENCE'; END IF;
 ELSIF TG_TABLE_NAME='document_understanding_state' THEN
  s:=ap_execution.understanding_identity();
  SELECT * INTO a FROM public.document_understanding_attempts WHERE run_id=NEW.attempt_run_id AND organization_id=s.organization_id;
  IF a.run_id IS NULL OR (NEW.organization_id,NEW.document_id,NEW.job_id,NEW.outcome) IS DISTINCT FROM (a.organization_id,a.document_id,a.job_id,a.outcome)
  OR (TG_OP='UPDATE' AND (NEW.document_id,NEW.organization_id,NEW.job_id) IS DISTINCT FROM (OLD.document_id,OLD.organization_id,OLD.job_id))
  THEN RAISE EXCEPTION 'UNDERSTANDING_PROJECTION'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER understanding_immutable BEFORE INSERT OR UPDATE OR DELETE ON public.document_understanding_requests FOR EACH ROW EXECUTE FUNCTION ap_execution.understanding_history_guard();
CREATE TRIGGER understanding_immutable BEFORE INSERT OR UPDATE OR DELETE ON public.document_understanding_attempts FOR EACH ROW EXECUTE FUNCTION ap_execution.understanding_history_guard();
CREATE TRIGGER understanding_projection BEFORE INSERT OR UPDATE OR DELETE ON public.document_understanding_state FOR EACH ROW EXECUTE FUNCTION ap_execution.understanding_history_guard();

CREATE FUNCTION ap_execution.understanding_job_guard() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
 IF TG_TABLE_NAME='background_jobs' THEN
  IF (NEW.job_type='DOCUMENT_UNDERSTANDING' OR NEW.idempotency_key LIKE 'document-understanding:%' OR (TG_OP='UPDATE' AND (OLD.job_type='DOCUMENT_UNDERSTANDING' OR OLD.idempotency_key LIKE 'document-understanding:%')))
  AND current_user<>'ap_employee_execution_owner' THEN RAISE EXCEPTION 'UNDERSTANDING_JOB_AUTHORITY'; END IF;
 ELSE
  IF EXISTS(SELECT 1 FROM public.background_jobs j WHERE j.id=NEW.job_id AND j.job_type='DOCUMENT_UNDERSTANDING') AND current_user<>'ap_employee_execution_owner' THEN RAISE EXCEPTION 'UNDERSTANDING_JOB_AUTHORITY'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER understanding_job BEFORE INSERT OR UPDATE ON public.background_jobs FOR EACH ROW EXECUTE FUNCTION ap_execution.understanding_job_guard();
CREATE TRIGGER understanding_run BEFORE INSERT OR UPDATE ON public.background_job_runs FOR EACH ROW EXECUTE FUNCTION ap_execution.understanding_job_guard();

CREATE FUNCTION ap_execution.understanding_context() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.understanding_identity();
BEGIN RETURN jsonb_build_object('service_identity_id',s.id,'organization_id',s.organization_id,'purpose',s.purpose,'pipeline_version',1); END $$;

CREATE FUNCTION ap_execution.understanding_claim() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.understanding_identity(); j public.background_jobs; q public.document_understanding_requests; d public.documents;
 run uuid:=gen_random_uuid(); now timestamptz:=clock_timestamp();
BEGIN
 SELECT * INTO j FROM public.background_jobs WHERE organization_id=s.organization_id AND job_type='DOCUMENT_UNDERSTANDING'
 AND status IN ('PENDING','RETRY') AND run_after<=clock_timestamp() AND attempt_count<max_attempts
 AND EXISTS(SELECT 1 FROM public.document_understanding_requests source WHERE source.job_id=background_jobs.id AND source.organization_id=s.organization_id AND ap_execution.understanding_release(source.document_id,s.organization_id,source.release_run_id))
 ORDER BY run_after,id LIMIT 1 FOR UPDATE SKIP LOCKED;
 IF j.id IS NULL THEN RETURN NULL; END IF;
 SELECT * INTO q FROM public.document_understanding_requests WHERE job_id=j.id AND organization_id=s.organization_id;
 SELECT * INTO d FROM public.documents WHERE id=q.document_id AND organization_id=s.organization_id;
 IF q.job_id IS NULL OR d.id IS NULL OR (d.content_sha256,d.size_bytes) IS DISTINCT FROM (q.content_sha256,q.size_bytes)
 OR j.payload::jsonb<>jsonb_build_object('document_id',d.id,'pipeline_version',1) OR j.payload_version<>1 OR j.max_attempts<>3 OR j.timeout_seconds<>180
 OR j.idempotency_key<>'document-understanding:v1:'||d.id::text OR EXISTS(SELECT 1 FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL) THEN RAISE EXCEPTION 'UNDERSTANDING_INTEGRITY'; END IF;
 -- The release row lock prevents revocation racing this claim. No provider I/O
 -- occurs here. It is checked again under the same lock at finalization.
 PERFORM 1 FROM public.document_security_state WHERE document_id=q.document_id AND organization_id=s.organization_id FOR SHARE;
 IF NOT ap_execution.understanding_release(q.document_id,s.organization_id,q.release_run_id) THEN RETURN NULL; END IF;
 UPDATE public.background_jobs SET status='RUNNING',attempt_count=attempt_count+1,lease_owner=run::text,lease_expires_at=now+interval '240 seconds',last_failure=NULL,updated_at=now WHERE id=j.id RETURNING * INTO j;
 INSERT INTO public.background_job_runs(id,organization_id,job_id,attempt_number,lease_owner,started_at,claim_service_identity_id,claim_transaction_id)
 VALUES(run,s.organization_id,j.id,j.attempt_count,run::text,now,s.id,pg_current_xact_id());
 PERFORM ap_execution.understanding_audit('document.understanding_claimed',d.id,s.id,jsonb_build_object('job_id',j.id,'run_id',run,'attempt',j.attempt_count));
 RETURN jsonb_build_object('organization_id',s.organization_id,'service_identity_id',s.id,'job_id',j.id,'run_id',run,'attempt_number',j.attempt_count,
 'lease_owner',run::text,'lease_expires_at',j.lease_expires_at,'document_id',d.id,'content_sha256',q.content_sha256,'size_bytes',q.size_bytes,
 'storage_reference',d.storage_reference,'content_type',d.content_type,'release_run_id',q.release_run_id,'pipeline_version',1);
END $$;

CREATE FUNCTION ap_execution.understanding_finish(p_job uuid,p_run uuid,p_attempt integer,p_hash text,p_size integer,p_result jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.understanding_identity(); j public.background_jobs; r public.background_job_runs;
 q public.document_understanding_requests; prior public.document_understanding_attempts; now timestamptz; audit uuid;
 f jsonb; e jsonb; p jsonb; field uuid; ordinal integer; page_count integer; n integer:=0; outcome text; failure_payload jsonb;
BEGIN
 SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=s.organization_id AND job_type='DOCUMENT_UNDERSTANDING' FOR UPDATE;
 SELECT * INTO r FROM public.background_job_runs WHERE id=p_run AND job_id=j.id AND organization_id=s.organization_id FOR UPDATE;
 SELECT * INTO q FROM public.document_understanding_requests WHERE job_id=j.id AND organization_id=s.organization_id;
 IF j.id IS NULL OR r.id IS NULL OR q.job_id IS NULL OR r.attempt_number IS DISTINCT FROM p_attempt OR r.claim_service_identity_id IS DISTINCT FROM s.id THEN RAISE EXCEPTION 'UNDERSTANDING_FENCE'; END IF;
 SELECT * INTO prior FROM public.document_understanding_attempts WHERE run_id=r.id AND organization_id=s.organization_id;
 IF prior.outcome='LEASE_EXPIRED' THEN RAISE EXCEPTION 'UNDERSTANDING_FENCE'; END IF;
 IF prior.run_id IS NOT NULL THEN RETURN jsonb_build_object('result_kind','RECORDED','run_id',prior.run_id,'outcome',prior.outcome); END IF;
 IF j.status<>'RUNNING' OR j.attempt_count IS DISTINCT FROM p_attempt OR j.lease_owner IS DISTINCT FROM r.id::text OR r.lease_owner IS DISTINCT FROM j.lease_owner
 OR r.claim_transaction_id IS NULL OR r.claim_transaction_id=pg_current_xact_id() OR r.finished_at IS NOT NULL OR j.lease_expires_at<=clock_timestamp()
 OR p_hash IS DISTINCT FROM q.content_sha256 OR p_size IS DISTINCT FROM q.size_bytes OR j.payload::jsonb<>jsonb_build_object('document_id',q.document_id,'pipeline_version',1)
 OR j.max_attempts<>3 OR j.timeout_seconds<>180 THEN RAISE EXCEPTION 'UNDERSTANDING_FENCE'; END IF;
 PERFORM 1 FROM public.document_security_state WHERE document_id=q.document_id AND organization_id=s.organization_id FOR SHARE;
 IF NOT ap_execution.understanding_release(q.document_id,s.organization_id,q.release_run_id) THEN
   p_result:=jsonb_build_object('pipeline_version',1,'classification','UNKNOWN','outcome','BLOCKED','code','SECURITY_NOT_RELEASED','provider','SYSTEM','pages','[]'::jsonb,'fields','[]'::jsonb);
 ELSIF p_result->>'outcome' IN ('BLOCKED','LEASE_EXPIRED') THEN
   RAISE EXCEPTION 'UNDERSTANDING_RESULT';
 END IF;
 -- Independently validate the provider wire shape. No arbitrary payloads or
 -- destination, SQL, tenant, source, identity or financial authority are accepted.
 IF p_result IS NULL OR jsonb_typeof(p_result)<>'object' OR octet_length(p_result::text)>524288
 OR (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(p_result) k)<>ARRAY['classification','code','fields','outcome','pages','pipeline_version','provider']
 OR p_result->>'pipeline_version'<>'1' OR jsonb_typeof(p_result->'fields')<>'array' OR jsonb_array_length(p_result->'fields')>2427
 OR jsonb_typeof(p_result->'pages')<>'array' OR jsonb_array_length(p_result->'pages')>20
 OR ((p_result->>'classification'<>'INVOICE' OR p_result->>'outcome' NOT IN ('CANDIDATES','NEEDS_REVIEW')) AND jsonb_array_length(p_result->'fields')<>0)
 THEN RAISE EXCEPTION 'UNDERSTANDING_RESULT'; END IF;
 page_count:=jsonb_array_length(p_result->'pages');
 IF p_result->>'classification'='INVOICE' AND p_result->>'outcome' IN ('CANDIDATES','NEEDS_REVIEW') AND p_result->>'code' NOT IN ('MULTIPLE_DOCUMENTS','RESOURCE_LIMIT') THEN
  IF (SELECT count(DISTINCT entry->>'name') FROM jsonb_array_elements(p_result->'fields') entry WHERE entry->>'line' IS NULL)<>27 THEN RAISE EXCEPTION 'UNDERSTANDING_RESULT'; END IF;
  IF EXISTS(SELECT 1 FROM jsonb_array_elements(p_result->'fields') entry WHERE entry->>'line' IS NOT NULL GROUP BY entry->>'line' HAVING count(*)<>12) THEN RAISE EXCEPTION 'UNDERSTANDING_RESULT'; END IF;
  IF (SELECT coalesce(max((entry->>'line')::integer),0) FROM jsonb_array_elements(p_result->'fields') entry)<>(SELECT count(DISTINCT entry->>'line') FROM jsonb_array_elements(p_result->'fields') entry) THEN RAISE EXCEPTION 'UNDERSTANDING_RESULT'; END IF;
 END IF;
 FOR p IN SELECT value FROM jsonb_array_elements(p_result->'pages') LOOP
  n:=n+1;
  IF (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(p) k)<>ARRAY['method','number','problem','rotation','skew']
  OR jsonb_typeof(p->'number') IS DISTINCT FROM 'number' OR jsonb_typeof(p->'method') IS DISTINCT FROM 'string'
  OR jsonb_typeof(p->'rotation') IS DISTINCT FROM 'number' OR jsonb_typeof(p->'skew') IS DISTINCT FROM 'number' OR jsonb_typeof(p->'problem') IS DISTINCT FROM 'string'
  OR p->>'number'<>n::text OR p->>'method' NOT IN ('DIGITAL_TEXT','OCR') OR p->>'rotation' NOT IN ('0','90','180','270')
  OR (p->>'skew')::numeric NOT BETWEEN -8 AND 8 OR p->>'problem' NOT IN ('NONE','PARTIALLY_UNREADABLE','UNREADABLE') THEN RAISE EXCEPTION 'UNDERSTANDING_RESULT'; END IF;
 END LOOP;
 now:=clock_timestamp();outcome:=p_result->>'outcome';
 audit:=ap_execution.understanding_audit('document.understanding_recorded',q.document_id,s.id,
  jsonb_build_object('run_id',r.id,'classification',p_result->>'classification','outcome',outcome,'code',p_result->>'code','pipeline_version',1));
 INSERT INTO public.document_understanding_attempts(run_id,job_id,organization_id,document_id,content_sha256,size_bytes,release_run_id,pipeline_version,
 service_identity_id,observer_service_identity_id,classification,outcome,code,provider,pages,started_at,observed_at,audit_event_id)
 VALUES(r.id,j.id,s.organization_id,q.document_id,q.content_sha256,q.size_bytes,q.release_run_id,1,s.id,s.id,
 p_result->>'classification',outcome,p_result->>'code',p_result->>'provider',p_result->'pages',r.started_at,now,audit);
 FOR f IN SELECT value FROM jsonb_array_elements(p_result->'fields') LOOP
  IF (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(f) k)<>ARRAY['confidence','evidence','line','name','raw','status','value']
  OR jsonb_typeof(f->'evidence')<>'array' OR jsonb_array_length(f->'evidence')>4
  OR length(f->>'raw')>400 OR length(f->>'value')>400
  OR (f->>'status' IN ('EXTRACTED','AMBIGUOUS','CONFLICTING') AND jsonb_array_length(f->'evidence')=0)
  OR (f->>'status'='EXTRACTED' AND (NULLIF(f->>'raw','') IS NULL OR NULLIF(f->>'value','') IS NULL))
  THEN RAISE EXCEPTION 'UNDERSTANDING_RESULT'; END IF;
  field:=gen_random_uuid();
  INSERT INTO public.extraction_fields(id,organization_id,extraction_id,understanding_run_id,line_position,candidate_status,field_name,value_state,raw_value_json,normalized_value_json,confidence)
  VALUES(field,s.organization_id,NULL,r.id,(f->>'line')::integer,f->>'status',f->>'name',CASE WHEN f->>'status'='EXTRACTED' THEN 'PRESENT' ELSE 'NOT_OBSERVED' END,
   NULLIF(f->'raw','null'::jsonb),NULLIF(f->'value','null'::jsonb),(f->>'confidence')::numeric);
  ordinal:=0;
  FOR e IN SELECT value FROM jsonb_array_elements(f->'evidence') LOOP
   ordinal:=ordinal+1;
   IF (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(e) k)<>ARRAY['box','element','page','text']
   OR jsonb_typeof(e->'page') IS DISTINCT FROM 'number' OR jsonb_typeof(e->'text') IS DISTINCT FROM 'string' OR jsonb_typeof(e->'element') IS DISTINCT FROM 'string'
   OR jsonb_typeof(e->'box'->0) IS DISTINCT FROM 'number' OR jsonb_typeof(e->'box'->1) IS DISTINCT FROM 'number'
   OR jsonb_typeof(e->'box'->2) IS DISTINCT FROM 'number' OR jsonb_typeof(e->'box'->3) IS DISTINCT FROM 'number'
   OR (e->>'page')::integer NOT BETWEEN 1 AND page_count OR length(e->>'text') NOT BETWEEN 1 AND 400
   OR e->>'element' !~ '^[a-zA-Z0-9:._-]{1,80}$' OR jsonb_typeof(e->'box')<>'array' OR jsonb_array_length(e->'box')<>4
   OR NOT ((e->'box'->>0)::numeric>=0 AND (e->'box'->>1)::numeric>=0 AND (e->'box'->>0)::numeric<(e->'box'->>2)::numeric
   AND (e->'box'->>1)::numeric<(e->'box'->>3)::numeric AND (e->'box'->>2)::numeric<=1 AND (e->'box'->>3)::numeric<=1) THEN RAISE EXCEPTION 'UNDERSTANDING_RESULT'; END IF;
   INSERT INTO public.evidence_anchors(id,organization_id,extraction_field_id,anchor_position,page_number,source_text,location_schema,location_json)
   VALUES(gen_random_uuid(),s.organization_id,field,ordinal,(e->>'page')::integer,e->>'text','source-page-normalized-v1',jsonb_build_object('box',e->'box','element',e->'element'));
  END LOOP;
 END LOOP;
 INSERT INTO public.document_understanding_state(document_id,organization_id,job_id,attempt_run_id,outcome,updated_at)
 VALUES(q.document_id,s.organization_id,j.id,r.id,outcome,now)
 ON CONFLICT(document_id,organization_id) DO UPDATE SET attempt_run_id=excluded.attempt_run_id,outcome=excluded.outcome,updated_at=excluded.updated_at;
 failure_payload:=CASE WHEN outcome='TECHNICAL_ERROR' THEN '{"kind":"TECHNICAL","code":"EXECUTION_ERROR"}'::jsonb ELSE NULL END;
 UPDATE public.background_job_runs SET finished_at=now,outcome=CASE WHEN failure_payload IS NULL THEN 'COMPLETED' ELSE 'FAILED_TECHNICAL' END,failure=failure_payload WHERE id=r.id;
 UPDATE public.background_jobs SET status=CASE WHEN failure_payload IS NULL THEN 'COMPLETED' WHEN attempt_count<3 THEN 'RETRY' ELSE 'DEAD_LETTER' END,
 last_failure=failure_payload,run_after=CASE WHEN failure_payload IS NOT NULL AND attempt_count<3 THEN now+make_interval(secs=>30*attempt_count) ELSE run_after END,
 lease_owner=NULL,lease_expires_at=NULL,updated_at=now WHERE id=j.id;
 PERFORM ap_execution.understanding_audit(CASE WHEN failure_payload IS NULL THEN 'document.understanding_completed' ELSE 'document.understanding_retry' END,q.document_id,s.id,jsonb_build_object('job_id',j.id,'run_id',r.id,'attempt',j.attempt_count,'outcome',outcome));
 PERFORM ap_execution.understanding_identity();
 IF j.lease_expires_at<=clock_timestamp() THEN RAISE EXCEPTION 'UNDERSTANDING_FENCE'; END IF;
 RETURN jsonb_build_object('result_kind','RECORDED','run_id',r.id,'outcome',outcome);
END $$;

CREATE FUNCTION ap_execution.understanding_reconcile(p_job uuid,p_run uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.understanding_identity(); j public.background_jobs; r public.background_job_runs; a public.document_understanding_attempts;
BEGIN
 SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=s.organization_id AND job_type='DOCUMENT_UNDERSTANDING' FOR UPDATE;
 SELECT * INTO r FROM public.background_job_runs WHERE id=p_run AND job_id=j.id AND organization_id=s.organization_id FOR UPDATE;
 IF j.id IS NULL THEN RAISE EXCEPTION 'UNDERSTANDING_FENCE'; END IF;
 IF r.id IS NULL THEN RETURN jsonb_build_object('result_kind','NOT_COMMITTED','run_id',p_run); END IF;
 IF r.claim_service_identity_id IS DISTINCT FROM s.id THEN RAISE EXCEPTION 'UNDERSTANDING_FENCE'; END IF;
 SELECT * INTO a FROM public.document_understanding_attempts WHERE run_id=r.id AND organization_id=s.organization_id;
 IF (a.outcome='LEASE_EXPIRED' OR (r.finished_at IS NULL AND j.lease_expires_at<=clock_timestamp()))
 AND NOT EXISTS(SELECT 1 FROM public.audit_events e WHERE e.organization_id=s.organization_id AND e.event_type='document.understanding_stale_result' AND e.metadata->>'run_id'=r.id::text) THEN
  PERFORM ap_execution.understanding_audit('document.understanding_stale_result',j.id,s.id,jsonb_build_object('job_id',j.id,'run_id',r.id));
 END IF;
 IF a.run_id IS NOT NULL THEN RETURN jsonb_build_object('result_kind','RECORDED','run_id',r.id,'outcome',a.outcome); END IF;
 IF j.status='RUNNING' AND j.attempt_count=r.attempt_number AND r.finished_at IS NULL AND j.lease_owner=r.lease_owner THEN
 RETURN jsonb_build_object('result_kind',CASE WHEN j.lease_expires_at>clock_timestamp() THEN 'LIVE_CLAIM' ELSE 'EXPIRED_CLAIM' END,'run_id',r.id); END IF;
 RAISE EXCEPTION 'UNDERSTANDING_INTEGRITY';
END $$;

CREATE FUNCTION ap_execution.understanding_recover() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.understanding_identity(); j public.background_jobs; r public.background_job_runs; q public.document_understanding_requests; now timestamptz; audit uuid;
BEGIN
 SELECT * INTO j FROM public.background_jobs WHERE organization_id=s.organization_id AND job_type='DOCUMENT_UNDERSTANDING' AND status='RUNNING' AND lease_expires_at<=clock_timestamp() ORDER BY lease_expires_at,id LIMIT 1 FOR UPDATE SKIP LOCKED;
 IF j.id IS NULL THEN RETURN NULL; END IF;
 SELECT * INTO r FROM public.background_job_runs WHERE job_id=j.id AND organization_id=s.organization_id AND attempt_number=j.attempt_count FOR UPDATE;
 SELECT * INTO q FROM public.document_understanding_requests WHERE job_id=j.id AND organization_id=s.organization_id;
 IF r.id IS NULL OR q.job_id IS NULL OR r.finished_at IS NOT NULL OR r.claim_service_identity_id IS NULL OR r.lease_owner IS DISTINCT FROM j.lease_owner OR EXISTS(SELECT 1 FROM public.document_understanding_attempts WHERE run_id=r.id) THEN RAISE EXCEPTION 'UNDERSTANDING_INTEGRITY'; END IF;
 now:=clock_timestamp();audit:=ap_execution.understanding_audit('document.understanding_expired',q.document_id,s.id,jsonb_build_object('job_id',j.id,'run_id',r.id));
 INSERT INTO public.document_understanding_attempts(run_id,job_id,organization_id,document_id,content_sha256,size_bytes,release_run_id,pipeline_version,service_identity_id,observer_service_identity_id,classification,outcome,code,provider,pages,started_at,observed_at,audit_event_id)
 VALUES(r.id,j.id,s.organization_id,q.document_id,q.content_sha256,q.size_bytes,q.release_run_id,1,r.claim_service_identity_id,s.id,'UNKNOWN','LEASE_EXPIRED','LEASE_EXPIRED','SYSTEM','[]',r.started_at,now,audit);
 INSERT INTO public.document_understanding_state(document_id,organization_id,job_id,attempt_run_id,outcome,updated_at) VALUES(q.document_id,s.organization_id,j.id,r.id,'LEASE_EXPIRED',now)
 ON CONFLICT(document_id,organization_id) DO UPDATE SET attempt_run_id=excluded.attempt_run_id,outcome=excluded.outcome,updated_at=excluded.updated_at;
 UPDATE public.background_job_runs SET finished_at=now,outcome='LEASE_EXPIRED',failure='{"kind":"TECHNICAL","code":"TIMEOUT"}' WHERE id=r.id;
 UPDATE public.background_jobs SET status=CASE WHEN attempt_count<3 THEN 'RETRY' ELSE 'DEAD_LETTER' END,last_failure='{"kind":"TECHNICAL","code":"TIMEOUT"}',run_after=now+make_interval(secs=>30*attempt_count),lease_owner=NULL,lease_expires_at=NULL,updated_at=now WHERE id=j.id;
 RETURN jsonb_build_object('result_kind','RECOVERED','run_id',r.id);
END $$;

-- Read scan Job/Run proof under the new purpose without broadening write checks.
DO $release_read$ DECLARE t text; old text; extra text;
BEGIN
 FOREACH t IN ARRAY ARRAY['background_jobs','background_job_runs'] LOOP
  SELECT qual INTO old FROM pg_policies WHERE tablename=t AND policyname='execution_owner_ceiling_'||t;
  extra:='(organization_id=(SELECT organization_id FROM public.service_identities WHERE database_role_name=session_user AND status=''ACTIVE'' AND purpose=''DOCUMENT_UNDERSTANDING'') OR (session_user=''ap_employee_migration'' AND organization_id::text=current_setting(''app.current_organization_id'',true)))';
  IF t='background_jobs' THEN extra:='('||extra||') AND job_type=''DOCUMENT_SECURITY_SCAN''';
  ELSE extra:='('||extra||') AND EXISTS(SELECT 1 FROM public.background_jobs j WHERE j.id=job_id AND j.organization_id=background_job_runs.organization_id AND j.job_type=''DOCUMENT_SECURITY_SCAN'')'; END IF;
  EXECUTE format('ALTER POLICY %I ON public.%I USING((%s) OR (%s))','execution_owner_ceiling_'||t,t,old,extra);
  EXECUTE format('CREATE POLICY understanding_scan_proof ON public.%I FOR SELECT TO ap_employee_execution_owner USING(%s)',t,extra);
 END LOOP;
END $release_read$;

GRANT CREATE ON SCHEMA ap_execution TO ap_employee_execution_owner;
GRANT EXECUTE ON FUNCTION ap_execution.understanding_context(),ap_execution.understanding_claim(),ap_execution.understanding_finish(uuid,uuid,integer,text,integer,jsonb),ap_execution.understanding_reconcile(uuid,uuid),ap_execution.understanding_recover() TO ap_employee_worker;
DO $owners$ DECLARE p regprocedure;
BEGIN
 FOR p IN SELECT oid::regprocedure FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace AND (proname LIKE 'understanding_%' OR proname='enqueue_document_understanding') LOOP
  EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',p);
  EXECUTE format('ALTER FUNCTION %s OWNER TO ap_employee_execution_owner',p);
 END LOOP;
END $owners$;
REVOKE CREATE ON SCHEMA ap_execution FROM ap_employee_execution_owner;
