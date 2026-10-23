-- M3 administrative bootstrap. Run against the intended application database
-- as the PostgreSQL role administrator before migration 0023. No credentials
-- or application-object grants are managed here. Existing contamination fails.
\set ON_ERROR_STOP on

BEGIN;

DO $worker_group$
DECLARE group_oid oid;
BEGIN
    SELECT oid INTO group_oid FROM pg_roles WHERE rolname = 'ap_employee_worker';
    IF group_oid IS NULL THEN
        CREATE ROLE ap_employee_worker NOLOGIN NOINHERIT NOSUPERUSER
            NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
        SELECT oid INTO group_oid FROM pg_roles WHERE rolname = 'ap_employee_worker';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles WHERE oid=group_oid AND NOT rolsuper
        AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication
        AND NOT rolbypassrls
    ) OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member=group_oid)
       OR EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r
                  ON r.oid=m.member WHERE m.roleid=group_oid AND
                  (NOT r.rolcanlogin OR NOT r.rolinherit OR r.rolsuper
                   OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication
                   OR r.rolbypassrls OR m.admin_option
                   OR EXISTS (SELECT 1 FROM pg_database d
                              WHERE d.datname=current_database() AND d.datdba=r.oid)
                   OR has_schema_privilege(r.oid, 'public', 'CREATE')
                   OR r.rolname IN ('ap_employee_user', 'ap_employee_migration',
                                     'postgres') OR
                   (SELECT count(*) FROM pg_auth_members WHERE member=r.oid) <> 1))
       OR EXISTS (SELECT 1 FROM pg_database d
                  WHERE d.datname=current_database() AND d.datdba=group_oid)
       OR has_schema_privilege(group_oid, 'public', 'CREATE')
       OR EXISTS (SELECT 1 FROM pg_namespace WHERE nspowner=group_oid
                  AND nspname='public')
       OR EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n
                  ON n.oid=c.relnamespace WHERE n.nspname='public'
                  AND c.relowner=group_oid)
       OR EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n
                  ON n.oid=p.pronamespace WHERE n.nspname='public'
                  AND p.proowner=group_oid)
       OR EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n
                  ON n.oid=c.relnamespace, LATERAL aclexplode(c.relacl) a
                  WHERE n.nspname='public' AND a.grantee=group_oid)
       OR EXISTS (SELECT 1 FROM pg_attribute col JOIN pg_class c
                  ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,
                  LATERAL aclexplode(col.attacl) a
                  WHERE n.nspname='public' AND a.grantee=group_oid)
       OR EXISTS (SELECT 1 FROM pg_namespace n, LATERAL aclexplode(n.nspacl) a
                  WHERE n.nspname='public' AND a.grantee=group_oid)
       OR EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n
                  ON n.oid=p.pronamespace, LATERAL aclexplode(p.proacl) a
                  WHERE n.nspname='public' AND a.grantee=group_oid)
       OR EXISTS (SELECT 1 FROM pg_default_acl d,
                  LATERAL aclexplode(d.defaclacl) a WHERE a.grantee=group_oid)
       OR EXISTS (SELECT 1 FROM pg_database d,
                  LATERAL aclexplode(d.datacl) a WHERE a.grantee=group_oid
                  AND d.datname<>current_database())
       OR EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n
                  ON n.oid=c.relnamespace, LATERAL aclexplode(c.relacl) a
                  WHERE n.nspname='public' AND a.grantee=0)
       OR EXISTS (SELECT 1 FROM pg_attribute col JOIN pg_class c
                  ON c.oid=col.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace,
                  LATERAL aclexplode(col.attacl) a
                  WHERE n.nspname='public' AND a.grantee=0)
    THEN
        RAISE EXCEPTION 'Existing worker group has unexpected authority';
    END IF;
END
$worker_group$;

-- The previously provisioned test login used this same name. Retire its
-- credential while converting it to a shared privilege group.
ALTER ROLE ap_employee_worker NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB
    NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;

-- An old direct CONNECT grant is unnecessary for a NOLOGIN group.
DO $connect$
BEGIN
    EXECUTE format('REVOKE CONNECT ON DATABASE %I FROM ap_employee_worker',
                   current_database());
END
$connect$;

COMMIT;
