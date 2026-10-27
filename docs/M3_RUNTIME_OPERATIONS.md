# M3 runtime operations and final acceptance checks

This describes the implemented runtime, using the contracts in
[ARCHITECTURE](ARCHITECTURE.md), [SECURITY_AND_AUTHORITY](SECURITY_AND_AUTHORITY.md)
and [DATABASE_ROLES](DATABASE_ROLES.md). See [CURRENT_STATE](CURRENT_STATE.md) for
acceptance/deployment status. Final independent M3 Slice 6 / M3 acceptance is PASS;
M3 is accepted and CLOSED.

Source and verified primary are both at `0027_controlled_internal_outbox`.
Primary was upgraded from 0026 on 2026-10-24 through the authorized migration role.
No primary worker LOGIN or ServiceIdentity has been provisioned, and neither
process has been launched on primary. Runtime provisioning and launch remain
separately authorized operational prerequisites. M4 is the next engineering
milestone and was not started as part of M3 closure.

## Prerequisites and configuration

Use the repository's installed Python environment. Both processes require the
reviewed 0027 objects, grants, functions and RLS policies. Startup checks object
compatibility without granting workers access to the Alembic version table.

Each process has one dedicated PostgreSQL LOGIN, one ACTIVE ServiceIdentity with
purpose `AP_WORK_ITEM_STEP`, and one organization. The LOGIN must have exactly the
accepted `ap_employee_worker` membership and restricted attributes. Its database
role name must map to that ServiceIdentity. Database authentication is authority;
configured UUIDs are assertions checked against it, not tenant authorization.

Provide secrets through secure process configuration; never put credentials in
source, shell history or logs. Both processes use these existing settings:

| Setting | Purpose/default |
|---|---|
| `WORKER_DATABASE_URL` | Required dedicated restricted worker credential |
| `WORKER_SERVICE_IDENTITY_ID` | Required expected database mapping UUID |
| `WORKER_ORGANIZATION_ID` | Required expected organization UUID |
| `WORKER_POLL_BASE_SECONDS` | Polling base, default 1 second |
| `WORKER_POLL_MAX_SECONDS` | Polling cap, default 10 seconds |
| `WORKER_POLL_JITTER_FRACTION` | Bounded jitter, default 0.1 |
| `WORKER_CONNECT_TIMEOUT_SECONDS` | Connection/pool wait, default 5 seconds |
| `WORKER_SHUTDOWN_GRACE_SECONDS` | Grace before operational query cancellation, default 30 seconds |
| `WORKER_INSTANCE_ID` | Optional diagnostic UUID; generated when absent |

Startup validates timing bounds and requires max delay >= base delay. Shared
application settings must also be valid. `DATABASE_URL` is API configuration;
neither it nor migration/admin credentials are a worker fallback. Each process
must keep migration/admin secrets out of its environment; use separate migration
configuration for the authorized schema CLI. Each process
uses its own READ COMMITTED pool, size 1 with no overflow, and fresh Sessions.
Different tenants require separate process credentials/configurations. Do not
reuse test credentials or dynamically switch a process's tenant.

## Start and stop

From the repository root, with the intended process configuration already loaded:

```text
python -m app.worker
python -m app.maintenance
```

Run these as separate processes. The worker claims already authorized due work,
commits its claim, then executes in a fresh transaction. It supports only
CHECK_DUPLICATE v1 and VALIDATE_INVOICE v1. Every next step still needs a separate
human-authorized enqueue; validation completion creates no unsupported next work.

Maintenance performs bounded rotating execution-recovery, delivery-recovery and
internal-outbox dispatch passes. Advisory locks coordinate tenant/responsibility
scans, never business authority. Outbox claim commits before fresh consumption;
protected disposition, projection, audit and acknowledgement commit atomically.
Neither process should hold a transaction while polling or sleeping.

Use Ctrl+C/SIGINT, SIGTERM, or Windows SIGBREAK as supported by the process host.
Stop prevents new claims/responsibilities. Bounded current work may finish during
the grace period; an active query can then be cancelled operationally. This creates
no AP cancellation outcome. Forced termination leaves committed claims for
database-time lease recovery. No manual lease or status rewrite is needed for an
ordinary process crash.

## Failures, restart and diagnostics

- Invalid settings exit nonzero with WORKER_CONFIGURATION_INVALID or
  MAINTENANCE_CONFIGURATION_INVALID, without raw inputs or traceback.
- Invalid identity, registry or schema fails closed with a bounded fatal event.
  Correct the authorized configuration/catalog prerequisite; never substitute an
  owner/admin credential to bypass the check.
- Database disconnects close broken Sessions, back off, reconnect and revalidate.
  Identity changes fail closed. No process exception establishes AP failure.
- Lost execution acknowledgements reconcile from committed handled/failure/
  disposition evidence. A committed success must never become technical failure
  because a response was lost.
- A committed DATABASE_OBSERVED failure includes protected outbox intent. The
  original worker may disappear; maintenance later applies the fixed disposition.
- A lost delivery acknowledgement is reconciled in a fresh transaction. Existing
  disposition/acknowledgement wins; replay does not create another projection,
  retry schedule or authoritative audit.

AP retry remains database policy: only a protected preparation 40P01 deadlock is
automatically retryable, with three total AP attempts and 30/60-second backoff.
Expired execution recovery dead-letters under current policy. Delivery has its own
three-attempt 30/60-second budget. Delivery quarantine alone does not fail AP rows,
dead-letter a Job, create an APException or authorize a new attempt.

Logs contain bounded events and diagnostic instance/Job/Run/outbox identifiers.
Health is process-local, not a persistent heartbeat or HTTP health service. The
maintenance `snapshot()` primitive reads tenant-scoped counts/ages of current
queue/outbox/undisposed evidence; it is not an administrative repair operation.
Recovery diagnostics identify the actual recovered row even when another delivery
is pending. PostgreSQL history/audit is authoritative; process logs are not.

For quarantine or integrity withholding, inspect authorized protected evidence and
escalate reconciliation. M3 has no automatic repair/unquarantine interface. Never
delete evidence, reset a delivery/AP budget, fabricate completion or create fresh
intent merely to bypass terminal history. Generic Jobs retain their accepted
database routing and never acquire controlled AP failure authority from caller
codes. Legacy direct Employee execution remains fail-closed.

## Test environment and integrated acceptance matrix

Local restricted-identity testing uses the independent PostgreSQL 17.11 UTF8
`ap_employee_test` cluster on localhost:5433. Primary is on 5432. Environment-
separated role catalogs are the durable requirement; the local port is not a
production hosting requirement. Keep all seven explicit settings, including
TEST_ADMIN_DATABASE_URL, available through secure local configuration.

Before mutating tests, verify actual database/port/encoding/session_user/current_user
for TEST_DATABASE_URL (migration), TEST_RUNTIME_DATABASE_URL (runtime), workers
A/A2/B/unmapped, and TEST_ADMIN_DATABASE_URL (postgres). All must target the same
disposable endpoint. Never substitute primary or use TEST settings for deployment.
The complete normal backend command, after this guard and safe test environment
initialization, is:

```text
python -B scripts/run_authority_repair_tests.py --real-security -q
```

Use the accepted fresh runner with all seven explicit TEST_* URLs supplied
privately in the invoking process. It verifies live identities and fixes TEST
runtime/migration configuration in a sanitized child; Alembic independently checks
its own physical connection before DDL. Provide the documented real OCR paths and
isolated service prerequisites for the full collection. Do not switch targets
after import or rely on older in-process runners to establish this boundary.
See `PRIMARY_AUTHORITY_REMEDIATION.md`; configuration-absence tests explicitly
isolate their settings. No credential file needs modification.

It uses the normal `tests` collection from pyproject.toml, including SQLite unit/API
tests and real restricted PostgreSQL tests. No exclusion/skip/deselection is allowed
for final acceptance. Reports under ignored `data/` are local validation artifacts.

The following existing/new tests provide the final matrix. Paths link to executable
assertions, not planned capabilities. Singleton checks cover the relevant intent,
Run, certificate, observation, disposition, projection and audit/acknowledgement.

| Matrix | Evidence |
|---|---|
| A–H: duplicate success/found/warning; validation pass/fail/unsupported boundary; DENIED/STALE | [Final independent-process one-step matrix](../tests/test_m3_runtime_closure_postgresql.py) |
| I–J: authoritative RETRY/DEAD_LETTER | [Real preparation deadlock and maintenance disposition tests](../tests/test_maintenance_process_postgresql.py), [failure policy/budget](../tests/test_m3_controlled_employee_failure_postgresql.py) |
| K: expired execution | `test_expired_worker_claim_is_recovered_by_a2_process` in maintenance tests |
| L–M: worker death, surviving outbox, later disposition/ack | `test_worker_failure_commit_survives_worker_exit_then_maintenance` |
| N: lost execution commit response | `test_lost_commit_ack_reconciles_durable_truth` in [worker tests](../tests/test_worker_process_postgresql.py) |
| O: lost delivery/disposition commit response | `test_lost_delivery_commit_ack_reconciles_fresh_sessions` |
| P–Q: stale execution/delivery claimants | Worker expiry/principal tests; maintenance expiry/reclaim test; [outbox fences](../tests/test_m3_internal_outbox_postgresql.py) |
| R: delivery quarantine | Maintenance budget and process-death-after-quarantine tests |
| S: tenant/identity/GUC/savepoint isolation | Worker/maintenance restrictions; outbox raw-DML/GUC tests; [RLS](../tests/test_postgresql_tenant_rls.py) |
| T: multiple workers | `test_two_independent_processes_same_identity_execute_once` |
| U: multiple maintenance processes | Explicit ready/go/PID recovery barrier and competing delivery tests, including advisory bypass |
| V: graceful stop | Worker/maintenance startup/preparation gates and real query-cancellation tests |
| W: crash/restart | Worker and maintenance `test_*process_crash_boundaries*` and lost-commit tests |
| Exact first-time RETRY/DEAD_LETTER singleton disposition | [Protected failure races](../tests/test_m3_controlled_employee_failure_postgresql.py) |
| Disposition/projection/audit/ack rollback | Outbox and maintenance failure-injection/final-fence tests |
| Admin/owner contamination and migration integrity | [Worker foundation](../tests/test_m3_controlled_employee_foundation_postgresql.py), outbox lifecycle/catalog/backfill/refusal tests |

## Primary deployment record and procedure

Primary was not connected to during final preparation. Following final independent
acceptance PASS and explicit deployment authorization, primary was verified and
successfully upgraded on 2026-10-24. The actual target was localhost:5432,
ap_employee, PostgreSQL 17.11, UTF8; session_user/current_user was
ap_employee_migration and the pre-revision was exactly 0026. The repository's
Alembic upgrade to head and immediate revision check established primary 0027.

Read-only post-verification passed for the outbox schema, five exact RLS policies,
constraints/indexes/triggers, all 31 function definitions/owners/signatures and
exact ACLs, including 12 worker entrypoints and inaccessible private helpers.
The original 22 function definitions and every preexisting row/column across 40
application tables were unchanged. Protected history had zero observations and
zero eligible backfill candidates; zero outbox events were created as expected.
No business work or evidence was fabricated for verification.

Database owner remains postgres. Migration database CREATE remained absent and
was never granted; public USAGE WITH GRANT OPTION and SET-only execution-owner
membership were preserved. Database/schema ACLs, role attributes and memberships
matched the preflight snapshot exactly, including unchanged existing database
PUBLIC CONNECT/TEMPORARY grants. No test worker LOGIN or test-specific role/
configuration artifact was found on primary. No runtime identity was provisioned
and neither process was launched. The isolated test cluster and all seven TEST_*
settings were retained unchanged.

The following source-derived procedure was used for this deployment and remains
a reference for reviewing another environment. Reverify that environment's actual
state before any separately authorized deployment; these recorded results do not
authorize runtime provisioning or launch.

1. Reverify read-only using **only**
   `get_settings().require_migration_database_url()`: actual database ap_employee,
   port 5432, UTF8, session_user/current_user ap_employee_migration and revision
   exactly 0026. Check unchanged accepted source, one head 0027 and no naming
   collisions. Review current live work and compatible undisposed observations;
   do not rely on historical row counts. Keep the unprovisioned primary processes
   stopped; determine any changed deployment/quiescence needs from actual state.
2. Confirm database owner postgres; migration ownership of existing application
   tables and ap_execution schema; migration USAGE/CREATE on public (the existing
   migration foundation); durable public USAGE WITH GRANT OPTION; and migration
   membership in execution owner with ADMIN=false, INHERIT=false, SET=true.
   Both worker group and execution owner retain their restricted NOLOGIN
   attributes. Execution owner owns no application tables and has no persistent
   CREATE on public/ap_execution, memberships or BYPASSRLS. Verify exact accepted
   0026 function/grant baseline, no unsafe PUBLIC/default grants, and no obsolete
   test LOGINs in the primary cluster.
3. **No temporary database CREATE is required by 0027.** It creates no schema or
   role. It creates a migration-owned public table and uses the existing
   ap_execution schema. The migration itself temporarily grants execution-owner
   CREATE on that schema, SETs its existing role to install functions, and revokes
   that CREATE again within the migration transaction. Do not manually re-grant
   database CREATE or weaken a catalog guard. Missing existing authority is a
   failed prerequisite requiring separate review.
4. Historical 0027 deployment used an explicitly authorized Alembic upgrade.
   This is a historical 0027 rollout record, not a current deployment instruction:
   primary is now at 0032_review_runtime_authority, still postgres-owned, after
   separately authorized deployment and successful post-verification on 27 October 2026.
   The accepted 0032 target boundary requires deliberate PRIMARY confirmation
   binding target identity, exact starting revision and intended destination.
   The 0032 preflight/deployment is complete; any future deployment requires its
   own preflight and explicit authorization;
   see `PRIMARY_AUTHORITY_REMEDIATION.md`. Do not use TEST URLs for deployment. Valid undisposed DATABASE_OBSERVED
   history receives source-verified outbox intent; disposed/diagnostic history does
   not. Contradiction intentionally aborts. On error, verify rollback/revision and
   stop; never patch accepted migration/data to force progress.
5. Read-only post-verification must establish revision exactly 0027 and preservation
   of preexisting data/statuses; migration-owned controlled_outbox with ENABLE/FORCE
   RLS, tenant FKs/checks, unique source_run_id and the accepted due/expiry indexes;
   enabled controlled_failure_outbox and controlled_outbox_immutable triggers;
   and only truthful backfilled rows (empty if there were no eligible sources).
6. Verify all 31 ap_execution functions against accepted definitions: execution-owner
   ownership, fixed `pg_catalog, ap_execution, pg_temp` search_path, VOLATILE,
   PARALLEL UNSAFE and exact reviewed definer/invoker properties. There are exactly
   12 worker-callable signatures: the existing eight plus claim_outbox(integer),
   consume_outbox(uuid,integer,uuid), recover_outbox() and outbox_status(uuid).
   Workers cannot EXECUTE internal helpers; PUBLIC has no application-function
   EXECUTE. Worker/API have no direct outbox
   DML; owner updates are restricted to reviewed delivery columns. Application
   tables remain migration-owned. Database CREATE remains absent for migration;
   public USAGE WITH GRANT OPTION remains intact; owner schema CREATE is revoked.
7. Schema deployment **does not require provisioning a primary worker LOGIN**.
   Runtime launch remains deferred until a separately authorized provisioning step
   establishes a dedicated restricted LOGIN/membership/CONNECT, distinct credential
   and matching ACTIVE ServiceIdentity for the intended organization. Neither 0027
   nor either daemon provisions these. Reverify authenticated startup and intended
   target before launch; do not create business work just for a primary smoke test.

Safe empty downgrade/re-upgrade is tested. Downgrade intentionally refuses when
outbox rows or associated protected audit evidence would be lost, including
delivered/quarantined history. Never delete history to permit downgrade; any later
forward remediation requires its own review/authorization.
