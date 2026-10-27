# Primary 0031 authority remediation

Current checkpoint: 2026-10-27. **Independent Astra acceptance: PASS.**
`0032_review_runtime_authority` is **IMPLEMENTED / INDEPENDENTLY ACCEPTED /
COMMITTED AND PUSHED / DEPLOYED / POST-DEPLOYMENT VERIFIED / CLOSED**.
Primary is at **0032_review_runtime_authority**, owned by `postgres`.
The TEST/PRIMARY target protections, cached-settings incident prevention and
both database-owner profiles remain accepted.

This repair was implemented in an isolated worktree created from accepted Slice 4 commit
`b98e71216df4cb03b64b5322444a4458d96b3604` (`Complete M4 Slice 4 trusted review and
promotion`). Accepted migration and SQL sources through 0031 are frozen.

## Incident and current operational state

The accidental early deployment left primary cleanly at
`0031_trusted_review_promotion`, with database owner `postgres`. This is the
accepted historical incident-assessment starting state; primary was not contacted
during repair implementation. At that checkpoint, review/promotion was inactive.
The separately authorized deployment subsequently resolved that guard outage,
as recorded below. No worker or service identity was provisioned or activated.

0031's `review_runtime()` required the database owner to equal
`ap_employee_migration`. That proxy conflicts with the documented infrastructure
ownership topology. The repair retains `postgres` ownership and the trusted
break-glass infrastructure boundary. Ordinary SQL cannot constrain a superuser;
the security claim is that ordinary runtime/worker identities cannot acquire
infrastructure authority.

Slice 5 is **PAUSED / READY TO RESUME AS 0033** after repository state-sync closure
and separate implementation authorization. Its partial implementation stays
untouched in the original worktree. This worktree contains no Slice 5 implementation.

## Verified deployment and incident closure (2026-10-27)

Accepted repair commit `47e6f5fe7a0e663fe9a4b0d3365297f8377f22ea` was committed
and pushed before production deployment. Following the completed preflight and
explicit deployment authorization, exactly one fresh sanitized guarded PRIMARY
upgrade ran as `ap_employee_migration`, from 0031 to 0032. It returned success at
23:22:21 IST; immediate post-deployment verification passed at 23:22:25 IST on
27 October 2026. The authority incident is **RESOLVED / CLOSED**.

- Primary revision is exactly `0032_review_runtime_authority`.
- `public.review_runtime()` matches the accepted repaired body, with OID 888979,
  migration owner, exact ACL and accepted signature/security/options preserved.
- Database owner remains `postgres`; schema owners, roles, memberships,
  privileges, ENABLE/FORCE RLS, policies and surrounding catalog were unchanged.
  All nine surrounding catalog fingerprints and all 54 non-Alembic public table
  counts/data digests matched. All 13 workflow tables remained empty.
- The restricted human runtime identity passed read-only
  `SELECT public.review_runtime();`, followed by rollback. No synthetic invoice,
  review or promotion was performed. Only the function and Alembic revision
  metadata changed; no retry, downgrade, stamp or manual repair was required.
- A complete 0031 backup was taken before deployment. Its isolated restore
  passed, all 55 table counts/digests matched, and FORCE-RLS completeness was
  verified across 44 protected tables, including 15 nonempty tables. The archive
  and recovery evidence were unchanged by deployment and remain retained. Keep
  them through the approved observation/rollback period. WAL archiving/PITR is not enabled;
  recovery from this logical backup is snapshot-only.

Operator-retained evidence is identified by `PRIMARY_0032_DEPLOYMENT_VERIFIED.md`
and its `DEPLOYMENT_EVIDENCE_SHA256.json` manifest; recovery material is indexed
by `READINESS_REPORT.md`, `RECOVERY_RUNBOOK.md` and
`EVIDENCE_MANIFEST_SHA256.json`. Sensitive local paths and credential material
are not copied into this repository. These records document completed operations;
they do not authorize another deployment or restore.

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
authorizes primary mode. At the historical implementation checkpoint, PRIMARY
parsing/gates were tested with fakes only and no real PRIMARY execution occurred.
The later explicitly authorized production execution passed the accepted guard
on Alembic's own physical connection, as recorded above.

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
initial mechanical repository closure packaged that frozen executable state with
commit message `Repair review runtime authority and migration targeting`. That
closure changed only documentation and ran lightweight checks, not another
acceptance suite. No primary connection, migration or runtime activation was
part of that closure; later deployment is recorded above.

The later preflight, backup/recovery gate, separately authorized deployment and
post-deployment verification are complete. The 0031 owner-profile guard outage
is resolved without changing human authorization or financial-history controls.
Repository state sync closes the remaining documentation step; Slice 5 is ready
for a separately authorized resumption as 0033 and is not resumed here.

## Retained independent-review qualifications

- Legacy quick-start/older runner instructions required alignment with the
  guarded fresh-process invocation; the current instructions now point to the
  accepted runner. Historical execution records remain historical evidence.
- Existing dependency warnings remain; closure changes no dependencies.
- Historical LF/CRLF differences remain; accepted raw manifests match exactly.
- Original Slice 5 preservation retains the reviewer's documented raw-snapshot
  limitation. The implementation's session-held 316-file comparison is historical
  evidence, not a newly reconstructed independent pre-repair raw snapshot.
  That closure compared its own start/end snapshot and did not broaden that claim.
