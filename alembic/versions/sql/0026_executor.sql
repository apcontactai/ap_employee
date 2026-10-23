CREATE OR REPLACE FUNCTION ap_execution.execute_claimed_step(p_job uuid,p_run uuid,p_attempt integer,p_owner text,p_action uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; r public.background_job_runs;
  i public.invoices; w public.ap_work_items; emp public.employees; t public.ap_tasks;
  a public.employee_actions; p public.work_plan_revisions; v public.invoice_versions;
  cap public.employee_capability_assignments; auth public.audit_events; member public.organization_memberships;
  checked timestamptz; finished timestamptz; tx xid8; reference jsonb; expected_auth jsonb;
  decision text:='ALLOWED'; reason text:='CONTROLLED_EXECUTION_AUTHORIZED'; outcome text;
  output jsonb; validation uuid; exception uuid; observed jsonb; state text; task_state text;
  expected_row bigint; audit_meta jsonb; event record; ex_type text;
  failure_stage text:='PREPARATION'; failure_class text; failure_sqlstate text; failure_message text;
BEGIN
  s:=ap_execution.identity();
  IF current_setting('transaction_read_only')<>'off' THEN RAISE EXCEPTION 'CONTROLLED_READ_ONLY'; END IF;
  IF p_job IS NULL OR p_run IS NULL OR p_action IS NULL OR p_attempt IS NULL OR p_attempt<1
    OR p_owner IS NULL OR length(p_owner) NOT BETWEEN 1 AND 128 THEN RAISE EXCEPTION 'CONTROLLED_ASSERTION'; END IF;
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=s.organization_id FOR UPDATE;
  IF j.id IS NULL THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  SELECT * INTO r FROM public.background_job_runs WHERE id=p_run AND job_id=j.id AND organization_id=s.organization_id FOR UPDATE;
  tx:=pg_current_xact_id();
  IF r.id IS NULL OR j.status<>'RUNNING' OR j.attempt_count<>p_attempt OR r.attempt_number<>p_attempt
    OR j.lease_owner IS DISTINCT FROM p_owner OR r.lease_owner IS DISTINCT FROM p_owner
    OR j.lease_expires_at IS NULL OR j.lease_expires_at<=clock_timestamp()
    OR r.finished_at IS NOT NULL OR r.outcome IS NOT NULL OR r.failure IS NOT NULL
    OR r.claim_service_identity_id IS DISTINCT FROM s.id OR r.claim_transaction_id IS NULL
    OR r.claim_transaction_id=tx OR pg_xact_status(r.claim_transaction_id) IS DISTINCT FROM 'committed'
    OR (SELECT count(*) FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL)<>1
    THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  IF NOT EXISTS(SELECT 1 FROM public.employee_actions WHERE id=p_action AND background_job_id=j.id AND organization_id=s.organization_id) THEN RAISE EXCEPTION 'CONTROLLED_ASSERTION'; END IF;
  BEGIN
  IF EXISTS(SELECT 1 FROM public.controlled_failure_observations o
    LEFT JOIN public.controlled_failure_dispositions d ON o.run_id=d.run_id
    JOIN public.background_jobs prior ON prior.id=o.job_id
    WHERE (prior.status='DEAD_LETTER' OR d.decision='DEAD_LETTER' OR d.projection_status='WITHHELD_INTEGRITY') AND prior.organization_id=j.organization_id
      AND prior.payload->>'work_item_id'=j.payload->>'work_item_id')
    THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
  IF j.job_type<>'AP_WORK_ITEM_STEP' OR j.payload_version<>1 OR j.max_attempts<>3 OR j.timeout_seconds<>300
    OR jsonb_typeof(j.payload::jsonb)<>'object'
    OR j.payload::jsonb<>jsonb_build_object('work_item_id',j.payload->>'work_item_id')
    THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  SELECT ii.* INTO i FROM public.invoices ii JOIN public.ap_work_items ww
    ON ww.invoice_id=ii.id AND ww.organization_id=ii.organization_id
    WHERE ww.id::text=j.payload->>'work_item_id' AND ww.organization_id=s.organization_id FOR UPDATE OF ii;
  IF i.id IS NULL THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  SELECT * INTO w FROM public.ap_work_items WHERE id::text=j.payload->>'work_item_id' AND organization_id=s.organization_id FOR UPDATE;
  SELECT * INTO emp FROM public.employees WHERE id=w.employee_id AND organization_id=s.organization_id FOR UPDATE;
  IF (SELECT count(*) FROM public.employee_actions WHERE background_job_id=j.id)<>1 THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  SELECT tt.* INTO t FROM public.ap_tasks tt JOIN public.employee_actions aa ON aa.task_id=tt.id
    AND aa.organization_id=tt.organization_id WHERE aa.id=p_action AND aa.background_job_id=j.id FOR UPDATE OF tt;
  SELECT * INTO a FROM public.employee_actions WHERE id=p_action AND background_job_id=j.id AND organization_id=s.organization_id FOR UPDATE;
  SELECT * INTO p FROM public.work_plan_revisions WHERE id=a.plan_revision_id AND organization_id=s.organization_id;
  SELECT * INTO v FROM public.invoice_versions WHERE id=p.source_invoice_version_id AND invoice_id=i.id AND organization_id=s.organization_id;
  SELECT * INTO auth FROM public.audit_events WHERE id=p.authorization_audit_event_id AND organization_id=s.organization_id;
  SELECT id,organization_id,user_id,status INTO member.id,member.organization_id,member.user_id,member.status
    FROM public.organization_memberships WHERE id=p.initiating_membership_id AND organization_id=s.organization_id;
  IF w.id IS NULL OR emp.id IS NULL OR t.id IS NULL OR a.id IS NULL OR p.id IS NULL OR v.id IS NULL
    OR a.status<>'PENDING' OR t.status<>'PENDING' OR w.status NOT IN ('NEW','WORKING')
    OR a.gate_decision IS NOT NULL OR a.gate_checked_at IS NOT NULL OR a.gate_service_identity_id IS NOT NULL
    OR a.action_version IS DISTINCT FROM 1 OR a.action_type NOT IN ('CHECK_DUPLICATE','VALIDATE_INVOICE')
    OR p.intended_action_type<>a.action_type OR p.intended_action_version<>a.action_version
    OR p.planner_key<>'DETERMINISTIC_AP_STEP' OR p.planner_version<>1
    OR a.work_item_id<>w.id OR t.work_item_id<>w.id OR p.work_item_id<>w.id
    OR a.employee_id<>emp.id OR t.employee_id<>emp.id OR t.plan_revision_id<>p.id
    OR p.invoice_id<>i.id OR w.invoice_id<>i.id
    OR t.task_type<>(CASE a.action_type WHEN 'CHECK_DUPLICATE' THEN 'DUPLICATE_CHECK' ELSE 'INVOICE_VALIDATION' END)
    OR j.correlation_id<>p.correlation_id OR j.idempotency_key<>'employee-step:'||p.id::text
    OR (SELECT count(*) FROM public.ap_tasks WHERE plan_revision_id=p.id)<>1
    OR (SELECT count(*) FROM public.employee_actions WHERE plan_revision_id=p.id)<>1
    OR EXISTS(SELECT 1 FROM public.work_plan_revisions WHERE work_item_id=w.id AND revision_number>p.revision_number)
    OR EXISTS(SELECT 1 FROM public.controlled_step_executions WHERE run_id=r.id OR action_id=a.id)
    THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  IF auth.id IS NULL OR member.id IS NULL OR jsonb_typeof(auth.metadata::jsonb->'row_version') IS DISTINCT FROM 'number'
    OR (auth.metadata->>'row_version') !~ '^[1-9][0-9]*$' THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  expected_row:=(auth.metadata->>'row_version')::bigint;
  reference:=jsonb_build_object('work_item_id',w.id,'invoice_id',i.id,'source_invoice_version_id',v.id,'expected_row_version',expected_row);
  IF a.input_data::jsonb IS DISTINCT FROM reference OR t.input_data::jsonb IS DISTINCT FROM reference THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  expected_auth:=jsonb_build_object('actor_type','HUMAN','initiating_membership_id',member.id,
    'correlation_id',p.correlation_id,'invoice_id',i.id,'source_invoice_version_id',v.id,'row_version',expected_row,
    'legal_entity_id',auth.metadata::jsonb->'legal_entity_id',
    'authorization',jsonb_build_object('decision','ALLOWED','required_permissions',jsonb_build_array('invoice.process')));
  IF auth.actor_user_id IS DISTINCT FROM member.user_id OR auth.actor_service_identity_id IS NOT NULL
    OR auth.actor_employee_id IS NOT NULL OR auth.event_type<>'employee.step_authorized'
    OR auth.entity_type<>'ap_work_item' OR auth.entity_id<>w.id OR auth.metadata::jsonb IS DISTINCT FROM expected_auth
    THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  -- Validate a referenced proof even if the current input has changed. Corruption
  -- must never be hidden by an earlier handled authority/staleness decision.
  IF a.action_type='VALIDATE_INVOICE' THEN
    IF p.prerequisite_execution_run_id IS NULL THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
    state:=ap_execution.proof_state(p.prerequisite_execution_run_id);
    IF NOT EXISTS(SELECT 1 FROM public.controlled_step_executions e WHERE e.run_id=p.prerequisite_execution_run_id
      AND e.organization_id=s.organization_id AND e.work_item_id=w.id AND e.invoice_id=i.id
      AND e.source_invoice_version_id=v.id) THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
  ELSIF p.prerequisite_execution_run_id IS NOT NULL THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  SELECT * INTO cap FROM public.employee_capability_assignments WHERE employee_id=emp.id
    AND organization_id=s.organization_id ORDER BY revision_number DESC LIMIT 1;
  IF NOT EXISTS(SELECT 1 FROM public.employee_capability_assignments ca WHERE ca.id=a.capability_assignment_id
    AND ca.organization_id=s.organization_id AND ca.employee_id=emp.id
    AND ca.profile_key='AP_DETERMINISTIC_CHECKS' AND ca.profile_version=1 AND ca.decision='ASSIGNED')
    THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  IF emp.status<>'ACTIVE' OR emp.employee_type<>'ACCOUNTS_PAYABLE' THEN
    decision:='DENIED'; reason:='EMPLOYEE_INACTIVE';
  ELSIF cap.id IS DISTINCT FROM a.capability_assignment_id OR cap.decision<>'ASSIGNED' THEN
    decision:='DENIED'; reason:='CAPABILITY_NOT_CURRENT';
  ELSIF member.status<>'ACTIVE' THEN decision:='DENIED'; reason:='INITIATING_MEMBERSHIP_INACTIVE';
  ELSIF auth.metadata::jsonb->'legal_entity_id' IS DISTINCT FROM to_jsonb(i)->'legal_entity_id'
    OR (i.legal_entity_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM public.legal_entities le WHERE le.id=i.legal_entity_id AND le.organization_id=s.organization_id AND le.status='ACTIVE'))
    THEN decision:='DENIED'; reason:='LEGAL_ENTITY_INVALID';
  ELSIF i.current_version_id IS DISTINCT FROM v.id OR i.row_version<>expected_row THEN
    decision:='STALE'; reason:='INVOICE_INPUT_CHANGED';
  ELSIF state='OBSOLETE' THEN decision:='STALE'; reason:='DUPLICATE_PROOF_OBSOLETE';
  ELSIF EXISTS(SELECT 1 FROM public.ap_exceptions WHERE work_item_id=w.id AND organization_id=s.organization_id AND status NOT IN ('RESOLVED','DISMISSED'))
    THEN decision:='DENIED'; reason:='OPEN_BLOCKING_EXCEPTION';
  END IF;
  IF j.lease_expires_at<=clock_timestamp() THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  failure_stage:='EXECUTION'; -- no consequential write precedes this marker
  checked:=clock_timestamp();
  UPDATE public.employee_actions SET gate_decision=decision,gate_checked_at=checked,gate_service_identity_id=s.id,
    policy_evaluation=jsonb_build_object('gate_version',1,'decision',decision,'reason',reason),
    permission_evaluation=jsonb_build_object('authorization_audit_event_id',auth.id,'initiating_membership_id',member.id),
    status=CASE WHEN decision='ALLOWED' THEN 'RUNNING' ELSE 'BLOCKED' END,
    started_at=CASE WHEN decision='ALLOWED' THEN checked ELSE NULL END,
    error_message=CASE WHEN decision='ALLOWED' THEN NULL ELSE reason END,updated_at=checked WHERE id=a.id;
  audit_meta:=jsonb_build_object('actor_type','AI_EMPLOYEE','gate_decision',decision,'gate_reason',reason,'gate_version',1,
    'job_id',j.id,'run_id',r.id,'plan_revision_id',p.id,'work_item_id',w.id,'action_type',a.action_type,'action_version',1);
  IF decision='ALLOWED' THEN
    UPDATE public.ap_work_items SET status='WORKING',started_at=coalesce(started_at,checked),assigned_at=coalesce(assigned_at,checked),updated_at=checked WHERE id=w.id;
    UPDATE public.ap_tasks SET status='WORKING',started_at=checked,updated_at=checked WHERE id=t.id;
    INSERT INTO public.audit_events(id,organization_id,actor_user_id,actor_service_identity_id,actor_employee_id,event_type,entity_type,entity_id,metadata)
      SELECT gen_random_uuid(),s.organization_id,NULL,s.id,emp.id,e.event,e.entity,e.id,audit_meta
      FROM (VALUES ('employee.action_started','employee_action',a.id),('employee.task_started','ap_task',t.id),('employee.work_item_started','ap_work_item',w.id)) e(event,entity,id);
    IF a.action_type='CHECK_DUPLICATE' THEN
      output:=ap_execution.duplicate_result(i.id,v.id);
      outcome:=CASE output->>'outcome' WHEN 'passed' THEN 'DUPLICATE_CLEAR' WHEN 'failed' THEN 'DUPLICATE_FOUND' ELSE 'MISSING_INVOICE_NUMBER' END;
      state:=CASE outcome WHEN 'DUPLICATE_CLEAR' THEN 'WORKING' ELSE 'WAITING_FOR_HUMAN' END;
    ELSE
      observed:=ap_execution.validation_result(i.id,v.id); validation:=gen_random_uuid();
      INSERT INTO public.invoice_validations(id,organization_id,invoice_id,source_invoice_version_id,passed_checks,failed_checks,warnings)
        VALUES(validation,s.organization_id,i.id,v.id,observed->'passed_checks',observed->'failed_checks',observed->'warnings');
      output:=observed||jsonb_build_object('executed',true,'action_type','VALIDATE_INVOICE','invoice_id',i.id,
        'source_invoice_version_id',v.id,'invoice_number',v.invoice_number,'validation_id',validation);
      outcome:=CASE WHEN (observed->>'is_valid')::boolean THEN 'VALIDATION_PASSED' ELSE 'VALIDATION_FAILED' END;
      state:=CASE outcome WHEN 'VALIDATION_PASSED' THEN 'BLOCKED' ELSE 'WAITING_FOR_HUMAN' END;
    END IF;
    finished:=clock_timestamp();
    UPDATE public.employee_actions SET status='COMPLETED',output_data=output,completed_at=finished,updated_at=finished WHERE id=a.id;
    IF outcome IN ('DUPLICATE_FOUND','VALIDATION_FAILED') THEN
      ex_type:=CASE outcome WHEN 'DUPLICATE_FOUND' THEN 'DUPLICATE' ELSE 'SYSTEM' END;
      SELECT id INTO exception FROM public.ap_exceptions e WHERE e.work_item_id=w.id AND e.invoice_id=i.id
        AND e.organization_id=s.organization_id AND e.status NOT IN ('RESOLVED','DISMISSED')
        AND e.exception_type=ex_type AND e.detected_by='employee_action:'||a.action_type
        AND e.evidence->>'action_id'=a.id::text AND e.evidence->>'source_invoice_version_id'=v.id::text
        ORDER BY e.opened_at,e.id LIMIT 1;
      IF exception IS NULL THEN
        exception:=gen_random_uuid();
        INSERT INTO public.ap_exceptions(id,organization_id,work_item_id,invoice_id,exception_type,severity,status,description,detected_by,evidence)
          VALUES(exception,s.organization_id,w.id,i.id,ex_type,'HIGH','OPEN',
            CASE outcome WHEN 'DUPLICATE_FOUND' THEN 'A duplicate invoice requires human review.' ELSE 'Deterministic invoice validation requires human review.' END,
            'employee_action:'||a.action_type,jsonb_build_object('work_item_id',w.id,'invoice_id',i.id,'action_id',a.id,'source_invoice_version_id',v.id,'validation_id',validation));
        INSERT INTO public.audit_events(id,organization_id,actor_user_id,actor_service_identity_id,actor_employee_id,event_type,entity_type,entity_id,metadata)
          VALUES(gen_random_uuid(),s.organization_id,NULL,s.id,emp.id,'employee.exception_created','ap_exception',exception,audit_meta||jsonb_build_object('business_outcome',outcome));
      END IF;
    END IF;
    UPDATE public.ap_tasks SET status='COMPLETED',completed_at=finished,updated_at=finished,
      result_data=jsonb_build_object('business_outcome',CASE outcome WHEN 'VALIDATION_PASSED' THEN 'UNSUPPORTED_NEXT_STAGE' ELSE outcome END,'output',output) WHERE id=t.id;
    UPDATE public.ap_work_items SET status=state,updated_at=finished WHERE id=w.id;
    audit_meta:=audit_meta||jsonb_build_object('business_outcome',outcome,'work_item_status',state,'exception_id',exception,'output',output);
    INSERT INTO public.audit_events(id,organization_id,actor_user_id,actor_service_identity_id,actor_employee_id,event_type,entity_type,entity_id,metadata)
      SELECT gen_random_uuid(),s.organization_id,NULL,s.id,emp.id,e.event,e.entity,e.id,audit_meta
      FROM (VALUES ('employee.action_completed','employee_action',a.id),('employee.task_completed','ap_task',t.id)) e(event,entity,id);
  ELSE
    state:='BLOCKED'; task_state:=CASE decision WHEN 'STALE' THEN 'CANCELLED' ELSE 'WAITING' END;
    finished:=clock_timestamp();
    UPDATE public.ap_tasks SET status=task_state,result_data=jsonb_build_object('gate_decision',decision,'gate_reason',reason),updated_at=finished WHERE id=t.id;
    UPDATE public.ap_work_items SET status=state,updated_at=finished WHERE id=w.id;
    UPDATE public.employee_actions SET completed_at=finished,updated_at=finished WHERE id=a.id;
    INSERT INTO public.audit_events(id,organization_id,actor_user_id,actor_service_identity_id,actor_employee_id,event_type,entity_type,entity_id,metadata)
      VALUES(gen_random_uuid(),s.organization_id,NULL,s.id,emp.id,'employee.action_blocked','employee_action',a.id,audit_meta||jsonb_build_object('work_item_status',state,'task_status',task_state));
  END IF;
  INSERT INTO public.controlled_step_executions(run_id,organization_id,action_id,plan_revision_id,work_item_id,invoice_id,
    source_invoice_version_id,service_identity_id,expected_row_version,execution_transaction_id,gate_decision,gate_reason,
    gate_version,gate_checked_at,action_type,action_version,handler_version,business_outcome,canonical_result,validation_id,exception_id,completed_at)
    VALUES(r.id,s.organization_id,a.id,p.id,w.id,i.id,v.id,s.id,expected_row,tx,decision,reason,1,checked,a.action_type,1,1,outcome,output,validation,exception,finished);
  -- Fresh PostgreSQL clock, after every business/evidence/audit flush.
  finished:=clock_timestamp();
  IF j.lease_expires_at<=finished OR NOT EXISTS(SELECT 1 FROM public.background_jobs b JOIN public.background_job_runs rr
      ON rr.job_id=b.id WHERE b.id=j.id AND b.status='RUNNING' AND b.attempt_count=p_attempt AND b.lease_owner=p_owner
      AND rr.id=r.id AND rr.finished_at IS NULL AND rr.outcome IS NULL AND rr.failure IS NULL
      AND rr.claim_service_identity_id=s.id) THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  UPDATE public.background_job_runs SET finished_at=finished,outcome='COMPLETED',failure=NULL WHERE id=r.id;
  IF NOT FOUND THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  UPDATE public.background_jobs SET status='COMPLETED',lease_owner=NULL,lease_expires_at=NULL,updated_at=finished WHERE id=j.id;
  IF NOT FOUND THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  PERFORM ap_execution.identity();
  IF j.lease_expires_at<=clock_timestamp() THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  RETURN jsonb_build_object('plan_id',p.id,'task_id',t.id,'action_id',a.id,'job_id',j.id,'run_id',r.id,
    'gate_decision',decision,'work_item_status',state,'exception_id',exception,'business_outcome',outcome);
  EXCEPTION WHEN deadlock_detected OR data_exception OR integrity_constraint_violation OR raise_exception THEN
    GET STACKED DIAGNOSTICS failure_sqlstate=RETURNED_SQLSTATE,failure_message=MESSAGE_TEXT;
    IF failure_sqlstate='40P01' THEN
      failure_class:=CASE failure_stage WHEN 'PREPARATION' THEN 'PREPARATION_DEADLOCK' ELSE 'EXECUTION_DEADLOCK' END;
    ELSIF left(failure_sqlstate,2)='22' THEN failure_class:='DATA_EXCEPTION';
    ELSIF left(failure_sqlstate,2)='23' THEN failure_class:='CONSTRAINT_VIOLATION';
    ELSIF failure_message IN ('CONTROLLED_INTEGRITY','CONTROLLED_PROOF_INTEGRITY','CONTROLLED_PREREQUISITE') THEN failure_class:='INTEGRITY';
    ELSIF failure_message='CONTROLLED_COMPUTATION' THEN failure_class:='COMPUTATION';
    ELSE RAISE; -- fence, cancellation, timeout and arbitrary raised text are not witnesses
    END IF;
  END;
  -- The protected inner block has rolled back. Outer Job/Run locks survive.
  -- Observe only after freshly fencing and independently reloading the target.
  RETURN ap_execution.observe_failure(j.id,r.id,'DATABASE_OBSERVED',failure_stage,failure_class);
END $$;
