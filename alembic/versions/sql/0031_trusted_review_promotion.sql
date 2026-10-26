-- No worker purpose, worker grant, role, asynchronous consequence or primary data backfill.
CREATE TABLE public.document_reviews (
 id uuid PRIMARY KEY, organization_id uuid NOT NULL, document_id uuid NOT NULL,
 current_revision_id uuid NOT NULL, row_version bigint NOT NULL DEFAULT 1 CHECK(row_version>=1),
 invoice_id uuid, created_at timestamptz NOT NULL DEFAULT clock_timestamp(), updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CONSTRAINT uq_document_review_document UNIQUE(organization_id,document_id),
 CONSTRAINT uq_document_review_scope UNIQUE(id,organization_id,document_id),
 FOREIGN KEY(document_id,organization_id) REFERENCES public.documents(id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(invoice_id,organization_id) REFERENCES public.invoices(id,organization_id) ON DELETE RESTRICT
);
CREATE TABLE public.document_review_revisions (
 id uuid PRIMARY KEY, organization_id uuid NOT NULL, document_id uuid NOT NULL, review_id uuid NOT NULL,
 revision_number integer NOT NULL CHECK(revision_number>=1), predecessor_id uuid,
 source_attempt_id uuid NOT NULL, baseline_version_id uuid, actor_user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
 membership_id uuid NOT NULL, operation varchar(16) NOT NULL CHECK(operation IN ('INITIALIZE','SAVE','REOPEN')),
 expected_row_version bigint, expected_invoice_row_version bigint, idempotency_key varchar(128) NOT NULL CHECK(length(trim(idempotency_key)) BETWEEN 1 AND 128),
 request_sha256 varchar(64) NOT NULL, snapshot_sha256 varchar(64) NOT NULL,
 snapshot jsonb NOT NULL, creation_transaction_id xid8 NOT NULL,
 audit_event_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CONSTRAINT uq_review_revision_organization UNIQUE(id,organization_id),
 CONSTRAINT uq_review_revision_scope UNIQUE(id,review_id,organization_id,document_id),
 CONSTRAINT uq_review_revision_number UNIQUE(review_id,revision_number),
 CONSTRAINT uq_review_command UNIQUE(organization_id,actor_user_id,operation,idempotency_key),
 FOREIGN KEY(review_id,organization_id,document_id) REFERENCES public.document_reviews(id,organization_id,document_id) ON DELETE RESTRICT,
 FOREIGN KEY(predecessor_id,review_id,organization_id,document_id) REFERENCES public.document_review_revisions(id,review_id,organization_id,document_id) ON DELETE RESTRICT,
 FOREIGN KEY(source_attempt_id,organization_id) REFERENCES public.document_understanding_attempts(run_id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(baseline_version_id,organization_id) REFERENCES public.invoice_versions(id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(membership_id,organization_id) REFERENCES public.organization_memberships(id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(audit_event_id,organization_id) REFERENCES public.audit_events(id,organization_id) ON DELETE RESTRICT
);
ALTER TABLE public.document_reviews ADD CONSTRAINT fk_review_current_revision
 FOREIGN KEY(current_revision_id,id,organization_id,document_id) REFERENCES public.document_review_revisions(id,review_id,organization_id,document_id)
 DEFERRABLE INITIALLY DEFERRED;
CREATE TABLE public.document_promotions (
 id uuid PRIMARY KEY, organization_id uuid NOT NULL, document_id uuid NOT NULL, review_id uuid NOT NULL,
 review_revision_id uuid NOT NULL UNIQUE, actor_user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
 membership_id uuid NOT NULL, idempotency_key varchar(128) NOT NULL CHECK(length(trim(idempotency_key)) BETWEEN 1 AND 128),
 request_sha256 varchar(64) NOT NULL, expected_row_version bigint NOT NULL CHECK(expected_row_version>=1),
 expected_invoice_row_version bigint, invoice_id uuid NOT NULL, invoice_version_id uuid NOT NULL UNIQUE,
 predecessor_version_id uuid, reason varchar(2000) NOT NULL CHECK(length(trim(reason))>0),
 line_mapping jsonb NOT NULL, initial_association boolean NOT NULL,
 creation_transaction_id xid8 NOT NULL, audit_event_id uuid NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CONSTRAINT uq_document_promotion_command UNIQUE(organization_id,actor_user_id,idempotency_key),
 FOREIGN KEY(review_revision_id,review_id,organization_id,document_id) REFERENCES public.document_review_revisions(id,review_id,organization_id,document_id) ON DELETE RESTRICT,
 FOREIGN KEY(invoice_version_id,invoice_id,organization_id) REFERENCES public.invoice_versions(id,invoice_id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(predecessor_version_id,invoice_id,organization_id) REFERENCES public.invoice_versions(id,invoice_id,organization_id) ON DELETE RESTRICT,
 CONSTRAINT fk_promotion_source_link FOREIGN KEY(document_id,invoice_id,organization_id) REFERENCES public.document_links(document_id,invoice_id,organization_id) DEFERRABLE INITIALLY DEFERRED,
 FOREIGN KEY(membership_id,organization_id) REFERENCES public.organization_memberships(id,organization_id) ON DELETE RESTRICT,
 FOREIGN KEY(audit_event_id,organization_id) REFERENCES public.audit_events(id,organization_id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX uq_document_initial_promotion ON public.document_promotions(organization_id,document_id) WHERE initial_association;
CREATE INDEX ix_document_reviews_queue ON public.document_reviews(organization_id,updated_at,id);
CREATE INDEX ix_document_promotions_invoice ON public.document_promotions(organization_id,invoice_id,created_at);
ALTER TABLE public.invoice_versions ADD CONSTRAINT fk_invoice_version_review_revision FOREIGN KEY(source_review_revision_id,organization_id)
 REFERENCES public.document_review_revisions(id,organization_id) ON DELETE RESTRICT;
ALTER TABLE public.invoice_versions DROP CONSTRAINT ck_invoice_versions_promotion_provenance;
ALTER TABLE public.invoice_versions ADD CONSTRAINT ck_invoice_versions_promotion_provenance CHECK(
 (origin='PROMOTION' AND ((source_extraction_id IS NOT NULL AND source_review_revision_id IS NULL AND supersedes_version_id IS NOT NULL)
 OR (source_extraction_id IS NULL AND source_review_revision_id IS NOT NULL)) AND created_by_actor_type='HUMAN'
 AND created_by_user_id IS NOT NULL AND reason IS NOT NULL AND source_recorded_at IS NULL)
 OR (origin<>'PROMOTION' AND source_extraction_id IS NULL AND source_review_revision_id IS NULL));

DO $tables$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['document_reviews','document_review_revisions','document_promotions'] LOOP
  EXECUTE format('ALTER TABLE public.%I OWNER TO ap_employee_migration',t);
  EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC,ap_employee_user,ap_employee_worker,ap_employee_execution_owner',t);
  EXECUTE format('CREATE POLICY review_tenant ON public.%I USING(organization_id=NULLIF(current_setting(''app.current_organization_id'',true),'''')::uuid) WITH CHECK(organization_id=NULLIF(current_setting(''app.current_organization_id'',true),'''')::uuid)',t);
  EXECUTE format('GRANT SELECT,INSERT ON public.%I TO ap_employee_user',t);
 END LOOP;
END $tables$;
GRANT UPDATE(current_revision_id,row_version,invoice_id,updated_at) ON public.document_reviews TO ap_employee_user;

CREATE FUNCTION public.review_canonical(j jsonb) RETURNS text
LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE result text;
BEGIN
 CASE jsonb_typeof(j)
 WHEN 'object' THEN SELECT '{'||coalesce(string_agg(to_jsonb(key)::text||':'||public.review_canonical(value),',' ORDER BY key COLLATE "C"),'')||'}' INTO result FROM jsonb_each(j);
 WHEN 'array' THEN SELECT '['||coalesce(string_agg(public.review_canonical(value),',' ORDER BY ordinal),'')||']' INTO result FROM jsonb_array_elements(j) WITH ORDINALITY a(value,ordinal);
 ELSE result:=j::text;
 END CASE;
 RETURN result;
END $$;

CREATE FUNCTION public.review_runtime() RETURNS void
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE t text; r text;
BEGIN
 IF session_user<>'ap_employee_user' OR current_user<>'ap_employee_user'
 OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication))
 OR EXISTS(SELECT 1 FROM pg_database WHERE datname=current_database() AND pg_get_userbyid(datdba)<>'ap_employee_migration')
 OR pg_has_role(current_user,'ap_employee_migration','MEMBER') OR pg_has_role(current_user,'ap_employee_execution_owner','MEMBER')
 OR pg_has_role(current_user,'ap_employee_worker','MEMBER') OR has_schema_privilege(current_user,'public','CREATE')
 OR EXISTS(SELECT 1 FROM pg_auth_members WHERE roleid=(SELECT oid FROM pg_roles WHERE rolname='ap_employee_user'))
 THEN RAISE EXCEPTION 'REVIEW_RUNTIME_AUTHORITY'; END IF;
 FOREACH t IN ARRAY ARRAY['documents','invoice_versions','invoice_line_versions','document_reviews','document_review_revisions','document_promotions'] LOOP
  IF NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname=t
    AND pg_get_userbyid(c.relowner)='ap_employee_migration' AND c.relrowsecurity AND c.relforcerowsecurity)
  THEN RAISE EXCEPTION 'REVIEW_CATALOG_AUTHORITY'; END IF;
 END LOOP;
 FOREACH t IN ARRAY ARRAY['document_reviews','document_review_revisions','document_promotions'] LOOP
  IF EXISTS(SELECT 1 FROM pg_class c CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) acl
   WHERE c.oid=('public.'||t)::regclass AND (acl.grantee NOT IN (c.relowner,(SELECT oid FROM pg_roles WHERE rolname='ap_employee_user'))
    OR (acl.grantee=(SELECT oid FROM pg_roles WHERE rolname='ap_employee_user') AND acl.is_grantable)))
   OR EXISTS(SELECT 1 FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid CROSS JOIN LATERAL aclexplode(a.attacl) acl
    WHERE c.oid=('public.'||t)::regclass AND acl.grantee NOT IN (c.relowner,(SELECT oid FROM pg_roles WHERE rolname='ap_employee_user')))
  THEN RAISE EXCEPTION 'REVIEW_UNEXPECTED_GRANT'; END IF;
  IF (SELECT count(*) FROM pg_policies WHERE schemaname='public' AND tablename=t)<>1
  OR NOT EXISTS(SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename=t AND policyname='review_tenant' AND cmd='ALL'
    AND roles=ARRAY['public']::name[] AND permissive='PERMISSIVE' AND qual=with_check
    AND qual='(organization_id = (NULLIF(current_setting(''app.current_organization_id''::text, true), ''''::text))::uuid)')
  THEN RAISE EXCEPTION 'REVIEW_CATALOG_POLICY'; END IF;
  FOREACH r IN ARRAY ARRAY['ap_employee_worker','ap_employee_execution_owner'] LOOP
   IF has_table_privilege(r,'public.'||t,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
   OR has_any_column_privilege(r,'public.'||t,'SELECT,INSERT,UPDATE,REFERENCES') THEN RAISE EXCEPTION 'REVIEW_WORKER_AUTHORITY'; END IF;
  END LOOP;
  IF has_table_privilege(current_user,'public.'||t,'DELETE,TRUNCATE,REFERENCES,TRIGGER,UPDATE')
  OR (t<>'document_reviews' AND has_any_column_privilege(current_user,'public.'||t,'UPDATE'))
  OR (t='document_reviews' AND EXISTS(SELECT 1 FROM pg_attribute a WHERE a.attrelid='public.document_reviews'::regclass
     AND a.attnum>0 AND NOT a.attisdropped AND a.attname NOT IN ('current_revision_id','row_version','invoice_id','updated_at')
     AND has_column_privilege(current_user,'public.document_reviews',a.attname,'UPDATE')))
  THEN RAISE EXCEPTION 'REVIEW_RUNTIME_GRANTS'; END IF;
 END LOOP;
 IF has_table_privilege(current_user,'public.invoice_versions','UPDATE,DELETE')
 OR has_table_privilege(current_user,'public.invoice_line_versions','UPDATE,DELETE') THEN RAISE EXCEPTION 'REVIEW_HISTORY_GRANTS'; END IF;
END $$;

CREATE FUNCTION public.review_authorize(org uuid,usr uuid,member uuid,permissions text[],entity uuid DEFAULT NULL) RETURNS void
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE requested text;
BEGIN
 PERFORM public.review_runtime();
 IF org IS DISTINCT FROM NULLIF(current_setting('app.current_organization_id',true),'')::uuid THEN RAISE EXCEPTION 'REVIEW_HUMAN_AUTHORITY'; END IF;
 PERFORM m.id FROM public.organization_memberships m JOIN public.users u ON u.id=m.user_id
 WHERE m.id=member AND m.user_id=usr AND m.organization_id=org AND m.status='ACTIVE';
 IF NOT FOUND THEN RAISE EXCEPTION 'REVIEW_HUMAN_AUTHORITY'; END IF;
 FOREACH requested IN ARRAY permissions LOOP
  PERFORM a.id FROM public.permissions p JOIN public.role_permissions rp ON rp.permission_id=p.id
  JOIN public.roles r ON r.id=rp.role_id JOIN public.membership_role_assignments a ON a.role_id=r.id
  WHERE a.membership_id=member AND a.organization_id=org AND r.organization_id=org AND p.code=requested;
  IF NOT FOUND THEN RAISE EXCEPTION 'REVIEW_PERMISSION'; END IF;
 END LOOP;
 IF entity IS NOT NULL THEN
  PERFORM e.id FROM public.legal_entities e JOIN public.membership_legal_entity_scopes s ON s.legal_entity_id=e.id AND s.organization_id=e.organization_id
  WHERE e.id=entity AND e.organization_id=org AND e.status='ACTIVE' AND s.membership_id=member;
  IF NOT FOUND THEN RAISE EXCEPTION 'REVIEW_ENTITY_AUTHORITY'; END IF;
 END IF;
END $$;

CREATE FUNCTION public.review_released(doc uuid,org uuid) RETURNS boolean
LANGUAGE sql STABLE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
 SELECT EXISTS(SELECT 1 FROM public.document_security_state s
 JOIN public.document_security_assessments a ON a.run_id=s.assessment_run_id AND a.organization_id=s.organization_id
 JOIN public.background_jobs j ON j.id=s.job_id AND j.organization_id=s.organization_id
 JOIN public.background_job_runs r ON r.id=a.run_id AND r.organization_id=a.organization_id
 JOIN public.documents d ON d.id=s.document_id AND d.organization_id=s.organization_id
 JOIN public.document_content_identities ci ON ci.document_id=d.id AND ci.organization_id=d.organization_id
 WHERE d.id=doc AND d.organization_id=org AND s.status='RELEASED' AND a.outcome='CLEAN' AND a.code='POLICY_ACCEPTED'
 AND a.policy_version=1 AND a.document_id=d.id AND a.content_sha256=d.content_sha256 AND a.size_bytes=d.size_bytes
 AND ci.content_sha256=d.content_sha256 AND ci.size_bytes=d.size_bytes AND j.status='COMPLETED' AND j.job_type='DOCUMENT_SECURITY_SCAN'
 AND r.job_id=j.id AND r.outcome='COMPLETED' AND r.claim_service_identity_id=a.service_identity_id)
$$;

CREATE FUNCTION public.review_header_columns() RETURNS jsonb
LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path=pg_catalog AS $$ SELECT '{"invoice_number":"invoice_number","invoice_date":"invoice_date","currency":"currency","subtotal":"subtotal","tax":"tax","total":"total","vendor_name":"supplier_printed_name","supplier_gstin":"supplier_printed_gstin","buyer_name":"buyer_printed_name","buyer_gstin":"buyer_printed_gstin","document_type":"printed_document_type","po_reference":"po_reference","discount":"discount_amount","freight":"freight_amount","other_charges":"other_charges_amount","taxable_value":"taxable_amount","cgst":"cgst_amount","sgst":"sgst_amount","igst":"igst_amount","cess":"cess_amount","rounding":"rounding_amount","payment_terms":"payment_terms","due_date":"due_date","hsn_sac":"printed_hsn_sac","irn":"printed_irn","place_of_supply":"place_of_supply"}'::jsonb $$;
CREATE FUNCTION public.review_line_columns() RETURNS jsonb
LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path=pg_catalog AS $$ SELECT '{"description":"description","item_reference":"item_reference","hsn_sac":"hsn_sac","quantity":"quantity","unit":"unit","unit_price":"unit_price","discount":"discount_amount","taxable_value":"taxable_amount","tax":"tax_amount","total":"line_total","tax_rate":"tax_rate","po_reference":"po_reference"}'::jsonb $$;

CREATE FUNCTION public.review_keys(j jsonb,keys text[]) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path=pg_catalog AS $$
 SELECT jsonb_typeof(j)='object' AND (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(j) k)=(SELECT array_agg(k ORDER BY k) FROM unnest(keys) k)
$$;

CREATE FUNCTION public.review_validate_value(v jsonb,name text,pos integer,org uuid,doc uuid,attempt uuid,baseline uuid,baseline_line uuid) RETURNS void
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE f public.extraction_fields; e jsonb; citation jsonb; page_count integer; original text; column_name text;
BEGIN
 IF public.review_keys(v,ARRAY['value','state','basis','source_field_id','evidence_ids','citation']) IS NOT TRUE
 OR jsonb_typeof(v->'state')<>'string' OR jsonb_typeof(v->'basis')<>'string'
 OR v->>'state' NOT IN ('RESOLVED','MISSING','UNREADABLE','AMBIGUOUS','CONFLICTING','NEEDS_REVIEW')
 OR v->>'basis' NOT IN ('MACHINE_CANDIDATE','HUMAN_SOURCE_READING','HUMAN_ASSERTION','EXISTING_AUTHORITY')
 OR ((v->>'state'='RESOLVED') IS DISTINCT FROM (jsonb_typeof(v->'value')='string'))
 OR (v->>'state'<>'RESOLVED' AND v->'value'<>'null'::jsonb)
 OR (v->>'value' IS NOT NULL AND (length(v->>'value')>2000 OR length(trim(v->>'value'))=0))
 OR jsonb_typeof(v->'evidence_ids')<>'array' OR jsonb_array_length(v->'evidence_ids')>4
 OR (v->'source_field_id'<>'null'::jsonb AND jsonb_typeof(v->'source_field_id')<>'string')
 THEN RAISE EXCEPTION 'REVIEW_VALUE_SCHEMA'; END IF;
 IF v->>'source_field_id' IS NOT NULL THEN
  SELECT * INTO f FROM public.extraction_fields WHERE id=(v->>'source_field_id')::uuid AND organization_id=org
  AND understanding_run_id=attempt AND field_name=name AND line_position IS NOT DISTINCT FROM pos;
  IF f.id IS NULL THEN RAISE EXCEPTION 'REVIEW_CANDIDATE_SCOPE'; END IF;
 END IF;
 IF v->>'basis'='MACHINE_CANDIDATE' AND (f.id IS NULL OR v->>'value' IS DISTINCT FROM f.normalized_value_json#>>'{}'
 OR v->>'state' IS DISTINCT FROM (CASE WHEN f.candidate_status='EXTRACTED' THEN 'RESOLVED' ELSE f.candidate_status END))
 THEN RAISE EXCEPTION 'REVIEW_MACHINE_VALUE'; END IF;
 IF (SELECT count(DISTINCT x) FROM jsonb_array_elements(v->'evidence_ids') x)<>jsonb_array_length(v->'evidence_ids') THEN RAISE EXCEPTION 'REVIEW_EVIDENCE_DUPLICATE'; END IF;
 FOR e IN SELECT value FROM jsonb_array_elements(v->'evidence_ids') LOOP
  IF jsonb_typeof(e)<>'string' OR f.id IS NULL OR NOT EXISTS(SELECT 1 FROM public.evidence_anchors a
  WHERE a.id=(e#>>'{}')::uuid AND a.organization_id=org AND a.extraction_field_id=f.id)
  THEN RAISE EXCEPTION 'REVIEW_EVIDENCE_SCOPE'; END IF;
 END LOOP;
 IF v->>'basis'='HUMAN_ASSERTION' AND jsonb_array_length(v->'evidence_ids')<>0 THEN RAISE EXCEPTION 'REVIEW_ASSERTION_EVIDENCE'; END IF;
 citation:=v->'citation';
 IF (v->>'basis'='HUMAN_SOURCE_READING') IS DISTINCT FROM (citation<>'null'::jsonb) THEN RAISE EXCEPTION 'REVIEW_CITATION_BASIS'; END IF;
 IF citation<>'null'::jsonb THEN
  SELECT jsonb_array_length(pages) INTO page_count FROM public.document_understanding_attempts WHERE run_id=attempt AND organization_id=org AND document_id=doc;
  IF public.review_keys(citation,ARRAY['document_id','page','box','text']) IS NOT TRUE
  OR (citation->>'document_id')::uuid IS DISTINCT FROM doc OR jsonb_typeof(citation->'page')<>'number'
  OR (citation->>'page')::numeric<>trunc((citation->>'page')::numeric) OR (citation->>'page')::integer NOT BETWEEN 1 AND page_count
  OR jsonb_typeof(citation->'text')<>'string' OR length(trim(citation->>'text')) NOT BETWEEN 1 AND 400
  OR jsonb_typeof(citation->'box')<>'array' OR jsonb_array_length(citation->'box')<>4
  OR EXISTS(SELECT 1 FROM jsonb_array_elements(citation->'box') b WHERE jsonb_typeof(b)<>'number')
  OR NOT (0<=(citation->'box'->>0)::numeric AND (citation->'box'->>0)::numeric<(citation->'box'->>2)::numeric AND (citation->'box'->>2)::numeric<=1
  AND 0<=(citation->'box'->>1)::numeric AND (citation->'box'->>1)::numeric<(citation->'box'->>3)::numeric AND (citation->'box'->>3)::numeric<=1)
  THEN RAISE EXCEPTION 'REVIEW_CITATION_SCOPE'; END IF;
 END IF;
 IF v->>'basis'='EXISTING_AUTHORITY' THEN
  IF baseline IS NULL THEN RAISE EXCEPTION 'REVIEW_BASELINE_REQUIRED'; END IF;
  IF pos IS NULL AND baseline_line IS NULL THEN
   column_name:=public.review_header_columns()->>name;
   SELECT to_jsonb(b)->>column_name INTO original FROM public.invoice_versions b WHERE b.id=baseline AND b.organization_id=org;
  ELSE
   column_name:=public.review_line_columns()->>name;
   SELECT to_jsonb(b)->>column_name INTO original FROM public.invoice_line_versions b WHERE b.id=baseline_line AND b.organization_id=org AND b.invoice_version_id=baseline;
   IF NOT FOUND THEN RAISE EXCEPTION 'REVIEW_BASELINE_LINE_SCOPE'; END IF;
  END IF;
  IF v->>'value' IS DISTINCT FROM original OR v->>'state' IS DISTINCT FROM (CASE WHEN original IS NULL THEN 'MISSING' ELSE 'RESOLVED' END)
  THEN RAISE EXCEPTION 'REVIEW_BASELINE_VALUE'; END IF;
 END IF;
END $$;

CREATE FUNCTION public.review_validate_snapshot(r public.document_review_revisions) RETURNS void
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE s jsonb:=r.snapshot; line jsonb; old_line jsonb; h record; a public.document_understanding_attempts; prev public.document_review_revisions;
 target public.invoices; entity uuid; existing_line uuid; linked record;
BEGIN
 IF octet_length(s::text)>1048576 THEN RAISE EXCEPTION 'REVIEW_TOO_LARGE'; END IF;
 IF jsonb_typeof(s->'lines')='array' AND jsonb_array_length(s->'lines')>400 THEN RAISE EXCEPTION 'REVIEW_TOO_LARGE'; END IF;
 IF public.review_keys(s,ARRAY['schema_version','classification','source_complete','multiple_invoices','context_basis','vendor_id','legal_entity_id','target_invoice_id','headers','lines']) IS NOT TRUE
 OR jsonb_typeof(s->'vendor_id') NOT IN ('string','null') OR jsonb_typeof(s->'legal_entity_id') NOT IN ('string','null') OR jsonb_typeof(s->'target_invoice_id') NOT IN ('string','null')
 OR s->'schema_version'<>'1'::jsonb OR jsonb_typeof(s->'classification')<>'string' OR jsonb_typeof(s->'context_basis')<>'string'
 OR s->>'classification' NOT IN ('INVOICE','SUPPORTING_DOCUMENT','OTHER','UNKNOWN')
 OR jsonb_typeof(s->'source_complete')<>'boolean' OR jsonb_typeof(s->'multiple_invoices')<>'boolean'
 OR s->>'context_basis'<>'AUTHORIZED_CONTEXT'
 OR jsonb_typeof(s->'lines')<>'array' OR jsonb_array_length(s->'lines')>400
 OR public.review_keys(s->'headers',ARRAY(SELECT jsonb_object_keys(public.review_header_columns()))) IS NOT TRUE
 THEN RAISE EXCEPTION 'REVIEW_SNAPSHOT_SCHEMA'; END IF;
 SELECT * INTO a FROM public.document_understanding_attempts WHERE run_id=r.source_attempt_id AND organization_id=r.organization_id AND document_id=r.document_id;
 IF a.run_id IS NULL OR a.outcome NOT IN ('CANDIDATES','NEEDS_REVIEW','UNREADABLE') OR public.review_released(r.document_id,r.organization_id) IS NOT TRUE
 THEN RAISE EXCEPTION 'REVIEW_SOURCE_SCOPE'; END IF;
 entity:=(s->>'legal_entity_id')::uuid;
 PERFORM public.review_authorize(r.organization_id,r.actor_user_id,r.membership_id,ARRAY['document.read','invoice.correct'],entity);
 IF s->>'vendor_id' IS NOT NULL AND NOT EXISTS(SELECT 1 FROM public.vendors WHERE id=(s->>'vendor_id')::uuid AND organization_id=r.organization_id)
 THEN RAISE EXCEPTION 'REVIEW_VENDOR_SCOPE'; END IF;
 IF s->>'target_invoice_id' IS NOT NULL THEN
  SELECT * INTO target FROM public.invoices WHERE id=(s->>'target_invoice_id')::uuid AND organization_id=r.organization_id;
  IF target.id IS NULL OR target.legal_entity_id IS DISTINCT FROM entity THEN RAISE EXCEPTION 'REVIEW_INVOICE_SCOPE'; END IF;
  PERFORM public.review_authorize(r.organization_id,r.actor_user_id,r.membership_id,ARRAY['invoice.read'],entity);
 END IF;
 IF r.baseline_version_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM public.invoice_versions WHERE id=r.baseline_version_id AND organization_id=r.organization_id AND invoice_id=target.id)
 THEN RAISE EXCEPTION 'REVIEW_BASELINE_SCOPE'; END IF;
 IF EXISTS(SELECT 1 FROM public.document_reviews head WHERE head.id=r.review_id AND head.organization_id=r.organization_id
 AND head.invoice_id IS NOT NULL AND head.invoice_id IS DISTINCT FROM target.id) THEN RAISE EXCEPTION 'REVIEW_FIXED_INVOICE'; END IF;
 -- Reuse the all-linked-invoices entity ceiling from source retrieval.
 FOR linked IN SELECT i.legal_entity_id FROM public.document_links l JOIN public.invoices i ON i.id=l.invoice_id AND i.organization_id=l.organization_id
 WHERE l.document_id=r.document_id AND l.organization_id=r.organization_id LOOP
  PERFORM public.review_authorize(r.organization_id,r.actor_user_id,r.membership_id,ARRAY['document.read'],linked.legal_entity_id);
 END LOOP;
 FOR h IN SELECT key,value FROM jsonb_each(s->'headers') LOOP
  PERFORM public.review_validate_value(h.value,h.key,NULL,r.organization_id,r.document_id,r.source_attempt_id,r.baseline_version_id,NULL);
 END LOOP;
 IF (SELECT count(DISTINCT value->>'id') FROM jsonb_array_elements(s->'lines'))<>jsonb_array_length(s->'lines')
 OR (SELECT count(*) FROM jsonb_array_elements(s->'lines') l WHERE l->>'disposition'='INCLUDED')>200
 THEN RAISE EXCEPTION 'REVIEW_LINE_IDENTITIES'; END IF;
 FOR line IN SELECT value FROM jsonb_array_elements(s->'lines') LOOP
  IF public.review_keys(line,ARRAY['id','origin','source_line_position','baseline_line_id','disposition','fields']) IS NOT TRUE
  OR jsonb_typeof(line->'id')<>'string' OR jsonb_typeof(line->'origin')<>'string' OR jsonb_typeof(line->'disposition')<>'string'
  OR jsonb_typeof(line->'source_line_position') NOT IN ('number','null') OR jsonb_typeof(line->'baseline_line_id') NOT IN ('string','null')
  OR line->>'origin' NOT IN ('MACHINE','HUMAN','BASELINE') OR line->>'disposition' NOT IN ('INCLUDED','EXCLUDED_BY_HUMAN','UNRESOLVED')
  OR public.review_keys(line->'fields',ARRAY(SELECT jsonb_object_keys(public.review_line_columns()))) IS NOT TRUE
  OR ((line->>'origin'='MACHINE') IS DISTINCT FROM (line->>'source_line_position' IS NOT NULL))
  THEN RAISE EXCEPTION 'REVIEW_LINE_SCHEMA'; END IF;
  PERFORM (line->>'id')::uuid;
  IF line->>'source_line_position' IS NOT NULL AND NOT EXISTS(SELECT 1 FROM public.extraction_fields f WHERE f.understanding_run_id=r.source_attempt_id AND f.organization_id=r.organization_id AND f.line_position=(line->>'source_line_position')::integer)
  THEN RAISE EXCEPTION 'REVIEW_LINE_SCOPE'; END IF;
  existing_line:=(line->>'baseline_line_id')::uuid;
  IF line->>'origin'='BASELINE' AND existing_line IS NULL THEN RAISE EXCEPTION 'REVIEW_BASELINE_LINE_SCOPE'; END IF;
  IF existing_line IS NOT NULL AND NOT EXISTS(SELECT 1 FROM public.invoice_line_versions WHERE id=existing_line AND organization_id=r.organization_id AND invoice_version_id=r.baseline_version_id)
  THEN RAISE EXCEPTION 'REVIEW_BASELINE_LINE_SCOPE'; END IF;
  FOR h IN SELECT key,value FROM jsonb_each(line->'fields') LOOP
   -- A human/baseline row has no machine position. MACHINE_CANDIDATE always
   -- requires a line position, preventing a header candidate being used as a line.
   IF h.value->>'source_field_id' IS NOT NULL AND line->>'source_line_position' IS NULL THEN RAISE EXCEPTION 'REVIEW_LINE_CANDIDATE_SCOPE'; END IF;
   IF h.value->>'basis'='EXISTING_AUTHORITY' AND existing_line IS NULL THEN RAISE EXCEPTION 'REVIEW_BASELINE_LINE_SCOPE'; END IF;
   PERFORM public.review_validate_value(h.value,h.key,(line->>'source_line_position')::integer,r.organization_id,r.document_id,r.source_attempt_id,r.baseline_version_id,existing_line);
  END LOOP;
 END LOOP;
 IF EXISTS(SELECT 1 FROM public.extraction_fields f WHERE f.understanding_run_id=r.source_attempt_id AND f.organization_id=r.organization_id AND f.line_position IS NOT NULL
 GROUP BY f.line_position HAVING (SELECT count(*) FROM jsonb_array_elements(s->'lines') l WHERE (l->>'source_line_position')::integer=f.line_position)<>1)
 THEN RAISE EXCEPTION 'REVIEW_MACHINE_LINE_OMITTED'; END IF;
 SELECT * INTO prev FROM public.document_review_revisions WHERE id=r.predecessor_id AND review_id=r.review_id AND organization_id=r.organization_id;
 IF prev.id IS NOT NULL AND prev.source_attempt_id=r.source_attempt_id THEN
  FOR old_line IN SELECT value FROM jsonb_array_elements(prev.snapshot->'lines') LOOP
   IF NOT EXISTS(SELECT 1 FROM jsonb_array_elements(s->'lines') l WHERE l->>'id'=old_line->>'id'
   AND l->>'origin'=old_line->>'origin' AND l->'source_line_position'=old_line->'source_line_position')
   THEN RAISE EXCEPTION 'REVIEW_LINE_OMITTED'; END IF;
  END LOOP;
 END IF;
END $$;

CREATE FUNCTION public.review_history_guard() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE head public.document_reviews; prev public.document_review_revisions; audit public.audit_events;
BEGIN
 IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'REVIEW_HISTORY_IMMUTABLE'; END IF;
 IF NEW.creation_transaction_id IS NOT NULL OR NEW.request_sha256 IS NOT NULL OR NEW.snapshot_sha256 IS NOT NULL
 THEN RAISE EXCEPTION 'REVIEW_GENERATED_PROVENANCE'; END IF;
 IF NEW.operation<>'REOPEN' AND NEW.expected_invoice_row_version IS NOT NULL THEN RAISE EXCEPTION 'REVIEW_UNEXPECTED_INVOICE_TOKEN'; END IF;
 PERFORM public.review_validate_snapshot(NEW);
 SELECT * INTO head FROM public.document_reviews WHERE id=NEW.review_id AND organization_id=NEW.organization_id AND document_id=NEW.document_id FOR UPDATE;
 IF head.id IS NULL THEN RAISE EXCEPTION 'REVIEW_HEAD_SCOPE'; END IF;
 IF NEW.operation='INITIALIZE' THEN
  IF NEW.predecessor_id IS NOT NULL OR NEW.revision_number<>1 OR NEW.expected_row_version IS NOT NULL OR head.current_revision_id<>NEW.id OR head.row_version<>1
  THEN RAISE EXCEPTION 'REVIEW_INITIAL_STATE'; END IF;
 ELSE
  SELECT * INTO prev FROM public.document_review_revisions WHERE id=head.current_revision_id AND review_id=head.id AND organization_id=NEW.organization_id;
  IF prev.id IS NULL OR NEW.predecessor_id IS DISTINCT FROM prev.id OR NEW.revision_number<>prev.revision_number+1
  OR NEW.expected_row_version IS DISTINCT FROM head.row_version THEN RAISE EXCEPTION 'REVIEW_STALE_REVISION'; END IF;
  IF NEW.operation='SAVE' AND EXISTS(SELECT 1 FROM public.document_promotions WHERE review_revision_id=prev.id)
  THEN RAISE EXCEPTION 'REVIEW_REOPEN_REQUIRED'; END IF;
  IF NEW.operation='REOPEN' AND (coalesce(head.invoice_id,(prev.snapshot->>'target_invoice_id')::uuid) IS NULL OR NEW.baseline_version_id IS NULL
   OR NOT EXISTS(SELECT 1 FROM public.invoices i WHERE i.id=coalesce(head.invoice_id,(prev.snapshot->>'target_invoice_id')::uuid) AND i.organization_id=NEW.organization_id AND i.current_version_id=NEW.baseline_version_id
    AND i.row_version=NEW.expected_invoice_row_version AND i.status IN ('NEEDS_REVIEW','VALIDATION_REQUIRED','VALIDATED')))
  THEN RAISE EXCEPTION 'REVIEW_REOPEN_INELIGIBLE'; END IF;
 END IF;
 SELECT * INTO audit FROM public.audit_events WHERE id=NEW.audit_event_id AND organization_id=NEW.organization_id;
 IF audit.id IS NULL OR audit.actor_user_id IS DISTINCT FROM NEW.actor_user_id OR audit.actor_service_identity_id IS NOT NULL
 OR audit.actor_employee_id IS NOT NULL OR audit.event_type<>'document.review_'||lower(NEW.operation)
 OR audit.entity_type<>'document_review_revision' OR audit.entity_id<>NEW.id THEN RAISE EXCEPTION 'REVIEW_AUDIT_PROVENANCE'; END IF;
 NEW.creation_transaction_id:=pg_current_xact_id();
 NEW.snapshot_sha256:=encode(sha256(convert_to(public.review_canonical(NEW.snapshot),'UTF8')),'hex');
 NEW.request_sha256:=encode(sha256(convert_to(public.review_canonical(jsonb_build_object(
  'operation',NEW.operation,'document_id',NEW.document_id,'actor_user_id',NEW.actor_user_id,
  'source_attempt_id',NEW.source_attempt_id,'baseline_version_id',NEW.baseline_version_id,
  'expected_row_version',NEW.expected_row_version,'expected_invoice_row_version',NEW.expected_invoice_row_version,'snapshot',NEW.snapshot)),'UTF8')),'hex');
 RETURN NEW;
END $$;
CREATE TRIGGER review_revision_history BEFORE INSERT OR UPDATE OR DELETE ON public.document_review_revisions FOR EACH ROW EXECUTE FUNCTION public.review_history_guard();

CREATE FUNCTION public.review_head_guard() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
BEGIN
 PERFORM public.review_runtime();
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'REVIEW_HEAD_IMMUTABLE'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('intake-document:'||NEW.organization_id::text||':'||NEW.document_id::text,0));
 IF TG_OP='INSERT' THEN
  IF NEW.row_version<>1 OR NEW.invoice_id IS NOT NULL THEN RAISE EXCEPTION 'REVIEW_HEAD_INITIAL'; END IF;
 ELSE
  IF (to_jsonb(NEW)-ARRAY['current_revision_id','row_version','invoice_id','updated_at']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['current_revision_id','row_version','invoice_id','updated_at'])
  OR NEW.row_version<>OLD.row_version+1 OR (OLD.invoice_id IS NOT NULL AND NEW.invoice_id IS DISTINCT FROM OLD.invoice_id)
  THEN RAISE EXCEPTION 'REVIEW_HEAD_TRANSITION'; END IF;
  IF NEW.current_revision_id<>OLD.current_revision_id THEN
   IF NOT EXISTS(SELECT 1 FROM public.document_review_revisions r WHERE r.id=NEW.current_revision_id AND r.review_id=NEW.id
    AND r.organization_id=NEW.organization_id AND r.predecessor_id=OLD.current_revision_id AND r.expected_row_version=OLD.row_version
    AND r.creation_transaction_id=pg_current_xact_id()) OR NEW.invoice_id IS DISTINCT FROM OLD.invoice_id
   THEN RAISE EXCEPTION 'REVIEW_HEAD_REVISION'; END IF;
  ELSIF NOT EXISTS(SELECT 1 FROM public.document_promotions p WHERE p.review_id=NEW.id AND p.review_revision_id=NEW.current_revision_id
   AND p.organization_id=NEW.organization_id AND p.invoice_id=NEW.invoice_id AND p.expected_row_version=OLD.row_version
   AND p.creation_transaction_id=pg_current_xact_id()) THEN RAISE EXCEPTION 'REVIEW_HEAD_PROMOTION'; END IF;
 END IF;
 NEW.updated_at:=clock_timestamp();
 RETURN NEW;
END $$;
CREATE TRIGGER review_head_transition BEFORE INSERT OR UPDATE OR DELETE ON public.document_reviews FOR EACH ROW EXECUTE FUNCTION public.review_head_guard();

CREATE FUNCTION public.review_revision_complete() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM public.document_reviews h WHERE h.id=NEW.review_id AND h.organization_id=NEW.organization_id
 AND h.current_revision_id=NEW.id AND h.row_version=CASE WHEN NEW.operation='INITIALIZE' THEN 1 ELSE NEW.expected_row_version+1 END)
 THEN RAISE EXCEPTION 'REVIEW_INCOMPLETE_REVISION'; END IF;
 RETURN NEW;
END $$;
CREATE CONSTRAINT TRIGGER review_revision_complete AFTER INSERT ON public.document_review_revisions DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.review_revision_complete();

CREATE FUNCTION public.review_version_seal() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
BEGIN
 IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'INVOICE_VERSION_IMMUTABLE'; END IF;
 IF NEW.creation_transaction_id IS NOT NULL THEN RAISE EXCEPTION 'INVOICE_VERSION_GENERATED_TRANSACTION'; END IF;
 NEW.creation_transaction_id:=pg_current_xact_id();
 RETURN NEW;
END $$;
CREATE TRIGGER invoice_version_seal BEFORE INSERT OR UPDATE OR DELETE ON public.invoice_versions FOR EACH ROW EXECUTE FUNCTION public.review_version_seal();
CREATE FUNCTION public.review_line_seal() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
BEGIN
 IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'INVOICE_LINE_IMMUTABLE'; END IF;
 IF NOT EXISTS(SELECT 1 FROM public.invoice_versions v WHERE v.id=NEW.invoice_version_id AND v.organization_id=NEW.organization_id
 AND v.creation_transaction_id=pg_current_xact_id()) THEN RAISE EXCEPTION 'INVOICE_LINE_VERSION_SEALED'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER invoice_line_seal BEFORE INSERT OR UPDATE OR DELETE ON public.invoice_line_versions FOR EACH ROW EXECUTE FUNCTION public.review_line_seal();

CREATE FUNCTION public.review_fact_matches(actual jsonb,value text,name text) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path=pg_catalog AS $$
 SELECT CASE WHEN value IS NULL THEN actual='null'::jsonb
 WHEN name IN ('subtotal','tax','total','discount','freight','other_charges','taxable_value','cgst','sgst','igst','cess','rounding','quantity','unit_price','tax_rate')
 THEN jsonb_typeof(actual)='number' AND (actual#>>'{}')::numeric=value::numeric
 ELSE actual#>>'{}'=value END
$$;

CREATE FUNCTION public.review_promotion_guard() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE head public.document_reviews; r public.document_review_revisions; i public.invoices; v public.invoice_versions;
 prior public.invoice_versions; audit public.audit_events; h record; mapped jsonb; line jsonb; actual public.invoice_line_versions; ordinal integer:=0;
BEGIN
 IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'PROMOTION_HISTORY_IMMUTABLE'; END IF;
 IF NEW.creation_transaction_id IS NOT NULL OR NEW.request_sha256 IS NOT NULL OR NEW.initial_association IS NOT NULL THEN RAISE EXCEPTION 'PROMOTION_GENERATED_PROVENANCE'; END IF;
 SELECT * INTO head FROM public.document_reviews WHERE id=NEW.review_id AND organization_id=NEW.organization_id AND document_id=NEW.document_id FOR UPDATE;
 SELECT * INTO r FROM public.document_review_revisions WHERE id=NEW.review_revision_id AND review_id=head.id AND organization_id=NEW.organization_id;
 IF r.id IS NULL OR head.current_revision_id<>r.id OR head.row_version<>NEW.expected_row_version THEN RAISE EXCEPTION 'PROMOTION_REVIEW_STATE'; END IF;
 PERFORM public.review_authorize(NEW.organization_id,NEW.actor_user_id,NEW.membership_id,
  ARRAY['document.read','invoice.correct'],(r.snapshot->>'legal_entity_id')::uuid);
 IF head.invoice_id IS NOT NULL AND head.invoice_id<>NEW.invoice_id THEN RAISE EXCEPTION 'PROMOTION_FIXED_INVOICE'; END IF;
 IF r.snapshot->>'target_invoice_id' IS NULL AND head.invoice_id IS NULL THEN
  PERFORM public.review_authorize(NEW.organization_id,NEW.actor_user_id,NEW.membership_id,ARRAY['invoice.create']);
 ELSE
  PERFORM public.review_authorize(NEW.organization_id,NEW.actor_user_id,NEW.membership_id,ARRAY['invoice.read']);
  IF NEW.invoice_id IS DISTINCT FROM coalesce(head.invoice_id,(r.snapshot->>'target_invoice_id')::uuid) THEN RAISE EXCEPTION 'PROMOTION_TARGET'; END IF;
 END IF;
 IF public.review_released(NEW.document_id,NEW.organization_id) IS NOT TRUE
 OR (public.review_readiness(r.snapshot,(SELECT code FROM public.document_understanding_attempts WHERE run_id=r.source_attempt_id AND organization_id=r.organization_id))->>'ready')::boolean IS NOT TRUE
 THEN RAISE EXCEPTION 'PROMOTION_NOT_READY'; END IF;
 SELECT * INTO i FROM public.invoices WHERE id=NEW.invoice_id AND organization_id=NEW.organization_id FOR UPDATE;
 SELECT * INTO v FROM public.invoice_versions WHERE id=NEW.invoice_version_id AND invoice_id=i.id AND organization_id=NEW.organization_id;
 IF i.id IS NULL OR v.id IS NULL OR v.creation_transaction_id IS DISTINCT FROM pg_current_xact_id()
 OR v.source_review_revision_id IS DISTINCT FROM r.id OR v.origin<>'PROMOTION' OR v.created_by_user_id IS DISTINCT FROM NEW.actor_user_id
 OR v.created_by_actor_type<>'HUMAN' OR v.reason IS DISTINCT FROM NEW.reason
 OR v.vendor_id IS DISTINCT FROM (r.snapshot->>'vendor_id')::uuid OR i.legal_entity_id IS DISTINCT FROM (r.snapshot->>'legal_entity_id')::uuid
 OR v.supersedes_version_id IS DISTINCT FROM NEW.predecessor_version_id THEN RAISE EXCEPTION 'PROMOTION_VERSION_SCOPE'; END IF;
 IF NEW.predecessor_version_id IS NULL THEN
  IF v.version_number<>1 OR i.current_version_id IS NOT NULL OR i.row_version<>1 OR NEW.expected_invoice_row_version IS NOT NULL
   OR i.status<>'NEEDS_REVIEW' OR r.snapshot->>'target_invoice_id' IS NOT NULL OR head.invoice_id IS NOT NULL
  THEN RAISE EXCEPTION 'PROMOTION_INITIAL_VERSION'; END IF;
 ELSE
  SELECT * INTO prior FROM public.invoice_versions WHERE id=NEW.predecessor_version_id AND invoice_id=i.id AND organization_id=NEW.organization_id;
  IF prior.id IS NULL OR i.current_version_id IS DISTINCT FROM prior.id OR i.row_version IS DISTINCT FROM NEW.expected_invoice_row_version
   OR v.version_number<>prior.version_number+1 OR r.baseline_version_id IS DISTINCT FROM prior.id
   OR i.status NOT IN ('NEEDS_REVIEW','VALIDATION_REQUIRED','VALIDATED') THEN RAISE EXCEPTION 'PROMOTION_BASELINE'; END IF;
 END IF;
 FOR h IN SELECT key,value FROM jsonb_each_text(public.review_header_columns()) LOOP
  IF public.review_fact_matches(to_jsonb(v)->h.value,r.snapshot->'headers'->h.key->>'value',h.key) IS NOT TRUE THEN RAISE EXCEPTION 'PROMOTION_HEADER_MAPPING'; END IF;
 END LOOP;
 IF jsonb_typeof(NEW.line_mapping)<>'array' OR jsonb_array_length(NEW.line_mapping)>200 THEN RAISE EXCEPTION 'PROMOTION_LINE_MAPPING'; END IF;
 FOR line IN SELECT value FROM jsonb_array_elements(r.snapshot->'lines') WHERE value->>'disposition'='INCLUDED' LOOP
  ordinal:=ordinal+1; mapped:=NEW.line_mapping->(ordinal-1);
  IF public.review_keys(mapped,ARRAY['review_line_id','line_version_id','position']) IS NOT TRUE OR mapped->>'review_line_id'<>line->>'id'
   OR (mapped->>'position')::integer<>ordinal THEN RAISE EXCEPTION 'PROMOTION_LINE_MAPPING'; END IF;
  SELECT * INTO actual FROM public.invoice_line_versions WHERE id=(mapped->>'line_version_id')::uuid AND invoice_version_id=v.id AND organization_id=NEW.organization_id AND line_position=ordinal;
  IF actual.id IS NULL THEN RAISE EXCEPTION 'PROMOTION_LINE_SCOPE'; END IF;
  FOR h IN SELECT key,value FROM jsonb_each_text(public.review_line_columns()) LOOP
   IF public.review_fact_matches(to_jsonb(actual)->h.value,line->'fields'->h.key->>'value',h.key) IS NOT TRUE THEN RAISE EXCEPTION 'PROMOTION_LINE_FACTS'; END IF;
  END LOOP;
 END LOOP;
 IF jsonb_array_length(NEW.line_mapping)<>ordinal OR (SELECT count(*) FROM public.invoice_line_versions WHERE invoice_version_id=v.id AND organization_id=NEW.organization_id)<>ordinal
 THEN RAISE EXCEPTION 'PROMOTION_LINE_COUNT'; END IF;
 IF prior.id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM jsonb_each_text(public.review_header_columns()) fact
 WHERE to_jsonb(v)->fact.value IS DISTINCT FROM to_jsonb(prior)->fact.value)
 AND v.vendor_id=prior.vendor_id
 AND (SELECT coalesce(jsonb_agg(to_jsonb(l)-ARRAY['id','invoice_version_id','created_at'] ORDER BY line_position),'[]') FROM public.invoice_line_versions l WHERE invoice_version_id=v.id AND organization_id=NEW.organization_id)
  = (SELECT coalesce(jsonb_agg(to_jsonb(l)-ARRAY['id','invoice_version_id','created_at'] ORDER BY line_position),'[]') FROM public.invoice_line_versions l WHERE invoice_version_id=prior.id AND organization_id=NEW.organization_id)
 THEN RAISE EXCEPTION 'PROMOTION_NO_CHANGES'; END IF;
 SELECT * INTO audit FROM public.audit_events WHERE id=NEW.audit_event_id AND organization_id=NEW.organization_id;
 IF audit.id IS NULL OR audit.actor_user_id IS DISTINCT FROM NEW.actor_user_id OR audit.actor_service_identity_id IS NOT NULL OR audit.actor_employee_id IS NOT NULL
 OR audit.event_type<>'document.promoted' OR audit.entity_type<>'document_promotion' OR audit.entity_id<>NEW.id THEN RAISE EXCEPTION 'PROMOTION_AUDIT'; END IF;
 NEW.creation_transaction_id:=pg_current_xact_id(); NEW.initial_association:=head.invoice_id IS NULL;
 NEW.request_sha256:=encode(sha256(convert_to(public.review_canonical(jsonb_build_object('document_id',NEW.document_id,'actor_user_id',NEW.actor_user_id,
 'review_revision_id',NEW.review_revision_id,'expected_row_version',NEW.expected_row_version,'expected_invoice_row_version',NEW.expected_invoice_row_version,'reason',NEW.reason)),'UTF8')),'hex');
 RETURN NEW;
END $$;
CREATE TRIGGER promotion_history BEFORE INSERT OR UPDATE OR DELETE ON public.document_promotions FOR EACH ROW EXECUTE FUNCTION public.review_promotion_guard();

CREATE FUNCTION public.review_consequence_guard() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE p public.document_promotions; version_id uuid; current_version public.invoice_versions;
BEGIN
 IF TG_TABLE_NAME='document_promotions' THEN version_id:=NEW.invoice_version_id;
 ELSIF TG_TABLE_NAME='invoice_line_versions' THEN
  IF NOT EXISTS(SELECT 1 FROM public.invoice_versions v WHERE v.id=NEW.invoice_version_id
   AND v.organization_id=NEW.organization_id AND v.source_review_revision_id IS NOT NULL) THEN RETURN NEW; END IF;
  version_id:=NEW.invoice_version_id;
 ELSIF TG_TABLE_NAME='invoice_versions' THEN
  IF NEW.source_review_revision_id IS NULL THEN RETURN NEW; END IF; version_id:=NEW.id;
 ELSE
  IF NEW.current_version_id IS NOT DISTINCT FROM OLD.current_version_id THEN RETURN NEW; END IF;
  IF EXISTS(SELECT 1 FROM public.document_reviews h WHERE h.invoice_id=NEW.id AND h.organization_id=NEW.organization_id) THEN
   SELECT * INTO current_version FROM public.invoice_versions WHERE id=NEW.current_version_id AND invoice_id=NEW.id AND organization_id=NEW.organization_id;
   IF current_version.id IS NULL OR current_version.creation_transaction_id IS DISTINCT FROM pg_current_xact_id()
   OR current_version.supersedes_version_id IS DISTINCT FROM OLD.current_version_id
   OR (OLD.current_version_id IS NOT NULL AND NEW.row_version<>OLD.row_version+1)
   THEN RAISE EXCEPTION 'PROMOTION_INVALID_CURRENT_POINTER'; END IF;
  END IF;
  IF NEW.current_version_id IS NOT DISTINCT FROM OLD.current_version_id OR NOT EXISTS(SELECT 1 FROM public.invoice_versions WHERE id=NEW.current_version_id AND source_review_revision_id IS NOT NULL) THEN RETURN NEW; END IF;
  version_id:=NEW.current_version_id;
 END IF;
 SELECT * INTO p FROM public.document_promotions WHERE invoice_version_id=version_id AND organization_id=NEW.organization_id;
 IF p.id IS NULL OR p.creation_transaction_id IS DISTINCT FROM pg_current_xact_id()
 OR NOT EXISTS(SELECT 1 FROM public.document_reviews h WHERE h.id=p.review_id AND h.organization_id=p.organization_id AND h.document_id=p.document_id
 AND h.invoice_id=p.invoice_id AND h.current_revision_id=p.review_revision_id AND h.row_version=p.expected_row_version+1)
 OR NOT EXISTS(SELECT 1 FROM public.invoices i WHERE i.id=p.invoice_id AND i.organization_id=p.organization_id AND i.current_version_id=p.invoice_version_id
 AND i.row_version=CASE WHEN p.predecessor_version_id IS NULL THEN 1 ELSE p.expected_invoice_row_version+1 END)
 OR NOT EXISTS(SELECT 1 FROM public.document_links l WHERE l.document_id=p.document_id AND l.invoice_id=p.invoice_id AND l.organization_id=p.organization_id
 AND l.created_by_actor_type='HUMAN' AND (l.created_by_user_id=p.actor_user_id OR NOT p.initial_association))
 THEN RAISE EXCEPTION 'PROMOTION_INCOMPLETE_CONSEQUENCE'; END IF;
 -- Receipt insertion already proves the immutable mapping's reviewed identities
 -- and facts. Recheck its exact authoritative membership after EVERY line insert,
 -- including inserts after SET CONSTRAINTS has drained the earlier events.
 IF (SELECT coalesce(jsonb_agg(jsonb_build_object('line_version_id',l.id,'position',l.line_position) ORDER BY l.line_position),'[]'::jsonb)
     FROM public.invoice_line_versions l WHERE l.invoice_version_id=p.invoice_version_id AND l.organization_id=p.organization_id)
 IS DISTINCT FROM (SELECT coalesce(jsonb_agg(m.value-'review_line_id' ORDER BY m.ordinality),'[]'::jsonb)
     FROM jsonb_array_elements(p.line_mapping) WITH ORDINALITY m(value,ordinality))
 THEN RAISE EXCEPTION 'PROMOTION_INCOMPLETE_LINES'; END IF;
 RETURN NEW;
END $$;
CREATE CONSTRAINT TRIGGER promotion_complete AFTER INSERT ON public.document_promotions DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.review_consequence_guard();
CREATE CONSTRAINT TRIGGER review_version_complete AFTER INSERT ON public.invoice_versions DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.review_consequence_guard();
CREATE CONSTRAINT TRIGGER review_line_complete AFTER INSERT ON public.invoice_line_versions DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.review_consequence_guard();
CREATE CONSTRAINT TRIGGER review_invoice_pointer AFTER UPDATE ON public.invoices DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.review_consequence_guard();

CREATE FUNCTION public.review_document_link_guard() RETURNS trigger
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SET search_path=pg_catalog,public,pg_temp AS $$
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended('intake-document:'||NEW.organization_id::text||':'||NEW.document_id::text,0));
 IF NOT EXISTS(SELECT 1 FROM public.documents WHERE id=NEW.document_id AND organization_id=NEW.organization_id) THEN RAISE EXCEPTION 'INTAKE_DOCUMENT_UNAVAILABLE'; END IF;
 IF EXISTS(SELECT 1 FROM public.document_content_identities WHERE document_id=NEW.document_id AND organization_id=NEW.organization_id) THEN
  IF public.review_released(NEW.document_id,NEW.organization_id) IS NOT TRUE THEN RAISE EXCEPTION 'INTAKE_QUARANTINED'; END IF;
  PERFORM public.review_runtime();
  IF NOT EXISTS(SELECT 1 FROM public.document_promotions p JOIN public.invoice_versions v ON v.id=p.invoice_version_id AND v.organization_id=p.organization_id
   WHERE p.document_id=NEW.document_id AND p.organization_id=NEW.organization_id AND p.invoice_id=NEW.invoice_id
   AND p.creation_transaction_id=pg_current_xact_id() AND v.creation_transaction_id=pg_current_xact_id()
   AND NEW.created_by_actor_type='HUMAN' AND NEW.created_by_user_id=p.actor_user_id)
  THEN RAISE EXCEPTION 'REVIEW_CANONICAL_LINK_AUTHORITY'; END IF;
 END IF;
 RETURN NEW;
END $$;
DROP TRIGGER intake_quarantine_link ON public.document_links;
CREATE TRIGGER intake_quarantine_link BEFORE INSERT ON public.document_links FOR EACH ROW EXECUTE FUNCTION public.review_document_link_guard();

CREATE FUNCTION public.review_value_problem(name text,v jsonb,is_line boolean) RETURNS text
LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE SET search_path=pg_catalog AS $$
DECLARE value text:=v->>'value'; amount numeric; scale integer; precision integer; bound integer;
BEGIN
 IF v->>'state'<>'RESOLVED' THEN RETURN NULL; END IF;
 IF name IN ('subtotal','tax','total','discount','freight','other_charges','taxable_value','cgst','sgst','igst','cess','rounding','quantity','unit_price','tax_rate') THEN
  scale:=CASE WHEN name IN ('quantity','unit_price','tax_rate') THEN 6 ELSE 2 END;
  precision:=CASE WHEN scale=6 THEN 20 ELSE 18 END;
  IF value !~ '^[+-]?[0-9]+(\.[0-9]+)?$' THEN RETURN 'INVALID_DECIMAL'; END IF;
  amount:=value::numeric;
  IF amount<>round(amount,scale) OR abs(amount)>=power(10::numeric,precision-scale) THEN RETURN 'UNREPRESENTABLE_DECIMAL'; END IF;
  IF NOT is_line AND name IN ('subtotal','tax','total') AND amount<0 THEN RETURN 'NEGATIVE_AMOUNT'; END IF;
 ELSIF name IN ('invoice_date','due_date') AND NOT is_line THEN
  IF value !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN RETURN 'INVALID_DATE'; END IF;
  PERFORM value::date;
 ELSIF name='currency' AND NOT is_line THEN
  IF value !~ '^[A-Z]{3}$' THEN RETURN 'INVALID_CURRENCY'; END IF;
 ELSE
  bound:=CASE WHEN is_line THEN CASE name WHEN 'description' THEN 2000 WHEN 'item_reference' THEN 255 WHEN 'hsn_sac' THEN 32 WHEN 'unit' THEN 64 ELSE 400 END
    ELSE CASE WHEN name IN ('invoice_number','supplier_gstin','buyer_gstin') THEN 128 ELSE 400 END END;
  IF length(value)>bound THEN RETURN 'VALUE_TOO_LONG'; END IF;
 END IF;
 RETURN NULL;
EXCEPTION WHEN invalid_datetime_format OR datetime_field_overflow OR numeric_value_out_of_range THEN RETURN 'INVALID_VALUE';
END $$;

CREATE FUNCTION public.review_readiness(s jsonb,source_code text) RETURNS jsonb
LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE problems jsonb:='[]'; optional jsonb:='[]'; h record; line jsonb; code text; arithmetic text:='NOT_DETERMINISTICALLY_VERIFIED';
BEGIN
 IF s->>'classification'<>'INVOICE' THEN problems:=problems||'"CLASSIFICATION_NOT_INVOICE"'; END IF;
 IF s->'multiple_invoices'='true'::jsonb OR source_code='MULTIPLE_DOCUMENTS' THEN problems:=problems||'"MULTIPLE_INVOICES"'; END IF;
 IF s->'source_complete'<>'true'::jsonb OR source_code='RESOURCE_LIMIT' THEN problems:=problems||'"SOURCE_INCOMPLETE"'; END IF;
 IF s->>'vendor_id' IS NULL THEN problems:=problems||'"VENDOR_REQUIRED"'; END IF;
 FOR h IN SELECT key,value FROM jsonb_each(s->'headers') LOOP
  IF h.key IN ('vendor_name','invoice_number','invoice_date','currency','total') AND h.value->>'state'<>'RESOLVED' THEN
   problems:=problems||to_jsonb('REQUIRED_'||upper(h.key));
  ELSIF h.value->>'state'<>'RESOLVED' THEN optional:=optional||to_jsonb('header.'||h.key); END IF;
  code:=public.review_value_problem(h.key,h.value,false);
  IF code IS NOT NULL THEN problems:=problems||to_jsonb('header.'||h.key||':'||code); END IF;
 END LOOP;
 FOR line IN SELECT value FROM jsonb_array_elements(s->'lines') LOOP
  IF line->>'disposition'='UNRESOLVED' THEN problems:=problems||'"UNRESOLVED_MACHINE_LINE"'; END IF;
  IF line->>'disposition'<>'INCLUDED' THEN CONTINUE; END IF;
  IF NOT EXISTS(SELECT 1 FROM jsonb_each(line->'fields') f WHERE f.value->>'state'='RESOLVED')
  THEN problems:=problems||to_jsonb('line.'||(line->>'id')||':'||'EMPTY_LINE'); END IF;
  FOR h IN SELECT key,value FROM jsonb_each(line->'fields') LOOP
   IF h.value->>'state'<>'RESOLVED' THEN optional:=optional||to_jsonb('line.'||(line->>'id')||'.'||h.key); END IF;
   IF h.key IN ('quantity','unit_price','discount','taxable_value','tax_rate','tax','total') AND h.value->>'state' IN ('UNREADABLE','AMBIGUOUS','CONFLICTING','NEEDS_REVIEW')
   THEN problems:=problems||to_jsonb('line.'||(line->>'id')||'.'||h.key||':'||'FINANCIAL_REVIEW_REQUIRED'); END IF;
   code:=public.review_value_problem(h.key,h.value,true);
   IF code IS NOT NULL THEN problems:=problems||to_jsonb('line.'||(line->>'id')||'.'||h.key||':'||code); END IF;
  END LOOP;
 END LOOP;
 -- The simple rule is structurally applicable only when all its operands are
 -- resolved and the complete review records NO other amount components. Never
 -- infer how printed adjustments compose or replace the printed total.
 IF s->'source_complete'='true'::jsonb AND s->'headers'->'subtotal'->>'state'='RESOLVED'
 AND s->'headers'->'tax'->>'state'='RESOLVED' AND s->'headers'->'total'->>'state'='RESOLVED'
 AND NOT EXISTS(SELECT 1 FROM jsonb_each(s->'headers') a WHERE a.key IN
  ('discount','freight','other_charges','rounding','taxable_value','cgst','sgst','igst','cess')
  AND a.value->>'state'<>'MISSING')
 AND public.review_value_problem('subtotal',s->'headers'->'subtotal',false) IS NULL
 AND public.review_value_problem('tax',s->'headers'->'tax',false) IS NULL
 AND public.review_value_problem('total',s->'headers'->'total',false) IS NULL THEN
  IF (s->'headers'->'subtotal'->>'value')::numeric+(s->'headers'->'tax'->>'value')::numeric=(s->'headers'->'total'->>'value')::numeric THEN arithmetic:='SUBTOTAL_PLUS_TAX_VERIFIED';
  ELSE arithmetic:='SUBTOTAL_PLUS_TAX_FAILED';problems:=problems||'"AMOUNT_COMPONENTS_MISMATCH"'; END IF;
 END IF;
 RETURN jsonb_build_object('ready',jsonb_array_length(problems)=0,'blockers',problems,'unresolved_optional',optional,'amount_consistency',arithmetic);
END $$;

DO $functions$ DECLARE p regprocedure; BEGIN
 FOR p IN SELECT oid::regprocedure FROM pg_proc WHERE pronamespace='public'::regnamespace AND proname LIKE 'review_%' LOOP
  EXECUTE format('ALTER FUNCTION %s OWNER TO ap_employee_migration',p);
  EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',p);
  EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO ap_employee_user',p);
 END LOOP;
END $functions$;
