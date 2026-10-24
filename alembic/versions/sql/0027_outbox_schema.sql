CREATE TABLE public.controlled_outbox (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL,
  event_kind varchar(60) NOT NULL,
  event_version integer NOT NULL,
  source_run_id uuid NOT NULL,
  job_id uuid NOT NULL,
  correlation_id uuid NOT NULL,
  causation_audit_event_id uuid NOT NULL REFERENCES public.audit_events(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL,
  status varchar(20) NOT NULL,
  next_attempt_at timestamptz NOT NULL,
  delivery_attempts integer NOT NULL,
  claim_service_identity_id uuid,
  claim_transaction_id xid8,
  lease_token uuid,
  lease_expires_at timestamptz,
  acknowledged_run_id uuid REFERENCES public.controlled_failure_dispositions(run_id) ON DELETE RESTRICT,
  acknowledged_at timestamptz,
  failure_code varchar(40),
  updated_at timestamptz NOT NULL,
  CONSTRAINT uq_controlled_outbox_source UNIQUE(source_run_id),
  FOREIGN KEY(source_run_id,organization_id) REFERENCES public.controlled_failure_observations(run_id,organization_id) ON DELETE RESTRICT,
  FOREIGN KEY(job_id,organization_id) REFERENCES public.background_jobs(id,organization_id) ON DELETE RESTRICT,
  FOREIGN KEY(claim_service_identity_id,organization_id) REFERENCES public.service_identities(id,organization_id) ON DELETE RESTRICT,
  CONSTRAINT ck_outbox_kind CHECK(event_kind='CONTROLLED_FAILURE_DISPOSITION_REQUIRED' AND event_version=1),
  CONSTRAINT ck_outbox_budget CHECK(delivery_attempts BETWEEN 0 AND 3),
  CONSTRAINT ck_outbox_failure CHECK(failure_code IS NULL OR failure_code IN ('DELIVERY_LEASE_EXPIRED','SOURCE_INTEGRITY')),
  CONSTRAINT ck_outbox_retry_state CHECK (((status='PENDING' AND ((delivery_attempts=0 AND failure_code IS NULL) OR (delivery_attempts IN (1,2) AND failure_code='DELIVERY_LEASE_EXPIRED')))
    OR (status='CLAIMED' AND ((delivery_attempts=1 AND failure_code IS NULL) OR (delivery_attempts IN (2,3) AND failure_code='DELIVERY_LEASE_EXPIRED')))
    OR status='DELIVERED' OR (status='QUARANTINED' AND (failure_code='SOURCE_INTEGRITY' OR (delivery_attempts=3 AND failure_code='DELIVERY_LEASE_EXPIRED')))) IS TRUE),
  CONSTRAINT ck_outbox_delivery CHECK (((status='PENDING' AND delivery_attempts<3 AND claim_service_identity_id IS NULL AND claim_transaction_id IS NULL AND lease_token IS NULL AND lease_expires_at IS NULL AND acknowledged_run_id IS NULL AND acknowledged_at IS NULL)
    OR (status='CLAIMED' AND delivery_attempts BETWEEN 1 AND 3 AND claim_service_identity_id IS NOT NULL AND claim_transaction_id IS NOT NULL AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL AND acknowledged_run_id IS NULL AND acknowledged_at IS NULL)
    OR (status='DELIVERED' AND delivery_attempts BETWEEN 1 AND 3 AND claim_service_identity_id IS NOT NULL AND claim_transaction_id IS NOT NULL AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL AND acknowledged_run_id=source_run_id AND acknowledged_run_id IS NOT NULL AND acknowledged_at IS NOT NULL AND failure_code IS NULL)
    OR (status='QUARANTINED' AND delivery_attempts BETWEEN 1 AND 3 AND claim_service_identity_id IS NULL AND claim_transaction_id IS NULL AND lease_token IS NULL AND lease_expires_at IS NULL AND acknowledged_run_id IS NULL AND acknowledged_at IS NULL AND failure_code IS NOT NULL)) IS TRUE)
);
CREATE INDEX ix_outbox_due ON public.controlled_outbox(organization_id,status,next_attempt_at,id);
CREATE INDEX ix_outbox_expired ON public.controlled_outbox(organization_id,lease_expires_at,id) WHERE status='CLAIMED';
