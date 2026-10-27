# Primary 0031 authority remediation

Acceptance checkpoint: 2026-10-27. **Independent Astra acceptance: PASS.**
`0032_review_runtime_authority` is **ACCEPTED / NOT YET DEPLOYED**. The
TEST/PRIMARY target protections, cached-settings incident prevention and both
database-owner profiles are accepted. **Primary has NOT received 0032.**

This repair is isolated from the partial Slice 5 tree, at accepted Slice 4 commit
`b98e71216df4cb03b64b5322444a4458d96b3604` (`Complete M4 Slice 4 trusted review and
promotion`). Accepted migration and SQL sources through 0031 are frozen.

## Incident and current operational state

The accidental early deployment left primary cleanly at
`0031_trusted_review_promotion`, with database owner `postgres`. This is the
accepted incident-assessment starting state; primary was not contacted during
this implementation. Review/promotion remains inactive on primary. No worker or
service identity is provisioned or activated by this repair.

0031's `review_runtime()` required the database owner to equal
`ap_employee_migration`. That proxy conflicts with the documented infrastructure
ownership topology. The repair retains `postgres` ownership and the trusted
break-glass infrastructure boundary. Ordinary SQL cannot constrain a superuser;
the security claim is that ordinary runtime/worker identities cannot acquire
infrastructure authority.

Slice 5 remains **paused**. Its partial implementation stays in the original
worktree. Revision 0032 is reserved for this repair; Slice 5 must use 0033 when
separately resumed. This worktree contains no Slice 5 implementation.

## Migration target boundary

Online Alembic uses `app/db/migration_target.py` and never obtains its target from
cached application settings, `DATABASE_URL`, Alembic configuration URL, or dotenv.
The unused primary-shaped URL default was removed from `alembic.ini`. All
online commands require explicit process environment:

- `MIGRATION_TARGET_MODE`: exact `TEST` or `PRIMARY`, with no default.
- `MIGRATION_DATABASE_URL`: explicit psycopg URL, correct migration role, exact
  loopback host/port/database; URL query/service/options indirection is rejected.

TEST requires loopback:5433 / `ap_employee_test`, authenticating as
`ap_employee_migration`. On Alembic's own physical connection, in a read-only
transaction, the gate verifies database, session/current identity, server port,
loopback server address, PostgreSQL 17.11-compatible version, and UTF8. It runs
before `context.configure`, migration hooks or version-table creation. The same
driver connection must still be present before entering the write transaction.
Identity mismatch or reconnection aborts before migration execution. There is no
separately verified engine substituted for the actual migration connection.

The environment owns two explicit transactions on that connection. The first
commits only read-only identity/revision checks; it contains no migration or
version-table work. PostgreSQL requires a new transaction to enter READ WRITE
after those reads. The second transaction contains all Alembic operations and
version updates, commits only on success, and rolls back the complete command on
failure. Alembic recognizes that enclosing transaction rather than creating a
new per-revision commit boundary. Accepted populated downgrade-refusal tests
verify rollback across 0032 and the older protected migrations.

PRIMARY additionally requires concrete `MIGRATION_EXPECTED_REVISION` and
`MIGRATION_DESTINATION_REVISION`, plus `MIGRATION_PRIMARY_CONFIRMATION` exactly
binding `PRIMARY|host|port|database|role|starting_revision|destination_revision`.
The resolved Alembic destination must match; the physical connection must prove
the exact starting revision before mutation. A primary URL alone never
authorizes primary mode. PRIMARY parsing/gates were tested with fakes only;
**PRIMARY mode was never executed against a real database in this task**.

The incident began when importing `app.db.session` cached primary application
settings, then a test override changed the environment without changing the
cached migration URL. Clearing that cache is not the repair. Online Alembic now
has an independent, explicit target and physical-connection gate. The regression
deliberately retains the cached primary-shaped settings, then supplies TEST
configuration. A fake primary-shaped physical identity is rejected before any
write transaction or migration hook; no real primary connection occurs.

Offline SQL rendering for earlier migrations retains its established interface
and cannot connect. 0032 requires live catalog pre/postconditions and is an
online migration, not an offline deployment script.

## Supported isolated test commands

Supply all seven retained TEST credentials in the invoking process through
private configuration. Do not echo credentials or put them on a command line.
`scripts/run_authority_repair_tests.py` validates every URL and live-verifies
each identity read-only before importing pytest or mutating test state. It then
runs pytest in a fresh subprocess with a sanitized environment, fixed TEST
runtime/migration configuration, and no repository dotenv migration fallback.
The admin credential is mandatory, including suites using controlled topology
setup/restoration. Do not switch migration targets inside a Python process.

```text
python -B scripts/run_authority_repair_tests.py
python -B scripts/run_authority_repair_tests.py tests/test_review_runtime_accepted_regressions_postgresql.py -q --tb=short
python -B scripts/run_test_migration.py upgrade 0032_review_runtime_authority
python -B scripts/run_test_migration.py downgrade 0031_trusted_review_promotion
```

Use only the disposable cluster on localhost:5433, database `ap_employee_test`,
PostgreSQL 17.11 UTF8. Existing test modules containing programmatic Alembic calls
must be launched through this runner. They inherit one fixed explicit TEST
target. Direct online invocations without a mode now fail closed.

For real OCR cases, explicitly provide the existing trusted nonsecret
`DOCUMENT_UNDERSTANDING_TESSERACT`, `DOCUMENT_UNDERSTANDING_TESSDATA` and optional
`DOCUMENT_UNDERSTANDING_WSL_DISTRIBUTION` settings. These are allowlisted through
the subprocess boundary. `--real-security` starts the existing isolated WSL
S3/TLS/SSE and ClamAV harness; temporary peer credentials remain private and are
removed with the harness. It does not provision primary services.

## Function-only migration

`0032_review_runtime_authority`, parent exactly `0031_trusted_review_promotion`,
executes only `CREATE OR REPLACE FUNCTION public.review_runtime()` after read-only
preconditions. It creates no table, role, policy, trigger, column, privilege
group, business data or backfill, and transfers no ownership.

The accepted zero-argument/void signature, OID, migration owner, SECURITY INVOKER,
VOLATILE, PARALLEL UNSAFE, plpgsql language and
`search_path=pg_catalog, public, pg_temp` remain unchanged. EXECUTE is retained
for the owner and runtime only, with no PUBLIC/worker grant or grant option.

The old equality proxy becomes an explicit two-profile owner check:

- `ap_employee_migration`: LOGIN/INHERIT and no SUPERUSER, BYPASSRLS, CREATEDB,
  CREATEROLE or REPLICATION.
- `postgres`: the named LOGIN infrastructure superuser.

Every other owner fails closed. Runtime must neither own the database nor reach
its owner by role membership. All outgoing runtime SQL-role memberships and
incoming runtime memberships are forbidden. Runtime database CREATE and CREATE
on public/ap_execution are forbidden. Public remains owned by
`pg_database_owner`; ap_execution remains migration-owned. Normal PUBLIC
CONNECT/TEMPORARY and public USAGE are not misclassified as contamination.

All accepted session/current identity, privileged-role exclusion, six protected
table ownership/ENABLE/FORCE RLS, exact tenant-policy, review grant/column grant,
worker exclusion, broad runtime update/destructive exclusion, and immutable
InvoiceVersion/InvoiceLineVersion authority checks remain. The repaired guard
also checks its own owner, security metadata, path and execution ACL. No human
authorization, review validation, promotion, canonical-link or financial-history
function body is changed.

Before replacement, migration 0032 checks the accepted original body SHA256,
signature/language/security/volatility/parallel/path/owner/ACL and surrounding
role, membership, schema, table, RLS, policy and grant topology. Unexpected
original function modification aborts. Postconditions check the exact repaired
body and same identity/metadata/ACL, plus exact catalog equality for surrounding
relations, columns, policies, function bodies/metadata, schema/database ownership
and ACLs, memberships, constraints and triggers. Only the target body differs.

## Downgrade and owner-profile acceptance

Downgrade restores the frozen accepted 0031 definition and metadata. It never
requires review tables to be empty or changes/deletes review, version or line
history. **On a postgres-owned database, downgrade intentionally restores the old
review-runtime outage.** Re-upgrade restores review operation. Tests compare all
review, promotion, Invoice/version/line, canonical-link and audit rows before and
after populated downgrade/re-upgrade.

Both profiles use real restricted identities on the disposable PostgreSQL
cluster. The postgres-owned profile explicitly grants migration public CREATE,
public USAGE WITH GRANT OPTION and CONNECT, and asserts no database CREATE.
Schema/object ownership remains unchanged. Before each admin topology switch,
the actual connection proves test database, port, admin identity, version and
encoding. Each case restores the original database owner and exact database and
public-schema ACLs, including grantors and grant options. Runtime behavior never
uses the administrative connection.

The accepted Slice 4 assertions are replayed unchanged at 0032 under both owner
profiles, except the old lifecycle and postgres-as-contamination case, which are
superseded by the repair's dedicated lifecycle and contamination matrix. Exact
head assertions advance to 0032, and the legacy-row upgrade returns to
the current head. The replay asserts 0032 before and after each case. No
authority/schema equality assertion is relaxed. The older source manifest mixes
LF and CRLF checkout hashes; its historical content hashes are checked in those
representations, while the new 46-file manifest separately enforces exact raw
bytes from the clean repair checkpoint and equality with accepted Git content.

## Validation and review checkpoint

Validation results and source SHA256 values are recorded in the accompanying
`PRIMARY_AUTHORITY_REMEDIATION_VALIDATION.md`. Independent acceptance is PASS;
mechanical repository closure packages that frozen executable state with commit
message `Repair review runtime authority and migration targeting`. Closure
changes only documentation and runs lightweight checks, not another acceptance
suite. No primary connection, migration or runtime activation is part of closure.

The next operational task is **PRIMARY 0032 DEPLOYMENT PREFLIGHT**. Deployment
requires separate explicit authorization. Review/promotion on primary remains
inactive until 0032 is deployed and post-deployment verification passes. Slice 5
remains paused and may resume separately as 0033 only afterward.

## Retained independent-review qualifications

- Legacy quick-start/older runner instructions required alignment with the
  guarded fresh-process invocation; the current instructions now point to the
  accepted runner. Historical execution records remain historical evidence.
- Existing dependency warnings remain; closure changes no dependencies.
- Historical LF/CRLF differences remain; accepted raw manifests match exactly.
- Original Slice 5 preservation retains the reviewer's documented raw-snapshot
  limitation. The implementation's session-held 316-file comparison is historical
  evidence, not a newly reconstructed independent pre-repair raw snapshot.
  Closure compares its own start/end snapshot and does not broaden that claim.
