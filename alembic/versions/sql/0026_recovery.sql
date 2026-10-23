CREATE OR REPLACE FUNCTION ap_execution.recover_expired_step() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; r public.background_job_runs; result jsonb; stamp timestamptz;
BEGIN
  s:=ap_execution.identity();
  SELECT * INTO j FROM public.background_jobs WHERE organization_id=s.organization_id AND status='RUNNING'
    AND lease_expires_at<=clock_timestamp() ORDER BY lease_expires_at,id LIMIT 1 FOR UPDATE SKIP LOCKED;
  IF j.id IS NULL THEN RETURN NULL; END IF;
  SELECT * INTO r FROM public.background_job_runs WHERE job_id=j.id AND attempt_number=j.attempt_count FOR UPDATE;
  IF r.id IS NULL OR r.finished_at IS NOT NULL OR r.outcome IS NOT NULL OR r.failure IS NOT NULL
    OR r.lease_owner IS DISTINCT FROM j.lease_owner OR j.lease_expires_at>clock_timestamp()
    OR (SELECT count(*) FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL)<>1
    THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  IF ap_execution.is_controlled_job(j.id) THEN
    PERFORM ap_execution.observe_failure(j.id,r.id,'RECOVERY_OBSERVED','RECOVERY','LEASE_EXPIRED');
    result:=ap_execution.dispose_controlled_failure(j.id);
  ELSE
    -- Preserve the generic, non-controlled timeout disposition.
    IF j.job_type IS DISTINCT FROM 'AP_WORK_ITEM_STEP' OR j.payload_version IS DISTINCT FROM 1
      OR j.max_attempts IS DISTINCT FROM 3 OR j.timeout_seconds IS DISTINCT FROM 300
      OR r.claim_service_identity_id IS NULL OR r.claim_transaction_id IS NULL
      OR r.claim_transaction_id=pg_current_xact_id() OR pg_xact_status(r.claim_transaction_id) IS DISTINCT FROM 'committed'
      THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
    stamp:=clock_timestamp();
    UPDATE public.background_job_runs SET finished_at=stamp,outcome='LEASE_EXPIRED',failure='{"kind":"TECHNICAL","code":"TIMEOUT"}'::jsonb WHERE id=r.id;
    UPDATE public.background_jobs SET status='DEAD_LETTER',last_failure='{"kind":"TECHNICAL","code":"TIMEOUT"}'::jsonb,
      lease_owner=NULL,lease_expires_at=NULL,updated_at=stamp WHERE id=j.id;
  END IF;
  PERFORM ap_execution.identity();
  RETURN jsonb_build_object('organization_id',s.organization_id,'job_id',j.id,'run_id',r.id,'attempt_number',j.attempt_count,'status','DEAD_LETTER');
END $$;
