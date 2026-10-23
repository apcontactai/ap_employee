CREATE OR REPLACE FUNCTION ap_execution.fail_claimed_step(p_job uuid,p_run uuid,p_attempt integer,p_owner text,p_code text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; r public.background_job_runs; now timestamptz; failure_payload jsonb;
BEGIN
  s:=ap_execution.identity();
  IF p_job IS NULL OR p_run IS NULL OR p_attempt IS NULL OR p_owner IS NULL
    OR p_code IS NULL OR p_code NOT IN ('EXECUTION_ERROR','TIMEOUT','TRANSIENT_PRE_EXECUTION_FAILURE') THEN RAISE EXCEPTION 'CONTROLLED_ASSERTION'; END IF;
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=s.organization_id FOR UPDATE;
  IF ap_execution.is_controlled_job(j.id) THEN RAISE EXCEPTION 'CONTROLLED_FAILURE_AUTHORITY'; END IF;
  SELECT * INTO r FROM public.background_job_runs WHERE id=p_run AND job_id=j.id AND organization_id=s.organization_id FOR UPDATE;
  now:=clock_timestamp();
  IF j.id IS NULL OR r.id IS NULL OR j.status<>'RUNNING' OR j.attempt_count<>p_attempt
    OR r.attempt_number<>p_attempt OR j.lease_owner IS DISTINCT FROM p_owner OR r.lease_owner IS DISTINCT FROM p_owner
    OR j.lease_expires_at<=now OR r.finished_at IS NOT NULL OR r.outcome IS NOT NULL OR r.failure IS NOT NULL
    OR r.claim_service_identity_id IS DISTINCT FROM s.id OR r.claim_transaction_id IS NULL
    OR r.claim_transaction_id=pg_current_xact_id()
    OR j.job_type<>'AP_WORK_ITEM_STEP' OR j.payload_version<>1 OR j.max_attempts<>3 OR j.timeout_seconds<>300
    OR (SELECT count(*) FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL)<>1
    THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  failure_payload:=jsonb_build_object('kind','TECHNICAL','code',p_code);
  UPDATE public.background_job_runs SET finished_at=now,outcome='FAILED_TECHNICAL',failure=failure_payload WHERE id=r.id;
  IF NOT FOUND THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  UPDATE public.background_jobs SET status='FAILED_TECHNICAL',last_failure=failure_payload,lease_owner=NULL,lease_expires_at=NULL,updated_at=now WHERE id=j.id;
  IF NOT FOUND THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  PERFORM ap_execution.identity();
  IF j.lease_expires_at<=clock_timestamp() THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
END $$;
CREATE OR REPLACE FUNCTION ap_execution.dispose_failed_step(p_job uuid) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; r public.background_job_runs; result text; now timestamptz;
BEGIN
  s:=ap_execution.identity();
  IF p_job IS NULL THEN RAISE EXCEPTION 'CONTROLLED_ASSERTION'; END IF;
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=s.organization_id FOR UPDATE;
  IF ap_execution.is_controlled_job(j.id) THEN RETURN ap_execution.dispose_controlled_failure(j.id)->>'decision'; END IF;
  SELECT * INTO r FROM public.background_job_runs WHERE job_id=j.id AND attempt_number=j.attempt_count AND organization_id=s.organization_id;
  IF j.id IS NULL OR r.id IS NULL OR j.status<>'FAILED_TECHNICAL' OR r.outcome<>'FAILED_TECHNICAL'
    OR r.finished_at IS NULL OR r.failure IS DISTINCT FROM j.last_failure OR j.lease_owner IS NOT NULL
    OR j.job_type<>'AP_WORK_ITEM_STEP' OR j.payload_version<>1 OR j.max_attempts<>3 OR j.timeout_seconds<>300
    OR r.claim_service_identity_id IS DISTINCT FROM s.id OR r.claim_transaction_id IS NULL
    THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  now:=clock_timestamp();
  result:=CASE WHEN j.last_failure->>'code'='TRANSIENT_PRE_EXECUTION_FAILURE' AND j.attempt_count<j.max_attempts THEN 'RETRY' ELSE 'DEAD_LETTER' END;
  UPDATE public.background_jobs SET status=result,run_after=CASE WHEN result='RETRY' THEN now+make_interval(secs=>least(30*power(2,j.attempt_count-1)::integer,300)) ELSE run_after END,updated_at=now WHERE id=j.id;
  IF NOT FOUND THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  PERFORM ap_execution.identity();
  RETURN result;
END $$;
