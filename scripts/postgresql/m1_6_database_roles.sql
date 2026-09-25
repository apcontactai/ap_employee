-- M1.6 manual PostgreSQL administration template.
--
-- Review the target database and role names before use. Run this only through
-- an approved administrative change process while connected to the intended
-- ap_employee database. Alembic and application startup do not execute it.
-- No password is set here; provision login credentials out of band.

\set ON_ERROR_STOP on

BEGIN;

DO $roles$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ap_employee_migration') THEN
        CREATE ROLE ap_employee_migration LOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ap_employee_user') THEN
        CREATE ROLE ap_employee_user LOGIN;
    END IF;
END
$roles$;

ALTER ROLE ap_employee_migration
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER ROLE ap_employee_user
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

-- Preserve each role's existing INHERIT attribute. The authority boundary is
-- explicit non-membership: runtime must not be able to SET ROLE to migration.
REVOKE ap_employee_migration FROM ap_employee_user;

GRANT CONNECT ON DATABASE ap_employee TO ap_employee_migration;
GRANT CONNECT ON DATABASE ap_employee TO ap_employee_user;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL PRIVILEGES ON SCHEMA public FROM ap_employee_user;
GRANT USAGE ON SCHEMA public TO ap_employee_user;
GRANT USAGE, CREATE ON SCHEMA public TO ap_employee_migration;

-- Normalize only the repository's known application tables. Ownership of
-- indexes and constraints follows their table. The conditional form also
-- supports a database that has not yet reached every historical revision.
DO $ownership$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'alembic_version',
        'organizations',
        'users',
        'organization_memberships',
        'legal_entities',
        'registrations',
        'membership_legal_entity_scopes',
        'external_human_identities',
        'browser_sessions',
        'oidc_login_transactions',
        'permissions',
        'roles',
        'role_permissions',
        'membership_role_assignments',
        'vendors',
        'invoices',
        'invoice_versions',
        'invoice_line_versions',
        'documents',
        'document_links',
        'invoice_validations',
        'audit_events',
        'invoice_extractions',
        'extraction_fields',
        'evidence_anchors',
        'invoice_reconciliations',
        'employees',
        'ap_work_items',
        'ap_tasks',
        'employee_actions',
        'ap_exceptions',
        'policies'
    ]
    LOOP
        IF to_regclass(format('public.%I', table_name)) IS NOT NULL THEN
            EXECUTE format(
                'ALTER TABLE public.%I OWNER TO ap_employee_migration',
                table_name
            );
        END IF;
    END LOOP;
END
$ownership$;

-- Clear historical runtime grants only on known application objects. The
-- Alembic version table remains migration-only.
REVOKE ALL PRIVILEGES ON TABLE
    public.alembic_version,
    public.organizations,
    public.users,
    public.organization_memberships,
    public.legal_entities,
    public.registrations,
    public.membership_legal_entity_scopes,
    public.external_human_identities,
    public.browser_sessions,
    public.oidc_login_transactions,
    public.permissions,
    public.roles,
    public.role_permissions,
    public.membership_role_assignments,
    public.vendors,
    public.invoices,
    public.invoice_versions,
    public.invoice_line_versions,
    public.documents,
    public.document_links,
    public.invoice_validations,
    public.audit_events,
    public.invoice_extractions,
    public.extraction_fields,
    public.evidence_anchors,
    public.invoice_reconciliations,
    public.employees,
    public.ap_work_items,
    public.ap_tasks,
    public.employee_actions,
    public.ap_exceptions,
    public.policies
FROM ap_employee_user;

-- Current application reads. Schema administration and alembic_version are
-- deliberately absent.
GRANT SELECT ON TABLE
    public.organizations,
    public.users,
    public.organization_memberships,
    public.legal_entities,
    public.registrations,
    public.membership_legal_entity_scopes,
    public.external_human_identities,
    public.browser_sessions,
    public.oidc_login_transactions,
    public.permissions,
    public.roles,
    public.role_permissions,
    public.membership_role_assignments,
    public.vendors,
    public.invoices,
    public.invoice_versions,
    public.invoice_line_versions,
    public.documents,
    public.document_links,
    public.invoice_validations,
    public.audit_events,
    public.invoice_extractions,
    public.extraction_fields,
    public.evidence_anchors,
    public.invoice_reconciliations,
    public.employees,
    public.ap_work_items,
    public.ap_tasks,
    public.employee_actions,
    public.ap_exceptions,
    public.policies
TO ap_employee_user;

-- Writes used by current runtime services and the explicit development RBAC
-- bootstrap. Provisioning-only master data stays read-only to the runtime.
GRANT INSERT ON TABLE
    public.external_human_identities,
    public.browser_sessions,
    public.oidc_login_transactions,
    public.roles,
    public.role_permissions,
    public.membership_role_assignments,
    public.vendors,
    public.invoices,
    public.invoice_versions,
    public.invoice_line_versions,
    public.documents,
    public.document_links,
    public.invoice_validations,
    public.audit_events,
    public.invoice_extractions,
    public.extraction_fields,
    public.evidence_anchors,
    public.invoice_reconciliations,
    public.employees,
    public.ap_work_items,
    public.ap_tasks,
    public.employee_actions,
    public.ap_exceptions
TO ap_employee_user;

GRANT UPDATE ON TABLE
    public.browser_sessions,
    public.oidc_login_transactions,
    public.invoices,
    public.invoice_extractions,
    public.employees,
    public.ap_work_items,
    public.ap_tasks,
    public.employee_actions,
    public.ap_exceptions
TO ap_employee_user;

GRANT DELETE ON TABLE public.oidc_login_transactions TO ap_employee_user;

-- Future tables receive no automatic runtime access. The migration that
-- introduces or changes a table must grant only its required runtime actions.
ALTER DEFAULT PRIVILEGES FOR ROLE ap_employee_migration IN SCHEMA public
    REVOKE ALL ON TABLES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE ap_employee_migration IN SCHEMA public
    REVOKE ALL ON TABLES FROM ap_employee_user;

-- Current models use application-generated UUID identifiers and no database
-- sequences. Future sequences also receive no automatic runtime access; a
-- sequence-backed migration must grant only the required sequence privileges.
ALTER DEFAULT PRIVILEGES FOR ROLE ap_employee_migration IN SCHEMA public
    REVOKE ALL ON SEQUENCES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE ap_employee_migration IN SCHEMA public
    REVOKE ALL ON SEQUENCES FROM ap_employee_user;

-- Retire the earlier local-development defaults that granted privileges on
-- objects created by postgres. New application objects belong to migrations.
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    REVOKE ALL ON TABLES FROM ap_employee_user;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    REVOKE ALL ON SEQUENCES FROM ap_employee_user;

-- Catch direct or indirect membership that would permit SET ROLE.
DO $authority_boundary$
BEGIN
    IF pg_has_role('ap_employee_user', 'ap_employee_migration', 'MEMBER') THEN
        RAISE EXCEPTION
            'ap_employee_user must not be a member of ap_employee_migration';
    END IF;
END
$authority_boundary$;

COMMIT;
