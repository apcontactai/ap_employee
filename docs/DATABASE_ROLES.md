# Database role setup

M1.6 separates the normal application connection from Alembic authority:

- `DATABASE_URL` authenticates as the restricted runtime role (`ap_employee_user`).
- `MIGRATION_DATABASE_URL` authenticates as the dedicated schema/migration role (`ap_employee_migration`).
- Alembic requires `MIGRATION_DATABASE_URL` and never falls back to `DATABASE_URL`.

The repository does not create or modify PostgreSQL roles automatically. The
administrator-reviewed template at
`scripts/postgresql/m1_6_database_roles.sql` prepares the intended topology,
but it must not be run as part of application startup, tests, or Alembic.

## Manual administrative procedure

1. Back up the intended database and verify its identity, current Alembic
   revision, existing owners, grants, and role memberships. For the current
   primary-local database, the expected starting revision remains
   `0012_legal_entity_authority`.
2. Review the SQL template against the target environment. It uses the current
   repository database and role names and explicitly enumerates all current
   application tables, including `alembic_version`, so mixed historical
   ownership can be normalized without reassigning unrelated objects.
3. Through an approved PostgreSQL administrative session, run the template
   against only the intended database. It creates login roles without
   passwords when absent; configure authentication and credentials separately
   through the deployment secret-management process.
4. Store distinct connection URLs in deployment secrets. The runtime URL must
   authenticate as `ap_employee_user`; the migration URL must authenticate as
   `ap_employee_migration`. Do not expose either URL in logs or command output.
5. Verify that the runtime role is not an owner, superuser, `BYPASSRLS`, or a
   direct/indirect member of the migration role; that it lacks public-schema
   `CREATE`; and that application tables (including `alembic_version`) are
   owned by the migration role. The template deliberately does not change the
   existing `INHERIT` attribute: `INHERIT` does not confer migration authority
   without role membership, and the template revokes and checks that
   membership separately.
6. Verify the explicit current-table DML grants and the migration role's
   default denial of runtime access for future tables. The migration that
   introduces or changes a table must deliberately grant only the runtime
   operations that table requires.
   The template also retires the earlier local `postgres` default grants so
   objects created outside the migration authority do not silently reach the
   runtime.
7. Current mapped identifiers are application-generated UUIDs, so the current
   schema has no runtime sequence requirement. Future sequences likewise
   default to no runtime access; a sequence-backed migration must grant only
   the sequence privileges its implementation requires.
8. The template intentionally does not grant `TRUNCATE`,
   `REFERENCES`, `TRIGGER`, role administration, ownership, or RLS bypass to
   the runtime.
9. Only after those checks, run Alembic with `MIGRATION_DATABASE_URL` and then
   validate the application through `DATABASE_URL`. Applying and validating
   migration `0013_postgresql_tenant_rls` on the primary-local database is a
   later manual step, not part of the repository-side M1.6 work.

`FORCE ROW LEVEL SECURITY` remains part of migration `0013`. The migration
owner is also non-superuser/non-`BYPASSRLS`; ownership separation does not
replace the transaction-local `app.current_organization_id` policy context or
application authorization.
