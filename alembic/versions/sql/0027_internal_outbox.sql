-- Internal functions are invoker functions: migration backfill runs as the
-- migration principal under its tenant policies, never impersonating a worker.
CREATE FUNCTION ap_execution.outbox_source(p_run uuid,p_live boolean) RETURNS public.controlled_failure_observations
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE o public.controlled_failure_observations; j public.background_jobs; r public.background_job_runs; a public.audit_events;
BEGIN
  SELECT * INTO o FROM public.controlled_failure_observations WHERE run_id=p_run;
  SELECT * INTO j FROM public.background_jobs WHERE id=o.job_id FOR UPDATE;
  SELECT * INTO r FROM public.background_job_runs WHERE id=o.run_id AND job_id=j.id FOR UPDATE;
  SELECT * INTO a FROM public.audit_events WHERE id=o.audit_event_id;
  IF o.run_id IS NULL OR j.id IS NULL OR r.id IS NULL OR a.id IS NULL OR p_live IS NULL
    OR o.origin IS DISTINCT FROM 'DATABASE_OBSERVED' OR o.executor_entry IS DISTINCT FROM 'KNOWN'
    OR o.classification_version IS DISTINCT FROM 1 OR o.claim_transaction_id IS NULL
    OR o.classification IS NULL OR o.classification NOT IN ('PREPARATION_DEADLOCK','EXECUTION_DEADLOCK','INTEGRITY','COMPUTATION','DATA_EXCEPTION','CONSTRAINT_VIOLATION')
    OR o.execution_stage IS NULL OR o.execution_stage NOT IN ('PREPARATION','EXECUTION')
    OR (o.classification='PREPARATION_DEADLOCK' AND o.execution_stage<>'PREPARATION')
    OR (o.classification='EXECUTION_DEADLOCK' AND o.execution_stage<>'EXECUTION')
    OR o.claim_service_identity_id IS NULL OR o.observer_service_identity_id IS DISTINCT FROM o.claim_service_identity_id
    OR o.observation_transaction_id IS NULL OR o.observation_transaction_id=o.claim_transaction_id
    OR pg_xact_status(o.claim_transaction_id) IS DISTINCT FROM 'committed'
    OR o.organization_id IS DISTINCT FROM j.organization_id OR o.organization_id IS DISTINCT FROM r.organization_id
    OR o.attempt_number IS DISTINCT FROM r.attempt_number OR o.attempt_number IS DISTINCT FROM j.attempt_count
    OR o.claim_service_identity_id IS DISTINCT FROM r.claim_service_identity_id OR o.claim_transaction_id IS DISTINCT FROM r.claim_transaction_id
    OR o.lease_owner IS DISTINCT FROM r.lease_owner OR o.lease_owner IS DISTINCT FROM o.claim_service_identity_id::text||':'||r.id::text
    OR o.observed_at>=o.lease_expires_at
    OR EXISTS(SELECT 1 FROM public.controlled_step_executions WHERE run_id=r.id)
    OR a.organization_id IS DISTINCT FROM o.organization_id OR a.event_type IS DISTINCT FROM 'employee.failure_observed'
    OR a.entity_type IS DISTINCT FROM 'background_job_run' OR a.entity_id IS DISTINCT FROM r.id
    OR a.actor_user_id IS NOT NULL OR a.actor_service_identity_id IS DISTINCT FROM o.observer_service_identity_id
    OR a.metadata->>'actor_type' IS DISTINCT FROM 'AI_EMPLOYEE' OR a.metadata->>'origin' IS DISTINCT FROM o.origin
    OR a.metadata->>'run_id' IS DISTINCT FROM r.id::text OR a.metadata->>'classification' IS DISTINCT FROM o.classification
    OR a.metadata->>'execution_stage' IS DISTINCT FROM o.execution_stage
    OR a.metadata->>'target_binding' IS DISTINCT FROM o.target_binding
    OR a.metadata->>'claim_service_identity_id' IS DISTINCT FROM o.claim_service_identity_id::text
    THEN RAISE EXCEPTION 'OUTBOX_SOURCE_INTEGRITY'; END IF;
  IF o.target_binding IS NULL OR o.target_binding NOT IN ('VERIFIED','WITHHELD_INTEGRITY')
    OR (o.target_binding='VERIFIED' AND (o.action_id IS NULL OR o.task_id IS NULL OR o.plan_revision_id IS NULL OR o.work_item_id IS NULL
      OR o.invoice_id IS NULL OR o.source_invoice_version_id IS NULL OR o.expected_row_version IS NULL OR o.expected_row_version<1 OR a.actor_employee_id IS NULL))
    OR (o.target_binding='WITHHELD_INTEGRITY' AND (o.action_id IS NOT NULL OR o.task_id IS NOT NULL OR o.plan_revision_id IS NOT NULL OR o.work_item_id IS NOT NULL
      OR o.invoice_id IS NOT NULL OR o.source_invoice_version_id IS NOT NULL OR o.expected_row_version IS NOT NULL OR a.actor_employee_id IS NOT NULL))
    OR a.metadata::jsonb IS DISTINCT FROM (
      jsonb_build_object('actor_type','AI_EMPLOYEE','origin',o.origin,'run_id',o.run_id,'target_binding',o.target_binding,
        'classification',o.classification,'execution_stage',o.execution_stage,'claim_service_identity_id',o.claim_service_identity_id)
      || CASE WHEN o.target_binding='VERIFIED' THEN jsonb_build_object('work_item_id',o.work_item_id,'invoice_id',o.invoice_id,
        'source_invoice_version_id',o.source_invoice_version_id,'expected_row_version',o.expected_row_version,'action_id',o.action_id,
        'task_id',o.task_id,'plan_revision_id',o.plan_revision_id,'employee_id',a.actor_employee_id) ELSE '{}'::jsonb END)
    THEN RAISE EXCEPTION 'OUTBOX_SOURCE_INTEGRITY'; END IF;
  IF p_live THEN
    IF o.observation_transaction_id IS DISTINCT FROM pg_current_xact_id() OR j.status IS DISTINCT FROM 'RUNNING'
      OR r.finished_at IS NOT NULL OR r.outcome IS NOT NULL OR r.failure IS NOT NULL
      OR j.lease_owner IS DISTINCT FROM o.lease_owner OR j.lease_expires_at IS DISTINCT FROM o.lease_expires_at
      OR j.lease_expires_at<=clock_timestamp()
      OR (SELECT count(*) FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL)<>1
      THEN RAISE EXCEPTION 'OUTBOX_SOURCE_INTEGRITY'; END IF;
  ELSE
    IF o.observation_transaction_id=pg_current_xact_id() OR pg_xact_status(o.observation_transaction_id) IS DISTINCT FROM 'committed'
      OR j.status IS DISTINCT FROM 'FAILED_TECHNICAL' OR r.outcome IS DISTINCT FROM 'FAILED_TECHNICAL' OR r.finished_at IS NULL
      OR j.lease_owner IS NOT NULL OR j.lease_expires_at IS NOT NULL
      OR r.failure::jsonb IS DISTINCT FROM jsonb_build_object('kind','TECHNICAL','code',CASE o.classification WHEN 'PREPARATION_DEADLOCK' THEN 'TRANSIENT_PRE_EXECUTION_FAILURE' ELSE 'EXECUTION_ERROR' END)
      OR r.failure IS DISTINCT FROM j.last_failure
      OR EXISTS(SELECT 1 FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL)
      THEN RAISE EXCEPTION 'OUTBOX_SOURCE_INTEGRITY'; END IF;
  END IF;
  RETURN o;
END $$;

CREATE FUNCTION ap_execution.outbox_audit(p_event text,p_id uuid) RETURNS void
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE b public.controlled_outbox; sid uuid;
BEGIN
  SELECT * INTO b FROM public.controlled_outbox WHERE id=p_id;
  SELECT id INTO sid FROM public.service_identities WHERE database_role_name=session_user AND organization_id=b.organization_id AND status='ACTIVE' AND purpose='AP_WORK_ITEM_STEP';
  IF b.id IS NULL OR p_event IS NULL OR p_event NOT IN ('runtime.outbox_created','runtime.delivery_claimed','runtime.delivery_retry','runtime.delivery_acknowledged','runtime.delivery_quarantined')
    OR (sid IS NULL AND session_user<>'ap_employee_migration') THEN RAISE EXCEPTION 'OUTBOX_AUTHORITY'; END IF;
  INSERT INTO public.audit_events(id,organization_id,actor_user_id,actor_service_identity_id,actor_employee_id,event_type,entity_type,entity_id,metadata)
    VALUES(gen_random_uuid(),b.organization_id,NULL,sid,NULL,p_event,'controlled_outbox',b.id,
      jsonb_build_object('actor_type',CASE WHEN sid IS NULL THEN 'SYSTEM' ELSE 'AI_EMPLOYEE' END,'origin','DATABASE_OBSERVED',
        'source_run_id',b.source_run_id,'job_id',b.job_id,'correlation_id',b.correlation_id,'causation_audit_event_id',b.causation_audit_event_id,
        'delivery_attempt',b.delivery_attempts,'status',b.status,'failure_code',b.failure_code,'claim_service_identity_id',b.claim_service_identity_id,
        'claim_transaction_id',b.claim_transaction_id,'lease_expires_at',b.lease_expires_at));
END $$;

CREATE FUNCTION ap_execution.create_outbox_intent(p_run uuid,p_live boolean) RETURNS void
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE o public.controlled_failure_observations; event uuid:=gen_random_uuid(); stamp timestamptz:=clock_timestamp();
BEGIN
  IF current_user NOT IN ('ap_employee_execution_owner','ap_employee_migration') THEN RAISE EXCEPTION 'OUTBOX_AUTHORITY'; END IF;
  o:=ap_execution.outbox_source(p_run,p_live);
  IF EXISTS(SELECT 1 FROM public.controlled_failure_dispositions WHERE run_id=o.run_id) THEN RAISE EXCEPTION 'OUTBOX_SOURCE_INTEGRITY'; END IF;
  INSERT INTO public.controlled_outbox(id,organization_id,event_kind,event_version,source_run_id,job_id,correlation_id,causation_audit_event_id,created_at,status,next_attempt_at,delivery_attempts,updated_at)
    SELECT event,o.organization_id,'CONTROLLED_FAILURE_DISPOSITION_REQUIRED',1,o.run_id,o.job_id,j.correlation_id,o.audit_event_id,stamp,'PENDING',stamp,0,stamp
    FROM public.background_jobs j WHERE j.id=o.job_id;
  PERFORM ap_execution.outbox_audit('runtime.outbox_created',event);
END $$;

CREATE FUNCTION ap_execution.produce_failure_outbox() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
  IF NEW.origin='DATABASE_OBSERVED' THEN PERFORM ap_execution.create_outbox_intent(NEW.run_id,true); END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION ap_execution.guard_outbox() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
  IF TG_OP='DELETE' OR current_user NOT IN ('ap_employee_execution_owner','ap_employee_migration') THEN RAISE EXCEPTION 'OUTBOX_IMMUTABLE'; END IF;
  IF TG_OP='INSERT' THEN
    IF NEW.status IS DISTINCT FROM 'PENDING' OR NEW.delivery_attempts IS DISTINCT FROM 0
      OR NOT EXISTS(SELECT 1 FROM public.controlled_failure_observations o JOIN public.background_jobs j ON j.id=o.job_id
        WHERE o.run_id=NEW.source_run_id AND o.organization_id=NEW.organization_id AND o.origin='DATABASE_OBSERVED'
        AND o.job_id=NEW.job_id AND j.correlation_id=NEW.correlation_id AND o.audit_event_id=NEW.causation_audit_event_id)
      THEN RAISE EXCEPTION 'OUTBOX_SOURCE_INTEGRITY'; END IF;
  ELSE
    IF ROW(NEW.id,NEW.organization_id,NEW.event_kind,NEW.event_version,NEW.source_run_id,NEW.job_id,NEW.correlation_id,NEW.causation_audit_event_id,NEW.created_at)
      IS DISTINCT FROM ROW(OLD.id,OLD.organization_id,OLD.event_kind,OLD.event_version,OLD.source_run_id,OLD.job_id,OLD.correlation_id,OLD.causation_audit_event_id,OLD.created_at)
      OR OLD.status IN ('DELIVERED','QUARANTINED')
      OR NOT ((OLD.status='PENDING' AND NEW.status='CLAIMED' AND NEW.delivery_attempts=OLD.delivery_attempts+1)
        OR (OLD.status='CLAIMED' AND NEW.status IN ('PENDING','DELIVERED','QUARANTINED') AND NEW.delivery_attempts=OLD.delivery_attempts))
      THEN RAISE EXCEPTION 'OUTBOX_IMMUTABLE'; END IF;
    IF (OLD.status='PENDING' AND (OLD.next_attempt_at>clock_timestamp() OR NEW.claim_transaction_id IS DISTINCT FROM pg_current_xact_id()))
      OR (NEW.status='DELIVERED' AND ROW(NEW.claim_service_identity_id,NEW.claim_transaction_id,NEW.lease_token,NEW.lease_expires_at)
        IS DISTINCT FROM ROW(OLD.claim_service_identity_id,OLD.claim_transaction_id,OLD.lease_token,OLD.lease_expires_at))
      OR (NEW.status IN ('PENDING','QUARANTINED') AND OLD.lease_expires_at>clock_timestamp())
      THEN RAISE EXCEPTION 'OUTBOX_FENCE'; END IF;
  END IF;
  IF NEW.status='DELIVERED' AND NOT EXISTS(SELECT 1 FROM public.controlled_failure_dispositions d WHERE d.run_id=NEW.source_run_id AND d.organization_id=NEW.organization_id
    AND (d.transaction_id=pg_current_xact_id() OR pg_xact_status(d.transaction_id)='committed')) THEN RAISE EXCEPTION 'OUTBOX_ACK_AUTHORITY'; END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION ap_execution.claim_outbox(p_seconds integer DEFAULT 60) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; b public.controlled_outbox; stamp timestamptz;
  restriction text:=current_setting('app.current_organization_id',true);
BEGIN
  s:=ap_execution.identity();
  -- identity() establishes the authenticated ceiling; the original GUC may
  -- only narrow it. Reject before discovery, locks, delivery writes or audits.
  IF nullif(restriction,'') IS NOT NULL THEN
    BEGIN
      IF restriction::uuid IS DISTINCT FROM s.organization_id THEN RAISE EXCEPTION 'OUTBOX_TENANT_RESTRICTION'; END IF;
    EXCEPTION WHEN invalid_text_representation THEN RAISE EXCEPTION 'OUTBOX_TENANT_RESTRICTION';
    END;
  END IF;
  IF p_seconds IS NULL OR p_seconds NOT BETWEEN 30 AND 300 THEN RAISE EXCEPTION 'OUTBOX_ASSERTION'; END IF;
  SELECT * INTO b FROM public.controlled_outbox WHERE organization_id=s.organization_id AND status='PENDING'
    AND next_attempt_at<=clock_timestamp() ORDER BY next_attempt_at,id LIMIT 1 FOR UPDATE SKIP LOCKED;
  IF b.id IS NULL THEN RETURN NULL; END IF;
  stamp:=clock_timestamp();
  UPDATE public.controlled_outbox SET status='CLAIMED',delivery_attempts=delivery_attempts+1,claim_service_identity_id=s.id,
    claim_transaction_id=pg_current_xact_id(),lease_token=gen_random_uuid(),lease_expires_at=stamp+make_interval(secs=>p_seconds),updated_at=stamp
    WHERE id=b.id RETURNING * INTO b;
  PERFORM ap_execution.outbox_audit('runtime.delivery_claimed',b.id);
  RETURN to_jsonb(b);
END $$;

CREATE FUNCTION ap_execution.consume_outbox(p_id uuid,p_attempt integer,p_token uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; b public.controlled_outbox; locked public.controlled_outbox; result jsonb;
  restriction text:=current_setting('app.current_organization_id',true);
BEGIN
  s:=ap_execution.identity();
  IF nullif(restriction,'') IS NOT NULL THEN
    BEGIN
      IF restriction::uuid IS DISTINCT FROM s.organization_id THEN RAISE EXCEPTION 'OUTBOX_TENANT_RESTRICTION'; END IF;
    EXCEPTION WHEN invalid_text_representation THEN RAISE EXCEPTION 'OUTBOX_TENANT_RESTRICTION';
    END;
  END IF;
  SELECT * INTO b FROM public.controlled_outbox WHERE id=p_id AND organization_id=s.organization_id;
  IF b.id IS NULL OR p_attempt IS NULL OR p_token IS NULL OR b.claim_service_identity_id IS DISTINCT FROM s.id
    OR b.delivery_attempts IS DISTINCT FROM p_attempt OR b.lease_token IS DISTINCT FROM p_token THEN RAISE EXCEPTION 'OUTBOX_FENCE'; END IF;
  -- No outbox row lock is held here. Existing authority takes Job -> Run ->
  -- Invoice -> WorkItem -> Employee -> Task -> Action, before the outbox lock.
  IF b.status NOT IN ('CLAIMED','DELIVERED') OR (b.status='CLAIMED' AND
    (b.lease_expires_at IS NULL OR b.lease_expires_at<=clock_timestamp() OR b.claim_transaction_id IS NULL OR b.claim_transaction_id=pg_current_xact_id()
      OR pg_xact_status(b.claim_transaction_id) IS DISTINCT FROM 'committed')) THEN RAISE EXCEPTION 'OUTBOX_FENCE'; END IF;
  PERFORM 1 FROM public.background_jobs WHERE id=b.job_id FOR UPDATE;
  PERFORM 1 FROM public.background_job_runs WHERE id=b.source_run_id FOR UPDATE;
  IF NOT EXISTS(SELECT 1 FROM public.controlled_failure_dispositions WHERE run_id=b.source_run_id) THEN
    PERFORM ap_execution.outbox_source(b.source_run_id,false);
  END IF;
  result:=ap_execution.dispose_controlled_failure(b.job_id,b.source_run_id);
  SELECT * INTO locked FROM public.controlled_outbox WHERE id=b.id FOR UPDATE;
  IF locked.status='DELIVERED' AND locked.lease_token=p_token AND locked.delivery_attempts=p_attempt THEN
    RETURN to_jsonb(locked)||jsonb_build_object('disposition',result);
  END IF;
  IF locked.status IS DISTINCT FROM 'CLAIMED' OR locked.lease_token IS DISTINCT FROM p_token OR locked.delivery_attempts IS DISTINCT FROM p_attempt
    OR locked.claim_service_identity_id IS DISTINCT FROM s.id OR locked.lease_expires_at IS NULL OR locked.lease_expires_at<=clock_timestamp()
    THEN RAISE EXCEPTION 'OUTBOX_FENCE'; END IF;
  UPDATE public.controlled_outbox SET status='DELIVERED',acknowledged_run_id=source_run_id,acknowledged_at=clock_timestamp(),failure_code=NULL,updated_at=clock_timestamp()
    WHERE id=b.id RETURNING * INTO locked;
  PERFORM ap_execution.outbox_audit('runtime.delivery_acknowledged',b.id);
  PERFORM ap_execution.identity();
  IF locked.lease_expires_at IS NULL OR locked.lease_expires_at<=clock_timestamp() THEN RAISE EXCEPTION 'OUTBOX_FENCE'; END IF;
  RETURN to_jsonb(locked)||jsonb_build_object('disposition',result);
END $$;

CREATE FUNCTION ap_execution.recover_outbox() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; b public.controlled_outbox; locked public.controlled_outbox; result jsonb; source_ok boolean:=true; stamp timestamptz;
  restriction text:=current_setting('app.current_organization_id',true);
BEGIN
  s:=ap_execution.identity();
  IF nullif(restriction,'') IS NOT NULL THEN
    BEGIN
      IF restriction::uuid IS DISTINCT FROM s.organization_id THEN RAISE EXCEPTION 'OUTBOX_TENANT_RESTRICTION'; END IF;
    EXCEPTION WHEN invalid_text_representation THEN RAISE EXCEPTION 'OUTBOX_TENANT_RESTRICTION';
    END;
  END IF;
  -- Discovery takes no outbox lock. Both recovery and consume use Job -> Run
  -- before Outbox. Claim never takes business locks.
  SELECT * INTO b FROM public.controlled_outbox WHERE organization_id=s.organization_id AND status='CLAIMED'
    AND lease_expires_at<=clock_timestamp() ORDER BY lease_expires_at,id LIMIT 1;
  IF b.id IS NULL THEN RETURN NULL; END IF;
  PERFORM 1 FROM public.background_jobs WHERE id=b.job_id FOR UPDATE;
  PERFORM 1 FROM public.background_job_runs WHERE id=b.source_run_id FOR UPDATE;
  IF EXISTS(SELECT 1 FROM public.controlled_failure_dispositions WHERE run_id=b.source_run_id) THEN
    result:=ap_execution.dispose_controlled_failure(b.job_id,b.source_run_id);
  ELSE
    BEGIN
      PERFORM ap_execution.outbox_source(b.source_run_id,false);
    EXCEPTION WHEN raise_exception THEN
      IF SQLERRM<>'OUTBOX_SOURCE_INTEGRITY' THEN RAISE; END IF;
      source_ok:=false;
    END;
  END IF;
  SELECT * INTO locked FROM public.controlled_outbox WHERE id=b.id FOR UPDATE SKIP LOCKED;
  IF locked.id IS NULL OR locked.status<>'CLAIMED' OR locked.lease_token IS DISTINCT FROM b.lease_token OR locked.lease_expires_at>clock_timestamp() THEN RETURN NULL; END IF;
  stamp:=clock_timestamp();
  IF result IS NOT NULL THEN
    UPDATE public.controlled_outbox SET status='DELIVERED',acknowledged_run_id=source_run_id,acknowledged_at=stamp,failure_code=NULL,updated_at=stamp WHERE id=b.id RETURNING * INTO locked;
    PERFORM ap_execution.outbox_audit('runtime.delivery_acknowledged',b.id);
  ELSE
    UPDATE public.controlled_outbox SET status=CASE WHEN NOT source_ok OR delivery_attempts=3 THEN 'QUARANTINED' ELSE 'PENDING' END,
      next_attempt_at=CASE WHEN source_ok AND delivery_attempts<3 THEN stamp+make_interval(secs=>30*power(2,delivery_attempts-1)::integer) ELSE stamp END,
      failure_code=CASE WHEN source_ok THEN 'DELIVERY_LEASE_EXPIRED' ELSE 'SOURCE_INTEGRITY' END,
      claim_service_identity_id=NULL,claim_transaction_id=NULL,lease_token=NULL,lease_expires_at=NULL,updated_at=stamp
      WHERE id=b.id RETURNING * INTO locked;
    PERFORM ap_execution.outbox_audit(CASE locked.status WHEN 'PENDING' THEN 'runtime.delivery_retry' ELSE 'runtime.delivery_quarantined' END,b.id);
  END IF;
  PERFORM ap_execution.identity();
  RETURN to_jsonb(locked);
END $$;

CREATE FUNCTION ap_execution.outbox_status(p_id uuid DEFAULT NULL) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; b public.controlled_outbox; result jsonb;
  restriction text:=current_setting('app.current_organization_id',true);
BEGIN
  s:=ap_execution.identity();
  IF nullif(restriction,'') IS NOT NULL THEN
    BEGIN
      IF restriction::uuid IS DISTINCT FROM s.organization_id THEN RAISE EXCEPTION 'OUTBOX_TENANT_RESTRICTION'; END IF;
    EXCEPTION WHEN invalid_text_representation THEN RAISE EXCEPTION 'OUTBOX_TENANT_RESTRICTION';
    END;
  END IF;
  IF p_id IS NOT NULL THEN
    SELECT * INTO b FROM public.controlled_outbox WHERE id=p_id AND organization_id=s.organization_id;
    IF b.id IS NULL THEN RAISE EXCEPTION 'OUTBOX_FENCE'; END IF;
    RETURN to_jsonb(b);
  END IF;
  SELECT jsonb_build_object('pending_due',count(*) FILTER(WHERE status='PENDING' AND next_attempt_at<=clock_timestamp()),
    'oldest_due_seconds',extract(epoch FROM clock_timestamp()-min(next_attempt_at) FILTER(WHERE status='PENDING' AND next_attempt_at<=clock_timestamp())),
    'claimed',count(*) FILTER(WHERE status='CLAIMED'),'expired',count(*) FILTER(WHERE status='CLAIMED' AND lease_expires_at<=clock_timestamp()),
    'quarantined',count(*) FILTER(WHERE status='QUARANTINED'),'delivery_attempts',coalesce(sum(delivery_attempts),0)) INTO result
    FROM public.controlled_outbox WHERE organization_id=s.organization_id;
  RETURN result;
END $$;
