-- Authentication is always session_user. No report or Python value is a witness.
CREATE FUNCTION ap_execution.is_controlled_job(p_job uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE j public.background_jobs;
BEGIN
  PERFORM ap_execution.identity();
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job;
  IF j.id IS NULL THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  RETURN j.idempotency_key LIKE 'employee-step:%'
    OR EXISTS(SELECT 1 FROM public.employee_actions WHERE background_job_id=j.id)
    OR EXISTS(SELECT 1 FROM public.work_plan_revisions p WHERE p.correlation_id=j.correlation_id)
    OR EXISTS(SELECT 1 FROM public.ap_tasks t JOIN public.work_plan_revisions p ON p.id=t.plan_revision_id WHERE p.correlation_id=j.correlation_id)
    OR EXISTS(SELECT 1 FROM public.ap_tasks t WHERE t.plan_revision_id IS NOT NULL AND t.work_item_id::text=j.payload->>'work_item_id')
    OR EXISTS(SELECT 1 FROM public.controlled_step_executions WHERE run_id IN (SELECT id FROM public.background_job_runs WHERE job_id=j.id))
    OR EXISTS(SELECT 1 FROM public.controlled_failure_observations WHERE job_id=j.id)
    OR EXISTS(SELECT 1 FROM public.work_plan_revisions p WHERE p.work_item_id::text=j.payload->>'work_item_id');
END $$;

-- Locks are acquired afresh after an inner failure. A target is never guessed.
-- Historical source freshness and current capability are gate questions, not
-- target identity: disabling/revoking cannot prevent factual terminal recording.
CREATE FUNCTION ap_execution.failure_target(p_job uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE j public.background_jobs; i public.invoices; w public.ap_work_items;
  emp public.employees; t public.ap_tasks; a public.employee_actions;
  p public.work_plan_revisions; v public.invoice_versions; au public.audit_events;
  m public.organization_memberships; expected jsonb; row_number bigint;
BEGIN
  PERFORM ap_execution.identity();
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job;
  IF j.id IS NULL OR j.job_type IS DISTINCT FROM 'AP_WORK_ITEM_STEP' OR j.payload_version IS DISTINCT FROM 1
    OR j.max_attempts IS DISTINCT FROM 3 OR j.timeout_seconds IS DISTINCT FROM 300
    OR jsonb_typeof(j.payload::jsonb) IS DISTINCT FROM 'object'
    OR j.payload::jsonb IS DISTINCT FROM jsonb_build_object('work_item_id',j.payload->>'work_item_id')
    THEN RETURN NULL; END IF;
  SELECT ii.* INTO i FROM public.invoices ii JOIN public.ap_work_items ww ON ww.invoice_id=ii.id AND ww.organization_id=ii.organization_id
    WHERE ww.id::text=j.payload->>'work_item_id' AND ww.organization_id=j.organization_id FOR UPDATE OF ii;
  SELECT * INTO w FROM public.ap_work_items WHERE id::text=j.payload->>'work_item_id' AND organization_id=j.organization_id FOR UPDATE;
  SELECT * INTO emp FROM public.employees WHERE id=w.employee_id AND organization_id=j.organization_id FOR UPDATE;
  IF (SELECT count(*) FROM public.employee_actions WHERE background_job_id=j.id)<>1 THEN RETURN NULL; END IF;
  SELECT tt.* INTO t FROM public.ap_tasks tt JOIN public.employee_actions aa ON aa.task_id=tt.id AND aa.organization_id=tt.organization_id
    WHERE aa.background_job_id=j.id FOR UPDATE OF tt;
  SELECT * INTO a FROM public.employee_actions WHERE background_job_id=j.id FOR UPDATE;
  SELECT * INTO p FROM public.work_plan_revisions WHERE id=a.plan_revision_id;
  SELECT * INTO v FROM public.invoice_versions WHERE id=p.source_invoice_version_id AND invoice_id=i.id;
  SELECT * INTO au FROM public.audit_events WHERE id=p.authorization_audit_event_id;
  SELECT id,organization_id,user_id,status INTO m.id,m.organization_id,m.user_id,m.status FROM public.organization_memberships WHERE id=p.initiating_membership_id;
  IF i.id IS NULL OR w.id IS NULL OR emp.id IS NULL OR t.id IS NULL OR a.id IS NULL OR p.id IS NULL OR v.id IS NULL OR au.id IS NULL OR m.id IS NULL
    OR a.organization_id IS DISTINCT FROM j.organization_id OR t.organization_id IS DISTINCT FROM j.organization_id
    OR p.organization_id IS DISTINCT FROM j.organization_id OR au.organization_id IS DISTINCT FROM j.organization_id OR m.organization_id IS DISTINCT FROM j.organization_id
    OR a.status IS DISTINCT FROM 'PENDING' OR t.status IS DISTINCT FROM 'PENDING' OR w.status NOT IN ('NEW','WORKING')
    OR a.gate_decision IS NOT NULL OR a.gate_service_identity_id IS NOT NULL OR a.gate_checked_at IS NOT NULL
    OR a.output_data::jsonb IS DISTINCT FROM '{}'::jsonb OR a.policy_evaluation::jsonb IS DISTINCT FROM '{}'::jsonb
    OR a.permission_evaluation::jsonb IS DISTINCT FROM '{}'::jsonb OR t.result_data::jsonb IS DISTINCT FROM '{}'::jsonb
    OR a.started_at IS NOT NULL OR a.completed_at IS NOT NULL OR t.started_at IS NOT NULL OR t.completed_at IS NOT NULL
    OR a.action_version IS DISTINCT FROM 1 OR a.action_type NOT IN ('CHECK_DUPLICATE','VALIDATE_INVOICE')
    OR p.intended_action_type IS DISTINCT FROM a.action_type OR p.intended_action_version IS DISTINCT FROM 1
    OR p.planner_key IS DISTINCT FROM 'DETERMINISTIC_AP_STEP' OR p.planner_version IS DISTINCT FROM 1
    OR a.work_item_id IS DISTINCT FROM w.id OR t.work_item_id IS DISTINCT FROM w.id OR p.work_item_id IS DISTINCT FROM w.id
    OR a.employee_id IS DISTINCT FROM emp.id OR t.employee_id IS DISTINCT FROM emp.id OR t.plan_revision_id IS DISTINCT FROM p.id
    OR p.invoice_id IS DISTINCT FROM i.id OR t.task_type IS DISTINCT FROM (CASE a.action_type WHEN 'CHECK_DUPLICATE' THEN 'DUPLICATE_CHECK' ELSE 'INVOICE_VALIDATION' END)
    OR j.correlation_id IS DISTINCT FROM p.correlation_id OR j.idempotency_key IS DISTINCT FROM 'employee-step:'||p.id::text
    OR (SELECT count(*) FROM public.ap_tasks WHERE plan_revision_id=p.id)<>1
    OR (SELECT count(*) FROM public.employee_actions WHERE plan_revision_id=p.id)<>1
    OR EXISTS(SELECT 1 FROM public.work_plan_revisions WHERE work_item_id=w.id AND revision_number>p.revision_number)
    OR jsonb_typeof(au.metadata::jsonb->'row_version') IS DISTINCT FROM 'number'
    OR coalesce(au.metadata->>'row_version','') !~ '^[1-9][0-9]{0,18}$' THEN RETURN NULL; END IF;
  IF (au.metadata->>'row_version')::numeric>9223372036854775807 THEN RETURN NULL; END IF;
  row_number:=(au.metadata->>'row_version')::bigint;
  expected:=jsonb_build_object('work_item_id',w.id,'invoice_id',i.id,'source_invoice_version_id',v.id,'expected_row_version',row_number);
  IF a.input_data::jsonb IS DISTINCT FROM expected OR t.input_data::jsonb IS DISTINCT FROM expected
    OR au.actor_user_id IS DISTINCT FROM m.user_id OR au.actor_service_identity_id IS NOT NULL OR au.actor_employee_id IS NOT NULL
    OR au.event_type IS DISTINCT FROM 'employee.step_authorized' OR au.entity_type IS DISTINCT FROM 'ap_work_item' OR au.entity_id IS DISTINCT FROM w.id
    OR au.metadata::jsonb IS DISTINCT FROM jsonb_build_object('actor_type','HUMAN','initiating_membership_id',m.id,'correlation_id',p.correlation_id,
      'invoice_id',i.id,'source_invoice_version_id',v.id,'row_version',row_number,'legal_entity_id',au.metadata::jsonb->'legal_entity_id',
      'authorization',jsonb_build_object('decision','ALLOWED','required_permissions',jsonb_build_array('invoice.process')))
    OR (jsonb_typeof(au.metadata::jsonb->'legal_entity_id') IS DISTINCT FROM 'null'
      AND (jsonb_typeof(au.metadata::jsonb->'legal_entity_id') IS DISTINCT FROM 'string'
        OR NOT EXISTS(SELECT 1 FROM public.legal_entities le WHERE le.id::text=au.metadata->>'legal_entity_id' AND le.organization_id=j.organization_id)))
    OR NOT EXISTS(SELECT 1 FROM public.employee_capability_assignments ca WHERE ca.id=a.capability_assignment_id AND ca.employee_id=emp.id AND ca.organization_id=j.organization_id
      AND ca.decision='ASSIGNED' AND ca.profile_key='AP_DETERMINISTIC_CHECKS' AND ca.profile_version=1)
    OR EXISTS(SELECT 1 FROM public.controlled_step_executions WHERE action_id=a.id)
    THEN RETURN NULL; END IF;
  RETURN expected||jsonb_build_object('action_id',a.id,'task_id',t.id,'plan_revision_id',p.id,'employee_id',emp.id);
END $$;

CREATE FUNCTION ap_execution.failure_audit(p_event text,p_run uuid,p_origin text,p_target jsonb,p_extra jsonb) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; result uuid:=gen_random_uuid();
BEGIN
  s:=ap_execution.identity();
  INSERT INTO public.audit_events(id,organization_id,actor_user_id,actor_service_identity_id,actor_employee_id,event_type,entity_type,entity_id,metadata)
    VALUES(result,s.organization_id,NULL,s.id,(p_target->>'employee_id')::uuid,p_event,'background_job_run',p_run,
      jsonb_build_object('actor_type','AI_EMPLOYEE','origin',p_origin,'run_id',p_run)
      ||CASE WHEN p_origin='WORKER_REPORTED' THEN '{}'::jsonb ELSE jsonb_build_object('target_binding',CASE WHEN p_target IS NULL THEN 'WITHHELD_INTEGRITY' ELSE 'VERIFIED' END) END
      ||coalesce(p_target,'{}'::jsonb)||p_extra);
  RETURN result;
END $$;

CREATE FUNCTION ap_execution.guard_failure_history() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE job uuid;
BEGIN
  IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'CONTROLLED_FAILURE_IMMUTABLE'; END IF;
  IF current_user<>'ap_employee_execution_owner' THEN RAISE EXCEPTION 'CONTROLLED_FAILURE_AUTHORITY'; END IF;
  IF TG_TABLE_NAME='controlled_failure_observations' THEN
    SELECT job_id INTO job FROM public.background_job_runs WHERE id=NEW.run_id AND organization_id=NEW.organization_id;
    PERFORM 1 FROM public.background_jobs WHERE id=job FOR UPDATE;
    IF job IS DISTINCT FROM NEW.job_id OR EXISTS(SELECT 1 FROM public.controlled_step_executions WHERE run_id=NEW.run_id)
      THEN RAISE EXCEPTION 'CONTROLLED_FAILURE_CONFLICT'; END IF;
  ELSIF TG_TABLE_NAME='controlled_failure_dispositions' THEN
    IF NOT EXISTS(SELECT 1 FROM public.controlled_failure_observations o WHERE o.run_id=NEW.run_id AND o.organization_id=NEW.organization_id
      AND ((o.observation_transaction_id<>NEW.transaction_id AND pg_xact_status(o.observation_transaction_id)='committed')
        OR (o.origin='RECOVERY_OBSERVED' AND o.observation_transaction_id=NEW.transaction_id)))
      THEN RAISE EXCEPTION 'CONTROLLED_FAILURE_UNCOMMITTED'; END IF;
  END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION ap_execution.guard_handled_failure_exclusion() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
  PERFORM 1 FROM public.background_jobs WHERE id=(SELECT job_id FROM public.background_job_runs WHERE id=NEW.run_id) FOR UPDATE;
  IF EXISTS(SELECT 1 FROM public.controlled_failure_observations WHERE run_id=NEW.run_id) THEN RAISE EXCEPTION 'CONTROLLED_FAILURE_CONFLICT'; END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION ap_execution.observe_failure(p_job uuid,p_run uuid,p_origin text,p_stage text,p_class text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; r public.background_job_runs; target jsonb; stamp timestamptz; audit uuid; failure_payload jsonb;
BEGIN
  s:=ap_execution.identity();
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job FOR UPDATE;
  SELECT * INTO r FROM public.background_job_runs WHERE id=p_run AND job_id=j.id FOR UPDATE;
  stamp:=clock_timestamp();
  IF j.id IS NULL OR r.id IS NULL OR j.status IS DISTINCT FROM 'RUNNING' OR r.attempt_number IS DISTINCT FROM j.attempt_count
    OR r.finished_at IS NOT NULL OR r.outcome IS NOT NULL OR r.failure IS NOT NULL
    OR r.lease_owner IS DISTINCT FROM j.lease_owner OR j.lease_expires_at IS NULL
    OR (SELECT count(*) FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL)<>1
    OR EXISTS(SELECT 1 FROM public.controlled_step_executions WHERE run_id=r.id)
    OR EXISTS(SELECT 1 FROM public.controlled_failure_observations WHERE run_id=r.id)
    OR (p_origin='DATABASE_OBSERVED' AND (r.claim_service_identity_id IS DISTINCT FROM s.id OR r.claim_transaction_id IS NULL
      OR r.claim_transaction_id=pg_current_xact_id() OR pg_xact_status(r.claim_transaction_id) IS DISTINCT FROM 'committed' OR j.lease_expires_at<=stamp))
    OR (p_origin='RECOVERY_OBSERVED' AND (j.lease_expires_at>stamp OR (r.claim_transaction_id IS NOT NULL
      AND (r.claim_transaction_id=pg_current_xact_id() OR pg_xact_status(r.claim_transaction_id) IS DISTINCT FROM 'committed')))) THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  target:=ap_execution.failure_target(j.id);
  audit:=ap_execution.failure_audit(CASE p_origin WHEN 'DATABASE_OBSERVED' THEN 'employee.failure_observed' ELSE 'employee.lease_expiry_observed' END,
    r.id,p_origin,target,jsonb_build_object('classification',p_class,'execution_stage',p_stage,'claim_service_identity_id',r.claim_service_identity_id));
  INSERT INTO public.controlled_failure_observations(run_id,organization_id,job_id,attempt_number,claim_service_identity_id,observer_service_identity_id,
    claim_transaction_id,observation_transaction_id,observed_at,lease_expires_at,lease_owner,origin,execution_stage,classification,classification_version,executor_entry,target_binding,
    action_id,task_id,plan_revision_id,work_item_id,invoice_id,source_invoice_version_id,expected_row_version,audit_event_id)
    VALUES(r.id,s.organization_id,j.id,r.attempt_number,r.claim_service_identity_id,s.id,r.claim_transaction_id,pg_current_xact_id(),stamp,j.lease_expires_at,r.lease_owner,
      p_origin,p_stage,p_class,1,CASE p_origin WHEN 'DATABASE_OBSERVED' THEN 'KNOWN' ELSE 'UNKNOWN' END,CASE WHEN target IS NULL THEN 'WITHHELD_INTEGRITY' ELSE 'VERIFIED' END,
      (target->>'action_id')::uuid,(target->>'task_id')::uuid,(target->>'plan_revision_id')::uuid,(target->>'work_item_id')::uuid,(target->>'invoice_id')::uuid,
      (target->>'source_invoice_version_id')::uuid,(target->>'expected_row_version')::bigint,audit);
  failure_payload:=jsonb_build_object('kind','TECHNICAL','code',CASE WHEN p_class='PREPARATION_DEADLOCK' THEN 'TRANSIENT_PRE_EXECUTION_FAILURE' WHEN p_origin='RECOVERY_OBSERVED' THEN 'TIMEOUT' ELSE 'EXECUTION_ERROR' END);
  UPDATE public.background_job_runs SET outcome=CASE p_origin WHEN 'RECOVERY_OBSERVED' THEN 'LEASE_EXPIRED' ELSE 'FAILED_TECHNICAL' END,finished_at=clock_timestamp(),failure=failure_payload WHERE id=r.id;
  UPDATE public.background_jobs SET status='FAILED_TECHNICAL',last_failure=failure_payload,lease_owner=NULL,lease_expires_at=NULL,updated_at=clock_timestamp() WHERE id=j.id;
  PERFORM ap_execution.identity();
  IF p_origin='DATABASE_OBSERVED' AND j.lease_expires_at<=clock_timestamp() THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  RETURN jsonb_build_object('result_kind','FAILURE_OBSERVED','organization_id',s.organization_id,'job_id',j.id,'run_id',r.id,'classification',p_class,
    'origin',p_origin,'target_binding',CASE WHEN target IS NULL THEN 'WITHHELD_INTEGRITY' ELSE 'VERIFIED' END);
END $$;

CREATE FUNCTION ap_execution.report_claim(p_job uuid,p_run uuid,p_attempt integer,p_owner text,p_code text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; r public.background_job_runs; prior public.controlled_worker_reports; audit uuid;
BEGIN
  s:=ap_execution.identity();
  IF p_code IS NULL OR p_code NOT IN ('EXECUTION_ERROR','TIMEOUT','TRANSIENT_PRE_EXECUTION_FAILURE','CONNECTION_UNCERTAIN') THEN RAISE EXCEPTION 'CONTROLLED_ASSERTION'; END IF;
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job FOR UPDATE;
  SELECT * INTO r FROM public.background_job_runs WHERE id=p_run AND job_id=j.id FOR UPDATE;
  IF j.id IS NULL OR r.id IS NULL OR p_attempt IS NULL OR j.status IS DISTINCT FROM 'RUNNING' OR j.attempt_count IS DISTINCT FROM p_attempt
    OR r.attempt_number IS DISTINCT FROM p_attempt OR j.lease_owner IS DISTINCT FROM p_owner OR r.lease_owner IS DISTINCT FROM p_owner
    OR j.lease_expires_at IS NULL OR j.lease_expires_at<=clock_timestamp() OR r.finished_at IS NOT NULL OR r.outcome IS NOT NULL OR r.failure IS NOT NULL
    OR r.claim_service_identity_id IS DISTINCT FROM s.id OR r.claim_transaction_id IS NULL OR r.claim_transaction_id=pg_current_xact_id()
    OR pg_xact_status(r.claim_transaction_id) IS DISTINCT FROM 'committed' THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  SELECT * INTO prior FROM public.controlled_worker_reports WHERE run_id=r.id;
  IF prior.run_id IS NOT NULL THEN RETURN jsonb_build_object('origin','WORKER_REPORTED','run_id',prior.run_id,'code',prior.code); END IF;
  audit:=ap_execution.failure_audit('employee.worker_diagnostic',r.id,'WORKER_REPORTED',NULL,jsonb_build_object('code',p_code,'authoritative',false));
  INSERT INTO public.controlled_worker_reports VALUES(r.id,s.organization_id,s.id,'WORKER_REPORTED',p_code,clock_timestamp(),pg_current_xact_id(),audit);
  RETURN jsonb_build_object('origin','WORKER_REPORTED','run_id',r.id,'code',p_code);
END $$;

CREATE FUNCTION ap_execution.dispose_controlled_failure(p_job uuid,p_run uuid DEFAULT NULL) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; r public.background_job_runs;
  o public.controlled_failure_observations; d public.controlled_failure_dispositions; target jsonb;
  stamp timestamptz; retry_time timestamptz; decision text; projection text; reason text; audit uuid; projection_audit uuid; action uuid;
BEGIN
  s:=ap_execution.identity();
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job FOR UPDATE;
  SELECT * INTO r FROM public.background_job_runs WHERE job_id=j.id
    AND ((p_run IS NOT NULL AND id=p_run) OR (p_run IS NULL AND attempt_number=j.attempt_count)) FOR UPDATE;
  SELECT * INTO o FROM public.controlled_failure_observations WHERE run_id=r.id;
  IF j.id IS NULL OR r.id IS NULL OR o.run_id IS NULL OR o.job_id IS DISTINCT FROM j.id OR o.attempt_number IS DISTINCT FROM r.attempt_number
    OR (NOT (o.origin='RECOVERY_OBSERVED' AND o.observation_transaction_id=pg_current_xact_id())
      AND (o.observation_transaction_id=pg_current_xact_id() OR pg_xact_status(o.observation_transaction_id) IS DISTINCT FROM 'committed'))
    OR o.claim_service_identity_id IS DISTINCT FROM r.claim_service_identity_id OR o.claim_transaction_id IS DISTINCT FROM r.claim_transaction_id
    OR EXISTS(SELECT 1 FROM public.controlled_step_executions WHERE run_id=r.id) THEN RAISE EXCEPTION 'CONTROLLED_FAILURE_AUTHORITY'; END IF;
  SELECT * INTO d FROM public.controlled_failure_dispositions WHERE run_id=o.run_id;
  IF d.run_id IS NOT NULL THEN
    IF d.organization_id IS DISTINCT FROM o.organization_id OR d.policy_version IS DISTINCT FROM 1
      OR d.decision IS NULL OR d.decision NOT IN ('RETRY','DEAD_LETTER') OR d.projection_status IS NULL
      OR (d.decision='DEAD_LETTER' AND (j.status IS DISTINCT FROM 'DEAD_LETTER' OR d.projection_status NOT IN ('APPLIED','WITHHELD_INTEGRITY')))
      OR (d.decision='RETRY' AND (d.projection_status IS DISTINCT FROM 'NOT_APPLICABLE' OR d.retry_at IS NULL
        OR (j.attempt_count=r.attempt_number AND (j.status IS DISTINCT FROM 'RETRY' OR j.run_after IS DISTINCT FROM d.retry_at))))
      THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
    RETURN to_jsonb(d);
  END IF;
  IF j.status IS DISTINCT FROM 'FAILED_TECHNICAL' OR r.attempt_number IS DISTINCT FROM j.attempt_count OR r.finished_at IS NULL OR r.failure IS DISTINCT FROM j.last_failure
    OR r.outcome IS DISTINCT FROM (CASE o.origin WHEN 'DATABASE_OBSERVED' THEN 'FAILED_TECHNICAL' ELSE 'LEASE_EXPIRED' END)
    OR j.lease_owner IS NOT NULL OR j.lease_expires_at IS NOT NULL
    OR EXISTS(SELECT 1 FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL) THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  stamp:=clock_timestamp();
  decision:=CASE WHEN o.origin='DATABASE_OBSERVED' AND o.classification='PREPARATION_DEADLOCK' AND o.execution_stage='PREPARATION' AND j.attempt_count<3 THEN 'RETRY' ELSE 'DEAD_LETTER' END;
  reason:=CASE WHEN decision='RETRY' THEN 'PREPARATION_DEADLOCK' WHEN o.classification='PREPARATION_DEADLOCK' THEN 'RETRY_BUDGET_EXHAUSTED' WHEN o.origin='RECOVERY_OBSERVED' THEN 'LEASE_EXPIRED' ELSE 'TERMINAL_DATABASE_FAILURE' END;
  target:=ap_execution.failure_target(j.id);
  IF target IS NOT NULL AND (o.target_binding IS DISTINCT FROM 'VERIFIED' OR (target->>'action_id')::uuid IS DISTINCT FROM o.action_id
    OR (target->>'task_id')::uuid IS DISTINCT FROM o.task_id OR (target->>'plan_revision_id')::uuid IS DISTINCT FROM o.plan_revision_id
    OR (target->>'work_item_id')::uuid IS DISTINCT FROM o.work_item_id OR (target->>'invoice_id')::uuid IS DISTINCT FROM o.invoice_id
    OR (target->>'source_invoice_version_id')::uuid IS DISTINCT FROM o.source_invoice_version_id OR (target->>'expected_row_version')::bigint IS DISTINCT FROM o.expected_row_version) THEN target:=NULL; END IF;
  -- Never retry an incoherent target. There is no automatic repair contract.
  IF target IS NULL THEN decision:='DEAD_LETTER'; reason:=CASE WHEN o.origin='RECOVERY_OBSERVED' THEN 'LEASE_EXPIRED' ELSE 'TERMINAL_DATABASE_FAILURE' END; END IF;
  projection:='NOT_APPLICABLE';
  IF decision='RETRY' THEN retry_time:=stamp+make_interval(secs=>30*power(2,j.attempt_count-1)::integer);
  ELSE
    projection:=CASE WHEN target IS NULL THEN 'WITHHELD_INTEGRITY' ELSE 'APPLIED' END;
    IF target IS NOT NULL THEN
      action:=(target->>'action_id')::uuid;
      UPDATE public.employee_actions SET status='FAILED',error_message='CONTROLLED_TECHNICAL_FAILURE',completed_at=stamp,updated_at=stamp WHERE id=action;
      UPDATE public.ap_tasks SET status='FAILED',result_data=jsonb_build_object('technical_failure_run_id',r.id,'origin',o.origin),completed_at=stamp,updated_at=stamp WHERE id=(target->>'task_id')::uuid;
      UPDATE public.ap_work_items SET status='FAILED_TECHNICAL',updated_at=stamp WHERE id=(target->>'work_item_id')::uuid;
    END IF;
    projection_audit:=ap_execution.failure_audit(CASE WHEN target IS NULL THEN 'employee.technical_projection_withheld' ELSE 'employee.technical_projection' END,r.id,o.origin,target,jsonb_build_object('classification',o.classification,'projection_status',projection));
  END IF;
  UPDATE public.background_jobs SET status=decision,run_after=coalesce(retry_time,run_after),updated_at=stamp WHERE id=j.id;
  audit:=ap_execution.failure_audit(CASE decision WHEN 'RETRY' THEN 'employee.retry_scheduled' ELSE 'employee.dead_letter_disposition' END,r.id,o.origin,target,
    jsonb_build_object('decision',decision,'reason',reason,'retry_at',retry_time,'policy_version',1));
  INSERT INTO public.controlled_failure_dispositions VALUES(o.run_id,s.organization_id,s.id,pg_current_xact_id(),stamp,1,decision,retry_time,projection,reason,action,audit,projection_audit)
    RETURNING * INTO d;
  PERFORM ap_execution.identity();
  RETURN to_jsonb(d);
END $$;

CREATE FUNCTION ap_execution.reconcile_step(p_job uuid,p_run uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; r public.background_job_runs; e public.controlled_step_executions;
  o public.controlled_failure_observations; d public.controlled_failure_dispositions; a public.employee_actions;
  t public.ap_tasks; p public.work_plan_revisions; v public.invoice_versions; validation public.invoice_validations;
  expected jsonb; duplicate_outcome text;
BEGIN
  s:=ap_execution.identity();
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job FOR UPDATE;
  SELECT * INTO r FROM public.background_job_runs WHERE id=p_run AND job_id=j.id FOR UPDATE;
  IF j.id IS NULL OR r.id IS NULL OR r.claim_service_identity_id IS DISTINCT FROM s.id THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  SELECT * INTO e FROM public.controlled_step_executions WHERE run_id=r.id;
  SELECT * INTO o FROM public.controlled_failure_observations WHERE run_id=r.id;
  SELECT * INTO d FROM public.controlled_failure_dispositions WHERE run_id=r.id;
  IF e.run_id IS NOT NULL AND o.run_id IS NOT NULL THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
  IF e.run_id IS NOT NULL THEN
    SELECT * INTO a FROM public.employee_actions WHERE id=e.action_id;
    SELECT * INTO t FROM public.ap_tasks WHERE id=a.task_id;
    SELECT * INTO p FROM public.work_plan_revisions WHERE id=e.plan_revision_id;
    SELECT * INTO v FROM public.invoice_versions WHERE id=e.source_invoice_version_id;
    IF j.status IS DISTINCT FROM 'COMPLETED' OR r.outcome IS DISTINCT FROM 'COMPLETED' OR r.finished_at IS NULL OR r.failure IS NOT NULL
      OR a.id IS NULL OR t.id IS NULL OR p.id IS NULL OR v.id IS NULL
      OR a.background_job_id IS DISTINCT FROM j.id OR a.plan_revision_id IS DISTINCT FROM p.id OR t.plan_revision_id IS DISTINCT FROM p.id
      OR a.work_item_id IS DISTINCT FROM e.work_item_id OR t.work_item_id IS DISTINCT FROM e.work_item_id OR p.work_item_id IS DISTINCT FROM e.work_item_id
      OR p.invoice_id IS DISTINCT FROM e.invoice_id OR v.invoice_id IS DISTINCT FROM e.invoice_id OR p.source_invoice_version_id IS DISTINCT FROM v.id
      OR a.action_type IS DISTINCT FROM e.action_type OR a.action_version IS DISTINCT FROM e.action_version
      OR a.gate_decision IS DISTINCT FROM e.gate_decision OR a.gate_service_identity_id IS DISTINCT FROM e.service_identity_id
      OR r.claim_service_identity_id IS DISTINCT FROM e.service_identity_id OR r.claim_transaction_id IS NULL
      OR r.claim_transaction_id=e.execution_transaction_id OR r.attempt_number IS DISTINCT FROM j.attempt_count
      OR a.completed_at IS DISTINCT FROM e.completed_at OR a.gate_checked_at IS DISTINCT FROM e.gate_checked_at
      OR (SELECT count(*) FROM public.ap_tasks WHERE plan_revision_id=p.id)<>1
      OR (SELECT count(*) FROM public.employee_actions WHERE plan_revision_id=p.id)<>1
      OR (SELECT count(*) FROM public.employee_actions WHERE background_job_id=j.id)<>1
      THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
    IF e.gate_decision='ALLOWED' THEN
      IF a.status IS DISTINCT FROM 'COMPLETED' OR t.status IS DISTINCT FROM 'COMPLETED' OR a.output_data::jsonb IS DISTINCT FROM e.canonical_result
        OR e.business_outcome IS NULL OR e.canonical_result IS NULL THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
      IF e.action_type='CHECK_DUPLICATE' THEN
        IF e.business_outcome='DUPLICATE_CLEAR' THEN PERFORM ap_execution.proof_state(e.run_id);
        ELSIF e.business_outcome IN ('DUPLICATE_FOUND','MISSING_INVOICE_NUMBER') THEN
          duplicate_outcome:=CASE e.business_outcome WHEN 'DUPLICATE_FOUND' THEN 'failed' ELSE 'warning' END;
          expected:=jsonb_build_object('executed',true,'action_type','CHECK_DUPLICATE','invoice_id',e.invoice_id,'source_invoice_version_id',v.id,
            'invoice_number',v.invoice_number,'vendor_id',v.vendor_id,'outcome',duplicate_outcome,'duplicate_found',e.business_outcome='DUPLICATE_FOUND',
            'check',jsonb_build_object('code','duplicate_invoice','outcome',duplicate_outcome,'message',CASE e.business_outcome WHEN 'DUPLICATE_FOUND' THEN 'Another invoice exists with the same organization, vendor, and invoice number.' ELSE 'Duplicate check skipped because invoice number is missing.' END));
          IF e.canonical_result IS DISTINCT FROM expected OR e.validation_id IS NOT NULL
            OR ((v.invoice_number IS NULL OR ap_execution.strip(v.invoice_number)='') IS DISTINCT FROM (e.business_outcome='MISSING_INVOICE_NUMBER'))
            OR t.result_data::jsonb IS DISTINCT FROM jsonb_build_object('business_outcome',e.business_outcome,'output',expected)
            THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
        ELSE RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
      ELSIF e.action_type='VALIDATE_INVOICE' THEN
        SELECT * INTO validation FROM public.invoice_validations WHERE id=e.validation_id;
        IF validation.id IS NULL OR validation.invoice_id IS DISTINCT FROM e.invoice_id OR validation.source_invoice_version_id IS DISTINCT FROM v.id
          OR e.business_outcome NOT IN ('VALIDATION_PASSED','VALIDATION_FAILED') OR p.prerequisite_execution_run_id IS NULL
          OR jsonb_typeof(validation.passed_checks::jsonb) IS DISTINCT FROM 'array' OR jsonb_typeof(validation.failed_checks::jsonb) IS DISTINCT FROM 'array'
          OR jsonb_typeof(validation.warnings::jsonb) IS DISTINCT FROM 'array' THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
        expected:=jsonb_build_object('executed',true,'action_type','VALIDATE_INVOICE','invoice_id',e.invoice_id,'source_invoice_version_id',v.id,
          'invoice_number',v.invoice_number,'validation_id',validation.id,'is_valid',e.business_outcome='VALIDATION_PASSED',
          'passed_checks',validation.passed_checks,'failed_checks',validation.failed_checks,'warnings',validation.warnings);
        IF e.canonical_result IS DISTINCT FROM expected OR ((jsonb_array_length(validation.failed_checks::jsonb)=0) IS DISTINCT FROM (e.business_outcome='VALIDATION_PASSED'))
          OR t.result_data::jsonb IS DISTINCT FROM jsonb_build_object('business_outcome',CASE e.business_outcome WHEN 'VALIDATION_PASSED' THEN 'UNSUPPORTED_NEXT_STAGE' ELSE 'VALIDATION_FAILED' END,'output',expected)
          THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
      ELSE RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
      IF e.business_outcome IN ('DUPLICATE_FOUND','VALIDATION_FAILED') THEN
        IF NOT EXISTS(SELECT 1 FROM public.ap_exceptions ex WHERE ex.id=e.exception_id AND ex.invoice_id=e.invoice_id AND ex.work_item_id=e.work_item_id
          AND ex.exception_type=(CASE e.business_outcome WHEN 'DUPLICATE_FOUND' THEN 'DUPLICATE' ELSE 'SYSTEM' END) AND ex.detected_by='employee_action:'||e.action_type
          AND ex.evidence::jsonb=jsonb_build_object('work_item_id',e.work_item_id,'invoice_id',e.invoice_id,'action_id',e.action_id,'source_invoice_version_id',v.id,'validation_id',e.validation_id))
          THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
      ELSIF e.exception_id IS NOT NULL THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
    ELSIF e.gate_decision IN ('DENIED','STALE') THEN
      IF a.status IS DISTINCT FROM 'BLOCKED' OR t.status IS DISTINCT FROM (CASE e.gate_decision WHEN 'DENIED' THEN 'WAITING' ELSE 'CANCELLED' END)
        OR e.business_outcome IS NOT NULL OR e.canonical_result IS NOT NULL OR e.validation_id IS NOT NULL OR e.exception_id IS NOT NULL
        OR t.result_data::jsonb IS DISTINCT FROM jsonb_build_object('gate_decision',e.gate_decision,'gate_reason',e.gate_reason)
        THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
    ELSE RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
    RETURN jsonb_build_object('result_kind','HANDLED','job_id',j.id,'run_id',r.id,'gate_decision',e.gate_decision);
  END IF;
  IF o.run_id IS NOT NULL AND (o.job_id IS DISTINCT FROM j.id OR o.attempt_number IS DISTINCT FROM r.attempt_number
    OR o.claim_service_identity_id IS DISTINCT FROM r.claim_service_identity_id OR o.claim_transaction_id IS DISTINCT FROM r.claim_transaction_id
    OR r.outcome IS DISTINCT FROM (CASE o.origin WHEN 'DATABASE_OBSERVED' THEN 'FAILED_TECHNICAL' ELSE 'LEASE_EXPIRED' END)
    OR r.finished_at IS NULL) THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
  IF d.run_id IS NOT NULL AND o.run_id IS NULL THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
  IF d.run_id IS NOT NULL THEN
    IF d.policy_version IS DISTINCT FROM 1 OR d.decision IS NULL OR d.decision NOT IN ('RETRY','DEAD_LETTER')
      OR (d.decision='DEAD_LETTER' AND j.status IS DISTINCT FROM 'DEAD_LETTER')
      OR (d.decision='RETRY' AND j.attempt_count=r.attempt_number AND (j.status IS DISTINCT FROM 'RETRY' OR j.run_after IS DISTINCT FROM d.retry_at))
      THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
    RETURN to_jsonb(d)||jsonb_build_object('result_kind','DISPOSED');
  END IF;
  IF o.run_id IS NOT NULL THEN
    IF j.status IS DISTINCT FROM 'FAILED_TECHNICAL' OR r.finished_at IS NULL THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
    RETURN jsonb_build_object('result_kind','FAILURE_OBSERVED','organization_id',s.organization_id,'job_id',j.id,'run_id',r.id,
      'classification',o.classification,'origin',o.origin,'target_binding',o.target_binding);
  END IF;
  IF j.status='RUNNING' AND r.finished_at IS NULL THEN
    IF r.attempt_number IS DISTINCT FROM j.attempt_count OR r.lease_owner IS DISTINCT FROM j.lease_owner OR j.lease_expires_at IS NULL
      OR r.outcome IS NOT NULL OR r.failure IS NOT NULL OR r.claim_transaction_id IS NULL
      OR (SELECT count(*) FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL)<>1
      THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
    RETURN jsonb_build_object('result_kind',CASE WHEN j.lease_expires_at>clock_timestamp() THEN 'LIVE_CLAIM' ELSE 'EXPIRED_CLAIM' END,'job_id',j.id,'run_id',r.id);
  END IF;
  RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY';
END $$;
