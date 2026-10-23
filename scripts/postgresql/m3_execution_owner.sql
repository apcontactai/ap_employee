-- One-time cluster administration, connected to the intended application DB:
-- psql -X -W -U postgres -d DB -v application_database=DB -f this_file
-- No credentials in this script. Run before corrected 0025, never from Alembic.
\set ON_ERROR_STOP on
\if :{?application_database}
\else
\echo 'application_database is required'
SELECT 1/0;
\endif
SELECT current_database()=:'application_database' AS correct_database \gset
\if :correct_database
\else
SELECT 1/0;
\endif
BEGIN;
DO $owner_setup$
DECLARE execution_oid oid;
BEGIN
  IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='ap_employee_execution_owner') THEN
    CREATE ROLE ap_employee_execution_owner NOLOGIN NOINHERIT NOSUPERUSER
      NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
  END IF;
  SELECT oid INTO execution_oid FROM pg_roles WHERE rolname='ap_employee_execution_owner'
    AND NOT rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb
    AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls;
  IF execution_oid IS NULL OR EXISTS(SELECT 1 FROM pg_auth_members WHERE member=execution_oid)
    OR EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member
      WHERE m.roleid=execution_oid AND (r.rolname<>'ap_employee_migration' OR m.admin_option OR m.inherit_option OR NOT m.set_option))
    OR EXISTS(SELECT 1 FROM pg_namespace WHERE nspowner=execution_oid)
    OR EXISTS(SELECT 1 FROM pg_database WHERE datdba=execution_oid)
    OR EXISTS(SELECT 1 FROM pg_class WHERE relowner=execution_oid)
    OR EXISTS(SELECT 1 FROM pg_proc WHERE proowner=execution_oid)
    OR has_schema_privilege(execution_oid,'public','CREATE')
    OR EXISTS(SELECT 1 FROM pg_class c,LATERAL aclexplode(c.relacl) a WHERE a.grantee=execution_oid)
    OR EXISTS(SELECT 1 FROM pg_attribute c,LATERAL aclexplode(c.attacl) a WHERE a.grantee=execution_oid)
    OR EXISTS(SELECT 1 FROM pg_namespace n,LATERAL aclexplode(n.nspacl) a WHERE a.grantee=execution_oid)
    OR EXISTS(SELECT 1 FROM pg_default_acl d,LATERAL aclexplode(d.defaclacl) a WHERE a.grantee=execution_oid)
    OR EXISTS(SELECT 1 FROM pg_database d,LATERAL aclexplode(d.datacl) a WHERE a.grantee=execution_oid)
    OR EXISTS(SELECT 1 FROM pg_proc p,LATERAL aclexplode(p.proacl) a WHERE a.grantee=execution_oid)
    THEN RAISE EXCEPTION 'Execution owner is contaminated or already has installed execution authority'; END IF;
  IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='ap_employee_migration' AND rolcanlogin
    AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls)
    THEN RAISE EXCEPTION 'Restricted migration principal required'; END IF;
END $owner_setup$;
GRANT ap_employee_execution_owner TO ap_employee_migration WITH ADMIN FALSE, INHERIT FALSE, SET TRUE;
COMMIT;
