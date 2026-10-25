-- Frozen 0028 DDL. New receipts only; no legacy backfill.

CREATE TABLE public.intake_submissions (
	id UUID NOT NULL,
	organization_id UUID NOT NULL,
	user_id UUID NOT NULL,
	channel VARCHAR(16) NOT NULL,
	origin VARCHAR(16) NOT NULL,
	idempotency_key VARCHAR(128) NOT NULL,
	request_sha256 VARCHAR(64) NOT NULL,
	correlation_id UUID NOT NULL,
	attachment_count INTEGER NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_intake_submission_tenant UNIQUE (id, organization_id),
	CONSTRAINT uq_intake_transport UNIQUE (organization_id, user_id, channel, idempotency_key),
	CONSTRAINT ck_intake_origin CHECK (channel IN ('WEB','API') AND origin='HUMAN'),
	CONSTRAINT ck_intake_request CHECK (length(trim(idempotency_key)) BETWEEN 1 AND 128 AND length(request_sha256)=64),
	CONSTRAINT ck_intake_count CHECK (attachment_count BETWEEN 1 AND 10),
	FOREIGN KEY(organization_id) REFERENCES public.organizations (id) ON DELETE RESTRICT,
	FOREIGN KEY(user_id) REFERENCES public.users (id) ON DELETE RESTRICT
)

;

CREATE TABLE public.intake_attachments (
	id UUID NOT NULL,
	organization_id UUID NOT NULL,
	submission_id UUID NOT NULL,
	ordinal INTEGER NOT NULL,
	filename VARCHAR(255) NOT NULL,
	claimed_content_type VARCHAR(100),
	detected_content_type VARCHAR(100) NOT NULL,
	content_sha256 VARCHAR(64) NOT NULL,
	size_bytes INTEGER NOT NULL,
	document_id UUID,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_intake_attachment_tenant UNIQUE (id, organization_id),
	CONSTRAINT uq_intake_attachment_order UNIQUE (submission_id, ordinal),
	FOREIGN KEY(submission_id, organization_id) REFERENCES public.intake_submissions (id, organization_id) ON DELETE RESTRICT,
	FOREIGN KEY(document_id, organization_id) REFERENCES public.documents (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT ck_intake_attachment_bounds CHECK (ordinal BETWEEN 1 AND 10 AND size_bytes BETWEEN 1 AND 20971520),
	CONSTRAINT ck_intake_attachment_identity CHECK (length(filename) BETWEEN 1 AND 255 AND length(content_sha256)=64),
	CONSTRAINT ck_intake_content_type CHECK (detected_content_type IN ('application/pdf','image/png','image/jpeg')),
	FOREIGN KEY(organization_id) REFERENCES public.organizations (id) ON DELETE RESTRICT
)

;

CREATE TABLE public.intake_stored_objects (
	id UUID NOT NULL,
	organization_id UUID NOT NULL,
	attachment_id UUID NOT NULL,
	state VARCHAR(16) NOT NULL,
	lease_token UUID,
	lease_expires_at TIMESTAMP WITH TIME ZONE,
	failure_code VARCHAR(32),
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	finished_at TIMESTAMP WITH TIME ZONE,
	cleanup_checked_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	FOREIGN KEY(attachment_id, organization_id) REFERENCES public.intake_attachments (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT ck_intake_object_state CHECK (state IN ('UPLOADING','REFERENCED','ORPHAN','CLEANED')),
	CONSTRAINT ck_intake_object_lease CHECK ((state='UPLOADING' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL AND finished_at IS NULL) OR (state<>'UPLOADING' AND lease_token IS NULL AND lease_expires_at IS NULL AND finished_at IS NOT NULL)),
	CONSTRAINT ck_intake_object_failure CHECK (failure_code IS NULL OR failure_code IN ('STORAGE_FAILED','FINALIZATION_FAILED','LEASE_EXPIRED','DUPLICATE_OBJECT','HISTORICAL_REVIEW','STORAGE_INTEGRITY','LATE_WRITE')),
	CONSTRAINT ck_intake_cleanup_observation CHECK (state<>'CLEANED' OR cleanup_checked_at IS NOT NULL),
	CONSTRAINT ck_intake_cleanup_not_active CHECK (state NOT IN ('UPLOADING','REFERENCED') OR cleanup_checked_at IS NULL),
	FOREIGN KEY(organization_id) REFERENCES public.organizations (id) ON DELETE RESTRICT
)

;
CREATE INDEX ix_intake_object_recovery ON public.intake_stored_objects (organization_id, state, lease_expires_at);
CREATE INDEX ix_intake_object_history ON public.intake_stored_objects (attachment_id, created_at, id);
CREATE INDEX ix_intake_cleanup_watch ON public.intake_stored_objects (attachment_id, COALESCE(cleanup_checked_at, created_at), id);
CREATE UNIQUE INDEX uq_intake_active_upload ON public.intake_stored_objects (attachment_id) WHERE state = 'UPLOADING';

CREATE TABLE public.document_content_identities (
	id UUID NOT NULL,
	organization_id UUID NOT NULL,
	content_sha256 VARCHAR(64) NOT NULL,
	size_bytes INTEGER NOT NULL,
	document_id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_document_exact_content UNIQUE (organization_id, content_sha256, size_bytes),
	CONSTRAINT uq_content_document UNIQUE (document_id, organization_id),
	FOREIGN KEY(document_id, organization_id) REFERENCES public.documents (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT ck_content_identity CHECK (size_bytes BETWEEN 1 AND 20971520 AND length(content_sha256)=64),
	FOREIGN KEY(organization_id) REFERENCES public.organizations (id) ON DELETE RESTRICT
)

;

ALTER TABLE public.intake_submissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.intake_submissions FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_intake_submissions ON public.intake_submissions TO ap_employee_migration, ap_employee_user
 USING (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid)
 WITH CHECK (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid);
REVOKE ALL ON public.intake_submissions FROM PUBLIC, ap_employee_worker, ap_employee_user;
GRANT SELECT, INSERT ON public.intake_submissions TO ap_employee_user;

ALTER TABLE public.intake_attachments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.intake_attachments FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_intake_attachments ON public.intake_attachments TO ap_employee_migration, ap_employee_user
 USING (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid)
 WITH CHECK (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid);
REVOKE ALL ON public.intake_attachments FROM PUBLIC, ap_employee_worker, ap_employee_user;
GRANT SELECT, INSERT ON public.intake_attachments TO ap_employee_user;

ALTER TABLE public.intake_stored_objects ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.intake_stored_objects FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_intake_stored_objects ON public.intake_stored_objects TO ap_employee_migration, ap_employee_user
 USING (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid)
 WITH CHECK (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid);
REVOKE ALL ON public.intake_stored_objects FROM PUBLIC, ap_employee_worker, ap_employee_user;
GRANT SELECT, INSERT ON public.intake_stored_objects TO ap_employee_user;

ALTER TABLE public.document_content_identities ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_content_identities FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_document_content_identities ON public.document_content_identities TO ap_employee_migration, ap_employee_user
 USING (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid)
 WITH CHECK (organization_id=NULLIF(current_setting('app.current_organization_id',true),'')::uuid);
REVOKE ALL ON public.document_content_identities FROM PUBLIC, ap_employee_worker, ap_employee_user;
GRANT SELECT, INSERT ON public.document_content_identities TO ap_employee_user;

GRANT UPDATE(document_id) ON public.intake_attachments TO ap_employee_user;
GRANT UPDATE(state,lease_token,lease_expires_at,failure_code,finished_at,cleanup_checked_at) ON public.intake_stored_objects TO ap_employee_user;
CREATE FUNCTION public.guard_intake_history() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE
SET search_path=pg_catalog,public,pg_temp AS $guard$
DECLARE staged record;
BEGIN
 IF TG_OP='DELETE' THEN
  IF TG_TABLE_NAME='documents' AND NOT EXISTS(SELECT 1 FROM public.document_content_identities i WHERE i.document_id=OLD.id AND i.organization_id=OLD.organization_id) THEN RETURN OLD; END IF;
  RAISE EXCEPTION 'INTAKE_HISTORY_IMMUTABLE';
 END IF;
 IF TG_TABLE_NAME='document_links' THEN
  PERFORM pg_advisory_xact_lock(hashtextextended('intake-document:'||NEW.organization_id::text||':'||NEW.document_id::text,0));
  IF NOT EXISTS(SELECT 1 FROM public.documents d WHERE d.id=NEW.document_id AND d.organization_id=NEW.organization_id) THEN
   RAISE EXCEPTION 'INTAKE_DOCUMENT_UNAVAILABLE';
  END IF;
  IF EXISTS(SELECT 1 FROM public.document_content_identities i WHERE i.document_id=NEW.document_id AND i.organization_id=NEW.organization_id) THEN
   RAISE EXCEPTION 'INTAKE_QUARANTINED';
  END IF;
 ELSIF TG_TABLE_NAME='documents' THEN
  IF TG_OP='UPDATE' AND EXISTS(SELECT 1 FROM public.document_content_identities i WHERE i.document_id=OLD.id AND i.organization_id=OLD.organization_id) THEN
   RAISE EXCEPTION 'INTAKE_DOCUMENT_IMMUTABLE';
  END IF;
  IF TG_OP='INSERT' THEN
   IF NEW.storage_reference ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    AND split_part(NEW.storage_reference,'/',1)::uuid<>NEW.organization_id THEN
    RAISE EXCEPTION 'INTAKE_STORAGE_TENANT_MISMATCH';
   END IF;
   SELECT s.state,s.organization_id,s.lease_expires_at,a.content_sha256,a.size_bytes INTO staged
    FROM public.intake_stored_objects s JOIN public.intake_attachments a ON a.id=s.attachment_id AND a.organization_id=s.organization_id
    WHERE NEW.storage_reference=s.organization_id::text||'/'||s.id::text FOR UPDATE OF s;
   IF FOUND AND (staged.organization_id<>NEW.organization_id OR staged.state<>'UPLOADING' OR staged.lease_expires_at<=clock_timestamp()
    OR staged.content_sha256 IS DISTINCT FROM NEW.content_sha256 OR staged.size_bytes IS DISTINCT FROM NEW.size_bytes) THEN
    RAISE EXCEPTION 'INTAKE_STORAGE_FENCED';
   END IF;
  END IF;
 ELSIF TG_TABLE_NAME='intake_submissions' THEN
  IF TG_OP='UPDATE' THEN RAISE EXCEPTION 'INTAKE_SUBMISSION_IMMUTABLE'; END IF;
 ELSIF TG_TABLE_NAME='intake_attachments' THEN
  IF TG_OP='INSERT' AND NEW.document_id IS NOT NULL THEN RAISE EXCEPTION 'INTAKE_BINDING_REQUIRED'; END IF;
  IF TG_OP='UPDATE' THEN
   IF (to_jsonb(NEW)-'document_id') IS DISTINCT FROM (to_jsonb(OLD)-'document_id') OR OLD.document_id IS NOT NULL OR NEW.document_id IS NULL THEN
    RAISE EXCEPTION 'INTAKE_ATTACHMENT_IMMUTABLE';
   END IF;
   IF NOT EXISTS(SELECT 1 FROM public.document_content_identities i WHERE i.organization_id=NEW.organization_id AND i.document_id=NEW.document_id AND i.content_sha256=NEW.content_sha256 AND i.size_bytes=NEW.size_bytes) THEN
    RAISE EXCEPTION 'INTAKE_CONTENT_MISMATCH';
   END IF;
  END IF;
 ELSIF TG_TABLE_NAME='document_content_identities' THEN
  IF TG_OP='UPDATE' THEN RAISE EXCEPTION 'INTAKE_CONTENT_IMMUTABLE'; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended('intake-document:'||NEW.organization_id::text||':'||NEW.document_id::text,0));
  IF EXISTS(SELECT 1 FROM public.document_links l WHERE l.document_id=NEW.document_id AND l.organization_id=NEW.organization_id) THEN
   RAISE EXCEPTION USING ERRCODE='P4001', MESSAGE='INTAKE_HISTORICAL_LINK_REQUIRES_REVIEW';
  END IF;
  IF NOT EXISTS(SELECT 1 FROM public.documents d WHERE d.id=NEW.document_id AND d.organization_id=NEW.organization_id AND d.content_sha256=NEW.content_sha256 AND d.size_bytes=NEW.size_bytes AND d.security_status='UNASSESSED') THEN
   RAISE EXCEPTION 'INTAKE_CONTENT_MISMATCH';
  END IF;
 ELSIF TG_TABLE_NAME='intake_stored_objects' THEN
  IF TG_OP='INSERT' AND (NEW.state<>'UPLOADING' OR NEW.lease_expires_at<=clock_timestamp() OR NEW.lease_expires_at>clock_timestamp()+interval '5 minutes') THEN RAISE EXCEPTION 'INTAKE_LEASE_INVALID'; END IF;
  IF TG_OP='UPDATE' THEN
   IF (to_jsonb(NEW)-ARRAY['state','lease_token','lease_expires_at','failure_code','finished_at','cleanup_checked_at']) IS DISTINCT FROM
      (to_jsonb(OLD)-ARRAY['state','lease_token','lease_expires_at','failure_code','finished_at','cleanup_checked_at'])
    OR NOT ((OLD.state='UPLOADING' AND NEW.state IN ('REFERENCED','ORPHAN')) OR (OLD.state='ORPHAN' AND NEW.state='CLEANED')
      OR (OLD.state='CLEANED' AND NEW.state='ORPHAN' AND NEW.failure_code='LATE_WRITE')
      OR (OLD.state='CLEANED' AND NEW.state='CLEANED'
          AND (to_jsonb(NEW)-'cleanup_checked_at') IS NOT DISTINCT FROM (to_jsonb(OLD)-'cleanup_checked_at')
          AND NEW.cleanup_checked_at>=OLD.cleanup_checked_at)) THEN
    RAISE EXCEPTION 'INTAKE_STORAGE_IMMUTABLE';
   END IF;
   IF NEW.state='REFERENCED' AND (OLD.lease_expires_at<=clock_timestamp() OR NOT EXISTS(
    SELECT 1 FROM public.intake_attachments a JOIN public.documents d ON d.id=a.document_id AND d.organization_id=a.organization_id
    WHERE a.id=NEW.attachment_id AND a.organization_id=NEW.organization_id AND d.storage_reference=NEW.organization_id::text||'/'||NEW.id::text)) THEN
    RAISE EXCEPTION 'INTAKE_STORAGE_FENCED';
   END IF;
  END IF;
 END IF;
 RETURN NEW;
END $guard$;
REVOKE ALL ON FUNCTION public.guard_intake_history() FROM PUBLIC;
CREATE TRIGGER intake_history BEFORE INSERT OR UPDATE OR DELETE ON public.intake_submissions FOR EACH ROW EXECUTE FUNCTION public.guard_intake_history();
CREATE TRIGGER intake_history BEFORE INSERT OR UPDATE OR DELETE ON public.intake_attachments FOR EACH ROW EXECUTE FUNCTION public.guard_intake_history();
CREATE TRIGGER intake_history BEFORE INSERT OR UPDATE OR DELETE ON public.intake_stored_objects FOR EACH ROW EXECUTE FUNCTION public.guard_intake_history();
CREATE TRIGGER intake_history BEFORE INSERT OR UPDATE OR DELETE ON public.document_content_identities FOR EACH ROW EXECUTE FUNCTION public.guard_intake_history();
CREATE TRIGGER intake_quarantine_link BEFORE INSERT ON public.document_links FOR EACH ROW EXECUTE FUNCTION public.guard_intake_history();
CREATE TRIGGER intake_document_guard BEFORE INSERT OR UPDATE OR DELETE ON public.documents FOR EACH ROW EXECUTE FUNCTION public.guard_intake_history();
