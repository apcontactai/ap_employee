-- Exact accepted 0031 function. Restores its postgres-owner outage.
CREATE OR REPLACE FUNCTION public.review_runtime() RETURNS void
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
