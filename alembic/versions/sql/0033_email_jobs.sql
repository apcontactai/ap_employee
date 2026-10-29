CREATE UNIQUE INDEX uq_email_processor ON public.email_intake_routes(processor_service_identity_id) WHERE status IN ('ACTIVE','DRAINING');

CREATE FUNCTION ap_execution.email_audit(p_code text,p_id uuid,p_meta jsonb DEFAULT '{}') RETURNS void
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
 INSERT INTO public.audit_events(id,organization_id,actor_service_identity_id,event_type,entity_type,entity_id,metadata,occurred_at)
 SELECT gen_random_uuid(),organization_id,id,'email.'||p_code,'inbound_message',p_id,p_meta,clock_timestamp()
 FROM public.service_identities WHERE database_role_name=session_user AND purpose='EMAIL_INTAKE' AND status='ACTIVE';
END $$;

CREATE FUNCTION ap_execution.email_route() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.intake_identity(); route public.email_intake_routes;
BEGIN
 IF s.purpose<>'EMAIL_INTAKE' THEN RAISE EXCEPTION 'EMAIL_PURPOSE'; END IF;
 SELECT * INTO route FROM public.email_intake_routes WHERE processor_service_identity_id=s.id AND organization_id=s.organization_id AND status IN ('ACTIVE','DRAINING');
 IF route.id IS NULL OR NOT route.source_retention_confirmed THEN RAISE EXCEPTION 'EMAIL_ROUTE_UNAVAILABLE'; END IF;
 RETURN to_jsonb(route);
END $$;

CREATE FUNCTION ap_execution.email_discover(p_route uuid,p_epoch text,p_messages jsonb,p_scan_end bigint DEFAULT NULL) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.intake_identity(); route public.email_intake_routes; item jsonb; mid uuid; jid uuid; cid uuid; prior uuid; added integer:=0; replayed integer:=0; uid bigint;
BEGIN
 IF s.purpose<>'EMAIL_INTAKE' OR jsonb_typeof(p_messages)<>'array' OR jsonb_array_length(p_messages)>25 OR octet_length(p_messages::text)>16384 OR p_epoch !~ '^[0-9]{1,10}$' THEN RAISE EXCEPTION 'EMAIL_DISCOVERY_SHAPE'; END IF;
 SELECT * INTO route FROM public.email_intake_routes WHERE id=p_route AND organization_id=s.organization_id AND processor_service_identity_id=s.id AND status='ACTIVE' AND source_retention_confirmed FOR UPDATE;
 IF route.id IS NULL THEN RAISE EXCEPTION 'EMAIL_ROUTE_UNAVAILABLE'; END IF;
 IF p_scan_end IS NOT NULL AND (p_scan_end<route.discovery_cursor OR p_scan_end>route.discovery_cursor+25 OR p_scan_end>4294967295) THEN RAISE EXCEPTION 'EMAIL_DISCOVERY_SHAPE'; END IF;
 IF route.reconciliation_required THEN RETURN jsonb_build_object('code','UID_RECONCILIATION_REQUIRED'); END IF;
 IF route.discovery_epoch IS NOT NULL AND route.discovery_epoch<>p_epoch THEN
  UPDATE public.email_intake_routes SET reconciliation_required=true,updated_at=clock_timestamp() WHERE id=route.id;
  PERFORM ap_execution.email_audit('epoch_changed',route.id);
  RETURN jsonb_build_object('code','UID_RECONCILIATION_REQUIRED');
 END IF;
 FOR item IN SELECT value FROM jsonb_array_elements(p_messages) LOOP
  IF jsonb_typeof(item)<>'object' OR EXISTS(SELECT 1 FROM jsonb_object_keys(item) k WHERE k NOT IN ('uid','received_at')) OR item->>'uid' !~ '^[0-9]{1,10}$' THEN RAISE EXCEPTION 'EMAIL_DISCOVERY_SHAPE'; END IF;
  uid:=(item->>'uid')::bigint;
  IF uid NOT BETWEEN 1 AND 4294967295 OR (p_scan_end IS NOT NULL AND uid>p_scan_end) THEN RAISE EXCEPTION 'EMAIL_DISCOVERY_SHAPE'; END IF;
  SELECT id INTO prior FROM public.inbound_messages WHERE route_id=route.id AND transport_epoch=p_epoch AND provider_message_id=uid::text;
  IF prior IS NOT NULL THEN
   replayed:=replayed+1;
   IF NOT EXISTS(SELECT 1 FROM public.audit_events WHERE organization_id=s.organization_id AND entity_id=prior AND event_type='email.replayed') THEN PERFORM ap_execution.email_audit('replayed',prior); END IF;
  ELSE
   mid:=gen_random_uuid(); jid:=gen_random_uuid(); cid:=gen_random_uuid();
   INSERT INTO public.background_jobs(id,organization_id,job_type,payload_version,payload,correlation_id,idempotency_key,status,attempt_count,max_attempts,run_after,timeout_seconds,created_at,updated_at)
   VALUES(jid,s.organization_id,'EMAIL_INTAKE',1,jsonb_build_object('inbound_message_id',mid,'recovery_generation',0),cid,'email:v1:'||mid::text||':0','PENDING',0,3,clock_timestamp(),300,clock_timestamp(),clock_timestamp());
   INSERT INTO public.inbound_messages(id,organization_id,route_id,transport_epoch,provider_message_id,correlation_id,received_service_identity_id,provider_received_at,source_reference,initial_job_id,current_job_id,recovery_generation)
   VALUES(mid,s.organization_id,route.id,p_epoch,uid::text,cid,s.id,(item->>'received_at')::timestamptz,p_epoch||':'||uid::text,jid,jid,0);
   PERFORM ap_execution.email_audit('received',mid,jsonb_build_object('route_id',route.id,'job_id',jid));
   added:=added+1;
  END IF;
  route.discovery_cursor:=greatest(route.discovery_cursor,uid);
 END LOOP;
 UPDATE public.email_intake_routes SET discovery_epoch=p_epoch,discovery_cursor=greatest(route.discovery_cursor,coalesce(p_scan_end,route.discovery_cursor)),updated_at=clock_timestamp() WHERE id=route.id;
 RETURN jsonb_build_object('code','DISCOVERED','received',added,'replayed',replayed);
END $$;

CREATE FUNCTION ap_execution.email_claim() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.intake_identity(); j public.background_jobs; m public.inbound_messages; rid uuid:=gen_random_uuid(); now timestamptz:=clock_timestamp();
BEGIN
 IF s.purpose<>'EMAIL_INTAKE' THEN RAISE EXCEPTION 'EMAIL_PURPOSE'; END IF;
 SELECT jobs.* INTO j FROM public.background_jobs jobs JOIN public.inbound_messages msg ON msg.current_job_id=jobs.id AND msg.organization_id=jobs.organization_id
 JOIN public.email_intake_routes route ON route.id=msg.route_id AND route.organization_id=msg.organization_id
 WHERE jobs.organization_id=s.organization_id AND jobs.job_type='EMAIL_INTAKE' AND jobs.status IN ('PENDING','RETRY') AND jobs.run_after<=clock_timestamp() AND jobs.attempt_count<3
 AND route.processor_service_identity_id=s.id AND route.status IN ('ACTIVE','DRAINING') AND route.source_retention_confirmed
 ORDER BY jobs.run_after,jobs.id LIMIT 1 FOR UPDATE OF jobs SKIP LOCKED;
 IF j.id IS NULL THEN RETURN NULL; END IF;
 SELECT * INTO m FROM public.inbound_messages WHERE current_job_id=j.id AND organization_id=s.organization_id;
 IF j.payload::jsonb<>jsonb_build_object('inbound_message_id',m.id,'recovery_generation',m.recovery_generation) OR j.payload_version<>1 OR j.max_attempts<>3 OR j.timeout_seconds<>300 OR EXISTS(SELECT 1 FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL) THEN RAISE EXCEPTION 'EMAIL_JOB_INTEGRITY'; END IF;
 UPDATE public.background_jobs SET status='RUNNING',attempt_count=attempt_count+1,lease_owner=rid::text,lease_expires_at=now+interval '330 seconds',last_failure=NULL,updated_at=now WHERE id=j.id RETURNING * INTO j;
 INSERT INTO public.background_job_runs(id,organization_id,job_id,attempt_number,lease_owner,started_at,claim_service_identity_id,claim_transaction_id)
 VALUES(rid,s.organization_id,j.id,j.attempt_count,rid::text,now,s.id,pg_current_xact_id());
 PERFORM ap_execution.email_audit('claimed',m.id,jsonb_build_object('job_id',j.id,'run_id',rid,'attempt',j.attempt_count));
 RETURN jsonb_build_object('organization_id',s.organization_id,'service_identity_id',s.id,'purpose',s.purpose,'inbound_message_id',m.id,'job_id',j.id,'run_id',rid,'attempt_number',j.attempt_count,
 'transport_epoch',m.transport_epoch,'provider_message_id',m.provider_message_id,'source_reference',m.source_reference,'route_id',m.route_id,'lease_expires_at',j.lease_expires_at);
END $$;

CREATE FUNCTION ap_execution.email_plan(p_receipt uuid,p_job uuid,p_run uuid,p_attempt integer,p_plan jsonb) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE ctx jsonb:=ap_execution.intake_context(p_receipt,p_job,p_run,p_attempt); org uuid:=(ctx->>'organization_id')::uuid; m public.inbound_messages; part jsonb; fingerprint text; ordinal integer:=0;
BEGIN
 IF jsonb_typeof(p_plan)<>'object' OR EXISTS(SELECT 1 FROM jsonb_object_keys(p_plan) k WHERE k NOT IN ('context','parts')) OR jsonb_typeof(p_plan->'context')<>'object' OR jsonb_typeof(p_plan->'parts')<>'array' OR jsonb_array_length(p_plan->'parts')>100 OR octet_length(p_plan::text)>262144
 OR EXISTS(SELECT 1 FROM jsonb_object_keys(p_plan->'context') k WHERE k NOT IN ('subject','body','body_available','body_truncated','headers_truncated','from','sender','reply_to','to','cc','message_id','in_reply_to','references','authentication','source_sha256')) OR octet_length(coalesce(p_plan->'context'->>'body',''))>65536 OR length(coalesce(p_plan->'context'->>'subject',''))>1000
 THEN RAISE EXCEPTION 'EMAIL_PLAN_SHAPE'; END IF;
 SELECT * INTO m FROM public.inbound_messages WHERE id=p_receipt AND organization_id=org FOR UPDATE;
 fingerprint:=encode(sha256(convert_to(p_plan::text,'UTF8')),'hex');
 IF m.plan_sha256 IS NOT NULL THEN
  IF m.plan_sha256<>fingerprint THEN RAISE EXCEPTION 'EMAIL_SOURCE_CHANGED'; END IF;
  RETURN fingerprint;
 END IF;
 FOR part IN SELECT value FROM jsonb_array_elements(p_plan->'parts') LOOP
  ordinal:=ordinal+1;
  IF jsonb_typeof(part)<>'object' OR part->>'disposition' NOT IN ('SELECTED','INLINE_CONTEXT','INLINE_AMBIGUOUS','UNSUPPORTED_TYPE','BODY_CONTEXT','NESTED_MESSAGE_UNSUPPORTED','INTAKE_UNSUPPORTED_OR_MALFORMED_CONTENT','INTAKE_CONTENT_TYPE_MISMATCH','INTAKE_EXTENSION_MISMATCH','INTAKE_EMPTY_FILE','INTAKE_SIZE_LIMIT','INTAKE_VALIDATION_LIMIT','INTAKE_VALIDATION_UNAVAILABLE') THEN RAISE EXCEPTION 'EMAIL_PART_SHAPE'; END IF;
  INSERT INTO public.inbound_message_parts(id,organization_id,inbound_message_id,part_path,part_order,filename,claimed_content_type,content_disposition,content_id,provider_part_id,size_bytes,disposition,candidate_ordinal)
  VALUES(gen_random_uuid(),org,m.id,part->>'part_path',ordinal,part->>'filename',part->>'claimed_content_type',part->>'content_disposition',part->>'content_id',part->>'provider_part_id',(part->>'size_bytes')::integer,part->>'disposition',(part->>'candidate_ordinal')::integer);
  PERFORM ap_execution.email_audit('part_disposition',m.id,jsonb_build_object('part_order',ordinal,'code',part->>'disposition'));
 END LOOP;
 UPDATE public.inbound_messages SET context=p_plan->'context',plan_sha256=fingerprint,parsed_at=clock_timestamp() WHERE id=m.id;
 PERFORM ap_execution.intake_context(p_receipt,p_job,p_run,p_attempt);
 RETURN fingerprint;
END $$;

CREATE FUNCTION ap_execution.email_finish(p_receipt uuid,p_job uuid,p_run uuid,p_attempt integer,p_code text,p_retry boolean DEFAULT false) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE ctx jsonb:=ap_execution.intake_context(p_receipt,p_job,p_run,p_attempt); org uuid:=(ctx->>'organization_id')::uuid; j public.background_jobs; terminal text; now timestamptz:=clock_timestamp(); sub uuid;
BEGIN
 SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=org FOR UPDATE;
 PERFORM 1 FROM public.background_job_runs WHERE id=p_run AND organization_id=org FOR UPDATE;
 IF p_code NOT IN ('CANONICALIZED','NO_SUPPORTED_ATTACHMENT','MALFORMED_MIME','EMAIL_LIMIT','PROVIDER_UNAVAILABLE','SOURCE_UNAVAILABLE','PARSER_UNAVAILABLE','INTAKE_UNAVAILABLE','CANONICAL_INCOMPLETE','SOURCE_CHANGED','PROVIDER_AUTH_CONFIG','ROUTE_INACTIVE','HISTORICAL_REVIEW_REQUIRED') THEN RAISE EXCEPTION 'EMAIL_RESULT_SHAPE'; END IF;
 IF p_code='CANONICALIZED' THEN
  SELECT id INTO sub FROM public.intake_submissions WHERE inbound_message_id=p_receipt AND organization_id=org;
  IF sub IS NULL OR EXISTS(SELECT 1 FROM public.intake_attachments WHERE submission_id=sub AND organization_id=org AND document_id IS NULL) THEN RAISE EXCEPTION 'EMAIL_CANONICAL_INCOMPLETE'; END IF;
  UPDATE public.inbound_message_parts part SET intake_attachment_id=a.id FROM public.intake_attachments a WHERE part.inbound_message_id=p_receipt AND part.organization_id=org AND a.submission_id=sub AND a.organization_id=org AND part.candidate_ordinal=a.ordinal AND part.intake_attachment_id IS NULL;
 ELSIF p_code='NO_SUPPORTED_ATTACHMENT' AND EXISTS(SELECT 1 FROM public.intake_submissions WHERE inbound_message_id=p_receipt AND organization_id=org) THEN RAISE EXCEPTION 'EMAIL_RESULT_CONFLICT'; END IF;
 terminal:=CASE WHEN p_retry AND j.attempt_count<3 THEN 'RETRY' WHEN p_retry OR p_code IN ('SOURCE_UNAVAILABLE','SOURCE_CHANGED','PROVIDER_AUTH_CONFIG','ROUTE_INACTIVE') THEN 'DEAD_LETTER' ELSE 'COMPLETED' END;
 UPDATE public.background_job_runs SET finished_at=now,outcome=terminal,failure=CASE WHEN terminal='COMPLETED' THEN NULL ELSE '{"kind":"TECHNICAL","code":"EXECUTION_ERROR"}'::jsonb END WHERE id=p_run AND organization_id=org;
 UPDATE public.background_jobs SET status=terminal,last_failure=CASE WHEN terminal='COMPLETED' THEN NULL ELSE '{"kind":"TECHNICAL","code":"EXECUTION_ERROR"}'::jsonb END,run_after=now+make_interval(secs=>30*j.attempt_count),lease_owner=NULL,lease_expires_at=NULL,updated_at=now WHERE id=j.id;
 UPDATE public.inbound_messages SET outcome_code=p_code WHERE id=p_receipt AND organization_id=org;
 PERFORM ap_execution.email_audit(CASE WHEN terminal='RETRY' THEN 'retry' WHEN terminal='DEAD_LETTER' THEN 'terminal_failure' ELSE 'handled' END,p_receipt,jsonb_build_object('code',p_code,'job_id',p_job,'run_id',p_run,'attempt',p_attempt));
 IF clock_timestamp()>=j.lease_expires_at THEN RAISE EXCEPTION 'EMAIL_FENCE'; END IF;
 RETURN jsonb_build_object('result_kind','RECORDED','code',p_code,'job_status',terminal,'run_id',p_run);
END $$;

CREATE FUNCTION ap_execution.email_reconcile(p_receipt uuid,p_job uuid,p_run uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.intake_identity(); j public.background_jobs; r public.background_job_runs;
BEGIN
 IF s.purpose<>'EMAIL_INTAKE' OR NOT EXISTS(SELECT 1 FROM public.inbound_messages m JOIN public.email_intake_routes route ON route.id=m.route_id AND route.organization_id=m.organization_id WHERE m.id=p_receipt AND m.organization_id=s.organization_id AND route.processor_service_identity_id=s.id) THEN RAISE EXCEPTION 'EMAIL_SCOPE'; END IF;
 SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=s.organization_id AND job_type='EMAIL_INTAKE' AND payload->>'inbound_message_id'=p_receipt::text;
 SELECT * INTO r FROM public.background_job_runs WHERE id=p_run AND job_id=p_job AND organization_id=s.organization_id;
 IF r.id IS NULL THEN RETURN jsonb_build_object('result_kind','NOT_COMMITTED'); END IF;
 RETURN jsonb_build_object('result_kind',CASE WHEN r.finished_at IS NOT NULL THEN 'RECORDED' WHEN j.status='RUNNING' AND j.lease_expires_at>clock_timestamp() THEN 'LIVE_CLAIM' ELSE 'EXPIRED_CLAIM' END,'outcome',r.outcome);
END $$;

CREATE FUNCTION ap_execution.email_recover() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities:=ap_execution.intake_identity(); j public.background_jobs; rid uuid; recovered integer:=0; now timestamptz:=clock_timestamp();
BEGIN
 IF s.purpose<>'EMAIL_INTAKE' THEN RAISE EXCEPTION 'EMAIL_PURPOSE'; END IF;
 FOR j IN SELECT jobs.* FROM public.background_jobs jobs JOIN public.inbound_messages m ON m.current_job_id=jobs.id AND m.organization_id=jobs.organization_id JOIN public.email_intake_routes route ON route.id=m.route_id AND route.organization_id=m.organization_id
 WHERE jobs.organization_id=s.organization_id AND jobs.job_type='EMAIL_INTAKE' AND jobs.status='RUNNING' AND jobs.lease_expires_at<=clock_timestamp() AND route.processor_service_identity_id=s.id ORDER BY jobs.id LIMIT 25 FOR UPDATE OF jobs SKIP LOCKED LOOP
  SELECT id INTO rid FROM public.background_job_runs WHERE job_id=j.id AND organization_id=s.organization_id AND finished_at IS NULL FOR UPDATE;
  IF rid IS NULL THEN RAISE EXCEPTION 'EMAIL_RUN_INTEGRITY'; END IF;
  UPDATE public.background_job_runs SET finished_at=now,outcome='LEASE_EXPIRED',failure='{"kind":"TECHNICAL","code":"TIMEOUT"}'::jsonb WHERE id=rid;
  UPDATE public.background_jobs SET status=CASE WHEN attempt_count<3 THEN 'RETRY' ELSE 'DEAD_LETTER' END,last_failure='{"kind":"TECHNICAL","code":"TIMEOUT"}'::jsonb,run_after=now+make_interval(secs=>30*attempt_count),lease_owner=NULL,lease_expires_at=NULL,updated_at=now WHERE id=j.id;
  PERFORM ap_execution.email_audit('lease_expired',(j.payload->>'inbound_message_id')::uuid,jsonb_build_object('job_id',j.id,'run_id',rid));
  recovered:=recovered+1;
 END LOOP;
 RETURN recovered;
END $$;

-- Operator-only recovery. Original terminal Job/Run history is not rewritten.
CREATE FUNCTION ap_execution.email_requeue(p_receipt uuid) RETURNS uuid
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE m public.inbound_messages; jid uuid:=gen_random_uuid();
BEGIN
 IF session_user<>'ap_employee_migration' OR current_user<>'ap_employee_migration' THEN RAISE EXCEPTION 'EMAIL_OPERATOR_REQUIRED'; END IF;
 SELECT * INTO m FROM public.inbound_messages WHERE id=p_receipt FOR UPDATE;
 IF m.id IS NOT NULL THEN PERFORM set_config('app.current_organization_id',m.organization_id::text,true); END IF;
 IF m.id IS NULL OR NOT EXISTS(SELECT 1 FROM public.background_jobs WHERE id=m.current_job_id AND organization_id=m.organization_id AND status='DEAD_LETTER') THEN RAISE EXCEPTION 'EMAIL_RECOVERY_STATE'; END IF;
 INSERT INTO public.background_jobs(id,organization_id,job_type,payload_version,payload,correlation_id,idempotency_key,status,attempt_count,max_attempts,run_after,timeout_seconds,created_at,updated_at)
 VALUES(jid,m.organization_id,'EMAIL_INTAKE',1,jsonb_build_object('inbound_message_id',m.id,'recovery_generation',m.recovery_generation+1),m.correlation_id,'email:v1:'||m.id::text||':'||(m.recovery_generation+1)::text,'PENDING',0,3,clock_timestamp(),300,clock_timestamp(),clock_timestamp());
 UPDATE public.inbound_messages SET current_job_id=jid,recovery_generation=recovery_generation+1 WHERE id=m.id;
 INSERT INTO public.audit_events(id,organization_id,event_type,entity_type,entity_id,metadata,occurred_at) VALUES(gen_random_uuid(),m.organization_id,'email.operator_recovery','inbound_message',m.id,jsonb_build_object('job_id',jid,'recovery_generation',m.recovery_generation+1,'actor_type','SYSTEM'),clock_timestamp());
 RETURN jid;
END $$;

CREATE FUNCTION ap_execution.email_guard() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
 IF TG_TABLE_NAME='service_identities' THEN
  IF TG_OP='UPDATE' AND (NEW.machine_issuer,NEW.machine_subject,NEW.machine_audience) IS DISTINCT FROM (OLD.machine_issuer,OLD.machine_subject,OLD.machine_audience) THEN RAISE EXCEPTION 'MACHINE_BINDING_IMMUTABLE'; END IF;
 ELSIF TG_TABLE_NAME='intake_submissions' THEN
  IF NEW.origin='INTEGRATION' AND current_user<>'ap_employee_execution_owner' THEN RAISE EXCEPTION 'INTAKE_ACTOR_AUTHORITY'; END IF;
 ELSIF TG_TABLE_NAME='email_intake_routes' THEN
  IF TG_OP='DELETE' THEN RAISE EXCEPTION 'EMAIL_HISTORY_IMMUTABLE'; END IF;
  IF TG_OP='UPDATE' AND (NEW.id,NEW.organization_id,NEW.provider,NEW.adapter,NEW.mailbox_identity,NEW.inbound_address,NEW.created_at) IS DISTINCT FROM (OLD.id,OLD.organization_id,OLD.provider,OLD.adapter,OLD.mailbox_identity,OLD.inbound_address,OLD.created_at) THEN RAISE EXCEPTION 'EMAIL_ROUTE_IMMUTABLE'; END IF;
  IF current_user='ap_employee_execution_owner' AND (TG_OP<>'UPDATE' OR (to_jsonb(NEW)-ARRAY['discovery_epoch','discovery_cursor','reconciliation_required','updated_at']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['discovery_epoch','discovery_cursor','reconciliation_required','updated_at'])) THEN RAISE EXCEPTION 'EMAIL_ROUTE_AUTHORITY'; END IF;
  IF NOT EXISTS(SELECT 1 FROM public.service_identities WHERE id=NEW.processor_service_identity_id AND organization_id=NEW.organization_id AND purpose='EMAIL_INTAKE') THEN RAISE EXCEPTION 'EMAIL_ROUTE_PURPOSE'; END IF;
 ELSIF TG_TABLE_NAME='inbound_messages' THEN
  IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND (to_jsonb(NEW)-ARRAY['context','plan_sha256','parsed_at','current_job_id','recovery_generation','outcome_code']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['context','plan_sha256','parsed_at','current_job_id','recovery_generation','outcome_code'])) THEN RAISE EXCEPTION 'EMAIL_HISTORY_IMMUTABLE'; END IF;
  IF TG_OP='UPDATE' AND OLD.parsed_at IS NOT NULL AND (NEW.context::jsonb,NEW.plan_sha256,NEW.parsed_at) IS DISTINCT FROM (OLD.context::jsonb,OLD.plan_sha256,OLD.parsed_at) THEN RAISE EXCEPTION 'EMAIL_PLAN_IMMUTABLE'; END IF;
 ELSIF TG_TABLE_NAME='inbound_message_parts' THEN
  IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND ((to_jsonb(NEW)-'intake_attachment_id') IS DISTINCT FROM (to_jsonb(OLD)-'intake_attachment_id') OR OLD.intake_attachment_id IS NOT NULL OR NEW.intake_attachment_id IS NULL)) THEN RAISE EXCEPTION 'EMAIL_PART_IMMUTABLE'; END IF;
 ELSIF TG_TABLE_NAME='background_jobs' THEN
  IF NEW.job_type='EMAIL_INTAKE' AND current_user NOT IN ('ap_employee_execution_owner','ap_employee_migration') THEN RAISE EXCEPTION 'EMAIL_JOB_AUTHORITY'; END IF;
 ELSIF TG_TABLE_NAME='background_job_runs' THEN
  IF EXISTS(SELECT 1 FROM public.background_jobs WHERE id=NEW.job_id AND job_type='EMAIL_INTAKE') AND current_user NOT IN ('ap_employee_execution_owner','ap_employee_migration') THEN RAISE EXCEPTION 'EMAIL_JOB_AUTHORITY'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER email_binding_guard BEFORE UPDATE ON public.service_identities FOR EACH ROW EXECUTE FUNCTION ap_execution.email_guard();
CREATE TRIGGER email_actor_guard BEFORE INSERT ON public.intake_submissions FOR EACH ROW EXECUTE FUNCTION ap_execution.email_guard();
CREATE TRIGGER email_history BEFORE INSERT OR UPDATE OR DELETE ON public.email_intake_routes FOR EACH ROW EXECUTE FUNCTION ap_execution.email_guard();
CREATE TRIGGER email_history BEFORE INSERT OR UPDATE OR DELETE ON public.inbound_messages FOR EACH ROW EXECUTE FUNCTION ap_execution.email_guard();
CREATE TRIGGER email_history BEFORE INSERT OR UPDATE OR DELETE ON public.inbound_message_parts FOR EACH ROW EXECUTE FUNCTION ap_execution.email_guard();
CREATE TRIGGER email_job_guard BEFORE INSERT OR UPDATE ON public.background_jobs FOR EACH ROW EXECUTE FUNCTION ap_execution.email_guard();
CREATE TRIGGER email_run_guard BEFORE INSERT OR UPDATE ON public.background_job_runs FOR EACH ROW EXECUTE FUNCTION ap_execution.email_guard();

GRANT CREATE ON SCHEMA ap_execution TO ap_employee_execution_owner;
GRANT EXECUTE ON FUNCTION ap_execution.intake_context(uuid,uuid,uuid,integer),ap_execution.intake_write(text,jsonb,uuid,uuid,uuid,integer),ap_execution.email_route(),ap_execution.email_discover(uuid,text,jsonb,bigint),ap_execution.email_claim(),ap_execution.email_plan(uuid,uuid,uuid,integer,jsonb),ap_execution.email_finish(uuid,uuid,uuid,integer,text,boolean),ap_execution.email_reconcile(uuid,uuid,uuid),ap_execution.email_recover() TO ap_employee_worker;
DO $owners$ DECLARE p regprocedure;
BEGIN
 FOR p IN SELECT oid::regprocedure FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace AND (proname LIKE 'intake_%' OR proname LIKE 'email_%') LOOP
  EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',p);
  IF p::text NOT LIKE '%email_requeue%' THEN EXECUTE format('ALTER FUNCTION %s OWNER TO ap_employee_execution_owner',p); END IF;
 END LOOP;
END $owners$;
REVOKE CREATE ON SCHEMA ap_execution FROM ap_employee_execution_owner;
