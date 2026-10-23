-- Run as PostgreSQL role administrator while connected to the intended
-- application database, after m3_worker_privilege_group.sql. Supply a fresh,
-- never-reused principal name with psql -v worker_role=NAME. Provision its
-- secret out of band. CREATE ROLE deliberately fails for an existing role.
\set ON_ERROR_STOP on
\if :{?worker_role}
\else
\echo 'worker_role psql variable is required'
SELECT 1 / 0;
\endif
\if :{?application_database}
\else
\echo 'application_database psql variable is required'
SELECT 1 / 0;
\endif

SELECT CASE WHEN current_database() = :'application_database'
            THEN 'true' ELSE 'false' END AS correct_database \gset
\if :correct_database
\else
\echo 'Connected database does not match application_database'
SELECT 1 / 0;
\endif

BEGIN;

DO $group_check$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ap_employee_worker'
                   AND NOT rolcanlogin AND NOT rolinherit AND NOT rolsuper
                   AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolbypassrls)
       OR EXISTS (SELECT 1 FROM pg_database d
                  WHERE d.datname=current_database() AND
                        d.datdba=(SELECT oid FROM pg_roles
                                  WHERE rolname='ap_employee_worker'))
       OR has_schema_privilege('ap_employee_worker', 'public', 'CREATE')
    THEN
        RAISE EXCEPTION 'Restricted worker privilege group is required';
    END IF;
END
$group_check$;

CREATE ROLE :"worker_role" LOGIN INHERIT NOSUPERUSER NOCREATEDB
    NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT ap_employee_worker TO :"worker_role";

SELECT CASE WHEN
    (SELECT count(*) FROM pg_auth_members
     WHERE member=(SELECT oid FROM pg_roles WHERE rolname=:'worker_role')) = 1
    AND EXISTS (
        SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
        WHERE m.member=(SELECT oid FROM pg_roles WHERE rolname=:'worker_role')
          AND r.rolname='ap_employee_worker' AND NOT m.admin_option
    )
    AND NOT EXISTS (
        SELECT 1 FROM pg_database d WHERE d.datname=current_database()
          AND d.datdba=(SELECT oid FROM pg_roles WHERE rolname=:'worker_role')
    )
    AND NOT has_schema_privilege(:'worker_role', 'public', 'CREATE')
    THEN 'true' ELSE 'false' END AS membership_clean \gset
\if :membership_clean
\else
\echo 'Worker login membership is not restricted'
SELECT 1 / 0;
\endif

-- CONNECT only. Migration 0023 owns all application-object grants.
GRANT CONNECT ON DATABASE :"application_database" TO :"worker_role";

COMMIT;
