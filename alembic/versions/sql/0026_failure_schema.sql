
CREATE TABLE public.controlled_failure_observations (
	run_id UUID NOT NULL,
	organization_id UUID NOT NULL,
	job_id UUID NOT NULL,
	attempt_number INTEGER NOT NULL,
	claim_service_identity_id UUID,
	observer_service_identity_id UUID NOT NULL,
	claim_transaction_id xid8,
	observation_transaction_id xid8 NOT NULL,
	observed_at TIMESTAMP WITH TIME ZONE NOT NULL,
	lease_expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	lease_owner VARCHAR(128) NOT NULL,
	origin VARCHAR(30) NOT NULL,
	execution_stage VARCHAR(30) NOT NULL,
	classification VARCHAR(50) NOT NULL,
	classification_version INTEGER NOT NULL,
	executor_entry VARCHAR(10) NOT NULL,
	target_binding VARCHAR(30) NOT NULL,
	action_id UUID,
	task_id UUID,
	plan_revision_id UUID,
	work_item_id UUID,
	invoice_id UUID,
	source_invoice_version_id UUID,
	expected_row_version BIGINT,
	audit_event_id UUID NOT NULL,
	PRIMARY KEY (run_id),
	CONSTRAINT uq_failure_observation_run_org UNIQUE (run_id, organization_id),
	FOREIGN KEY(run_id, organization_id) REFERENCES background_job_runs (id, organization_id) ON DELETE RESTRICT,
	FOREIGN KEY(job_id, organization_id) REFERENCES background_jobs (id, organization_id) ON DELETE RESTRICT,
	FOREIGN KEY(observer_service_identity_id, organization_id) REFERENCES service_identities (id, organization_id) ON DELETE RESTRICT,
	FOREIGN KEY(claim_service_identity_id, organization_id) REFERENCES service_identities (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT fk_failure_observation_action FOREIGN KEY(action_id, organization_id) REFERENCES employee_actions (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT fk_failure_observation_task FOREIGN KEY(task_id, organization_id) REFERENCES ap_tasks (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT fk_failure_observation_plan FOREIGN KEY(plan_revision_id, organization_id, work_item_id) REFERENCES work_plan_revisions (id, organization_id, work_item_id) ON DELETE RESTRICT,
	CONSTRAINT fk_failure_observation_work FOREIGN KEY(work_item_id, organization_id, invoice_id) REFERENCES ap_work_items (id, organization_id, invoice_id) ON DELETE RESTRICT,
	CONSTRAINT fk_failure_observation_version FOREIGN KEY(source_invoice_version_id, invoice_id, organization_id) REFERENCES invoice_versions (id, invoice_id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT ck_failure_observation_version CHECK (attempt_number BETWEEN 1 AND 3 AND classification_version=1),
	CONSTRAINT ck_failure_claim_pair CHECK ((claim_service_identity_id IS NULL)=(claim_transaction_id IS NULL)),
	CONSTRAINT ck_failure_observation_origin CHECK (((origin='DATABASE_OBSERVED' AND executor_entry='KNOWN' AND execution_stage IN ('PREPARATION','EXECUTION') AND classification IN ('PREPARATION_DEADLOCK','EXECUTION_DEADLOCK','INTEGRITY','COMPUTATION','DATA_EXCEPTION','CONSTRAINT_VIOLATION') AND claim_service_identity_id=observer_service_identity_id AND claim_transaction_id IS NOT NULL AND claim_transaction_id<>observation_transaction_id) OR (origin='RECOVERY_OBSERVED' AND executor_entry='UNKNOWN' AND execution_stage='RECOVERY' AND classification='LEASE_EXPIRED')) IS TRUE),
	CONSTRAINT ck_failure_retry_stage CHECK (classification<>'PREPARATION_DEADLOCK' OR execution_stage='PREPARATION'),
	CONSTRAINT ck_failure_target_binding CHECK (((target_binding='VERIFIED' AND action_id IS NOT NULL AND task_id IS NOT NULL AND plan_revision_id IS NOT NULL AND work_item_id IS NOT NULL AND invoice_id IS NOT NULL AND source_invoice_version_id IS NOT NULL AND expected_row_version>=1) OR (target_binding='WITHHELD_INTEGRITY' AND action_id IS NULL AND task_id IS NULL AND plan_revision_id IS NULL AND work_item_id IS NULL AND invoice_id IS NULL AND source_invoice_version_id IS NULL AND expected_row_version IS NULL)) IS TRUE),
	FOREIGN KEY(audit_event_id) REFERENCES audit_events (id) ON DELETE RESTRICT
)

;

CREATE TABLE public.controlled_failure_dispositions (
	run_id UUID NOT NULL,
	organization_id UUID NOT NULL,
	service_identity_id UUID NOT NULL,
	transaction_id xid8 NOT NULL,
	decided_at TIMESTAMP WITH TIME ZONE NOT NULL,
	policy_version INTEGER NOT NULL,
	decision VARCHAR(20) NOT NULL,
	retry_at TIMESTAMP WITH TIME ZONE,
	projection_status VARCHAR(30) NOT NULL,
	reason VARCHAR(50) NOT NULL,
	projected_action_id UUID,
	audit_event_id UUID NOT NULL,
	projection_audit_event_id UUID,
	PRIMARY KEY (run_id),
	FOREIGN KEY(service_identity_id, organization_id) REFERENCES service_identities (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT fk_failure_disposition_observation FOREIGN KEY(run_id, organization_id) REFERENCES controlled_failure_observations (run_id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT fk_failure_disposition_action FOREIGN KEY(projected_action_id, organization_id) REFERENCES employee_actions (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT ck_failure_disposition_policy CHECK (policy_version=1 AND reason IN ('PREPARATION_DEADLOCK','RETRY_BUDGET_EXHAUSTED','TERMINAL_DATABASE_FAILURE','LEASE_EXPIRED')),
	CONSTRAINT ck_failure_disposition_result CHECK (((decision='RETRY' AND retry_at IS NOT NULL AND projection_status='NOT_APPLICABLE' AND projected_action_id IS NULL AND projection_audit_event_id IS NULL) OR (decision='DEAD_LETTER' AND retry_at IS NULL AND ((projection_status='APPLIED' AND projected_action_id IS NOT NULL AND projection_audit_event_id IS NOT NULL) OR (projection_status='WITHHELD_INTEGRITY' AND projected_action_id IS NULL AND projection_audit_event_id IS NOT NULL)))) IS TRUE),
	FOREIGN KEY(audit_event_id) REFERENCES audit_events (id) ON DELETE RESTRICT,
	FOREIGN KEY(projection_audit_event_id) REFERENCES audit_events (id) ON DELETE RESTRICT
)

;
CREATE UNIQUE INDEX uq_controlled_terminal_projection ON public.controlled_failure_dispositions (projected_action_id);

CREATE TABLE public.controlled_worker_reports (
	run_id UUID NOT NULL,
	organization_id UUID NOT NULL,
	service_identity_id UUID NOT NULL,
	origin VARCHAR(30) NOT NULL,
	code VARCHAR(50) NOT NULL,
	reported_at TIMESTAMP WITH TIME ZONE NOT NULL,
	transaction_id xid8 NOT NULL,
	audit_event_id UUID NOT NULL,
	PRIMARY KEY (run_id),
	FOREIGN KEY(run_id, organization_id) REFERENCES background_job_runs (id, organization_id) ON DELETE RESTRICT,
	FOREIGN KEY(service_identity_id, organization_id) REFERENCES service_identities (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT ck_worker_report_diagnostic CHECK (origin='WORKER_REPORTED' AND code IN ('EXECUTION_ERROR','TIMEOUT','TRANSIENT_PRE_EXECUTION_FAILURE','CONNECTION_UNCERTAIN')),
	FOREIGN KEY(audit_event_id) REFERENCES audit_events (id) ON DELETE RESTRICT
)

;
