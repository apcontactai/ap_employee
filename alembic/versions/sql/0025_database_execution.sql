-- All application references are qualified. No caller SQL, output, actor,
-- function name, organization, or permission result is accepted as authority.
CREATE FUNCTION ap_execution.identity() RETURNS public.service_identities
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities;
BEGIN
  IF current_setting('transaction_isolation') <> 'read committed' THEN
    RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='CONTROLLED_ISOLATION';
  END IF;
  SELECT * INTO s FROM public.service_identities WHERE database_role_name=session_user;
  IF s.id IS NULL OR s.status<>'ACTIVE' OR s.purpose<>'AP_WORK_ITEM_STEP' THEN
    RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='CONTROLLED_IDENTITY';
  END IF;
  PERFORM set_config('app.current_organization_id',s.organization_id::text,true);
  RETURN s;
END $$;

CREATE FUNCTION ap_execution.execute_claimed_step(p_job uuid,p_run uuid,p_attempt integer,p_owner text,p_action uuid) RETURNS jsonb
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
BEGIN
  s:=ap_execution.identity();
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
END $$;

-- Python str.strip() whitespace, including Unicode separators and C0 28..31.
CREATE FUNCTION ap_execution.strip(p_value text) RETURNS text
LANGUAGE sql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
  SELECT btrim(p_value,chr(9)||chr(10)||chr(11)||chr(12)||chr(13)||chr(28)||chr(29)||chr(30)||chr(31)||chr(32)||chr(133)||chr(160)||chr(5760)||chr(8192)||chr(8193)||chr(8194)||chr(8195)||chr(8196)||chr(8197)||chr(8198)||chr(8199)||chr(8200)||chr(8201)||chr(8202)||chr(8232)||chr(8233)||chr(8239)||chr(8287)||chr(12288))
$$;

CREATE FUNCTION ap_execution.duplicate_result(p_invoice uuid,p_version uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE v public.invoice_versions; i public.invoices; outcome text; message text;
BEGIN
  SELECT * INTO i FROM public.invoices WHERE id=p_invoice;
  SELECT * INTO v FROM public.invoice_versions WHERE id=p_version AND invoice_id=i.id AND organization_id=i.organization_id;
  IF i.id IS NULL OR v.id IS NULL THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  IF v.invoice_number IS NULL OR ap_execution.strip(v.invoice_number)='' THEN
    outcome:='warning'; message:='Duplicate check skipped because invoice number is missing.';
  ELSIF EXISTS(SELECT 1 FROM public.invoices ii JOIN public.invoice_versions vv
      ON vv.id=ii.current_version_id AND vv.invoice_id=ii.id AND vv.organization_id=ii.organization_id
      WHERE ii.organization_id=i.organization_id AND ii.id<>i.id
        AND vv.vendor_id=v.vendor_id AND vv.invoice_number=v.invoice_number) THEN
    outcome:='failed'; message:='Another invoice exists with the same organization, vendor, and invoice number.';
  ELSE
    outcome:='passed'; message:='No duplicate invoice was found.';
  END IF;
  RETURN jsonb_build_object('executed',true,'action_type','CHECK_DUPLICATE','invoice_id',i.id,
    'source_invoice_version_id',v.id,'invoice_number',v.invoice_number,'vendor_id',v.vendor_id,
    'outcome',outcome,'duplicate_found',outcome='failed',
    'check',jsonb_build_object('code','duplicate_invoice','outcome',outcome,'message',message));
END $$;

CREATE FUNCTION ap_execution.validation_result(p_invoice uuid,p_version uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE v public.invoice_versions; i public.invoices; obs jsonb:='[]'; checks jsonb;
  field text; value numeric; outcome text; code text; message text; dup jsonb;
  passed jsonb; failed jsonb; warnings jsonb;
BEGIN
  SELECT * INTO i FROM public.invoices WHERE id=p_invoice;
  SELECT * INTO v FROM public.invoice_versions WHERE id=p_version AND invoice_id=i.id AND organization_id=i.organization_id;
  IF i.id IS NULL OR v.id IS NULL THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  IF EXISTS(SELECT 1 FROM public.vendors WHERE id=v.vendor_id AND organization_id=i.organization_id) THEN
    outcome:='passed'; message:='Vendor belongs to the invoice organization.';
  ELSE outcome:='failed'; message:='Vendor does not belong to the invoice organization.'; END IF;
  obs:=obs||jsonb_build_array(jsonb_build_object('code','vendor_organization','outcome',outcome,'message',message));
  IF v.invoice_number IS NOT NULL AND ap_execution.strip(v.invoice_number)<>'' THEN
    outcome:='passed'; message:='Invoice number is present.';
  ELSE outcome:='failed'; message:='Invoice number is required.'; END IF;
  obs:=obs||jsonb_build_array(jsonb_build_object('code','invoice_number_present','outcome',outcome,'message',message));
  IF v.invoice_date IS NOT NULL THEN outcome:='passed'; message:='Invoice date is present and valid.';
  ELSE outcome:='failed'; message:='Invoice date is required.'; END IF;
  obs:=obs||jsonb_build_array(jsonb_build_object('code','invoice_date_valid','outcome',outcome,'message',message));
  IF v.currency IS NOT NULL AND ap_execution.strip(v.currency)<>'' THEN
    obs:=obs||jsonb_build_array(jsonb_build_object('code','currency_present','outcome','passed','message','Currency is present.'));
    IF length(ap_execution.strip(v.currency))<>3 THEN
      obs:=obs||jsonb_build_array(jsonb_build_object('code','currency_format','outcome','warning','message','Currency is not a three-character code.'));
    END IF;
  ELSE obs:=obs||jsonb_build_array(jsonb_build_object('code','currency_present','outcome','failed','message','Currency is required.')); END IF;
  FOREACH field IN ARRAY ARRAY['total','subtotal','tax'] LOOP
    value:=CASE field WHEN 'total' THEN v.total WHEN 'subtotal' THEN v.subtotal ELSE v.tax END;
    -- Decimal('NaN') comparison raises in the V1 Python reference. It is a
    -- technical computation error, never a successful financial observation.
    IF value::text='NaN' THEN RAISE EXCEPTION 'CONTROLLED_COMPUTATION'; END IF;
    IF value IS NULL THEN
      code:=field||'_present'; outcome:=CASE WHEN field='total' THEN 'failed' ELSE 'warning' END;
      message:=initcap(field)||CASE WHEN field='total' THEN ' is required.' ELSE ' was not provided.' END;
    ELSE
      code:=field||'_non_negative'; outcome:=CASE WHEN value<0 THEN 'failed' ELSE 'passed' END;
      message:=initcap(field)||CASE WHEN value<0 THEN ' must be non-negative.' ELSE ' is non-negative.' END;
    END IF;
    obs:=obs||jsonb_build_array(jsonb_build_object('code',code,'outcome',outcome,'message',message));
  END LOOP;
  IF v.subtotal IS NULL OR v.tax IS NULL OR v.total IS NULL THEN
    outcome:='warning'; message:='Subtotal, tax, and total are required to compare amount components.';
  ELSIF v.subtotal+v.tax=v.total THEN outcome:='passed'; message:='Subtotal plus tax equals total.';
  ELSE outcome:='failed'; message:='Subtotal plus tax must equal total.'; END IF;
  obs:=obs||jsonb_build_array(jsonb_build_object('code','amount_components_match_total','outcome',outcome,'message',message));
  dup:=ap_execution.duplicate_result(i.id,v.id); obs:=obs||jsonb_build_array(dup->'check');
  SELECT coalesce(jsonb_agg(x ORDER BY n) FILTER(WHERE x->>'outcome'='passed'),'[]'),
    coalesce(jsonb_agg(x ORDER BY n) FILTER(WHERE x->>'outcome'='failed'),'[]'),
    coalesce(jsonb_agg(x ORDER BY n) FILTER(WHERE x->>'outcome'='warning'),'[]')
    INTO passed,failed,warnings FROM jsonb_array_elements(obs) WITH ORDINALITY a(x,n);
  RETURN jsonb_build_object('is_valid',jsonb_array_length(failed)=0,'passed_checks',passed,'failed_checks',failed,'warnings',warnings);
END $$;

-- Invoker triggers preserve the actual caller for provenance creation checks.
CREATE FUNCTION ap_execution.guard_claim() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
  IF TG_OP='UPDATE' AND (NEW.claim_service_identity_id,NEW.claim_transaction_id)
    IS DISTINCT FROM (OLD.claim_service_identity_id,OLD.claim_transaction_id) THEN
    RAISE EXCEPTION 'CONTROLLED_CLAIM_IMMUTABLE';
  END IF;
  IF TG_OP='INSERT' AND (NEW.claim_service_identity_id IS NOT NULL OR NEW.claim_transaction_id IS NOT NULL)
    AND current_user<>'ap_employee_execution_owner' THEN RAISE EXCEPTION 'CONTROLLED_CLAIM_AUTHORITY'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER job_run_claim_immutable BEFORE INSERT OR UPDATE ON public.background_job_runs
FOR EACH ROW EXECUTE FUNCTION ap_execution.guard_claim();

CREATE FUNCTION ap_execution.guard_history() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
  IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'CONTROLLED_HISTORY_IMMUTABLE'; END IF;
  IF current_user<>'ap_employee_execution_owner' THEN RAISE EXCEPTION 'CONTROLLED_HISTORY_AUTHORITY'; END IF;
  IF NOT EXISTS(SELECT 1 FROM public.employee_actions a
    JOIN public.ap_tasks t ON t.id=a.task_id AND t.organization_id=a.organization_id
    JOIN public.work_plan_revisions p ON p.id=a.plan_revision_id AND p.organization_id=a.organization_id
    JOIN public.background_jobs j ON j.id=a.background_job_id AND j.organization_id=a.organization_id
    JOIN public.background_job_runs r ON r.job_id=j.id AND r.organization_id=j.organization_id
    WHERE a.id=NEW.action_id AND a.organization_id=NEW.organization_id AND p.id=NEW.plan_revision_id
      AND a.work_item_id=NEW.work_item_id AND t.work_item_id=NEW.work_item_id AND p.work_item_id=NEW.work_item_id
      AND t.plan_revision_id=p.id AND t.employee_id=a.employee_id AND p.invoice_id=NEW.invoice_id
      AND p.source_invoice_version_id=NEW.source_invoice_version_id
      AND a.action_type=NEW.action_type AND a.action_version=NEW.action_version
      AND a.gate_decision=NEW.gate_decision AND a.gate_service_identity_id=NEW.service_identity_id
      AND r.id=NEW.run_id AND r.attempt_number=j.attempt_count AND r.lease_owner=j.lease_owner
      AND r.claim_service_identity_id=NEW.service_identity_id AND r.claim_transaction_id<>NEW.execution_transaction_id
      AND j.status='RUNNING' AND j.lease_expires_at>clock_timestamp() AND r.finished_at IS NULL
      AND r.outcome IS NULL AND r.failure IS NULL
      AND ((NEW.gate_decision='ALLOWED' AND a.status='COMPLETED' AND a.output_data::jsonb=NEW.canonical_result)
        OR (NEW.gate_decision<>'ALLOWED' AND a.status='BLOCKED')))
    THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  IF NEW.validation_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM public.invoice_validations v
    WHERE v.id=NEW.validation_id AND v.organization_id=NEW.organization_id AND v.invoice_id=NEW.invoice_id
      AND v.source_invoice_version_id=NEW.source_invoice_version_id) THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  IF NEW.exception_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM public.ap_exceptions e
    WHERE e.id=NEW.exception_id AND e.organization_id=NEW.organization_id AND e.work_item_id=NEW.work_item_id
      AND e.invoice_id=NEW.invoice_id AND e.evidence->>'action_id'=NEW.action_id::text)
    THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER execution_history_immutable BEFORE INSERT OR UPDATE OR DELETE ON public.controlled_step_executions
FOR EACH ROW EXECUTE FUNCTION ap_execution.guard_history();

CREATE FUNCTION ap_execution.guard_prerequisite() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
BEGIN
  IF NEW.intended_action_type='CHECK_DUPLICATE' AND NEW.prerequisite_execution_run_id IS NOT NULL THEN
    RAISE EXCEPTION 'CONTROLLED_PREREQUISITE'; END IF;
  IF NEW.intended_action_type='VALIDATE_INVOICE' AND NOT EXISTS(SELECT 1 FROM public.controlled_step_executions e
    WHERE e.run_id=NEW.prerequisite_execution_run_id AND e.organization_id=NEW.organization_id
      AND e.work_item_id=NEW.work_item_id AND e.invoice_id=NEW.invoice_id
      AND e.source_invoice_version_id=NEW.source_invoice_version_id
      AND e.action_type='CHECK_DUPLICATE' AND e.action_version=1 AND e.gate_decision='ALLOWED'
      AND e.business_outcome='DUPLICATE_CLEAR') THEN RAISE EXCEPTION 'CONTROLLED_PREREQUISITE'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER plan_trusted_prerequisite BEFORE INSERT ON public.work_plan_revisions
FOR EACH ROW EXECUTE FUNCTION ap_execution.guard_prerequisite();

CREATE FUNCTION ap_execution.claim_next_step(p_lease_seconds integer DEFAULT 330) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; rid uuid; started timestamptz; owner text;
BEGIN
  s:=ap_execution.identity();
  IF p_lease_seconds IS NULL OR p_lease_seconds<330 OR p_lease_seconds>3600 THEN RAISE EXCEPTION 'CONTROLLED_LEASE_DURATION'; END IF;
  SELECT * INTO j FROM public.background_jobs b WHERE b.organization_id=s.organization_id
    AND b.job_type='AP_WORK_ITEM_STEP' AND b.payload_version=1 AND b.max_attempts=3 AND b.timeout_seconds=300
    AND b.status IN ('PENDING','RETRY') AND b.run_after<=clock_timestamp() AND b.attempt_count<b.max_attempts
    ORDER BY b.run_after,b.id LIMIT 1 FOR UPDATE SKIP LOCKED;
  IF j.id IS NULL THEN RETURN NULL; END IF;
  IF jsonb_typeof(j.payload::jsonb)<>'object' OR j.payload::jsonb<>jsonb_build_object('work_item_id',j.payload->>'work_item_id')
    OR NOT EXISTS(SELECT 1 FROM public.ap_work_items w WHERE w.id::text=j.payload->>'work_item_id' AND w.organization_id=j.organization_id)
    OR EXISTS(SELECT 1 FROM public.background_job_runs r WHERE r.job_id=j.id AND r.finished_at IS NULL)
    THEN RAISE EXCEPTION 'CONTROLLED_INTEGRITY'; END IF;
  started:=clock_timestamp(); rid:=gen_random_uuid(); owner:=s.id::text||':'||rid::text;
  UPDATE public.background_jobs SET status='RUNNING',attempt_count=j.attempt_count+1,lease_owner=owner,
    lease_expires_at=started+make_interval(secs=>p_lease_seconds),updated_at=started WHERE id=j.id;
  INSERT INTO public.background_job_runs(id,organization_id,job_id,attempt_number,lease_owner,started_at,
    claim_service_identity_id,claim_transaction_id) VALUES(rid,s.organization_id,j.id,j.attempt_count+1,owner,started,s.id,pg_current_xact_id());
  RETURN jsonb_build_object('organization_id',s.organization_id,'job_id',j.id,'run_id',rid,
    'attempt_number',j.attempt_count+1,'lease_owner',owner,'lease_expires_at',started+make_interval(secs=>p_lease_seconds));
END $$;

-- Integrity is established BEFORE comparing any prerequisite with current input.
CREATE FUNCTION ap_execution.proof_state(p_run uuid) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE e public.controlled_step_executions; a public.employee_actions; t public.ap_tasks;
  p public.work_plan_revisions; j public.background_jobs; r public.background_job_runs;
  w public.ap_work_items; i public.invoices; v public.invoice_versions; expected jsonb;
BEGIN
  SELECT * INTO e FROM public.controlled_step_executions WHERE run_id=p_run;
  IF e.run_id IS NULL THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
  SELECT * INTO a FROM public.employee_actions WHERE id=e.action_id;
  SELECT * INTO t FROM public.ap_tasks WHERE id=a.task_id;
  SELECT * INTO p FROM public.work_plan_revisions WHERE id=e.plan_revision_id;
  SELECT * INTO r FROM public.background_job_runs WHERE id=e.run_id;
  SELECT * INTO j FROM public.background_jobs WHERE id=r.job_id;
  SELECT * INTO w FROM public.ap_work_items WHERE id=e.work_item_id;
  SELECT * INTO i FROM public.invoices WHERE id=e.invoice_id;
  SELECT * INTO v FROM public.invoice_versions WHERE id=e.source_invoice_version_id;
  expected:=jsonb_build_object('executed',true,'action_type','CHECK_DUPLICATE','invoice_id',e.invoice_id,
    'source_invoice_version_id',e.source_invoice_version_id,'invoice_number',v.invoice_number,'vendor_id',v.vendor_id,
    'outcome','passed','duplicate_found',false,'check',jsonb_build_object('code','duplicate_invoice','outcome','passed','message','No duplicate invoice was found.'));
  IF a.id IS NULL OR t.id IS NULL OR p.id IS NULL OR j.id IS NULL OR r.id IS NULL OR w.id IS NULL OR i.id IS NULL OR v.id IS NULL
    OR e.gate_decision IS DISTINCT FROM 'ALLOWED' OR e.action_type IS DISTINCT FROM 'CHECK_DUPLICATE' OR e.action_version IS DISTINCT FROM 1
    OR e.business_outcome IS DISTINCT FROM 'DUPLICATE_CLEAR' OR e.canonical_result IS DISTINCT FROM expected
    OR e.validation_id IS NOT NULL OR e.exception_id IS NOT NULL OR e.gate_version IS DISTINCT FROM 1 OR e.handler_version IS DISTINCT FROM 1
    OR e.gate_reason IS DISTINCT FROM 'CONTROLLED_EXECUTION_AUTHORIZED'
    OR v.invoice_number IS NULL OR ap_execution.strip(v.invoice_number)=''
    OR e.execution_transaction_id=r.claim_transaction_id OR r.claim_transaction_id IS NULL
    OR r.claim_service_identity_id IS DISTINCT FROM e.service_identity_id
    OR a.gate_service_identity_id IS DISTINCT FROM e.service_identity_id OR a.gate_decision IS DISTINCT FROM 'ALLOWED'
    OR a.gate_checked_at IS DISTINCT FROM e.gate_checked_at
    OR a.completed_at IS DISTINCT FROM e.completed_at OR a.started_at IS DISTINCT FROM e.gate_checked_at
    OR t.started_at IS DISTINCT FROM e.gate_checked_at OR t.completed_at IS DISTINCT FROM e.completed_at
    OR r.finished_at<e.completed_at
    OR a.output_data::jsonb IS DISTINCT FROM e.canonical_result
    OR t.result_data::jsonb IS DISTINCT FROM jsonb_build_object('business_outcome','DUPLICATE_CLEAR','output',e.canonical_result)
    OR a.status IS DISTINCT FROM 'COMPLETED' OR t.status IS DISTINCT FROM 'COMPLETED' OR j.status IS DISTINCT FROM 'COMPLETED' OR r.outcome IS DISTINCT FROM 'COMPLETED'
    OR r.finished_at IS NULL OR r.failure IS NOT NULL OR j.lease_owner IS NOT NULL OR j.lease_expires_at IS NOT NULL
    OR r.attempt_number IS DISTINCT FROM j.attempt_count OR a.background_job_id IS DISTINCT FROM j.id
    OR r.lease_owner IS DISTINCT FROM e.service_identity_id::text||':'||r.id::text
    OR a.plan_revision_id IS DISTINCT FROM p.id OR t.plan_revision_id IS DISTINCT FROM p.id OR a.work_item_id IS DISTINCT FROM w.id OR t.work_item_id IS DISTINCT FROM w.id
    OR p.work_item_id IS DISTINCT FROM w.id OR w.invoice_id IS DISTINCT FROM i.id OR p.invoice_id IS DISTINCT FROM i.id OR v.invoice_id IS DISTINCT FROM i.id
    OR p.source_invoice_version_id IS DISTINCT FROM v.id OR a.employee_id IS DISTINCT FROM w.employee_id OR t.employee_id IS DISTINCT FROM w.employee_id
    OR p.intended_action_type IS DISTINCT FROM 'CHECK_DUPLICATE' OR p.intended_action_version IS DISTINCT FROM 1 OR t.task_type IS DISTINCT FROM 'DUPLICATE_CHECK'
    OR p.planner_key IS DISTINCT FROM 'DETERMINISTIC_AP_STEP' OR p.planner_version IS DISTINCT FROM 1 OR p.prerequisite_execution_run_id IS NOT NULL
    OR a.action_type IS DISTINCT FROM 'CHECK_DUPLICATE' OR a.action_version IS DISTINCT FROM 1 OR j.correlation_id IS DISTINCT FROM p.correlation_id
    OR a.plan_revision_id IS DISTINCT FROM p.id OR a.task_id IS DISTINCT FROM t.id
    OR NOT EXISTS(SELECT 1 FROM public.employee_capability_assignments ca WHERE ca.id=a.capability_assignment_id
      AND ca.employee_id=w.employee_id AND ca.organization_id=e.organization_id AND ca.decision='ASSIGNED'
      AND ca.profile_key='AP_DETERMINISTIC_CHECKS' AND ca.profile_version=1)
    OR j.idempotency_key IS DISTINCT FROM 'employee-step:'||p.id::text
    OR j.job_type IS DISTINCT FROM 'AP_WORK_ITEM_STEP' OR j.payload_version IS DISTINCT FROM 1 OR j.max_attempts IS DISTINCT FROM 3 OR j.timeout_seconds IS DISTINCT FROM 300
    OR j.payload::jsonb IS DISTINCT FROM jsonb_build_object('work_item_id',w.id::text)
    OR a.input_data::jsonb IS DISTINCT FROM jsonb_build_object('work_item_id',w.id,'invoice_id',i.id,'source_invoice_version_id',v.id,'expected_row_version',e.expected_row_version)
    OR t.input_data::jsonb IS DISTINCT FROM a.input_data::jsonb
    OR (SELECT count(*) FROM public.ap_tasks WHERE plan_revision_id=p.id) IS DISTINCT FROM 1
    OR (SELECT count(*) FROM public.employee_actions WHERE plan_revision_id=p.id) IS DISTINCT FROM 1
    OR (SELECT count(*) FROM public.employee_actions WHERE background_job_id=j.id) IS DISTINCT FROM 1
    OR EXISTS(SELECT 1 FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL)
    THEN RAISE EXCEPTION 'CONTROLLED_PROOF_INTEGRITY'; END IF;
  IF i.current_version_id IS DISTINCT FROM v.id OR i.row_version IS DISTINCT FROM e.expected_row_version
    OR ap_execution.duplicate_result(i.id,v.id)->>'outcome' IS DISTINCT FROM 'passed' THEN RETURN 'OBSOLETE'; END IF;
  RETURN 'CURRENT';
END $$;

-- Existing generic technical job services retain only these bounded operations.
-- Controlled Chunk 2 does not call them or project retry/dead-letter business state.
CREATE FUNCTION ap_execution.fail_claimed_step(p_job uuid,p_run uuid,p_attempt integer,p_owner text,p_code text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; r public.background_job_runs; now timestamptz; failure_payload jsonb;
BEGIN
  s:=ap_execution.identity();
  IF p_job IS NULL OR p_run IS NULL OR p_attempt IS NULL OR p_owner IS NULL
    OR p_code IS NULL OR p_code NOT IN ('EXECUTION_ERROR','TIMEOUT','TRANSIENT_PRE_EXECUTION_FAILURE') THEN RAISE EXCEPTION 'CONTROLLED_ASSERTION'; END IF;
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=s.organization_id FOR UPDATE;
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

CREATE FUNCTION ap_execution.dispose_failed_step(p_job uuid) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; r public.background_job_runs; result text; now timestamptz;
BEGIN
  s:=ap_execution.identity();
  IF p_job IS NULL THEN RAISE EXCEPTION 'CONTROLLED_ASSERTION'; END IF;
  SELECT * INTO j FROM public.background_jobs WHERE id=p_job AND organization_id=s.organization_id FOR UPDATE;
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

CREATE FUNCTION ap_execution.recover_expired_step() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,ap_execution,pg_temp AS $$
DECLARE s public.service_identities; j public.background_jobs; r public.background_job_runs; now timestamptz; failure_payload jsonb;
BEGIN
  s:=ap_execution.identity();
  SELECT * INTO j FROM public.background_jobs WHERE organization_id=s.organization_id AND status='RUNNING'
    AND lease_expires_at<=clock_timestamp() ORDER BY lease_expires_at,id LIMIT 1 FOR UPDATE SKIP LOCKED;
  IF j.id IS NULL THEN RETURN NULL; END IF;
  SELECT * INTO r FROM public.background_job_runs WHERE job_id=j.id AND attempt_number=j.attempt_count AND organization_id=s.organization_id FOR UPDATE;
  IF r.id IS NULL OR r.finished_at IS NOT NULL OR r.outcome IS NOT NULL OR r.failure IS NOT NULL
    OR r.lease_owner IS DISTINCT FROM j.lease_owner OR r.claim_transaction_id IS NULL
    OR r.claim_service_identity_id IS NULL OR j.job_type<>'AP_WORK_ITEM_STEP' OR j.payload_version<>1
    OR j.max_attempts<>3 OR j.timeout_seconds<>300
    OR (SELECT count(*) FROM public.background_job_runs WHERE job_id=j.id AND finished_at IS NULL)<>1 THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  now:=clock_timestamp(); failure_payload:='{"kind":"TECHNICAL","code":"TIMEOUT"}';
  IF j.lease_expires_at>now THEN RETURN NULL; END IF;
  UPDATE public.background_job_runs SET finished_at=now,outcome='LEASE_EXPIRED',failure=failure_payload WHERE id=r.id;
  IF NOT FOUND THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  UPDATE public.background_jobs SET status='DEAD_LETTER',last_failure=failure_payload,lease_owner=NULL,lease_expires_at=NULL,updated_at=now WHERE id=j.id;
  IF NOT FOUND THEN RAISE EXCEPTION 'CONTROLLED_FENCE'; END IF;
  PERFORM ap_execution.identity();
  RETURN jsonb_build_object('organization_id',s.organization_id,'job_id',j.id,'run_id',r.id,'attempt_number',j.attempt_count,'status','DEAD_LETTER');
END $$;
