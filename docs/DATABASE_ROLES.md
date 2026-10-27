# Database role setup

M1.6 separates the normal application connection from Alembic authority:

- `DATABASE_URL` authenticates as the restricted runtime role (`ap_employee_user`).
- `MIGRATION_DATABASE_URL` authenticates as the dedicated schema/migration role (`ap_employee_migration`).
- Alembic requires `MIGRATION_DATABASE_URL` and never falls back to `DATABASE_URL`.

The repository does not create or modify PostgreSQL roles automatically. The
administrator-reviewed template at
`scripts/postgresql/m1_6_database_roles.sql` prepares the intended topology,
but it must not be run as part of application startup, tests, or Alembic.

## Current migration target boundary (0032 repair)

Online Alembic requires explicit process `MIGRATION_TARGET_MODE=TEST` or
`PRIMARY` and `MIGRATION_DATABASE_URL`. It never reads its online target from
cached application settings or dotenv. TEST is fixed to loopback:5433 /
`ap_employee_test` and the migration role; Alembic validates its own physical
connection read-only before any hook/version DDL, then uses that same physical
connection. PRIMARY additionally requires deliberately bound target, starting
revision and destination confirmation. PRIMARY mode was not used during repair
implementation; the later explicitly authorized production deployment used it
successfully on 27 October 2026.

Primary is postgres-owned at `0032_review_runtime_authority`. The independently
accepted repair is committed/pushed, deployed, post-deployment verified and CLOSED.
The restricted runtime read-only guard smoke passed. Database/schema ownership,
roles, memberships, grants, RLS, policies and application data were unchanged.
Both owner profiles remain validated; the authority incident is resolved.
Slice 5 is PAUSED / READY TO RESUME AS 0033 after state-sync closure and separate
authorization. Use
`scripts/run_authority_repair_tests.py` and `scripts/run_test_migration.py` for
fresh sanitized TEST subprocesses with all seven identities live-verified.
See [PRIMARY_AUTHORITY_REMEDIATION.md](PRIMARY_AUTHORITY_REMEDIATION.md) for the
required configuration, two owner profiles, downgrade consequence and evidence.
Historical administrative procedures below are not an authorization to deploy.

## Manual administrative procedure

1. Back up the intended database and verify its identity, current Alembic
   revision, existing owners, grants, and role memberships. Before the
   primary-local M1.6 procedure described below, its verified starting revision
   was `0012_legal_entity_authority`; do not assume that historical starting
   point for another environment.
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
9. Only after the appropriate separate authorization and checks, use the explicit
   guarded migration mode/configuration documented above. TEST uses the fresh
   subprocess helper; PRIMARY additionally binds target, expected starting
   revision and intended destination through deliberate confirmation. A URL
   alone never authorizes migration. This historical procedure is not permission
   to migrate primary or run application validation now.

`FORCE ROW LEVEL SECURITY` remains part of migration `0013`. The migration
owner is also non-superuser/non-`BYPASSRLS`; ownership separation does not
replace the transaction-local `app.current_organization_id` policy context or
application authorization.

## Completed primary-local M1 validation

The M1.6 administrative procedure and the `0013_postgresql_tenant_rls`
migration have been completed and validated on the primary local development
database. This is local validation evidence, not a claim of production
deployment readiness.

The completed checks established:

- all 27 public tables, including `alembic_version`, are owned by the migration
  role;
- the runtime role has public-schema `USAGE` but not `CREATE`, is not a member
  of the migration role, and is neither superuser nor `BYPASSRLS`;
- runtime DML grants are explicitly enumerated and future migration-created
  objects receive no automatic runtime access;
- Alembic reports `0013_postgresql_tenant_rls` as the primary-local head;
- all 13 protected tables have both ENABLE and FORCE RLS and one tenant policy
  with `USING` and `WITH CHECK`; and
- a runtime `CREATE TABLE` attempt was rejected.

The guarded disposable-PostgreSQL security suite was subsequently extended to
eight tests and passed 8/8, including pooled/rollback tenant non-leakage and the
rollback-before-independent-audit-commit regression. Future environments must
repeat the administrative and catalog checks against their own intended
targets without reusing local credentials or URLs.
