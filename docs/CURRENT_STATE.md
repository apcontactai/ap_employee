AI Accounts Payable Employee â€” Current Implementation State

Status: Authoritative Current-State Register
Snapshot date: 2026-10-29
Product: AI Accounts Payable Employee
Target: Final V1 â€” December 2026
Purpose: Record what the repository actually implements today, what is partial, what is broken, what is missing, and what must happen next.

Final authoritative closure checkpoint (2026-10-29): **M4 — CLOSED.**
**M4 Slice 6 independent acceptance: PASS. M4 Slice 6: ACCEPTED / CLOSED.
M4 final independent acceptance: PASS.** M3 remains CLOSED; M4 Slices 1–5
remain CLOSED. Slices 1–6 are now ACCEPTED / CLOSED. **M5 has NOT STARTED.**
The next engineering milestone is M5 — Vendor Intelligence, Duplicate & Risk
Controls, to be separately bounded in a new task. Earlier implementation,
pending, blocked and closure checkpoints below remain historical evidence;
this final checkpoint supersedes their current M4/Slice 6 status wording.

The accepted supported M4 flow converges Web, Email and authenticated Machine/API
intake through canonical submission/Document identity, structural validation and
quarantine, secure immutable storage, mandatory scan/release, durable document
understanding, classification/extraction/normalization and retained evidence,
trusted human review/correction and explicit promotion into authoritative
Invoice/InvoiceVersion truth. Processing visibility, intake history and the
attention/review workflow are operationally exposed in the authenticated frontend.
Processing does not depend on one synchronous HTTP request. Machine identities
retain no human review/promotion authority; no autonomous payment, accounting or
approval authority is introduced. No M5+ implementation is included.

Accepted Alembic source head remains **0033_supported_email_machine_intake**,
parent exactly **0032_review_runtime_authority**, with one head and no 0034.
Slice 6 needed no schema migration. Accepted migrations/SQL and authority/target
guards remain unchanged. Repository acceptance and closure do not deploy 0033,
connect to primary, provision identities, or activate any primary runtime.

Final independent acceptance evidence is retained outside Git at
`C:/Users/dell/.codex/attachments/m4_slice6_independent_review_20261029/`, notably
`INDEPENDENT_ACCEPTANCE_REPORT.md`, `backend-full.xml`, `final-tree-integrity.json`,
`database-final.json` and `service-teardown.json`. The reviewer independently
reconstructed the requirement matrix and passed the complete current tree:

- **2,852 backend cases passed; zero failures, errors, skips or deselections.**
  This is a fresh complete collection, not the earlier pre-correction run.
- **Four additional independent probes passed.**
- **53 frontend unit and 10 optimized-app Chrome browser cases passed.**
- **12 real POSIX structural cases passed.**
- Optimized production build, TypeScript and lint: **PASS**.
- Real PostgreSQL authority/concurrency/recovery and private HTTPS/SSE storage,
  ClamAV and local PDFium/Tesseract boundaries passed within the complete suite.
  Controlled browser/mailbox/issuer fixtures remain distinguished from retained
  accepted live Gmail/Auth0 qualification. Overlapping counts are not added.

All **369 reviewed source fingerprints**, index entries, exact status and binary
diffs were preserved throughout independent review; no source, test, document or
configuration edits occurred during that review. Mechanical closure first
reverified that exact 369-file tree at branch
`m4-slice6-operational-integration`, base HEAD
`6dff59b7ba860d1ec73de826aa6ca487aa783c08`, with 22 modified + 11 untracked files
and nothing staged. Closure changes only current acceptance/status documentation
and the privacy-coverage qualification; accepted executable/test/dependency
content remains unchanged. All 54 migration/SQL fingerprints and six accepted
guard sources remain intact. The full backend collection is not rerun for these
documentation-only closure edits.

Independent final teardown reverified all seven isolated TEST identities and
restored the TEST environment empty: no public/ap_execution application relations
or Alembic marker, permanent roles/settings retained. Owned temporary integration
services and ephemeral data were stopped/removed. Neither independent acceptance
nor mechanical closure connects to PostgreSQL primary or performs deployment,
primary migration, runtime/worker activation, Gmail activation, machine IdP
changes or IAM/secret provisioning. The old dirty detached checkout remains
untouched.

Non-blocking findings remain tracked, without reopening accepted M4 scope:

- Existing dependency findings: four high and one critical npm audit findings;
  unchanged dependencies/lockfiles, existing deprecation warnings and native
  Linux renderer-limit qualification. No production-readiness claim follows.
- Generic unhandled HTTP 500 responses may lack Cache-Control, Pragma and
  nosniff because the outer unhandled-error response bypasses the inner privacy
  wrapper. The independent dependency-failure probe exposed no private sentinel,
  document, credential, candidate or financial content. Normal/handled responses
  remain private. This is non-blocking privacy-header/documentation coverage debt
  for follow-up; no executable fix is included in mechanical closure.
- Retained external-provider qualification explicitly distinguishes raw checkout
  hashes from newline-only, compiled-code-identical source differences. Supported
  operating and future launch qualifications remain in force.

Independent final verdicts: **M4 SLICE 6 INDEPENDENT ACCEPTANCE: PASS;
M4 FINAL ACCEPTANCE: PASS; M4 SLICE 6: READY TO CLOSE; M4: READY TO CLOSE.**
Mechanical repository closure packages the accepted tree and these final status
updates with commit message `Complete M4 production intake and document intelligence`.

Latest implementation checkpoint (2026-10-29): **M4 Slice 6 — IMPLEMENTED /
INDEPENDENT ACCEPTANCE PENDING. M4 — INCOMPLETE.** M3 and M4 Slices 1–5
remain CLOSED. This checkpoint supersedes earlier Slice 6 NOT STARTED wording;
the accepted historical checkpoints below remain intact. No independent Slice 6
or final M4 acceptance is claimed.

Implementation started only in `D:/AI Employee/ap_employee_m4_slice6`, branch
`m4-slice6-operational-integration`, clean at accepted Slice 5 closure commit
`6dff59b7ba860d1ec73de826aa6ca487aa783c08` (also local origin/main). The original
detached dirty checkout was neither accessed nor modified during this slice.
No commit, push, merge, primary connection, deployment or primary provisioning/
worker activation occurred. All database mutation was confined to the positively
verified disposable TEST environment.

The remaining gap was operational integration: accepted web intake had no upload
surface or rediscoverable cross-channel receipt history; security, understanding,
review and promoted authority were disconnected. The authenticated `/intake`
surface now submits through the existing command, retains a same-request retry
after uncertain acknowledgement, rediscovers persisted receipts after refresh,
and connects attachment staging/security, durable understanding, bounded evidence,
the accepted trusted-review workspace and authoritative promotion receipts.
Reopened human review retains the existing authoritative Invoice link and clearly
withholds draft changes from authority. There is no localStorage/mock business
state, new editing model, automatic promotion or pipeline-control command.

Two bounded human GETs under `/intake-workflow` compose existing persisted state.
They require document.read + invoice.review, validated tenant context and current
linked-Invoice/current-review entity and target scope. Inaccessible receipts are
withheld; responses are bounded and private/no-store, including dependency/error
responses. Summary output excludes storage keys, credentials, provider details,
OCR/candidate payloads, financial amounts and mutation tokens. Attention filtering
is server-derived; network failure is never represented as no work. Existing
bounded candidate/evidence and review/promotion APIs retain their own authority.
See `M4_OPERATIONAL_INTAKE.md` for the operating and recovery contract.

No schema change was needed. Alembic remains exactly
`0033_supported_email_machine_intake`, parent `0032_review_runtime_authority`.
All 49 accepted migration/SQL and five 0033 raw SHA256 fingerprints, plus the six
accepted migration-target/session/configuration guard sources, are unchanged.
Worker purposes, SQL authority, RLS/FORCE RLS, financial version history, machine
evidence, scanning/release, leases/fencing and human concurrency/idempotency
contracts are preserved.

Full validation exposed stale global-head tests and a malformed-host startup
defect with the installed allowed SQLAlchemy 2.1.6 environment. Tests now require
exact head 0033 while retaining ancestor/schema/authority assertions. The shared
historical-data test restores its exact starting fixture revision instead of
global head, preserving 0031/0032/0033 owner-profile isolation. The only runtime
foundation change rejects whitespace/control characters in a worker URL hostname
before engine/DNS setup; the existing bounded startup error and credential-safety
tests are retained. No timeout was increased, valid worker authority changed,
dependency added, accepted migration rewritten or frozen guard modified.

Validation evidence (overlapping collections are not additive):

- Complete backend collection: **2,833 passed / 10 failed / 0 errors / 0 skipped**
  across 2,843 cases. Nine failures were stale 0032 expectations; one was the
  reproducible malformed-host startup timeout. All ten were classified and fixed.
- Final affected/corrective collection: **426 passed / 0 failed / 0 errors /
  0 skipped**. It reruns every original failed case, all changed head contracts,
  worker/maintenance processes, affected M1/M2 migrations, security/understanding
  PostgreSQL suites and historical-data owner profiles. The entire 2,843-case
  collection was not repeated after these corrections.
- Final Slice 6 focused collection: **24 passed / 0 failed / 0 errors / 0 skipped**:
  nine real PostgreSQL operational cases, three full channel seams with real
  private HTTPS/SSE storage + ClamAV + local provider, nine malformed-host
  no-engine guards and three unchanged credential-safe scanner startup cases.
  Web/email/machine sources reach canonical identity, release, durable machine
  evidence, human review, explicit promotion and authoritative versions; reopened
  review preserves existing authority. Transports/issuer discovery in these seam
  tests are controlled fixtures, not new live Gmail/Auth0 qualification.
- The full run separately passed eight real security/storage cases, two real
  Slice 5 channel/storage/scan cases, the 24-case M3 S3 selection, 51 provider/
  contract cases and 72 real-layout cases. Earlier live Gmail/Auth0 qualification
  remains accepted historical evidence; no live credentials or production routes
  were changed or requalified by Slice 6.
- **12 real POSIX spool adversarial cases**, **53 frontend library cases** and
  **10 optimized-app Chrome browser cases** pass. Browser boundaries use scoped
  synthetic APIs; PostgreSQL/provider seams establish backend correctness.
  TypeScript, ESLint and optimized Next.js build pass.
- Python AST, connection-prohibited application/worker imports, pip check,
  source/migration fingerprints, single head/exact parent, credential/artifact
  scans and diff/whitespace checks pass. Final integrity is retained outside Git.

All seven TEST identities were live-verified before mutation and at completion:
loopback:5433 / ap_employee_test / PostgreSQL 17.11 / UTF8 / exact expected roles.
Final owner is ap_employee_migration; public/ap_execution application relations
and the Alembic marker are absent. Permanent test LOGINs and all seven TEST_*
settings, including TEST_ADMIN_DATABASE_URL, remain intact. Local integration
service processes/data are disposed by the established isolated harness.

Non-blocking qualifications remain explicit: existing npm audit findings (four
high and one critical), dependency deprecation warnings, native Linux renderer
resource-limit qualification, and the distinction between synthetic browser/
transport tests and retained external-provider qualification. No dependency fix,
production-readiness declaration, primary migration/activation or M5+ work is
included. No outstanding implementation/test failure remains after corrective
validation. The unstaged, uncommitted tree is preserved for separate independent
Slice 6 and final M4 acceptance.

Latest authoritative closure checkpoint (2026-10-29): **M3 CLOSED; M4 is the
current milestone and remains INCOMPLETE. M4 Slices 1-5 are ACCEPTED / CLOSED.**

**M4 Slice 5 - Supported Email and Machine Integration Intake is independently
ACCEPTED / CLOSED.** Final independent verdict: `M4 SLICE 5 INDEPENDENT
ACCEPTANCE: PASS`; `M4 SLICE 5: READY TO CLOSE`. B1 remains CLOSED, B2 is
STRUCTURALLY CLOSED for the reviewed local Linux / native Windows NTFS operating
contract, and B3 remains CLOSED. No blocker remains for authorized Slice 5
acceptance. Both `REAL_MAILBOX_INTEGRATION_REQUIRED` and
`REAL_MACHINE_IDP_INTEGRATION_REQUIRED` are CLEARED.

The accepted review tree was on `m4-slice5-resumption-0033` at
`0e6c835ad3c95ec12ead703db29ca57be83335b9`, with accepted Slice 5 changes still
unstaged/uncommitted. Before this mechanical closure, all 358 repository source
hashes, branch, HEAD, index and status matched the final independent review
checkpoint. Source Alembic has exactly one head,
`0033_supported_email_machine_intake`, parent exactly
`0032_review_runtime_authority`. Accepted migrations/SQL through 0032, all five
current 0033 sources and migration-target guards remain unchanged by closure.

Independent acceptance includes 173 focused backend cases, 18 real POSIX cases,
123 real understanding/provider/layout cases, 49 frontend unit cases and five
browser cases, plus frontend lint/build/TypeScript and static/privacy checks.
These overlapping evidence sets are not additive totals. The original broad
run's 1,808 passes, 15 failures and 42 errors were fully classified: four stale
source-head failures plus 42 stale revision-fixture errors have 46 passing
exact-0033 review-only equivalents; all eleven OCR-configuration failures passed
unchanged with the existing required configuration. Genuine Slice 5 regressions
and unclassified outcomes are both **0**. Legacy repository `0032` expectations
remain unchanged. Existing npm findings (four high and one critical) remain
separate tracked findings; review established no new material Slice 5 exploit
path and did not treat them as acceptance blockers. Closure does not fix them.

Final independent evidence is retained unchanged at
`C:/Users/dell/.codex/attachments/m4_slice5_structural_independent_20261029/`:
`INDEPENDENT_ACCEPTANCE_REPORT.md`, `failure_classification.json` and
`final_result.json`, with the associated hash/test records. Independent review
made no primary connection, commit, push or deployment. This separately
authorized mechanical Git closure changes only current-status documentation
and records the already accepted implementation/tests without altering them.

Acceptance and repository closure are **not production deployment, production
readiness or primary activation**. The last separately verified primary
deployment remains 0032; this task does not connect to primary to recheck it,
apply 0033, provision identities, or activate workers/services. The preserved
original partial worktree remains recovery evidence. **Slice 6 is NOT STARTED.**
M4 remains INCOMPLETE until its remaining scope and final milestone acceptance
are completed. Next implementation work is M4 Slice 6, to be separately bounded
before implementation; neither Slice 6 nor M5 is begun by this closure.

This later checkpoint supersedes earlier Slice 5 BLOCKED/PENDING/unaccepted
labels below. Those checkpoints, the October 27 migration incident and its
separately authorized remediation/deployment remain historical evidence.

Historical pre-closure checkpoint (2026-10-29): **M3 CLOSED; M4 remains INCOMPLETE.**
M4 Slices 1, 2, 3 and 4 are each **ACCEPTED / CLOSED**. Authority remediation
`0032_review_runtime_authority`, parent `0031_trusted_review_promotion`, is
**IMPLEMENTED / INDEPENDENTLY ACCEPTED (Astra PASS) / COMMITTED AND PUSHED /
DEPLOYED / POST-DEPLOYMENT VERIFIED / CLOSED**. The accepted implementation is
commit `47e6f5fe7a0e663fe9a4b0d3365297f8377f22ea`; accepted main baseline
`0e6c835ad3c95ec12ead703db29ca57be83335b9` records source and verified primary at
**0032_review_runtime_authority**. This separate resumption worktree adds only
the unaccepted `0033_supported_email_machine_intake`, parent 0032;
primary has not received this migration and was not contacted here.

Historical incident: accidental early deployment left primary cleanly at 0031,
owned by postgres. Its review-runtime database-owner equality proxy rejected the
documented infrastructure-owned topology. Repair implementation and its initial
repository closure did not contact primary; preflight and deployment were later
separately authorized. On **27 October 2026**, the single guarded 0031 -> 0032
upgrade succeeded; post-deployment verification passed at **23:22:25 IST**.
The authority incident is **RESOLVED**. `public.review_runtime()` matches accepted
0032, and its read-only guard smoke passed as restricted `ap_employee_user`.
Database owner remains `postgres`; function identity/owner/ACL/properties, roles,
memberships, privileges, RLS, policies and application data were unchanged.
This is not a claim of a primary promotion or end-to-end financial workflow test.
Primary worker LOGIN / ServiceIdentity remains UNPROVISIONED; no worker process
was provisioned or activated by deployment.

A complete pre-deployment 0031 backup was created; the isolated restore drill and
FORCE-RLS completeness verification passed. Backup/recovery evidence is retained
through deployment verification and the approved observation/rollback period.
WAL archiving remains OFF: this backup is snapshot-only, with no PITR claim. See
[PRIMARY_AUTHORITY_REMEDIATION.md](PRIMARY_AUTHORITY_REMEDIATION.md) for closure
and deployment evidence.

Migration target guards now require explicit TEST/PRIMARY modes and verify
Alembic's own physical connection before mutation, independent of cached
application settings. Acceptance includes migration-owned and postgres-owned
disposable PostgreSQL test profiles. See
[PRIMARY_AUTHORITY_REMEDIATION.md](PRIMARY_AUTHORITY_REMEDIATION.md).

Slice 5 is **IMPLEMENTED / INDEPENDENT ACCEPTANCE BLOCKED; B2 STRUCTURAL REMEDIATION /
INDEPENDENT RECHECK PENDING** in the dedicated
`m4-slice5-resumption-0033` working tree. Local implementation includes the shared
service-principal canonical intake path, dedicated machine OIDC API, verified-TLS
IMAP adapter, bounded MIME subprocess, durable receipt/part/job/run history,
replay/fencing/recovery, narrow technical authority, human status APIs and minimal
/intake email UI. Migration 0033 has upgrade and protected-evidence-refusing
downgrade, parent exactly accepted 0032. Accepted 0023-0032 migration/SQL sources
and migration-target safeguards remain unchanged. Both database-owner profiles
are supported. No Slice 6 or M5+ financial functionality is added.

Real Gmail qualification **PASSED on 28 October 2026**. The
**REAL_MAILBOX_INTEGRATION_REQUIRED** prerequisite is **CLEARED** for the tested
source-retention operating contract: real verified-TLS authentication/delivery,
tenant-bound receipt/job, provider MIME, canonical quarantine/scan intent,
restart/replay and retained source passed on isolated TEST only. No financial
consequence occurred. TEST was restored clean; the Gmail message remains retained.
See [M4_GMAIL_QUALIFICATION.md](M4_GMAIL_QUALIFICATION.md).

Real Auth0 client-credentials machine qualification also **PASSED on 28 October
2026**. **REAL_MACHINE_IDP_INTEGRATION_REQUIRED is CLEARED**: live HTTPS
issuance/discovery/JWKS verification, exact issuer/audience/validated-subject
binding, actual machine HTTP intake, canonical quarantine/scan intent, replay,
conflict, wrong-tenant/receipt isolation and TEST-side revocation passed. No human
identity or financial consequence occurred. TEST was restored clean; provider
credentials were unchanged. See [M4_AUTH0_QUALIFICATION.md](M4_AUTH0_QUALIFICATION.md).

Both external prerequisites remain **CLEARED**. Independent review CLOSED B1 and
B3, but a fresh post-validation POSIX attack independently rejected the v2 B2
lock-file/reusable-path design. The structural replacement uses generation-specific
directory objects, directory-bound leases and pinned IO/deletion; child lock
filenames have no deletion authority. Review/acceptance remains BLOCKED pending
fresh independent recheck. See
[M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md](M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md).
Final v3 validation: 12 real POSIX adversarial cases and 173 affected backend
cases passed, including B1/B3 preservation under both owner profiles. Final-hash
targeted real Gmail requalification PASSED on the retained source without new
delivery/deletion; restart cleanup preserved durable truth and recovery/replay
produced one canonical consequence. Auth0/shared canonical sources are unchanged
and no live Auth0 rerun occurred. TEST was restored empty; primary was not contacted.
The earlier B1/B2/B3 and v2 reports are historical checkpoints, not acceptance.
No commit, push or deployment is authorized. Primary is not contacted.
Slice 5 is not accepted or closed; M4 remains incomplete. See
[M4_INTAKE_CHANNEL_OPERATIONS.md](M4_INTAKE_CHANNEL_OPERATIONS.md) and
[M4_INTAKE_CHANNEL_EVIDENCE.md](M4_INTAKE_CHANNEL_EVIDENCE.md).

The original interrupted tree remains unchanged and detached at the accepted
Slice 4 checkpoint as recovery evidence. The resumption tree remains unstaged,
uncommitted and unpushed. Primary remains at separately accepted/verified 0032;
it was not connected to or mutated during Slice 5 work, and 0033 deployment is
not authorized. The earlier reconciliation record is historical:
[M4_SLICE5_RECONCILIATION.md](M4_SLICE5_RECONCILIATION.md).
Slice 6 is not started. Both owner profiles, TEST/PRIMARY target protections and
cached-settings incident prevention are independently accepted.
Review qualifications (legacy runner guidance, dependency warnings, historical
line endings and the original-tree raw-snapshot limitation) are retained in
`PRIMARY_AUTHORITY_REMEDIATION.md`. Historical entries below retain their status
at the time recorded.

1. Purpose of This Document

This document answers:

What actually exists today?

It does not define the desired product.

Use:

FINAL_V1_PRODUCT_SPEC.md

for WHAT Final V1 must become.

Use:

ARCHITECTURE.md

for HOW Final V1 is intended to work.

Use:

SECURITY_AND_AUTHORITY.md

for WHO/WHAT may do what and under which controls.

Use this document for:

DONE
PARTIAL
BROKEN
MISSING
CURRENT BLOCKERS
KNOWN DEBT
NEXT IMPLEMENTATION PRIORITY
2. Source-of-Truth Hierarchy

When determining current implementation status:

actual current source code;
database schema and Alembic migrations;
tests as evidence of verification;
frontend/backend wiring;
documentation.

Existing documentation may be stale.

A model, enum, route, test, interface, comment or placeholder does not prove that a capability is implemented end-to-end.

3. Status Definitions
DONE

Implemented end-to-end for its current intended scope and not known to be materially broken.

PARTIAL

Meaningful implementation exists, but important behavior, integration, safety, depth or verification is incomplete.

BROKEN

Implementation exists but contains a confirmed defect, unsafe behavior, contradictory architecture, unreachable path or other issue preventing it from being trusted.

MISSING

Required capability is not meaningfully implemented.

MUST BUILD

Required for Final V1.

CAN WAIT

Useful but legitimately outside the locked Final V1 or unnecessary for current implementation milestones.

4. Current Overall Assessment

The repository is a prototype/foundation, not yet a production AI Accounts Payable Employee.

Important foundations already exist:

FastAPI backend;
PostgreSQL/SQLAlchemy/Alembic structure;
organization-scoped domain objects;
invoices;
immutable authoritative invoice versions and correction history;
vendors;
document attachment;
AI extraction;
deterministic invoice validation;
stored-invoice/extraction reconciliation;
invoice workflow;
audit-event infrastructure;
Employee/WorkItem/Task/Action concepts;
deterministic action registry;
exception concepts;
policy models;
frontend foundation.

However, Final V1 requires a major architectural evolution.

The current implementation should not be thrown away blindly, but it should also not constrain Final V1 to the prototype's current workflow.

5. Current Final V1 Completion Estimate

The repository audit's earlier estimate of approximately 14% predated completed
M1 and the accepted M2 authoritative invoice foundation. It is no longer a
current completion measure.

No replacement percentage has been assigned at this checkpoint. Most deep AP
automation, production deployment work, compliance, matching, reliable
autonomy, integrations and production UI remain incomplete or absent.

6. Backend Foundation
FastAPI Application

Status: PARTIAL

Current backend uses FastAPI and exposes routers including:

health;
vendors;
invoices.

The application foundation is useful.

However, Final V1 requires many additional production domain APIs/read models and background workflows.

Database Session Infrastructure

Status: DONE â€” basic foundation

Current implementation provides:

SQLAlchemy engine;
PostgreSQL configuration;
session factory;
session cleanup;
pool pre-ping.

This is adequate as a basic persistence foundation.

It does not imply production database security, transaction architecture or migration correctness is complete.

PostgreSQL Runtime Privileges

Status: PARTIAL / LOCAL DEVELOPMENT OPERATIONAL

The project previously encountered runtime PostgreSQL permission errors on tables including users, vendors and invoices.

During M0.3, the local application role `ap_employee_user` was granted the table, sequence and schema-usage privileges required for the existing application, and the relevant default privileges for objects created by `postgres` were configured. The immediate runtime privilege blocker was therefore resolved for local development.

During M1.1 migration validation, additional local migration authority was required: `CREATE` on schema `public` and `REFERENCES` on the existing `users` and `organizations` tables. These grants allowed the real Alembic migration path to reach `0008_identity_membership` without stamping or manually creating the M1.1 production tables.

This local privilege configuration is not the intended production security model. A dedicated migration role and a more restricted runtime application role have not yet been implemented. M1.5 now contains source migration `0013_postgresql_tenant_rls` and disposable-database PostgreSQL security tests, but that migration has not been applied to the primary local database and no disposable PostgreSQL URL was available during M1.5 validation. Production database-role separation, least privilege and executed PostgreSQL tenant-isolation/security validation therefore remain required work.

7. Authentication

Status: PARTIAL â€” production-shaped backend OIDC bearer authentication implemented in M1.3.1

Outside the explicitly gated development/testing adapter, protected backend requests now require a bearer access token. The backend independently validates the token signature and required claims against issuer discovery and JWKS, then resolves the human only through the exact ExternalHumanIdentity `(issuer, subject)` binding. Email, name, roles, groups and token organization claims do not establish identity or authority.

This establishes the backend authentication boundary only. No production identity provider is selected or configured, and the frontend still lacks production sign-in, callback/logout, secure server-managed sessions and BFF/API forwarding. See section 125.

MUST BUILD further.

8. Tenant Context

Status: PARTIAL — validated request tenant binding and M1.5 RLS source implemented

Current API dependency verifies:

path organization;
organization header;
user;
user's organization relationship.

M1.1 replaced the legacy user organization authorization relationship with active OrganizationMembership. M1.2 additionally requires explicit organization-role permissions on every current business HTTP route; see section 124.

M1.5 now binds PostgreSQL tenant context only after this active membership check succeeds. The binding uses transaction-local PostgreSQL state and is reapplied to later transactions in the same validated request Session after current service-layer commits/rollbacks. It is not derived from `User.organization_id`, an OIDC organization claim, frontend state or an unchecked organization UUID; see section 131.

This is useful development tenant-scoping behavior.

However:

production IdP/deployment configuration remains incomplete;
the complete Final V1 authority model is absent;
M1.4 legal-entity scope now protects controlled correction of invoices with a
non-null legal entity, while broader M2+ resource integration remains incomplete;
M1.5 RLS is present in source but live PostgreSQL enforcement is not yet executed/verified;
bootstrap/identity/authorization and mixed pre-tenant audit tables remain intentionally outside RLS;
additional tenant relationships introduced by later milestones must receive equivalent integrity and RLS treatment.

MUST BUILD further.

9. Authorization / RBAC

Status: PARTIAL â€” organization-scoped human RBAC implemented in M1.2

Explicit server-side role-derived permissions now protect current invoice/vendor HTTP operations. This does not establish production authentication or the complete Final V1 authority model; see section 124.

The application does not yet provide the locked Final V1 model for:

approval limits;
delegation;
segregation of duties;
Employee capabilities.

MUST BUILD.

10. Organization

Status: PARTIAL

Organization domain structure exists.

Relationships exist across multiple AP objects.

Final V1 still requires:

production legal-entity/registration administration;
production tenant/security model;
onboarding/configuration.
11. Legal Entity / Registration

Status: PARTIAL — M1.4 foundation implemented

Organization-owned LegalEntity, Registration and explicit membership-to-legal-entity scope models now exist with active/inactive lifecycle, composite tenant integrity and default-deny server-side scope evaluation. `/api/v1/me` exposes only the caller's active explicitly assigned legal-entity scope. Controlled correction now enforces explicit active scope for an invoice with a non-null legal entity; production administration and compliance integration remain missing. See sections 33 and 130.

This foundation is required for later serious GST/compliance and multi-entity AP behavior, but it does not implement those capabilities.

MUST BUILD further.

12. Users

Status: PARTIAL

User persistence exists with organization relationship and email/display name.

Production identity, memberships, roles, permissions, delegation and authority are not implemented.

13. Vendors â€” Basic CRUD

Status: PARTIAL

Current API supports:

vendor creation;
vendor listing;
vendor retrieval;
organization scoping;
duplicate-name conflict handling.

This is a useful basic foundation.

It is not the Final V1 Vendor Intelligence subsystem.

14. Vendor Intelligence

Status: MISSING / EARLY FOUNDATION ONLY

Final V1 still requires meaningful support for:

legal identity;
GSTIN/registration structure;
PAN context where appropriate;
contacts;
payment terms;
MSME/MSE status/evidence;
trusted identifiers;
vendor matching;
onboarding;
historical intelligence;
risk indicators.

MUST BUILD.

15. Trusted Vendor Bank Accounts

Status: MISSING

Current system does not implement the locked trusted-bank architecture.

Required:

trusted bank records;
restricted access;
version/history;
bank-change requests;
independent verification;
payment hold;
authorized human decision.

MUST BUILD.

16. Invoice Persistence

Status: DONE for M2 authority / PARTIAL for Final V1 lifecycle

`Invoice` is now the stable organization-owned aggregate for identity,
legal-entity ownership, lifecycle, the current-version pointer and optimistic
row version. Authoritative vendor/header/financial facts are read from the
referenced `InvoiceVersion`.

The original vendor/header/financial columns remain physically present on
`Invoice` for migration compatibility and initial creation seeding. They are no
longer authoritative for API reads, internal business logic or corrections,
and controlled corrections do not dual-write them.

17. Immutable Invoice Versions

Status: IMPLEMENTED — M2 AUTHORITATIVE INVOICE FOUNDATION

The target architecture requires:

Invoice
â†’ InvoiceVersion
â†’ InvoiceLineVersion

Migration `0014_m2_invoice_versions` implements this relationship with
tenant-safe and same-invoice constraints. Existing structurally valid invoices
received an initial version without inventing legal entities, actors, evidence
or lines.

New invoice creation atomically creates authoritative Version 1. API reads and
the current validation, duplicate, workflow-readiness, reconciliation and
Employee-action consumers resolve business facts through
`Invoice.current_version_id` without falling back to legacy invoice facts.

Authorized human corrections append a complete immutable N+1 snapshot,
preserve N, copy the current line snapshot, move the current pointer, increment
the aggregate row version once and write the success audit in one transaction.
They use strict strong `If-Match` validation and PostgreSQL row locking.

18. Invoice Line Items

Status: PARTIAL — IMMUTABLE LINE-VERSION FOUNDATION IMPLEMENTED

`InvoiceLineVersion` provides tenant-owned immutable line snapshots associated
with an authoritative invoice version. A correction copies the complete
current line snapshot into fresh N+1 rows; zero-line versions remain valid.

Current creation, correction and promotion APIs remain header-oriented; they
do not author or edit line facts. The versioned line structure and
copy-on-correction behavior satisfy the M2 foundation, while meaningful line
authoring and downstream use remain later work.

Final V1 requires authoritative line-level data for meaningful:

PO matching;
GRN matching;
GST;
TDS context;
accounting;
reconciliation.

MUST BUILD line authoring and downstream integration in later milestones.

19. Invoice Status Machine

Status: PARTIAL / LEGACY

Current centralized transitions include:

RECEIVED
PROCESSING
NEEDS_REVIEW
READY_FOR_APPROVAL
APPROVED
COMPLETED
EXCEPTION

plus legacy:

VALIDATION_REQUIRED
VALIDATED

Central transition enforcement is a useful foundation.

However, this state machine is not the locked Final V1 lifecycle architecture.

Legacy and newer states coexist.

Must be migrated deliberately rather than endlessly expanded.

20. Invoice Workflow

Status: PARTIAL / BROKEN for the broader Final V1 runtime

Current workflow supports operations such as:

processing;
review;
readiness for approval;
approval;
completion;
exception;
restart.

Confirmed problems include:

current /workflow/process behavior does not fulfill the implied full processing contract;
valid extraction may leave the invoice in PROCESSING;
legacy/new workflow semantics coexist;
workflow logic and Employee runtime are not coherently unified;
consequential transitions lack Final V1 authorization architecture.

This path should not be patched indefinitely.

It must migrate toward the target lifecycle/runtime architecture.

21. Document Attachment

Status: DONE for M2 evidence foundation / PARTIAL for Final V1 intake

The M2 Document and DocumentLink records give stored invoice evidence a
stable identity, content hash for new evidence (unprovable legacy hashes stay
NULL), source/security metadata, storage reference and tenant-safe links.
Extraction attempts refer to this evidence. Document
identity and evidence relationships are distinct from authoritative invoice
facts. Production object storage, malware scanning, classification and
multi-document intake remain later Final V1 work.

22. Production Document Storage

Status: MISSING

Current local storage architecture is not suitable for production financial documents.

MUST BUILD.

23. AP Email Intake

Status: MISSING

Final V1 requires practical email-based invoice intake.

Required future behavior includes:

connected/forwarded AP inbox;
message/thread identity;
attachment ingestion;
idempotency;
sender metadata;
reply/communication linkage.

MUST BUILD.

24. API Intake

Status: PARTIAL

Basic invoice APIs exist.

A production authenticated/idempotent external intake architecture is not complete.

25. Document Classification

Status: MISSING / NOT ESTABLISHED

The system does not yet provide the required robust classification of:

invoice;
supporting document;
non-invoice;
credit/debit document where supported;
combined submissions.

MUST BUILD.

26. AI Extraction

Status: PARTIAL

Current extraction service:

loads tenant-scoped documents;
creates extraction records;
calls an AI extraction service;
validates candidate fields;
records provider/model information;
stores extracted data;
retains error information;
avoids directly mutating authoritative invoice fields.

Each attempt is preserved independently. Candidate fields and evidence anchors
record the interpretation; downstream workflow failure does not relabel a
completed extraction as failed. AI output remains non-authoritative until an
explicit, authorized promotion creates a new InvoiceVersion.

27. AI Extraction Trust Boundary

Status: DONE as a useful current principle / PARTIAL as full architecture

Current AI output is stored separately from the authoritative invoice.

This is correct.

The immutable invoice-version foundation, candidate evidence and explicit
human promotion now exist. Human acceptance of selected candidate-covered
facts is recorded; promotion does not certify AI interpretation as correct.
The fuller Final V1 evidence and intake architecture remains incomplete.

28. Extraction Evidence

Status: DONE for M2 candidate evidence / PARTIAL for Final V1 depth

Immutable extraction attempts store candidate fields and evidence anchors,
including modeled observed/normalized values and extraction context. The
current scope is narrower than full Final V1 per-field evidence and line
coverage.

Final V1 requires much richer per-field evidence:

raw value;
normalized value;
confidence;
page;
evidence/source;
coordinates where possible;
model/provider;
extraction version.

MUST BUILD.

29. Line-Level Extraction

Status: MISSING / INSUFFICIENT

Final V1 requires robust line-item extraction.

MUST BUILD.

30. Extraction Recovery

Status: PARTIAL / MISSING MAJOR BEHAVIOR

Current invalid extraction can move an invoice toward human review.

However, Final V1 requires deliberate recovery:

primary extraction
â†’ retry/alternate strategy
â†’ normalization
â†’ trusted cross-reference
â†’ request information
â†’ human review

Temporary provider failure, business ambiguity and unsupported input need separate treatment.

MUST BUILD.

31. Confirmed Extraction State Bug

Status: RESOLVED for the M2 immutable attempt path

The former path could relabel a completed extraction FAILED after a downstream
operation such as moving the invoice to review failed. The M2 extraction
attempt path keeps the completed attempt unchanged and records downstream
failure separately.

The former behavior violated the invariant:

A completed extraction attempt remains a completed extraction attempt.

Downstream workflow failure must be represented separately.

The remaining extraction recovery and durable runtime work belongs to later
milestones.

32. Deterministic Invoice Validation

Status: PARTIAL for Final V1 depth / M2 provenance and freshness implemented

Current deterministic validation infrastructure exists and is persisted.

It provides useful separation from AI extraction.

However:

exact validation depth remains limited relative to Final V1;
multiple validation paths exist;
new validation results bind the exact source InvoiceVersion;
legacy missing provenance remains unverified rather than inferred;
authority changes make old version-bound results stale at read and workflow
gate time, without rewriting history;
persisted duplicate outcomes require a fresh duplicate query when current
clearance is needed;
the prototype Employee action planner and interpreter reject stale or
unprovable validation proof.

33. Human Review / Correction

Status: IMPLEMENTED FOR THE CURRENT M2 CORRECTION FOUNDATION

The review endpoint is a controlled complete-snapshot correction command. It
requires `invoice.correct`, server-derived human identity and strict strong
`If-Match`; locks the stable invoice; creates immutable N+1 with predecessor,
actor, reason and changed-field provenance; copies line snapshots; advances the
pointer and row version; and records version-aware audit evidence atomically.

For an invoice with a non-null `legal_entity_id`, correction requires explicit
active scope to that active same-organization legal entity. A legacy invoice
whose legal entity remains unresolved (`NULL`) retains transitional
organization-level correction authority under active membership and
`invoice.correct`; no legal entity is inferred or assigned by correction.

M2 validation and reconciliation bind their source InvoiceVersion and become
stale when correction advances authority. Current workflow gates reject stale
supporting results. Approval and later financial-result dependencies remain
separate future work.

Correction records the actor, reason and changed-field list, but the current
command does not attach a correction-specific source document or evidence
reference. Existing invoice documents remain separately linked to the invoice.

34. Current Reconciliation

Status: PARTIAL for Final V1 depth / M2 history and freshness implemented

Current reconciliation compares current authoritative `InvoiceVersion` data
against AI-extracted data.

It can identify:

match
difference
incomplete

This is useful as:

Document/Extraction â†” Invoice reconciliation

Each new run inserts a new historical row bound to the exact InvoiceVersion
and immutable extraction used. Freshness compares that source with current
authority and the observed normalized vendor name with the current vendor
name. Legacy missing provenance/input is UNVERIFIED; changed modeled input is
STALE. Latest run ordering is performed time then ID descending, and latest
does not imply CURRENT. The fuller Final V1 reconciliation subsystem remains
future work.

35. PO Matching

Status: MISSING

No production Final V1 2-way PO matching engine is implemented.

MUST BUILD.

36. GRN / Receipt Matching

Status: MISSING

No production Final V1 3-way matching architecture is implemented.

MUST BUILD.

37. Purchase Order Domain

Status: MISSING

Required:

PurchaseOrder;
POLine;
revisions;
source/integration;
tenant/legal-entity relationship.

MUST BUILD.

38. Receipt / GRN Domain

Status: MISSING

Required:

Receipt/GRN;
receipt lines;
partial receipts;
multiple receipts;
source/integration.

MUST BUILD.

39. Partial PO / Partial GRN / Partial Invoice Handling

Status: MISSING

Final V1 must not assume one PO = one GRN = one invoice.

MUST BUILD.

40. Matching Tolerances

Status: MISSING

Final V1 requires configurable/versioned:

price tolerance;
quantity tolerance;
tax tolerance;
rounding tolerance;
monetary tolerance;
freight/charge tolerance.

MUST BUILD.

41. PO / Non-PO Classification

Status: MISSING

Required controlled classification:

PO
NON_PO
AMBIGUOUS

MUST BUILD.

42. Non-PO Workflow

Status: MISSING

Final V1 requires meaningful processing of valid non-PO invoices rather than treating them as generic exceptions.

MUST BUILD.

43. Contracts

Status: MISSING

No meaningful Final V1 contract/version/matching subsystem exists.

MUST BUILD where required by supported V1 workflows.

44. Duplicate Detection

Status: PARTIAL

The Employee action layer contains a deterministic duplicate-check action.

This is useful foundation.

Final V1 requires broader signals including:

document hash;
vendor + invoice number;
GSTIN + invoice number;
IRN;
amount/date/vendor;
PO/amount;
near duplicate;
cross-channel duplicate.

It also requires evidence and graded outcomes.

45. Policy Model

Status: PARTIAL FOUNDATION

Current Policy persistence and policy enums exist.

This does not mean policies are enforced.

Final V1 requires immutable/effective-dated policy versions and actual evaluation.

46. Policy Enforcement

Status: MISSING / SECURITY-CRITICAL

Current EmployeeAction contains fields for policy/permission evaluation.

However, the action executor does not actually enforce policy/permission gates before executing handlers.

This is a major gap.

MUST BUILD before consequential Employee actions.

47. Compliance Rule Architecture

Status: MISSING

The required:

ComplianceRule
â†’ ComplianceRuleVersion
â†’ RuleEvaluation

architecture does not currently exist.

MUST BUILD.

48. GST Engine

Status: MISSING for Final V1

Current enums/models mentioning GST do not constitute a GST engine.

Required Final V1 functionality includes supported:

GST identity controls;
deterministic tax arithmetic;
CGST/SGST/IGST logic;
invoice controls;
mismatch handling;
effective-dated rules.

MUST BUILD.

49. GSTR-2B / IMS / ITC Reconciliation

Status: MISSING

No meaningful Final V1 subsystem exists.

MUST BUILD.

50. E-Invoice Controls

Status: MISSING

No production effective-dated e-invoice applicability/validation subsystem exists.

MUST BUILD.

51. TDS Engine

Status: MISSING

No production deterministic/effective-dated TDS engine exists.

MUST BUILD.

52. MSME/MSE Engine

Status: MISSING

No production MSE status/deadline/exposure subsystem exists.

MUST BUILD.

53. Fraud / Anomaly Detection

Status: MISSING / EARLY SIGNALS ONLY

Duplicate checking is one risk control, but the Final V1 anomaly subsystem does not exist.

Required signals include supported combinations of:

bank change;
unusual vendor/amount;
threshold behavior;
identity mismatch;
unusual payment terms;
historical deviations;
PO/invoice inconsistencies.

MUST BUILD.

54. Employee Persistence

Status: DONE as foundation

Current Employee model exists and supports:

organization;
Employee type;
status;
configuration.

This is a useful architectural foundation.

It is not evidence that the full AI Employee runtime is complete.

55. APWorkItem

Status: PARTIAL

Work items exist and can be associated with an AP Employee and invoice.

Useful foundation.

The current work-state architecture must be redesigned to match the locked architecture.

56. APTask

Status: PARTIAL / BROKEN FAILURE PATH

Tasks exist and support basic start/complete behavior.

Confirmed defect:

When an Employee action fails, the associated task can remain stuck in WORKING.

This creates orphaned operational state.

MUST FIX during runtime redesign.

57. EmployeeAction

Status: PARTIAL

Employee actions provide an important controlled-action foundation.

Current implementation supports:

action persistence;
pending/running/completed/failed/blocked states;
registered handlers;
input/output;
audit;
policy/permission evaluation fields.

However, actual policy/permission enforcement is missing.

58. Registered Action Allowlist

Status: DONE as architectural foundation

The current action system uses a controlled handler registry rather than allowing arbitrary AI execution.

This is a strong design direction and should be retained.

Current handlers are very limited.

59. Current Action Handlers

Status: PARTIAL

Current handlers include:

INITIAL_INVOICE_PROCESSING
CHECK_DUPLICATE
VALIDATE_INVOICE

This is proof/foundation behavior, not the Final V1 action catalog.

60. INITIAL_INVOICE_PROCESSING

Status: BROKEN / UNREACHABLE IN NORMAL FLOW

The current runner transitions a NEW work item to WORKING before planner execution.

Planner ordering means the INITIAL_INVOICE_PROCESSING action is effectively unreachable during normal execution.

The handler itself is largely scaffold/proof behavior.

This should not be preserved merely for compatibility.

61. INVESTIGATE_EXCEPTION

Status: BROKEN

The planner can propose:

INVESTIGATE_EXCEPTION

but no corresponding registered action handler exists.

Therefore the planner can deliberately select an action guaranteed to fail.

MUST FIX through runtime redesign.

62. Employee Planner

Status: PARTIAL for Final V1 runtime

Current planner is deterministic and intentionally bounded, which is a useful direction.

Remaining confirmed issues include:

missing handler for planned exception investigation;
unreachable initial processing path;
active/orphaned tasks not sufficiently incorporated;
broader runtime version/revision awareness remains incomplete.

Historical duplicate/validation actions are now checked for current proof.

Final V1 should retain deterministic workflow-first planning while redesigning these behaviors.

63. Historical Action Staleness

Status: RESOLVED for M2 duplicate/validation action proof

New completed CHECK_DUPLICATE and VALIDATE_INVOICE outputs record the source
InvoiceVersion resolved after action start commits. Legacy missing, malformed,
mismatched or stale provenance cannot satisfy the current planner or
interpreter. Validation references must match the same invoice, tenant and
source version. The persisted validation's duplicate observation must match a
fresh execution of the existing duplicate rule even when validation failed;
an old duplicate-only failure no longer suppresses validation after the
duplicate disappears. Old
EmployeeAction and APTask output remains historical; the durable runtime and
other future action dependencies remain M3 work.

64. Employee Decisioning

Status: PARTIAL / BROKEN

Current result interpretation exists for duplicate and validation actions.

Useful foundation.

Confirmed defects remain.

65. Validation Exception Type Bug

Status: BROKEN

Current validation-failure decisioning searches for an unresolved:

ExceptionType.VENDOR

but creates:

ExceptionType.SYSTEM

when absent.

Repeated validation failures can therefore create duplicate SYSTEM exceptions.

MUST FIX.

66. Exception Decision State Bug

Status: BROKEN

Current decisioning can return:

EXCEPTION
continue_processing=False

without coherently transitioning the WorkItem into an appropriate waiting/blocked/failure state.

The WorkItem may remain WORKING.

MUST FIX through authoritative runtime transitions.

67. WorkItem Completion Audit Bug

Status: BROKEN

Current work-item completion audit metadata incorrectly hardcodes:

previous_status = ACTIVE

rather than the actual previous WorkItem status.

This damages audit accuracy.

MUST FIX.

68. Employee / Invoice State Synchronization

Status: BROKEN / ARCHITECTURAL CONFLICT

The current repository contains two partially independent state systems:

InvoiceStatus

and:

APWorkItem.status

They can drift.

Final architecture intentionally keeps invoice and work state separate, but requires explicit coordination and invariants.

Current implementation does not provide that robust coordination.

69. Employee Runtime Transaction Boundaries

Status: PARTIAL / UNSAFE FOR FINAL V1

One Employee step can span multiple independently committed operations.

A crash can leave:

task;
action;
work item;
invoice;
exception

in inconsistent combinations.

Final V1 requires deliberate transaction boundaries, durable jobs, recovery and idempotency.

70. Exception Persistence

Status: PARTIAL

APException exists with:

type;
severity;
status;
evidence;
recommendation;
owner;
resolution.

Useful foundation.

Final V1 requires richer recovery/escalation behavior and integration with authoritative work state.

71. Approval Transition

Status: BROKEN / SECURITY-CRITICAL

M1.2 requires active tenant membership and explicit approval.decide permission for the current invoice approval HTTP path. This prerequisite does not implement Final V1 financial approval authority; the development identity remains spoofable and policy/limits/SoD/version-bound controls remain missing.

There is no production:

approval role;
approval limit;
approval matrix;
SoD;
delegation;
policy-driven approval request.

MUST REPLACE before real financial use.

72. Approval Engine

Status: MISSING

Required:

ApprovalRequest
ApprovalStep
ApprovalDecision
OverrideDecision

with version binding and policy routing.

MUST BUILD.

73. Segregation of Duties

Status: MISSING

No production SoD engine exists.

MUST BUILD.

74. Delegation

Status: MISSING

No production approval delegation architecture exists.

MUST BUILD.

75. Communication Engine

Status: MISSING

No Final V1 controlled communication subsystem exists.

Required:

draft;
policy authorization;
send;
recipient validation;
thread/history;
responses;
audit.

MUST BUILD.

76. Payment Prioritization

Status: MISSING

No Final V1 payment-priority/readiness engine exists.

MUST BUILD.

77. Payment Proposal

Status: MISSING

No production payment-proposal subsystem exists.

Actual funds release remains outside autonomous V1 authority.

MUST BUILD for Final V1 payment readiness.

78. Accounting Handoff

Status: MISSING

No production canonical accounting handoff/posting architecture is implemented.

MUST BUILD.

79. ERP / Accounting Connector

Status: MISSING

No production-grade first accounting connector exists.

Architecture remains provider-neutral until target/pilot customer needs determine the first connector.

MUST BUILD at least one practical production path before launch.

80. Integration Framework

Status: MISSING / EARLY FOUNDATION ONLY

No complete:

IntegrationConnection
IntegrationOperation
InboundIntegrationEvent

architecture exists.

MUST BUILD.

81. Durable Background Jobs

Status: PARTIAL — M3 Slices 1–4 COMPLETE; worker execution and controlled Employee runtime remain

The source defines tenant-owned BackgroundJob and append-oriented
BackgroundJobRun records, registered transactional enqueue, and atomic
per-tenant PostgreSQL claiming with an open attempt, bounded lease and fencing
identity. Slice 3 adds fenced completion and technical-failure finalization
of a claimed attempt. Slice 4 adds bounded technical retry disposition,
due RETRY claims, expired-lease recovery and dead-letter disposition.
Current important AP work is still dependent on synchronous service/API
execution. No worker execution or scheduler process exists.

Final V1 requires PostgreSQL-backed durable jobs with:

leases;
retries;
backoff;
stale-job recovery;
dead-letter handling;
scheduling;
observability.

MUST BUILD early.

82. Transactional Outbox

Status: MISSING

No authoritative outbox architecture exists.

MUST BUILD where domain transaction â†’ asynchronous work reliability requires it.

83. Idempotency

Status: PARTIAL — tenant/job-type scoped durable-job creation only

Final V1 requires explicit idempotency for consequential/retryable operations.

Examples:

intake;
extraction;
email;
approval;
ERP posting;
external callbacks;
payment proposals.

MUST BUILD.

84. Concurrency Control

Status: PARTIAL — CONTROLLED INVOICE CORRECTIONS IMPLEMENTED

Invoice correction uses a strict strong row-version `If-Match` precondition and
`SELECT ... FOR UPDATE` on the stable tenant-owned invoice. Competing
corrections serialize; one advances `row_version` and a stale competitor fails
without overwriting it. This behavior has real disposable-PostgreSQL
concurrency coverage.

A comprehensive Final V1 concurrency/idempotency strategy for other aggregates
and operations remains to be built.

85. Row Versioning

Status: PARTIAL — INVOICE AGGREGATE IMPLEMENTED

`Invoice.row_version` starts at 1, is exposed through strong ETags on applicable
responses and increments exactly once per accepted controlled correction.
Other important mutable aggregates still require version-aware mutation where
appropriate.

86. Transaction Boundaries

Status: PARTIAL / INCONSISTENT

Current services frequently commit internally. Controlled invoice correction
is now an explicit exception: version, copied lines, pointer, row-version and
success audit changes share one transaction and roll back together.

Final architecture requires business use cases to define atomic transaction boundaries.

MUST REFACTOR progressively.

87. Audit Event Model

Status: PARTIAL FOUNDATION

AuditEvent exists.

Multiple services emit audit events.

This is valuable.

However, Final V1 requires stronger:

actor typing;
causation/correlation;
rule/policy versions;
evidence references;
append-only enforcement;
accurate state history;
security around audit mutation.
88. Audit Accuracy

Status: BROKEN in at least one confirmed path

The WorkItem completion audit bug proves audit metadata cannot yet be assumed fully reliable.

Audit should be treated as a critical subsystem during redesign.

89. Append-Only Audit Protection

Status: MISSING / NOT ESTABLISHED

Final V1 requires stronger protection against normal mutation/deletion of historical audit evidence.

MUST BUILD.

90. Observability

Status: MISSING / BASIC ONLY

Production Final V1 still requires:

structured logs;
correlation IDs;
worker health;
queue health;
integration health;
AI-provider metrics;
error monitoring;
alerts.

MUST BUILD.

91. Frontend Foundation

Status: PARTIAL / PROTOTYPE

A Next.js/TypeScript/Tailwind frontend exists.

Useful visual/application foundation may be reusable.

However, the current frontend is not yet the Final V1 AP Command Center.

92. Frontend Production Data Wiring

Status: PARTIAL / BROKEN FOR FINAL PRODUCT

The existing frontend contains prototype/mock/local-storage behavior rather than being fully driven by authenticated production backend read models.

This must be replaced progressively.

93. AP Command Center

Status: MISSING

Required Final V1 operational UI includes:

Employee status;
today's processing;
attention queue;
approval queue;
exception queue;
compliance risk;
payment readiness;
activity.

MUST BUILD.

94. Attention Queue

Status: MISSING

Final V1's primary human workflow:

Needs your attention

does not yet exist as a complete backend/frontend capability.

MUST BUILD.

95. Invoice Workspace

Status: MISSING / CURRENT UI INSUFFICIENT

Final V1 requires one integrated workspace showing:

document;
authoritative facts;
extraction/evidence;
matching;
compliance;
exceptions;
approvals;
communications;
Employee activity;
audit.

MUST BUILD.

96. Evidence UX

Status: MISSING

Field-to-document evidence interaction is not implemented.

MUST BUILD where supported by extraction evidence.

97. Employee Activity Feed

Status: MISSING / AUDIT FOUNDATION ONLY

Audit/action records provide some backend foundation.

The Final V1 persisted operational activity feed/read model does not exist.

MUST BUILD.

98. Conversational AP Interface

Status: MISSING

No production grounded conversational interface exists for:

explaining blocked invoices;
querying AP work;
explaining compliance/matches;
requesting controlled actions.

MUST BUILD for locked Final V1.

99. Conversational Action Security

Status: MISSING

No chat-action â†’ registered-action â†’ policy/permission gate architecture is implemented.

MUST BUILD before conversational actions.

100. Tests

Status: PARTIAL

Tests exist and provide useful evidence.

However, passing tests do not prove Final V1 readiness.

Major required test areas remain:

PostgreSQL-specific behavior;
tenant isolation;
RBAC;
SoD;
concurrency;
idempotency;
background recovery;
immutable versioning;
PO/GRN;
GST;
TDS;
MSME;
approvals;
bank change;
integration failures;
end-to-end AP scenarios;
frontend/backend production flows.
101. Test Environment Fidelity

Status: PARTIAL / INSUFFICIENT

Behavior relying on PostgreSQL must be verified against PostgreSQL.

SQLite-only success is not sufficient for:

enums;
RLS;
locking;
privileges;
PostgreSQL constraints;
concurrency;
migrations.
102. Documentation

Status: MIXED

Historical repository documentation is known to contain stale scope/architecture assumptions.

In particular, older documents may describe a much smaller V1 that excluded capabilities now explicitly required.

The new authoritative hierarchy is:

docs/FINAL_V1_PRODUCT_SPEC.md
docs/ARCHITECTURE.md
docs/SECURITY_AND_AUTHORITY.md
docs/CURRENT_STATE.md

Older documentation must not override these files.

103. Legacy Small-V1 Exclusions Are Superseded

Old documentation may have excluded:

PO matching;
GRN matching;
vendor creation/onboarding;
accounting integration;
payment-related preparation;
communication;
broader compliance.

Those exclusions are no longer authoritative.

The locked Final V1 specification governs current scope.

104. Current Code Worth Retaining

The following concepts/foundations are worth preserving and evolving:

FastAPI
PostgreSQL
SQLAlchemy
Alembic
Next.js / TypeScript / Tailwind

organization-scoped domain approach

Invoice stable identity concept
Vendor concept
Document concept
Extraction separate from invoice truth

deterministic validation concept
AuditEvent concept

Employee
WorkItem
Task
EmployeeAction
APException
Policy

controlled action registry

centralized transition concept

Retain concepts selectively, not every current implementation detail.

105. Current Code Requiring Major Refactor

Major redesign/refactor is required for:

legacy Invoice financial-column retirement after the authoritative cutover
Invoice status architecture
Workflow service
Employee runtime
Planner
Decisioning
Action gating
Validation versioning
Audit semantics
Transaction boundaries
Frontend data model
106. Current Code That Must Not Dictate Final Architecture

Do not preserve behavior merely because it already exists.

Examples:

legacy VALIDATION_REQUIRED / VALIDATED states;
prototype approval without complete financial authority controls (M1.2 adds the RBAC prerequisite only);
synchronous long-running processing;
historical action-type completion as permanent proof (fixed for M2 duplicate
and validation actions; broader action dependencies remain future work);
mutable extraction outcome corruption (fixed for M2 immutable attempts);
local production document storage;
development identity headers;
mock/localStorage frontend business state (removed from the Overview invoice
queue in M2 closure; other future UI work remains).
107. Highest-Risk Confirmed Bugs and M2 Resolutions

This earlier audit tracked the following high-priority defects. Items fixed by
M2 are marked as resolved; other entries need separate current-milestone
assessment.

1. production authentication absent

2. approval authorization unsafe

3. policy/permission action gates not enforced

4. invoice/work-item state systems can drift

5. failed Employee actions can leave tasks WORKING

6. completed extraction could become FAILED due to downstream failure — fixed
   for M2 immutable extraction attempts

7. /workflow/process does not perform its implied full pipeline

8. INVESTIGATE_EXCEPTION is planned without a handler

9. INITIAL_INVOICE_PROCESSING is effectively unreachable

10. historical completed duplicate/validation actions blocked reprocessing
    after correction — fixed for M2 action proof

11. validation exception dedupe checks VENDOR but creates SYSTEM

12. exception/stop decisions can leave WorkItem in WORKING

13. work-item completion audit records incorrect previous status

14. transaction/recovery/idempotency/concurrency strategy is insufficient

15. PostgreSQL migration/runtime role separation and production least-privilege configuration remain incomplete

This list is not necessarily exhaustive.

108. Major Missing Final V1 Capabilities

Major missing systems include:

production authentication
RBAC
segregation of duties

legal entities / registrations

authoritative invoice-line population and downstream use
field promotion
input fingerprints

production document storage
document security
email intake
document classification
rich extraction evidence
line extraction
extraction recovery

vendor intelligence
vendor onboarding
trusted bank accounts
bank-change protection

PO domain
GRN domain
2-way matching
3-way matching
partial matching
matching tolerances
PO/non-PO processing
contracts

GST
ITC / GSTR-2B / IMS
e-invoice
TDS
MSME/MSE

anomaly/risk engine

versioned policy engine
effective-dated compliance rules

production Employee runtime
action authorization gates
version-aware planning
recovery

approval engine
delegation
SoD

communication engine

accounting handoff
ERP connector

payment readiness
payment prioritization
payment proposals

durable jobs
scheduler
transactional outbox
idempotency
concurrency controls

production audit integrity
observability

AP Command Center
attention queue
invoice workspace
evidence UX
activity feed
conversational AP interface
109. Critical Dependency Observation

Many missing features depend on the same foundations.

For example, we should not independently build:

GST
PO MATCHING
APPROVALS
TDS
BANK CHANGE

on top of the remaining legacy workflow and unversioned derived-result
architecture and later rebuild them around authoritative versions and
controlled actions.

Therefore foundational architecture migration comes first.

110. Immediate Architectural Blockers

Before deep AP feature expansion, the highest-impact foundations are:

1. reliable PostgreSQL development/runtime setup

2. production-target identity / tenant / authority foundation

3. remaining document/extraction/promotion and derived-result binding around
the implemented authoritative invoice-version model

4. durable jobs + idempotency + transaction strategy

5. controlled Employee runtime and action gate

6. reliable audit foundation

These unlock most later capabilities.

111. What We Should NOT Do Next

Do not next:

add GST directly into the old Invoice model

add 30 more InvoiceStatus values

build every target table as empty scaffolding

make the frontend look finished using mock data

add unrestricted AI tool calling

implement payment execution

patch every legacy workflow bug before deciding whether the path survives

hard-code one ERP throughout the domain

hard-code current tax rules across random services
112. Current Development Philosophy

From this point forward:

Build Final V1 through dependency-aware vertical slices against the locked product, architecture and security documents.

Each meaningful slice should consider:

DOMAIN
DATABASE
MIGRATION
SERVICE
ACTION/JOB
API
SECURITY
AUDIT
TESTS
FRONTEND where appropriate
113. Documentation Discipline

After a milestone changes implementation reality, update this document.

For example:

MISSING â†’ PARTIAL
PARTIAL â†’ DONE
BROKEN â†’ FIXED/DONE

Do not mark a capability complete merely because Codex created code for it.

Verification matters.

114. Codex Operating Rule

Before significant implementation tasks, Codex should be instructed to read:

docs/FINAL_V1_PRODUCT_SPEC.md
docs/ARCHITECTURE.md
docs/SECURITY_AND_AUTHORITY.md
docs/CURRENT_STATE.md
docs/IMPLEMENTATION_ROADMAP.md

once the roadmap exists.

Codex should then receive one bounded implementation objective, not:

Build the rest of the AI Employee.

115. Code Change Rule

For each implementation task:

READ AUTHORITATIVE DOCS
        â†“
INSPECT RELEVANT CURRENT CODE
        â†“
STATE INTENDED CHANGE
        â†“
IMPLEMENT NARROW SLICE
        â†“
MIGRATIONS IF REQUIRED
        â†“
TEST
        â†“
REVIEW DIFF
        â†“
VERIFY INVARIANTS
        â†“
COMMIT
        â†“
UPDATE CURRENT_STATE
116. Destructive Change Rule

Do not:

force reset;
wipe database;
delete historical evidence;
rewrite migration history casually;
discard working code without understanding dependencies;
perform broad refactors unrelated to the current objective.

Migration from prototype architecture must be deliberate.

117. Product Quality Rule

Final V1 should target:

zero known Critical defects;
zero known High security/financial-correctness defects;
strong core scenario coverage;
tested failure recovery;
tested tenant isolation;
tested authorization;
reliable migrations;
production observability;
tested backups/restoration.

â€œNo bugsâ€ cannot literally be guaranteed.

The launch standard is:

No known critical/high defects in the systems that protect money, tenant data, authority, compliance decisions and audit evidence, with strong testing and controlled failure behavior.

118. Current Product Reality

Today the repository is closer to:

AP AUTOMATION PROTOTYPE
+
AI EXTRACTION
+
DETERMINISTIC VALIDATION
+
EARLY EMPLOYEE RUNTIME
+
EARLY FRONTEND

than to the locked Final V1.

That is acceptable.

The prototype has already established useful concepts and revealed architectural problems early enough to fix them.

119. Target Product Reality

The target is:

SECURE AP OPERATING SYSTEM
+
CONTROLLED AI EMPLOYEE
+
DETERMINISTIC FINANCIAL ENGINES
+
INDIA COMPLIANCE
+
PROCUREMENT MATCHING
+
VENDOR INTELLIGENCE
+
HUMAN AUTHORITY
+
ACCOUNTING/PAYMENT READINESS
+
RECOVERY
+
AUDITABILITY
+
COMMAND CENTER

The remaining implementation plan must close that gap deliberately.

120. Current Milestone

Current milestone:

M0 â€” REPOSITORY & DATABASE STABILIZATION

Product definition is locked.

Target architecture is defined.

Security/authority model is defined.

Current repository state has been audited.

The dependency-aware implementation roadmap is defined.

M0.1 through M0.5 have been completed:

M0.1 established the exact Git working-tree, migration and repository state.

M0.2 added repository hygiene protection for ZIP archives without deleting existing local snapshots.

M0.3 repaired the local PostgreSQL runtime privileges required for the current application while preserving the future requirement for stricter migration/runtime role separation.

M0.4 validated the migration chain against a disposable PostgreSQL database, aligned the current ORM/schema contract through migration 0007, and verified that the runtime role does not retain schema CREATE authority.

M0.5 established the current backend test baseline at 37 passing tests and 0 failures. The existing suite is still primarily SQLite-based and does not constitute the production PostgreSQL, concurrency, security, compliance or end-to-end test coverage required by Final V1.

The Employee/work-item runtime remains an early partial foundation. Its presence in the stabilized baseline does not mean its current behavior is accepted as the Final V1 runtime architecture.

M0.6 â€” stabilized baseline documentation and Git checkpoint â€” is now in progress.

121. Immediate Next Implementation Step

Complete M0.6 by reviewing the stabilized working tree, committing the intended baseline and authoritative documentation, and pushing the verified checkpoint to the main Git branch.

After M0 is closed, begin:

M1 â€” IDENTITY, TENANCY & AUTHORITY FOUNDATION

M1 must replace the prototype's spoofable development identity assumptions with the production authority foundation defined by:

docs/ARCHITECTURE.md

and:

docs/SECURITY_AND_AUTHORITY.md

Implementation must follow docs/IMPLEMENTATION_ROADMAP.md and must not treat prototype behavior as authoritative where it conflicts with the locked Final V1 documents.

122. Final Current-State Statement

The repository contains valuable early AP and AI Employee foundations, but it is not currently a production-ready AI Accounts Payable Employee.

The Final V1 product definition, target architecture, security/authority model, current-state assessment and dependency-aware implementation roadmap are now established.

Repository/database stabilization has validated the current migration path, corrected the immediate ORM/schema alignment issue, established safer local database privileges and restored a green 37-test backend baseline.

This does not resolve the larger prototype limitations already documented above. Frontend/session identity, the remaining authority model, strong tenant isolation, versioned financial records, durable execution, controlled authority, procurement matching, India compliance, exception recovery, approvals, integrations, payment readiness, production-grade frontend behavior and launch hardening remain future implementation work.

The next challenge is:

Transform the stabilized prototype into the locked Final V1 architecture milestone by milestone, beginning with identity, tenancy and authority, without carrying forward unsafe prototype assumptions or mistaking foundation code for completed product capability.

123. M1.1 â€” Human Identity and Organization Membership Foundation

### M1.1 local migration status

The M1.1 migration `0008_identity_membership` has been successfully applied to the primary local development PostgreSQL database `ap_employee`.

Verified locally:

- Alembic executed the real migration path `0007_orm_schema_alignment -> 0008_identity_membership`.
- At M1.1 completion, `alembic current` reported `0008_identity_membership`; the same primary local database was subsequently advanced through the real `0009_rbac_foundation` migration and now reports `0009_rbac_foundation (head)`.
- The migration was not bypassed with `alembic stamp`, manual advancement of `alembic_version`, manual creation of the M1.1 production tables, or disabled constraints.
- Local migration execution required `ap_employee_user` to have `CREATE` on schema `public` and `REFERENCES` on the existing `users` and `organizations` tables.
- The current local setup therefore still gives the application database role migration-related authority that should not be treated as the production security design. Separation of migration and runtime database authority remains unresolved security work.
- Successful migration proves that the primary local database reached the M1.1 schema revision; it does not prove production authentication, RBAC, RLS, PostgreSQL tenant isolation, or the final production database-role model.
- The automated M1.1/backend test suite currently uses SQLite/temp-file testing plus PostgreSQL offline migration SQL rather than real PostgreSQL authorization/tenant-isolation tests.

124. M1.2 â€” RBAC and Server-Side Authority Foundation

Implemented in source: application-owned Permission catalog, organization-owned Role, RolePermission and MembershipRoleAssignment. Composite foreign keys require assignment membership and role to belong to the selected organization. A supporting membership (id, organization_id) unique constraint is the only change to the M1.1 schema. User.organization_id remains unchanged and is not an authorization fallback.

The framework-independent authorization service revalidates active human membership, then requires all requested role-derived permissions in that organization. Empty/unknown requirements, missing grants and invalid membership deny. No wildcard, administrator bypass, role inheritance, frontend authority or Employee-derived human permission exists. Membership alone no longer permits business HTTP operations. HTTP authentication failures remain 401 and authorization failures are 403. Existing scoped resource queries, status checks and business audit events remain in place; direct internal service calls are not automatically secured by HTTP dependencies.

Fixed catalog: vendor.read, vendor.create, invoice.read, invoice.create, invoice.correct, invoice.process, invoice.review, invoice.complete, document.read, document.upload, approval.decide. invoice.review covers current reconciliation/readiness/exception/restart behavior, not a finished AP-exception engine. invoice.complete only controls prototype lifecycle completion, not accounting or payment. approval.decide is an RBAC prerequisite for the current prototype approval route, not M9 authority.

All 19 current business HTTP routes are checked: vendor GETs require vendor.read and POST requires vendor.create; invoice GETs require invoice.read and POST requires invoice.create; document upload requires document.upload; document metadata/latest extraction require document.read; extraction/workflow processing require invoice.process plus document.read; validation requires invoice.process; review correction requires invoice.correct; reconciliation requires invoice.review plus document.read; readiness/exception/restart require invoice.review; approval requires approval.decide; completion requires invoice.complete. Missing authority is denied before handlers mutate business state or invoke extraction. Health remains public.

Migration 0009_rbac_foundation follows 0008_identity_membership, creates the RBAC structures and seeds only the 11 permission codes. It creates no roles/assignments or inherited access. Migrations 0001â€“0008 were not changed. The primary local PostgreSQL database `ap_employee` has since been verified at `0009_rbac_foundation (head)` with exactly 11 permission catalog rows; the migration itself created zero membership-role assignments. Downgrade deletes introduced RBAC configuration in dependency order and removes only the added membership constraint; export grants before downgrade.

Explicit development bootstrap command:

    python -m app.cli.bootstrap_development_rbac --user-id <UUID> --organization-id <UUID>

It requires DEVELOPMENT_AUTH_ENABLED=true, exact development/testing mode and active human membership. It idempotently creates/assigns the organization-local DEVELOPMENT_AP_OPERATOR role with the nine normal operational permissions, excluding approval.decide and invoice.complete. After the 0009 migration, an explicit local development bootstrap assigned this role to the existing active membership; the role was verified with exactly those nine permissions and without approval.decide or invoice.complete. There is no startup bootstrap or hardcoded identity. An existing development role with unexpected grants is rejected for manual review. Grant changes are audited atomically; the event records the target user/membership and changes, but actor_user_id is null because explicit CLI target identifiers do not authenticate the operator. This is local administrative tooling, not production role administration. It does not remove any separate grants the user already holds.

Validation: final focused M1.2 plus existing M1.1 identity tests â€” 59 passed, 0 failed. Full backend suite â€” 96 passed, 0 failed, with 9 dependency/configuration deprecation warnings. Tests use SQLite/temp files and PostgreSQL offline SQL. They cover default deny, all route requirements, permission combination/revocation, independent memberships, inactive/cross-organization denial, assignment FK integrity, denied-operation side effects, nonhuman rejection, migration catalog/preservation/schema agreement and explicit scoped bootstrap. Membership fixtures stay unprivileged; positive tests receive explicit operation-specific grants. These results do not prove live PostgreSQL authority/tenant isolation.

Development X-User-ID remains spoofable, explicitly gated and non-production. M1.3.1 now provides the backend OIDC bearer authenticator described in section 125, but production provider configuration and frontend sessions remain incomplete. RLS, final migration/runtime DB-role separation, legal-entity authority, delegation, service/Employee authority and durable material authorization-denial auditing remain incomplete. M9 approval policy, approval limits, SoD and version-bound approvals remain incomplete. M1 overall is not complete.

125. M1.3.1 â€” Backend OIDC Bearer Authentication

Implemented in source: production/staging protected requests require `Authorization: Bearer`; the backend independently validates JWT access tokens with PyJWT cryptography against validated OIDC discovery metadata and JWKS. Validation uses an explicit asymmetric algorithm allowlist and requires signature, exact issuer, configured audience, `iss`, non-empty string `sub`, `aud`, `exp` and `iat`; `nbf` is validated when present with bounded configured clock skew. Discovery issuer must exactly match configuration, `jwks_uri` is accepted only from that validated metadata, discovery/JWKS retrieval has a short timeout and bounded cache, and an unknown `kid` can cause one controlled JWKS refresh. Unavailable discovery/JWKS without usable validated cache fails closed.

After cryptographic validation, the backend resolves a User only through the exact ExternalHumanIdentity `(issuer, subject)` pair and then continues through the existing active OrganizationMembership and organization-scoped M1.2 RBAC chain. It does not link or authorize from email, display name, provider roles/groups or token organization claims. Unknown or unusable local bindings are forbidden; there is no JIT user or identity provisioning.

Missing or invalid bearer authentication returns 401 with `WWW-Authenticate: Bearer`; a cryptographically valid but unbound identity and existing membership/RBAC denials return 403; provider/discovery/JWKS unavailability without usable validated cache returns 503. Production/staging reject `X-User-ID`, including when bearer credentials are also present. Development/testing retain the prior X-User-ID adapter only when `DEVELOPMENT_AUTH_ENABLED=true`; bearer and development-header credentials cannot be combined, and disabling the gate selects OIDC.

Configuration is provider-neutral through `OIDC_ISSUER`, `OIDC_AUDIENCE`, optional `OIDC_DISCOVERY_URL`, `OIDC_ALLOWED_ALGORITHMS`, `OIDC_CLOCK_SKEW_SECONDS`, `OIDC_HTTP_TIMEOUT_SECONDS` and `OIDC_JWKS_CACHE_SECONDS`. HTTPS is required for configured discovery/JWKS endpoints outside development/testing. No secret values are stored in source.

Validation: focused M1.3.1 suite â€” 49 passed, 0 failed. Full backend suite at M1.3.1 completion â€” 145 passed, 0 failed, with 9 existing framework/Alembic deprecation warnings. Tests perform real RSA signature verification through the actual FastAPI authentication dependency with deterministic discovery/JWKS HTTP fixtures. They cover exact identity binding, issuer separation, ignored email/name/authority claims, every required token failure, algorithm confusion/allowlisting, key refresh/rotation, bounded concurrent unknown-key refresh, provider/cache-expiry behavior, discovery mismatch, absent/invalid production configuration, production spoof rejection, the gated development adapter, active membership, organization-local RBAC and denial-before-side-effect behavior. Validated discovery metadata and keys are used only during their configured cache TTL; expired cache material is not used as an outage fallback.

No migration was added or applied for M1.3.1; the existing ExternalHumanIdentity schema is sufficient, and the primary PostgreSQL database was not modified during this implementation. No production provider is selected/configured yet. Next.js sign-in/callback/logout, browser sessions, BFF proxying, CSRF and frontend identity cleanup remain later M1.3 slices. Legal-entity scope, RLS, database migration/runtime-role separation, service/Employee authority and delegation remain later M1 work. M9 approval policy, limits, segregation of duties and version-bound approval authority remain out of scope. Neither M1.3 nor M1 is complete.

126. M1.3.2 â€” Authenticated Self Context and Explicit External Identity Provisioning

Implemented `GET /api/v1/me` behind the existing M1.3.1 `get_human_principal` authentication boundary. The response contains the local user ID and display name plus only that user's active OrganizationMembership rows. Each membership exposes its local membership and organization identifiers, local organization name, active status and sorted/deduplicated effective permission codes derived from MembershipRoleAssignment â†’ organization-owned Role â†’ RolePermission â†’ Permission. It does not require a business permission merely to read the caller's own context. A user with no active memberships receives 200 with an empty memberships list. Legacy `User.organization_id`, inactive memberships and grants belonging to another membership or organization do not create output authority.

The self-context response does not expose tokens, JWTs, OIDC claims, external subjects or provider-derived roles/groups/organization claims. It does not infer authority from identity claims and does not alter the M1.2 authorization path.

Added the explicit administrative command:

    python -m app.cli.bind_external_human_identity --user-id <UUID> --issuer <exact-issuer> --subject <exact-subject>

The command binds an exact case-sensitive `(issuer, subject)` pair only to an existing User. It does not locate users by email/name, create users or memberships, grant roles/permissions, or perform JIT provisioning. Exact reruns for the same user are successful no-ops; an existing pair owned by another user is a hard conflict and is never reassigned. Issuer and subject length/non-empty constraints are checked, issuer identifiers are not canonicalized, subject case is preserved, and non-development/testing use requires an absolute HTTPS issuer.

New bindings and their audit events are staged atomically in a savepoint and committed together by the CLI transaction. Uniqueness races resolve to idempotent success only for the same target user and otherwise fail without reassignment or partial audit. The audit event has no fabricated actor, identifies the local target user and exact issuer, and records a domain-separated SHA-256 subject fingerprint rather than duplicating the raw subject. The target User's required legacy organization association is used only to place evidence in the existing organization-partitioned AuditEvent table; it grants no membership or authority. Idempotent no-ops do not emit duplicate change events.

Validation: focused M1.3.2 tests â€” 26 passed, 0 failed. M1.3.1 OIDC regression suite â€” 49 passed, 0 failed. Combined M1.1 membership, M1.2 authorization and development-bootstrap regression suites â€” 57 passed, 0 failed. Full backend suite â€” 171 passed, 0 failed, with 9 existing framework/Alembic deprecation warnings. Coverage includes authenticated and unbound identities, empty/inactive/legacy-only membership behavior, organization-scoped and deduplicated permissions, the gated development adapter, exact/idempotent/conflicting bindings, input preservation/validation, CLI transaction execution, audit evidence, rollback and uniqueness-race behavior, and absence of authority-provisioning side effects.

NO MIGRATION REQUIRED. The existing ExternalHumanIdentity unique `(issuer, subject)` constraint, User foreign key and AuditEvent structure satisfy this slice. No migration was created or applied, and the primary PostgreSQL database was not modified.

Frontend sign-in/callback/logout, browser sessions, BFF proxying, CSRF, frontend organization selection and production OIDC provider selection/configuration remain incomplete. Legal-entity authority scope, RLS, migration/runtime database-role separation, service/Employee authority and delegation remain later M1 work. M9 approval policy, limits, segregation of duties and version-bound approval authority remain out of scope. Neither M1.3 nor M1 is complete.

127. M1.3.3 â€” Browser Authentication Session Boundary

Implemented a durable server-managed browser-session boundary for an already authenticated local HumanPrincipal/User. `BrowserSession` belongs to exactly one existing User through a restrictive foreign key and stores only a domain-separated SHA-256 digest of a 48-byte cryptographically random opaque token, plus creation, bounded expiration and explicit revocation timestamps. It stores no organization, membership, role or permission authority. The internal creation service cannot create or link users, memberships or grants, and no production endpoint can create a session for an arbitrary user ID. The raw session token exists only in the creation result intended for the immediate cookie-setting boundary; its result representation is redacted and neither session nor CSRF secrets are placed in audit evidence.

Cookie configuration is centralized. The default dedicated cookie is `ap_browser_session`, `HttpOnly`, `SameSite=Lax`, scoped to `/api/v1`, limited to eight hours and `Secure` outside development/testing. Development/testing relaxes `Secure` only for local HTTP use. The cookie contains only the opaque token and no user or authority data. Production deployment cookie/domain configuration remains a deployment task.

The existing human authentication dependency now accepts a valid browser session in addition to the retained OIDC bearer path and explicitly gated development `X-User-ID` adapter. The session resolves only to `HumanPrincipal(user_id=<existing local user>)`; a join to the current User fails closed for missing users, and unknown, expired or revoked sessions return 401. Any combination of browser cookie, Authorization header and development identity header is rejected before authentication selection. Cookie sessions continue through the existing live OrganizationMembership and RBAC queries, so membership deactivation/removal and role/permission removal take effect without session reissue. `User.organization_id` is not an authorization fallback.

Cookie-authenticated `POST`, `PUT`, `PATCH` and `DELETE` requests require a separate `X-CSRF-Token`. `GET /api/v1/auth/csrf` is available only through a valid browser session, rotates a cryptographically random CSRF token, persists only its session-bound domain-separated digest, and returns the raw CSRF token with no-store/no-cache response headers. Validation uses constant-time digest comparison. The browser-session secret and CSRF token are independent and cannot substitute for one another. Safe GET/HEAD authentication does not require CSRF, and bearer-authenticated mutations do not acquire a browser CSRF requirement.

`POST /api/v1/auth/logout` revokes only the exact valid cookie session, requires its CSRF token, atomically records the revocation audit event and clears the cookie using the same scope/security attributes. A repeated request after the cookie is cleared is a safe 204 no-op. Unknown, expired or already revoked cookies receive a safe 204 cookie clear without fabricating an actor or change event. Bearer-only logout cannot revoke a browser session; bearer-plus-cookie is rejected as ambiguous.

Session creation and revocation are audited with the local human actor and session record ID, never raw tokens, CSRF values, bearer tokens or OIDC claims. Because AuditEvent remains organization-partitioned, the User's required legacy organization association is used only to place authentication evidence; it grants no membership or authority.

Migration `0010_browser_sessions` follows `0009_rbac_foundation` and was then the source migration head. It creates only `browser_sessions`, its restrictive User foreign key, digest uniqueness/checks and lookup/expiry indexes. Migrations 0001–0009 were not changed, existing records are preserved, and downgrade removes only the new session table. During post-implementation review, the migration was successfully applied through the real Alembic path `0009_rbac_foundation` → `0010_browser_sessions` to the primary local development PostgreSQL database `ap_employee`. `alembic current` subsequently confirmed `0010_browser_sessions (head)`, and direct schema inspection confirmed the `browser_sessions` table with the expected columns. The migration was applied earlier than intended because `TEST_DATABASE_URL` was not defined in the PowerShell environment, so an attempted test-database override did not select a separate disposable database. No stamp, manual schema creation, rollback or repair was used.

Validation: focused M1.3.3 tests â€” 29 passed, 0 failed, with 5 framework/Alembic deprecation warnings. The requested M1.3.3 plus OIDC, self-context, external-identity, membership, authorization and development-bootstrap regression set â€” 161 passed, 0 failed, with 7 warnings. Full backend suite â€” 200 passed, 0 failed, with 12 existing framework/Alembic deprecation warnings. Coverage includes token entropy/distinctness and digest-only storage, bounded expiry, secret-free and atomic audit evidence, valid/unknown/expired/revoked/missing-user authentication, absence of membership/permission creation, live membership/RBAC changes, all credential ambiguity combinations, bearer/development regressions, cookie flags, session-bound CSRF and token non-substitution, safe methods, bearer mutations, exact atomic session revocation, cookie clearing, idempotent/invalid logout, unrelated-session preservation and PostgreSQL offline migration SQL.

Still incomplete: the actual OIDC authorization-code/PKCE browser login callback; frontend login/callback/logout UX; frontend authenticated shell/BFF wiring; frontend organization selection; production OIDC provider selection/configuration; production deployment cookie/domain configuration; legal-entity authority; RLS; migration/runtime database-role separation; service/Employee authority; delegation; and M9 approval policy, limits, segregation of duties and version-bound approval authority. M1.3 is not complete. M1 is not complete.

128. M1.3.4 — Browser OIDC Authorization Code + PKCE Boundary

Implemented provider-neutral backend browser login initiation at `GET /api/v1/auth/login` and callback handling at `GET /api/v1/auth/callback`. Initiation obtains exact-issuer discovery metadata through the existing bounded OIDC discovery/JWKS boundary, requires an advertised authorization-code response type and PKCE `S256`, and redirects only to the validated provider authorization endpoint. The authorization request uses the exact configured client ID and redirect URI, fixed minimal `openid` scope, and cryptographically random state, nonce and PKCE values. No provider role, group, organization, email or display-name claim is requested or accepted as local authority.

Added a distinct short-lived `OidcLoginTransaction`; BrowserSession is not overloaded. Each transaction has a five-minute default lifetime bounded by configuration to 1–15 minutes, is single-use, and stores domain-separated SHA-256 digests of state, nonce and a separate initiating-browser correlation token. Expired rows are opportunistically pruned during successful new initiation so inactive pre-authentication state does not grow without bound. The PKCE verifier is required later and is therefore stored only as authenticated Fernet ciphertext under `OIDC_LOGIN_TRANSACTION_KEY`, a validated/redacted SecretStr configuration value. The raw verifier is never returned to the browser, included in URLs, logged or audited. The initiating browser receives a separate host-only `HttpOnly`, `SameSite=Lax` correlation cookie scoped only to `/api/v1/auth/callback`, `Secure` outside development/testing and limited to the transaction lifetime. This browser binding supplements state to prevent login-CSRF/session-swapping attacks.

Callback state and browser correlation must each occur exactly once and match the same unexpired server-side transaction. Consumption is a conditional atomic database update and is committed before token exchange; provider rejection, verification failure or a process interruption therefore cannot make the transaction reusable. Concurrent/repeated callbacks have exactly one possible consumer and cannot create two BrowserSessions. Missing, malformed, unknown, expired, mismatched or reused transactions receive a generic 400 response and no provider exchange/session cookie.

The callback exchanges the authorization code only at the validated discovery token endpoint, authenticates the confidential client with `client_secret_basic`, supplies the exact configured redirect URI and recovered PKCE verifier, follows no redirects, and never returns or persists provider access, ID or refresh tokens. Provider/network/5xx failures return a generic 503; rejected codes, malformed token responses and invalid ID tokens return a generic 401. Provider error callback parameters are not reflected.

Returned ID tokens are verified cryptographically against validated JWKS and an explicit asymmetric algorithm allowlist. Validation requires exact issuer, client-ID audience, signature, `sub`, `exp`, `iat` and nonce, honors bounded clock skew, enforces authorized-party semantics where present/required, and rejects wrong issuer/audience/signature, expired/future-issued or malformed tokens. Nonce is compared to the stored digest in constant time only after cryptographic verification. Decoded-but-unverified claims and access-token claims are never used.

After successful provider verification, the callback resolves a local User only through the exact case-sensitive ExternalHumanIdentity `(issuer, subject)` binding. It performs no JIT provisioning, email/name linking, automatic identity binding, User/membership/role/permission creation or claim-derived authorization. Unbound valid identities receive 403. A successful exact binding invokes the existing BrowserSession creation service with the `oidc_authorization_code_pkce` audit mechanism, commits its audit evidence and session record, then sets the existing secure opaque session cookie through the M1.3.3 helper. Current OrganizationMembership/RBAC data remains the sole human authority source.

Post-login redirects are built only from configured `BROWSER_FRONTEND_ORIGIN` plus a validated local absolute path. Scheme-relative, cross-origin, backslash/control-character, fragment-bearing and overlong return targets are rejected before a transaction is committed. Success uses a 303 redirect with no-store and no-referrer headers. The callback correlation cookie is cleared on success and all controlled failures.

Successful browser login is evidenced by the existing atomic `authentication.browser_session_created` audit event with mechanism `oidc_authorization_code_pkce`, local human actor and session ID. State, nonce, browser correlation, PKCE verifier/ciphertext, authorization code, provider tokens and raw external subject are absent from audit evidence. Pre-authentication initiation/failure events are not forced into the organization-partitioned AuditEvent table because no authorized local actor/organization is yet established.

New configuration is limited to `OIDC_CLIENT_ID`, redacted `OIDC_CLIENT_SECRET`, exact `OIDC_REDIRECT_URI`, redacted Fernet `OIDC_LOGIN_TRANSACTION_KEY`, bounded `OIDC_LOGIN_TRANSACTION_LIFETIME_SECONDS`, `BROWSER_FRONTEND_ORIGIN` and local `BROWSER_POST_LOGIN_PATH`. Browser login fails closed when required configuration is absent. Redirect/frontend URLs and all discovered provider endpoints must use HTTPS outside development/testing. The implementation remains provider-neutral and selects no production OIDC vendor.

Migration `0011_oidc_login_transactions` follows `0010_browser_sessions` and was then the source migration head. It creates only the short-lived OIDC transaction table with digest/ciphertext/path/timestamp checks, unique state digest and expiry index. Historical migrations 0001–0010 are unchanged. SQLite migration/schema comparison and PostgreSQL offline SQL passed. After implementation review, migration `0011_oidc_login_transactions` was deliberately applied through the real Alembic path `0010_browser_sessions` → `0011_oidc_login_transactions` to the verified primary local development `ap_employee` PostgreSQL database. `alembic current` confirmed `0011_oidc_login_transactions (head)`, and direct schema inspection confirmed the expected OIDC login transaction table and columns.

Validation: focused M1.3.4 tests — 31 passed, 0 failed, with 5 existing framework/Alembic deprecation warnings. Requested M1.1–M1.3.4 identity, bearer, session, CSRF, membership, RBAC, bootstrap and migration regressions — 194 passed, 0 failed, with 13 warnings. Full backend suite — 231 passed, 0 failed, with 15 warnings. Tests use real RSA signature verification and deterministic mocked discovery/JWKS/token HTTP. Coverage includes S256 construction/provider advertisement, random state/nonce/correlation and digest-only storage, encrypted verifier recovery, browser binding, successful callback/session use, exact identity binding, ignored authority/email claims, missing/unknown/expired/replayed state, nonce mismatch, issuer/audience/signature/expiry/iat failures, code rejection, malformed responses, provider outages, open redirects, atomic concurrent consumption, expired-row pruning, cookie issuance timing, secret-free audit evidence, configuration secrecy and all earlier authentication/authorization boundaries.

Still incomplete: frontend login/callback/logout UX; frontend authenticated shell and BFF/API forwarding; frontend organization selection; production OIDC provider selection/configuration; production deployment cookie/domain/secrets configuration; provider-specific operational monitoring and key/secret rotation procedures; legal-entity authority; RLS; migration/runtime database-role separation; service/Employee authority; delegation; and M9 approval policy, limits, segregation of duties and version-bound approval authority. M1.3 is not complete. M1 is not complete.

129. M1.3.5 — Frontend Authenticated Shell and Session Integration

DONE: The Next.js application is now gated by a client-side authenticated boundary that establishes local identity and current authority only through `GET /api/v1/me`. Business pages are not mounted while session status is unknown, unauthenticated, unavailable, or missing an unambiguous organization context. A 401 clears in-memory authenticated state and shows the sign-in/session-expired experience; a 403 remains a distinct authorization failure and does not create a login loop. Backend/network unavailability is shown as an unavailable state rather than authenticated or successfully logged out.

The frontend now uses the existing backend browser boundary directly. `NEXT_PUBLIC_API_BASE_URL` is the only public backend location setting; the local default is `http://localhost:8000`, matching the existing allowed frontend origin's site so the `SameSite=Lax` cookie works during local development. Requests use `credentials: include`. No Next.js BFF was added because the current FastAPI deployment contract already exposes explicit credentialed CORS and owns login, callback, session, CSRF and logout. Production origin/CORS/cookie-domain deployment configuration remains unresolved and must preserve a compatible same-site or explicitly redesigned boundary.

The frontend no longer reads `NEXT_PUBLIC_USER_ID` or `NEXT_PUBLIC_ORGANIZATION_ID`, never emits `X-User-ID` or `X-Organization-ID`, and rejects attempts to inject development or bearer credentials through its browser API client. It does not read, expose or persist the opaque HttpOnly BrowserSession token or any OIDC provider token. Login is a browser navigation to `GET /api/v1/auth/login` with only a locally validated path/query return target. The backend remains the sole authorization-code callback and token-validation authority; the redirected frontend re-establishes state through `/api/v1/me` and contains no token callback/parser.

Unsafe cookie-authenticated `POST`, `PUT`, `PATCH` and `DELETE` requests use the existing `GET /api/v1/auth/csrf` contract. The independent CSRF token is held only in module memory, attached only as `X-CSRF-Token`, shared by the single API client, cleared on logout/session failure, and never written to localStorage, sessionStorage, cookies or URLs. Safe reads do not request CSRF. A failed consequential mutation is not automatically retried; a 403 stays an authorization/CSRF denial and a later user-initiated action must acquire a fresh token. Logout obtains CSRF, calls `POST /api/v1/auth/logout`, and clears frontend identity only after success or a confirmed 401-expired session. Ambiguous provider/backend failures leave the session represented as potentially active and show an error.

The shell's user presentation now comes from the local `display_name` returned by `/api/v1/me`; the previous hard-coded initials are gone. Small encoding-corrupted navigation icons were repaired without redesigning the command-center UI. Exactly one active membership is used as the temporary organization context for existing organization-scoped APIs. Zero active memberships show a no-organization state. Multiple active memberships show an explicit organization-selection-required state and do not silently select an organization. Organization identifiers remain request context only; backend membership/RBAC checks remain authoritative.

Validation: focused frontend auth/session tests — 12 passed, 0 failed. Frontend ESLint — passed with 0 errors and 0 warnings. TypeScript `tsc --noEmit` — passed. Next.js production build — passed after network access allowed the existing `next/font` Google font downloads. Relevant M1.1–M1.3.4 backend identity, OIDC, browser-session, CSRF, membership, RBAC and migration regressions — 192 passed, 0 failed, with 10 existing framework/Alembic deprecation warnings. No backend source was changed, no migration was created or applied, and no database was modified for M1.3.5.

PARTIAL/MISSING: The overview still contains pre-existing prototype/localStorage invoice presentation; replacing it with authenticated Command Center read models belongs to later vertical slices. Frontend organization selection remains unimplemented. Production OIDC provider selection/configuration, production frontend/backend origin and cookie-domain deployment configuration, secrets operations, provider monitoring and rotation remain incomplete. Legal-entity authority, RLS, migration/runtime database-role separation, service/Employee authority and delegation remain later M1 work. M9 approval policy, limits, segregation of duties and version-bound approval authority remain out of scope. M1.3 is not complete. M1 is not complete.

130. M1.4 — Legal Entity & Registration Authority Foundation

Implemented the minimum organization-owned legal-entity foundation required by the locked architecture. `LegalEntity` has UUID identity, organization ownership, a non-empty organization-local name, explicit `ACTIVE`/`INACTIVE` lifecycle and project-standard timestamps. It is not an invoice version, company-master expansion, GST engine or source of authority merely by existing.

Implemented foundational `Registration` master data with UUID identity, explicit organization and legal-entity ownership, registration type, identifier, optional jurisdiction code, active/inactive lifecycle, optional validity dates and timestamps. A composite foreign key requires the registration's `(legal_entity_id, organization_id)` to reference one LegalEntity in the same organization. Registration type and identifier are identification/context only; they grant no permission, scope or compliance result. No GST, ITC, IMS/2B, e-invoice, TDS, MSME or other compliance behavior was added.

Implemented explicit `MembershipLegalEntityScope` assignments. Each assignment binds one OrganizationMembership to one LegalEntity through two composite tenant foreign keys sharing the assignment's `organization_id`. No assignments are backfilled by migration. Organization membership alone therefore grants no legal-entity scope, and neither `User.organization_id`, an OIDC/provider claim, a browser header nor possession of a LegalEntity UUID is an authority fallback. Duplicate membership/entity assignments are prohibited.

The authorization service now provides a narrow legal-entity-scope evaluator and a combined permission-plus-scope evaluator. Usable legal-entity authority requires an active server-side membership in the requested organization, an active LegalEntity owned by that organization and an explicit same-organization scope assignment. The combined evaluator additionally requires all existing M1.2 role-derived permissions. Missing, unknown, inactive and cross-organization state fails closed. Existing organization RBAC remains unchanged for current routes that do not yet operate on a legal-entity-owned resource.

`GET /api/v1/me` now includes a `legal_entities` list within each active membership. The list contains only active LegalEntities reached through explicit local scope assignments and exposes local entity ID, name and status. It exposes no registrations, OIDC subjects, tokens, provider roles/groups or provider authority claims. The matching frontend type was updated, but no organization/legal-entity selector or frontend authority behavior was added.

No LegalEntity, Registration or scope CRUD endpoint and no new permission were introduced. The slice has no production scope-mutation path, so it does not claim audit completeness or fabricate audit events for test/bootstrap setup. Future production administration of these records must be permission-controlled and auditable without unnecessarily logging registration identifiers.

Migration `0012_legal_entity_authority` follows `0011_oidc_login_transactions` and was then the source migration head. It creates only `legal_entities`, `registrations` and `membership_legal_entity_scopes`; adds restrictive ownership/composite tenant foreign keys, organization/entity uniqueness, lifecycle and non-empty/value-period checks, and supporting indexes; creates no default legal entities, registrations, scopes, roles or permissions; and leaves all existing records/tables unchanged. Historical migrations 0001–0011 remain unchanged. SQLite migration/schema-alignment validation and PostgreSQL offline SQL inspection passed, including both intended composite tenant constraints. Migration 0012 was subsequently applied successfully to the primary local PostgreSQL development database from revision 0011, and Alembic confirmed `0012_legal_entity_authority (head)` afterward. This validates successful migration execution on the local PostgreSQL development target; it does not constitute disposable-database, production, RLS or broader PostgreSQL security validation.

Validation: focused M1.4 plus identity/membership/RBAC/auth/self-context/migration/schema-alignment suite — 83 passed, 0 failed, with 18 existing dependency/Alembic deprecation warnings. Full backend suite — 246 passed, 0 failed, with 18 warnings. Frontend authenticated-session tests — 12 passed, 0 failed; ESLint, TypeScript `tsc --noEmit` and the Next.js production build passed. Coverage includes explicit active scope, default deny, permission/scope conjunction, inactive membership/entity denial, cross-organization and unknown UUID denial, database rejection of cross-organization scope and Registration relationships, legacy `User.organization_id` and provider/browser claim non-authority, unchanged organization-only RBAC behavior, `/me` filtering, data preservation, ORM/schema agreement and PostgreSQL offline composite-constraint SQL.

Still incomplete: production LegalEntity/Registration/scope administration and its audit trail; frontend organization/legal-entity selection; invoice legal-entity/version integration in M2; all GST/compliance behavior in M7; PostgreSQL RLS and stronger tenant isolation; live PostgreSQL constraint/security validation; migration/runtime database-role separation; production OIDC provider/deployment configuration; service/Employee authority; delegation; and durable material authorization-denial auditing. M9 approval policy, approval limits, segregation of duties and version-bound approval authority remain out of scope. M1 is not complete.

131. M1.5 — PostgreSQL Tenant Isolation & RLS Foundation

Status: IMPLEMENTED IN SOURCE / LIVE DISPOSABLE POSTGRESQL VALIDATION PASSED

M1.5 keeps the existing explicit organization filters, active OrganizationMembership check and M1.2 RBAC. PostgreSQL RLS supplements those controls; it does not replace them. `get_db()` still creates the request Session before tenant authority is known so browser-session, OIDC identity and membership bootstrap can run. Only after `get_tenant_context()` has authenticated the local human, matched the path and `X-Organization-ID` request context and loaded an active server-side membership does it establish database tenant context.

The trusted organization is retained only in that request Session's in-memory metadata. PostgreSQL receives it through `set_config('app.current_organization_id', <validated UUID>, true)`, making the database value transaction-local. A SQLAlchemy transaction-begin hook reapplies the same already-validated organization when current legacy services commit or roll back and then open another transaction in the same request. A Session cannot switch to a different organization. Closing the request Session rolls back any open transaction; transaction-local state is not copied into the pooled connection or another Session. Missing context produces NULL/false policy predicates and therefore fails closed on protected rows.

Migration `0013_postgresql_tenant_rls` follows `0012_legal_entity_authority` and was then the source migration head. It enables and forces RLS, including for the current table owner, and creates one `USING` plus `WITH CHECK` policy on each of these current tenant-owned business/master-data tables:

- `vendors`
- `invoices`
- `invoice_documents`
- `invoice_validations`
- `invoice_extractions`
- `invoice_reconciliations`
- `employees`
- `ap_work_items`
- `ap_tasks`
- `employee_actions`
- `ap_exceptions`
- `policies`
- `registrations`

`FORCE ROW LEVEL SECURITY` is required because M1.6 role separation is not silently bundled here and the current migration/runtime role may own the tables. The live security test explicitly requires the exercising PostgreSQL role to be neither superuser nor `BYPASSRLS`, verifies both ENABLE/FORCE flags and policy predicates from the PostgreSQL catalogs, and then exercises access through that role. M1.5 creates no database roles, grants or role topology.

The migration also replaces current single-column tenant-to-tenant foreign keys with composite `(resource_id, organization_id)` foreign keys for the invoice/vendor/document/validation/extraction/reconciliation graph and the Employee/work-item/task/action/exception graph. Supporting `(id, organization_id)` unique constraints are added to the referenced parents. Existing rows are neither rewritten nor backfilled; PostgreSQL must validate the new constraints and will abort the migration if historical cross-tenant relationships exist. The existing M1.4 Registration and legal-entity-scope relationships remain composite. Assigned human user references are not tied to legacy `User.organization_id`, because active OrganizationMembership—not that legacy column—defines human organization authority.

The following tables remain intentionally outside M1.5 RLS:

- `organizations`, `users`, `organization_memberships`, `external_human_identities`, `browser_sessions` and `oidc_login_transactions`, because authentication and membership discovery must work before tenant selection;
- `permissions`, `roles`, `role_permissions` and `membership_role_assignments`, plus `legal_entities` and `membership_legal_entity_scopes`, because `GET /api/v1/me` must enumerate the authenticated human's server-side permissions and legal-entity choices across active memberships before one organization is selected;
- `audit_events`, because the existing table currently mixes organization business audit with browser-session/login evidence created before tenant selection and placed using a legacy organization association. Treating `User.organization_id` as RLS authority would violate the locked security model. No audit read API currently exposes this table, existing application queries remain explicitly scoped where present, and separating pre-tenant authentication evidence from tenant business audit remains future security work;
- global `permissions` catalog data and other tables without tenant ownership.

No new production authorization mutation or financial action was added, and no audit event was fabricated for setting ephemeral database context. Existing business/security audit behavior is unchanged.

Validation completed for M1.5:

- focused tenant-context, composite-integrity, RLS migration, authorization, legal-entity, invoice and vendor suite: 59 passed, 0 failed, with 5 existing framework/Alembic deprecation warnings;
- full backend suite: 253 passed, 0 failed, 7 skipped, with 21 existing framework/Alembic deprecation warnings;
- the initial full backend run had 7 skips because `TEST_DATABASE_URL` was not configured; after an explicit empty disposable PostgreSQL database `ap_employee_m15_rls_test` was created and its identity and emptiness were verified, the dedicated live PostgreSQL RLS suite was executed separately and passed: 7 passed, 0 failed, with 4 existing dependency/Alembic deprecation warnings;
- PostgreSQL offline migration SQL passed for forward and reverse `0013`, including all 13 policies, ENABLE/FORCE RLS, fail-closed `current_setting(..., true)` predicates, composite foreign keys and non-destructive/no-backfill SQL;
- SQLite application tests passed for request authority ordering, forged/mismatched organization denial before database binding, bootstrap `/me` behavior, session tenant non-switching, preserved RBAC/legal-entity behavior and representative composite tenant-FK rejection;
- historical migration-head assertions were advanced to `0013`; migrations `0001` through `0012` were not changed.

Live disposable PostgreSQL validation was subsequently executed successfully against the explicitly created empty database `ap_employee_m15_rls_test` using the existing `ap_employee_user` role. Before execution, the target was verified as `ap_employee_m15_rls_test`, the exercising role was verified as `ap_employee_user`, schema CREATE authority was verified for the disposable public schema, and the target was verified to contain no public tables. The live suite then passed 7 tests with 0 failures and 4 existing dependency/Alembic deprecation warnings. The suite exercised the real Alembic migration chain and PostgreSQL RLS behavior, including verification that the exercising role is neither superuser nor `BYPASSRLS`, ENABLE/FORCE RLS and policy catalog state, own-row access, cross-tenant read/write denial, organization-spoof insert denial, composite cross-tenant relationship rejection, missing-context fail-closed behavior, post-commit rebinding, pooled-connection tenant non-leakage, rollback/error non-leakage, bootstrap access and server-validated membership binding. After the run, the fixture downgraded and cleaned the disposable database; direct inspection confirmed its public table list was empty. The primary local `ap_employee` database was not used or modified by the disposable live validation. Before attempting the primary-local migration, a read-only compatibility preflight checked all 16 relationships that `0013` strengthens with composite tenant foreign keys and found 0 cross-tenant relationships. The application/Alembic target was then explicitly verified as `ap_employee`, separately from `TEST_DATABASE_URL` targeting `ap_employee_m15_rls_test`.

A deliberate primary-local `alembic upgrade head` attempt was subsequently made from `0012_legal_entity_authority` to `0013_postgresql_tenant_rls`. It failed while attempting to drop `invoices_vendor_id_fkey` because the migration was executing as `ap_employee_user`, while `invoices` and most older application tables are owned by `postgres`; PostgreSQL reported `must be owner of table invoices`. Alembic was using PostgreSQL transactional DDL, and the failed migration rolled back cleanly. A subsequent `alembic current` confirmed that the primary local database remains at `0012_legal_entity_authority`. Read-only ownership inspection confirmed mixed historical ownership: most older protected tables are owned by `postgres`, while the newer `registrations` table is owned by `ap_employee_user`. No ownership, role, grant or privilege workaround was applied. This is now an explicit dependency on M1.6 migration/runtime database-role separation rather than a reason to broaden the runtime role's authority.

The checked-in live PostgreSQL suite is deliberately destructive only to an empty disposable database, refuses the documented primary database name and any target containing existing public tables, migrates through the real Alembic chain, and cleans up afterward. When an explicit disposable URL is supplied, it is designed to prove: own-row access; omitted/misstated-filter isolation; cross-tenant UPDATE/DELETE/organization-spoof INSERT denial; composite cross-tenant INSERT rejection; missing-context default deny; same-request post-commit rebinding; sequential pooled tenant isolation; rollback/error non-leakage; bootstrap identity/membership access; server-validated membership binding; FORCE-RLS catalog state; and a non-superuser/non-`BYPASSRLS` exercising role. Until that suite actually passes against PostgreSQL, M1.5 must not be represented as live-validated or production-ready.

M1 remains incomplete. Existing primary-local data has been reviewed for the 16 tenant relationships strengthened by `0013` and no cross-tenant violations were found. Applying `0013` to the primary local database is now blocked on the intended M1.6 migration/runtime database-role separation rather than data compatibility. Required remaining work includes M1.6 migration/runtime database-role separation and deployment-controlled privileges; applying and verifying `0013` through appropriate migration authority after that boundary exists; deciding and implementing the longer-term RLS-safe split for tenant business audit versus pre-tenant authentication evidence; production OIDC/provider/deployment and secrets operations; frontend organization/legal-entity selection; service/Employee authority; delegation; durable material authorization-denial auditing; and later milestone authority such as approval limits, segregation of duties and version-bound approvals.

132. M1.6 — Database Roles / Migration & Runtime Authority Separation

Status: IMPLEMENTED / PRIMARY-LOCAL POSTGRESQL DEPLOYMENT AND VALIDATION COMPLETE

M1.6 separates PostgreSQL schema/migration authority from normal application runtime authority. `DATABASE_URL` remains the restricted application-runtime connection, while Alembic now requires the separate `MIGRATION_DATABASE_URL`; there is no fallback from migration authority to the runtime URL. The runtime application therefore does not casually inherit schema-migration authority.

The reviewed PostgreSQL administrative bootstrap was executed transactionally against the intended primary local database `ap_employee`. A dedicated `ap_employee_migration` login now owns all 27 public tables. Both `ap_employee_migration` and `ap_employee_user` are non-superuser, non-`BYPASSRLS`, non-`CREATEDB`, and non-`CREATEROLE`, and `ap_employee_user` is not a member of `ap_employee_migration`. The runtime role retains `USAGE` on the public schema but not `CREATE`; the migration role retains `USAGE, CREATE`. Mixed historical table ownership was normalized to the migration role rather than broadening runtime authority.

Runtime table privileges were reduced to explicitly enumerated application operations. Current validation showed runtime grants across the public tables of 26 SELECT, 18 INSERT, 9 UPDATE, and 1 DELETE privilege. Automatic default runtime grants for future migration-owned or postgres-owned tables and sequences are absent, so future schema objects do not silently become runtime-accessible merely because a migration creates them. Migrations must explicitly grant any runtime operations that a new table actually requires.

Separate local credentials are used for administrator, migration, and runtime authority. The administrator credential is not an application connection URL. `DATABASE_URL` authenticates as the restricted `ap_employee_user`, while Alembic authenticates through `MIGRATION_DATABASE_URL` as `ap_employee_migration`.

Before the role separation, the primary-local M1.5 `0013_postgresql_tenant_rls` migration had failed with `must be owner of table invoices` because the runtime migration connection did not own the older tables. After M1.6 ownership normalization and migration/runtime separation, `alembic upgrade head` successfully applied `0013_postgresql_tenant_rls` through `ap_employee_migration`. `alembic current` then confirmed the primary local database at `0013_postgresql_tenant_rls (head)`. The earlier M1.5 primary-local ownership blocker is therefore resolved through the intended M1.6 authority boundary rather than by granting schema ownership or broad privileges to the runtime role.

Primary-local PostgreSQL catalog validation confirmed that all 13 M1.5 tenant-protected tables have both ENABLE and FORCE ROW LEVEL SECURITY and each has its tenant-isolation policy with both `USING` and `WITH CHECK`. A restricted runtime query without established tenant context returned no visible invoice rows, and an attempted runtime `CREATE TABLE` was rejected with `permission denied for schema public`.

A separate empty disposable PostgreSQL database `ap_employee_test`, owned by `ap_employee_migration`, was configured through `TEST_DATABASE_URL` for destructive integration validation. The dedicated PostgreSQL tenant/RLS suite executed rather than skipping and passed all 7 tests. It verified the exercising runtime role is neither superuser nor `BYPASSRLS`; bootstrap behavior before tenant context; fail-closed protected-table behavior; own-tenant access; cross-tenant update, delete, insert and relationship blocking; sequential pooled-session tenant isolation; rollback/error non-leakage; and establishment of live tenant context only after server-validated membership.

Final backend validation with the disposable PostgreSQL target enabled collected 265 tests and passed all 265 with zero skips and 25 existing framework/Alembic deprecation warnings.

This completes the primary-local M1.6 database-role deployment and validation scope and resolves the pending M1.5 primary-local `0013` deployment blocker. It does not represent production deployment or production readiness. Production credentials and deployment-controlled administration, provider configuration, secrets operations, and later milestone authority/security work remain separate.

133. Roadmap §18 — Initial Frontend Authentication

Status: IMPLEMENTED / FRONTEND TEST AND PRODUCTION-BUILD VALIDATED

The frontend now derives its application identity and organization context from the authenticated backend browser session and `GET /api/v1/me` response rather than from public/mock user or organization configuration. Existing browser-session handling distinguishes unauthenticated, authorization-denied, and backend-unavailable states; browser callers cannot establish authority by supplying development/bearer identity headers; unsafe cookie-authenticated requests follow the existing CSRF contract.

Organization context continues to fail safely: exactly one active organization membership may be selected automatically, zero active memberships produce no organization context, and multiple active memberships require explicit future selection rather than silently choosing one.

Roadmap §18 now also has basic legal-entity context derived only from the already selected authenticated organization membership. Inactive legal entities are excluded. Exactly one active legal entity may be selected automatically, zero active legal entities produce no legal-entity selection, and multiple active legal entities produce `selection_required`; the frontend does not arbitrarily choose among them. No legal-entity authority is derived across multiple organizations.

This milestone does not add organization or legal-entity selector UI and does not broaden backend authorization. Explicit multi-organization or multi-legal-entity selection remains future UI work where required. Backend membership, RBAC, legal-entity scope, tenant isolation, and RLS remain the authority boundaries.

Validation completed for roadmap §18:

- authenticated-session/auth-state frontend suite: 14 passed, 0 failed, 0 skipped;
- Next.js optimized production build completed successfully, including TypeScript validation and static-page generation;
- tracked frontend source contains no `NEXT_PUBLIC_ORGANIZATION_ID`, `NEXT_PUBLIC_USER_ID`, or `NEXT_PUBLIC_LEGAL_ENTITY` authority configuration references;
- `git diff --check` reported no patch/whitespace errors; only the existing Windows LF-to-CRLF working-copy warnings were emitted.

Roadmap §18 is complete in source and local validation. M1 is not yet being declared complete here; roadmap §19 acceptance criteria remain the next explicit validation gate.

134. M1 Acceptance Criterion 9 — Material Authorization Auditability Remediation

Status: IMPLEMENTED IN SOURCE / NON-LIVE BACKEND VALIDATION PASSED / LIVE POSTGRESQL REGRESSION NOT RUN

Material authorization denials are now durably audited for the four current M1 operations whose authority decisions have financial or controlled-master-data significance: invoice approval, invoice completion, invoice correction and vendor creation. Ordinary read denials retain their previous behavior and are not expanded into durable audit writes.

For an attributable material denial, the request/business Session is rolled back before a distinct audit Session starts its write. Only the independent denial-audit transaction is committed; the rejected business transaction is never committed. Failure to roll back the request transaction or commit the audit evidence fails closed with a generic service-unavailable response, rolls back the audit transaction and does not expose the database error. Successful material actions continue to store ALLOWED authorization evidence inside their existing business audit event so that the event and business mutation commit or roll back atomically.

Denial events use the existing `audit_events` schema and the stable `authorization.material_denied` event type. Evidence is restricted to server-defined actor type, material action, DENIED decision, exact required permission, stable reason category and an attempted target description. Invoice UUIDs taken from a request path are explicitly marked as unverified attempted references; the authorization dependency does not load the invoice merely to enrich denial evidence. Request bodies, arbitrary headers, cookies, tokens, claims and raw exception messages are not persisted.

Attribution remains fail-safe. Pre-authentication failures are not written as tenant audit events. A path/header organization mismatch and a completely missing membership are not attributed to a client-selected tenant. An inactive existing membership may be audited because the exact actor/organization relationship was verified server-side, and active-membership RBAC denials are audited after trusted tenant context is established.

No migration, schema, PostgreSQL grant, role or RLS change was required. `audit_events` remains outside M1.5 RLS for the previously documented mixed pre-tenant/business-audit reason, and the existing M1.6 runtime INSERT privilege on that table is sufficient. FORCE RLS, transaction-local tenant binding and migration/runtime authority separation were not changed.

Validation for this remediation:

- focused authorization, material-audit, workflow, invoice and vendor suite: 58 passed, 0 failed, with 2 existing framework deprecation warnings;
- full non-live backend suite with the destructive disposable-PostgreSQL module explicitly excluded: 268 passed, 0 failed, with 23 existing framework/Alembic deprecation warnings;
- tests prove one durable safe denial event, correct actor/organization/action/permission/reason, unchanged business state for all four operations, unchanged approval/completion status, non-material denial behavior, inactive/missing/mismatched-membership attribution, generic fail-closed audit-write failure, rollback-before-audit ordering under SQLite `StaticPool`, successful-action audit atomicity and exclusion of secret sentinel values;
- a live PostgreSQL rollback-before-independent-audit regression was added to the guarded disposable-database suite, but was not run in this validation because `TEST_DATABASE_URL` was absent. `DATABASE_URL` was not substituted.

This section records the criterion 9 remediation and its current evidence only. It does not declare M1 complete; final M1 acceptance remains a separate all-criteria decision.

135. Roadmap §19 — Final Independent M1 Acceptance Audit

Status: COMPLETE — 10/10 M1 ACCEPTANCE CRITERIA PASSED

The finished working tree was independently audited against roadmap §19 and
the implementation, migrations, current tests and documentation. All ten M1
acceptance criteria passed: genuine authentication; server-derived identity;
fail-closed spoofed/ambiguous authority headers; verified membership; basic
RBAC; legal-entity scope; application and PostgreSQL tenant isolation;
authenticated frontend identity; durable material authorization evidence; and
PostgreSQL-specific security tests.

The final audit confirmed the completed criterion 3 remediation directly from
raw ASGI header behavior. Repeated `Authorization`, `X-Organization-ID`, and
development `X-User-ID` field instances are rejected case-insensitively before
credential verification, membership lookup or tenant binding, including
identical and conflicting duplicates and both value orderings. Comma-combined
single fields continue through normal JWT/UUID validation and fail closed;
unrelated repeated headers remain allowed. Ordinary and material protected
dependencies share the guard, and ambiguous requests do not create trusted
tenant-attributed denial evidence.

The authenticated frontend organization contract was also verified. `/me`,
login, callback, CSRF and logout remain organization-unscoped. Exactly one
active `/me` membership creates an immutable organization API whose route
prefix and single `X-Organization-ID` header use the same captured ID; caller
`Authorization`, `X-User-ID`, and `X-Organization-ID` overrides are rejected.
Zero active memberships provide no scoped API, and multiple active memberships
require selection. Unsafe scoped requests retain the CSRF contract. Backend
membership, RBAC and RLS remain authoritative.

The criterion 9 implementation was rechecked after the header and frontend
changes. The four current material operations are invoice approval, invoice
completion, invoice correction and vendor creation. Attributable denials roll
back the request/business Session before an independent audit transaction is
started and committed; the business transaction is never committed to retain
denial evidence. Audit-write failure returns a generic 503 and fails closed.
Allowed evidence remains in the same transaction as successful business work.
Only verified actor/organization relationships are attributed, and allowlisted
metadata excludes bodies, arbitrary headers, cookies, tokens, claims and raw
database errors.

Final validation on 2026-09-23:

- complete backend suite: 306 passed, 8 skipped, 0 failed; all eight skips were
  the guarded live PostgreSQL module because `TEST_DATABASE_URL` was absent
  from the audit process;
- focused duplicate-authority-header and material-authorization-audit suites:
  48 passed, 0 failed;
- complete frontend suite: 17 passed, 0 failed;
- frontend production build: passed, including TypeScript and page generation;
- frontend lint: passed; and
- `git diff --check`: no patch/whitespace errors, only Windows line-ending
  conversion warnings.

The absent `TEST_DATABASE_URL` was not replaced with `DATABASE_URL`, and the
primary database was not used. The already completed guarded run against the
verified empty disposable PostgreSQL target remains the live evidence: all
eight tests passed, including restricted-role/FORCE-RLS catalog checks,
pre-context fail-closed behavior, own-tenant access, cross-tenant write and
relationship blocking, pooled and rollback/error non-leakage, server-validated
membership binding, and rollback-before-independent-denial-audit commit. This
supersedes section 134's then-accurate statement that its newly added eighth
regression had not yet been run.

The finished working-tree scope contains only the combined criterion 9,
criterion 3 and frontend organization-contract implementation/tests plus M1
documentation closure. No migration, schema, grant or RLS implementation was
changed by these acceptance fixes. At that M1 acceptance point, no M2 work had
started.

M1 implementation acceptance is complete. This does not mean Final V1 is
complete or that the system is production-ready. In particular, a production
OIDC provider/deployment has not been selected, configured or end-to-end
validated; production secrets, infrastructure and launch controls remain
separate work.

136. M2 Authoritative Invoice Foundation — Historical Checkpoint #1

Status at this checkpoint: IMPLEMENTED AND ACCEPTED / M2 THEN IN PROGRESS

Migration `0014_m2_invoice_versions` follows
`0013_postgresql_tenant_rls` and was the source Alembic head at that checkpoint. It is
accepted and applied. It adds the stable invoice legal-entity/current-version/
row-version foundation, immutable authoritative invoice and line-version
tables, tenant-safe and same-invoice relationships, legacy Version 1 backfill,
FORCE RLS and restricted runtime privileges. Unresolved legacy invoice
legal-entity ownership remains `NULL`; the migration does not infer it.

The accepted application slices now create Version 1 atomically, use the
current version for invoice API reads and current internal business consumers,
and append controlled human correction versions without writing corrected
facts back to legacy invoice columns. Correction copies line snapshots,
preserves immutable history, uses strict strong `If-Match` plus PostgreSQL row
locking, enforces the correction legal-entity rule described in section 33,
and commits the new version, lines, pointer, row version and success audit as
one unit. The correction implementation was accepted with the normal suite and
real disposable-PostgreSQL concurrency validation.

At that checkpoint M2 was not complete. Remaining work then included the document/evidence foundation;
immutable extraction attempts and candidates; explicit candidate-to-authority
promotion; binding important derived results to input/version identities;
fingerprints and stale-result detection/invalidation; frontend distinction
among evidence, candidates and authoritative truth; lifecycle integration; and
the remaining M2 integration and acceptance verification. AI/extraction output
was non-authoritative unless explicitly promoted.

137. M2 Final Implementation and Completion

Status: M2 COMPLETE — FINAL INDEPENDENT ACCEPTANCE PASSED

The current source migration head and primary development database revision
are `0018_m2_derived_result_provenance`. No primary database migration is
required for this documentation and UI consistency closure.

M2 now keeps Invoice as stable identity and lifecycle, with an authoritative
`current_version_id` pointing to immutable InvoiceVersion snapshots and
InvoiceLineVersion history. Valid legacy invoices received a truthful initial
version; new invoices create Version 1. Controlled human correction and
explicit candidate promotion append N+1 rather than rewriting N. Correction
records actor, reason and changes; promotion records selected candidate
acceptance and durable `source_extraction_id`. Neither operation makes AI
evidence authoritative without an explicit authorized act.

Document/DocumentLink provide stable, tenant-scoped evidence identity,
content hash for new evidence (legacy unknown hashes remain NULL),
source/security metadata and storage reference. Immutable
extraction attempts, candidate fields and evidence anchors preserve AI
interpretation separately from invoice authority. Downstream failure does not
rewrite a completed extraction attempt. The current create/correction/
promotion flow is still header-oriented; deeper line authoring, production
intake/storage and downstream matching remain later work.

New validation and reconciliation results bind the exact source
InvoiceVersion. Reconciliation also retains its immutable extraction input and
appends a new row for every run. Historical rows are never rewritten to mark
them stale. Read/gate-time freshness is CURRENT when modeled inputs are still
current, STALE when proven inputs changed, and UNVERIFIED when legacy
provenance or required input is missing. Persisted duplicate clearance is
RECHECK_REQUIRED for current use until the existing duplicate query runs
again. CURRENT describes input freshness, not a passing business outcome.
Workflow readiness and review resolution reject stale supporting results;
correction/promotion serialize authority changes on the stable Invoice row.
The prototype Employee CHECK_DUPLICATE and VALIDATE_INVOICE action outputs
carry server-written source provenance, and planner/interpreter checks prevent
old or malformed proof from suppressing current work or producing CONTINUE.

The invoice workspace distinguishes current authoritative truth, extraction
candidate evidence and historical validation/reconciliation outcomes, including
CURRENT, STALE, UNVERIFIED and RECHECK_REQUIRED. The Overview queue now reads
the same authenticated organization invoice API as Invoices; it no longer
displays demo/local-only invoices. Approval guidance reflects Approved and
Completed statuses. Invoice lists and detail preserve the source currency,
show unknown totals as unavailable, and do not invent a verified owner.
Backend scope and legal-entity permissions remain
enforced by existing authenticated API paths and PostgreSQL FORCE RLS.

M2 is complete following final independent acceptance. This is not Final V1
completion or a claim of production readiness. Known M2 limits:
vendor-name freshness compares the
current normalized value with the observed value and cannot detect an
away-and-back rename; approval itself does not repeat the duplicate query
after readiness; a failed historical validation stays historical if a later
duplicate disappears, while its old action is rechecked and cannot suppress
current validation; and the frontend does not invent version origin/history
fields absent from its backend read contract. Human correction has actor,
reason and changed-field audit evidence, but no correction-specific document
reference. The explicit section 32 M2 acceptance list requires versioned
corrections; richer evidence association remains a Final V1 depth question.

138. M3 Slice 1 — Durable Job State and Transactional Creation

Status: COMPLETE — M3 SLICE 1 ACCEPTANCE PASSED

M3 — Durable Execution & Controlled Employee Runtime has completed its first
bounded slice: durable background-job state and safe transactional creation.
Source migration head is `0019_background_job_foundation`. The primary
development database `ap_employee` is at
`0019_background_job_foundation`; migration 0018 → 0019 was applied
successfully.

Primary verification confirmed that `background_jobs` and
`background_job_runs` exist and are owned by `ap_employee_migration`. Both
tables have RLS enabled, FORCE RLS enabled and tenant-isolation policies. The
runtime role `ap_employee_user` has exactly SELECT and INSERT on both tables,
with no UPDATE or DELETE grants.

The only registered creation type is `AP_WORK_ITEM_STEP`, version 1, carrying
the durable APWorkItem UUID reference. Registration validates its typed payload
and same-tenant APWorkItem existence. The job begins PENDING with zero
attempts. The enqueue service uses the caller's validated-tenant Session and
does not commit internally, so the caller's business change and job commit or
roll back together. Savepoint-based insertion and database uniqueness arbitrate
concurrent tenant/job-scoped idempotency keys. A matching key returns the
existing job; reuse for different work is rejected. Job-level idempotency is
not an exactly-once guarantee for future business handlers.

Slice 1 includes the BackgroundJob durable-state foundation,
BackgroundJobRun attempt-history foundation, registered `AP_WORK_ITEM_STEP` v1
creation contract, typed reference payload, same-tenant APWorkItem validation,
caller-owned transaction semantics, savepoint-based concurrent idempotency
handling and tenant-scoped RLS/grant foundation.

Final live PostgreSQL validation passed: the focused M3 PostgreSQL suite passed
6 tests with 0 skipped and 0 failures. The full backend suite, using explicit
disposable PostgreSQL URLs and disposable database `ap_employee_test`, passed
513 tests with 0 skipped, 0 failures and 58 warnings. Independent read-only
review result: `M3 SLICE 1 ACCEPTANCE: PASS`.

Slice 1 does not implement worker execution, atomic claim / `SKIP LOCKED`,
lease renewal or fencing, retry/backoff, stale-lease recovery, dead-letter
execution behavior, scheduler, transactional outbox or controlled Employee
runtime conversion. M3 is not complete. Next planned work is M3 Slice 2 —
atomic per-tenant worker claim plus bounded lease/attempt creation/fencing
foundation.

139. M3 Slice 2 — Atomic Tenant Job Claim and Lease Foundation

Status: COMPLETE — M3 SLICE 2 ACCEPTANCE PASSED

Source migration head is `0020_background_job_claim_attempts`, following
`0019_background_job_foundation`. The primary development database
`ap_employee` is at `0020_background_job_claim_attempts`. Migration
`0019_background_job_foundation` → `0020_background_job_claim_attempts` was
applied successfully, and primary migration verification passed.

Primary verification confirmed that BackgroundJobRun supports open attempts
with NULL `finished_at`, `outcome` and `failure`, with the structural
open/closed-attempt CHECK constraint. `background_jobs` and
`background_job_runs` remain owned by `ap_employee_migration`; RLS and FORCE
RLS remain enabled, with tenant-isolation policies present. Runtime role
`ap_employee_user` retains SELECT and INSERT on both tables. It has no broad
table UPDATE and no DELETE grant. `background_jobs` has column-level UPDATE
only for `status`, `attempt_count`, `lease_owner`, `lease_expires_at` and
`updated_at`. `background_job_runs` has no runtime UPDATE or DELETE.

Live migration and test validation used only the explicit disposable
`ap_employee_test` database.

`claim_next_job` uses the caller's validated tenant Session and PostgreSQL
`FOR UPDATE SKIP LOCKED` to select one due, registered
`AP_WORK_ITEM_STEP` version 1 PENDING job ordered by run-after then ID. It
atomically changes the job to RUNNING, increments its attempt count, sets a
bounded lease and inserts one open BackgroundJobRun. PostgreSQL live-clock
time establishes the attempt start and expiry, avoiding transaction-start
clock drift. The default lease is the job timeout plus 30 seconds (330 seconds
for the current registered type); an explicit lease must cover that minimum
and be no more than 3,600 seconds. The immutable claim result carries tenant,
job and run IDs, attempt number, lease owner and expiry for later fencing.
The caller alone commits or rolls back; no work executes in this slice.

Migration 0020 permits null `finished_at` and `outcome` for an open run, with a
check requiring `failure` to be null too. Existing valid closed runs remain
valid. Downgrade refuses while open runs exist. The runtime role retains
SELECT and INSERT on both job tables, gains column-level UPDATE only for the
five job claim-transition columns, and still has no broad job UPDATE or
job/run DELETE or run UPDATE. Migration ownership, ENABLE/FORCE RLS, tenant
policies and the composite run-to-job tenant relationship remain in force.

Slice 2 provides tenant-scoped `claim_next_job`, PostgreSQL
`FOR UPDATE SKIP LOCKED`, deterministic due-job ordering, PENDING-only
eligibility, attempt-count increment, RUNNING transition, bounded lease
creation, open BackgroundJobRun creation, caller-owned transaction semantics,
rollback atomicity, immutable claim identity carrying run ID plus attempt
number for later fencing, and column-limited runtime UPDATE authority.

Validation: focused Slice 2 live PostgreSQL suite — 9 passed, 0 skipped,
0 failed; historical Slice 1 PostgreSQL suite — 6 passed, 0 skipped, 0 failed;
affected background-job, migration and tenant/RLS regressions — 55 passed,
0 skipped, 0 failed; full backend suite — 522 passed, 0 skipped, 0 failed,
64 warnings. Tests exercised separate PostgreSQL connections for competing
workers and `SKIP LOCKED` progress, rollback atomicity, cross-tenant denial,
exact column grants, FORCE RLS/ownership and downgrade refusal/preservation.
Independent read-only review result: `M3 SLICE 2 ACCEPTANCE: PASS`.

Slice 2 does not implement worker daemon/loop, AP work execution,
completion/failure transitions, retry/backoff, stale-lease recovery, lease
renewal/heartbeat, dead-letter processing, scheduler, reminders, integration
polling, transactional outbox, Employee runtime conversion or frontend work.
Slice 2 is complete; M3 is not complete.

140. M3 Slice 3 — Fenced Job Attempt Finalization

Status: COMPLETE — M3 SLICE 3 ACCEPTANCE PASSED

Source migration head is `0021_background_job_finalization`, following
`0020_background_job_claim_attempts`. The primary development database is
`ap_employee`, currently at `0021_background_job_finalization`. Migration
`0020_background_job_claim_attempts` → `0021_background_job_finalization`
was applied successfully and primary migration verification passed. Live
test validation used only the explicit disposable `ap_employee_test` database.

`complete_claimed_job` and `fail_claimed_job` require a validated tenant
Session and the persisted Slice 2 claim identity. They lock the BackgroundJob
then BackgroundJobRun with PostgreSQL `FOR UPDATE`, obtain one fresh
`clock_timestamp()` after both locks, and reject missing, stale, mismatched,
closed or expired claims. The persisted lease expiry is authoritative and
equality is expired. Both services flush the job and run changes together;
the caller alone commits or rolls back. A second or conflicting finalization
is rejected.

Successful finalization closes the run as COMPLETED, changes the job to
COMPLETED and clears its lease. Technical failure closes the run and moves the
job to nonclaimable FAILED_TECHNICAL with only a controlled structured
technical code. This is a holding state for later retry/dead-letter policy,
not an AP business outcome. Attempt count and run-after are unchanged.

Migration 0021 adds the technical state and outcome with structural failure
checks. It converts the two failure fields to PostgreSQL JSONB so duplicate
input keys cannot remain hidden in stored failure data; FAILED_TECHNICAL
requires exactly one of the two controlled two-key objects. Existing valid
0020 closed rows are preserved; new or updated COMPLETED runs cannot carry
failure. On primary, the job and run tables remain owned by
`ap_employee_migration`; RLS and FORCE RLS remain enabled. Tenant-isolation
policies and restrictive runtime INSERT/UPDATE history policies exist for
`background_job_runs`. Runtime role `ap_employee_user` retains SELECT and
INSERT on both tables, with no table-wide UPDATE or DELETE. Its
`background_jobs` column UPDATE is limited to `status`, `attempt_count`,
`lease_owner`, `lease_expires_at`, `updated_at` and `last_failure`; its
`background_job_runs` UPDATE is limited to `finished_at`, `outcome` and
`failure`. The composite tenant relationship remains in force.

Validation: Slice 3 PostgreSQL suite — 12 passed, 0 skipped, 0 failed; Slice 2
PostgreSQL regression — 9 passed, 0 skipped, 0 failed; Slice 1 PostgreSQL
regression — 6 passed, 0 skipped, 0 failed; affected regressions — 57 passed,
0 skipped, 0 failed; full backend — 534 passed, 0 skipped, 0 failed.
Independent review result: `M3 SLICE 3 ACCEPTANCE: PASS`. Primary migration
verification: PASS.

Slice 3 provides `complete_claimed_job` and `fail_claimed_job`, actual
persisted fencing enforcement, deterministic job → run locking, PostgreSQL
`clock_timestamp()` authority and persisted lease validation. It rejects
stale, expired or mismatched claims, finalizes the job and run atomically,
stores controlled technical failure payloads as JSONB, prevents hidden
duplicate-key content, closes each run once, and preserves caller-owned
transaction semantics.

Slice 3 does not implement worker daemon/loop, AP business execution,
AP/business exception handling, RETRY assignment, retry scheduling/backoff,
stale-lease recovery, lease renewal/heartbeat, max-attempt disposition,
dead-letter processing, cancellation behavior, scheduler/reminders,
integration polling, transactional outbox, Employee runtime conversion or
frontend work. M3 is not complete.

141. M3 Slice 4 — Bounded Technical Retry and Lease Recovery

Status: COMPLETE — M3 SLICE 4 ACCEPTANCE PASSED

Source migration head is `0022_background_job_retry_recovery`, following
`0021_background_job_finalization`. The primary development database
`ap_employee` is at `0022_background_job_retry_recovery`. Migration
`0021_background_job_finalization` → `0022_background_job_retry_recovery`
was applied and primary migration verification passed. Live validation used
only the explicit disposable `ap_employee_test` database.

`disposition_failed_job` locks a tenant-owned FAILED_TECHNICAL job and
checks its closed current run and matching controlled failure evidence.
For registered `AP_WORK_ITEM_STEP` v1, the existing maximum is three total
attempts. Only `TRANSIENT_PRE_EXECUTION_FAILURE`, positively known to have
occurred before any consequential handler effect, is retryable. Remaining
attempts use deterministic PostgreSQL-time backoff of 30 seconds after the
first attempt and 60 seconds after the second; disposition leaves the attempt
count and closed run unchanged. `EXECUTION_ERROR` and `TIMEOUT` have unknown
external outcomes and go to DEAD_LETTER without automatic replay. Exhausted
attempts also go to DEAD_LETTER. Due RETRY jobs can be claimed with the same
tenant-scoped `FOR UPDATE SKIP LOCKED` path, receiving a new run and higher
attempt number.

`recover_next_expired_job` selects one expired tenant-owned RUNNING job with
`FOR UPDATE SKIP LOCKED`, then locks its open current run in job → run order.
It uses a fresh PostgreSQL `clock_timestamp()` after locking, closes the
abandoned attempt once as LEASE_EXPIRED with controlled TIMEOUT evidence,
clears the lease, and applies disposition in the same caller-owned transaction.
For the current registered job type, recovery dead-letters the job because
an expired lease does not establish that consequential work had no effect.
The old claim cannot pass Slice 3 fencing after recovery. Neither service
commits internally.

Migration 0022 extends the exact JSONB technical-failure checks with the
one controlled pre-execution code, requires an exact TIMEOUT payload for
new or updated LEASE_EXPIRED run history, and preserves valid 0021
LEASE_EXPIRED rows unchanged with a PostgreSQL NOT VALID CHECK. It adds a
tenant-scoped partial expired-lease index,
and permits only column-level runtime UPDATE of `background_jobs.run_after`
beyond prior grants. The restrictive run-history UPDATE policy now permits
one-time closure as LEASE_EXPIRED while keeping closed runs and identity
columns immutable to runtime. RLS, FORCE RLS, migration-role ownership,
and tenant policies remain in force. Both job tables are owned by
`ap_employee_migration`; runtime role `ap_employee_user` retains SELECT and
INSERT on both, has no table-wide UPDATE or DELETE, and has column-level
UPDATE only on `background_jobs.status`, `attempt_count`, `lease_owner`,
`lease_expires_at`, `updated_at`, `last_failure`, and `run_after`, plus
`background_job_runs.finished_at`, `outcome`, and `failure`. Downgrade
refuses active RETRY jobs, new technical-failure payloads or LEASE_EXPIRED
history.

Primary verification confirms the controlled
`TRANSIENT_PRE_EXECUTION_FAILURE` vocabulary alongside the existing
`EXECUTION_ERROR` and `TIMEOUT` codes, the LEASE_EXPIRED structural rule,
and the expired-RUNNING lookup index. RLS is enabled and FORCE RLS remains
enabled on both job tables.

Final validation: Slice 4 PostgreSQL — 15 passed, 0 skipped, 0 failed; Slice 3
PostgreSQL regression — 12 passed, 0 skipped, 0 failed; Slice 2 PostgreSQL
regression — 9 passed, 0 skipped, 0 failed; Slice 1 PostgreSQL regression —
6 passed, 0 skipped, 0 failed; affected regressions — 52 passed, 0 skipped,
0 failed; full backend — 549 passed, 0 skipped, 0 failed. Independent review:
`M3 SLICE 4 ACCEPTANCE: PASS`.

Slice 4 provides deterministic FAILED_TECHNICAL disposition; retry only for
positively known `TRANSIENT_PRE_EXECUTION_FAILURE`; fail-closed DEAD_LETTER
disposition for `EXECUTION_ERROR` and `TIMEOUT` in current
`AP_WORK_ITEM_STEP` v1; deterministic PostgreSQL-time backoff; due RETRY
claiming with monotonic new attempts; expired RUNNING lease recovery and
LEASE_EXPIRED run closure; preserved stale-worker fencing; attempt exhaustion
to DEAD_LETTER; caller-owned transaction semantics; and concurrency-safe
recovery and disposition.

Cancellation remains deferred. No worker daemon/process loop, AP business
execution, AP/business exception retry, lease renewal/heartbeat, general
scheduler, reminders, integration polling, transactional outbox,
WorkItem/Task/Action runtime redesign, registered action gate, Employee
runtime conversion, frontend work or launch observability is implemented.
M3 is not complete.

M3 Slice 5 Pass 2, internal Chunk 1 (October 2026, accepted)

Source head at Chunk 1 acceptance was `0024_controlled_employee_execution_authority`, following
the accepted `0023_controlled_employee_runtime` foundation. This authority-only
migration adds the approved worker column reads, evidence/audit INSERT,
column-limited execution UPDATE and lock-only Invoice/Employee UPDATE privilege.
Authenticated ServiceIdentity ceilings and restrictive evidence/actor policies
confine this authority. Memberships, LegalEntities and audit events now have
FORCE RLS; existing API discovery and separate human denial auditing remain
available. Downgrade restores the 0023 authority without deleting history.
No new business fields or execution-link uniqueness constraints are introduced.
This work was applied only to disposable `ap_employee_test`; it does not update
the primary database deployment described above.

The immutable registered definitions are exactly CHECK_DUPLICATE v1 and
VALIDATE_INVOICE v1. Human-only provisioning appends AP_DETERMINISTIC_CHECKS v1
assignment/revocation revisions under `employee.capabilities.manage`, with
Employee locking, initiating membership evidence and atomic HUMAN audit.
There is no automatic assignment/backfill.

The new authorized bounded enqueue service requires validated human membership,
`invoice.process`, legal-entity scope when an entity is present, current invoice
version/row version, an active Employee and its latest explicit capability.
Invoice then WorkItem locks serialize acceptance; an equivalent active step is
reused before a new plan is created. Plan revision, Task, versioned Action,
bounded WorkItem-reference job and HUMAN authorization/acceptance audits are
flushed in one caller-owned transaction. The job idempotency key derives from
the persisted plan revision UUID. The two new API commands are capability
revision and Employee-step enqueue; neither dispatches a handler. Controlled
planning recognizes only registered versioned current proof, preserves
duplicate-before-validation ordering and stops for open blocking exceptions.

Chunk 1 implements durable intent only. Controlled execution is described in
the Chunk 2 section below. Technical retry/dead-letter orchestration and business
projection remain Chunk 3 work. Worker daemon, scheduler and outbox remain
unimplemented. M3 is incomplete.

Chunk 1 validation: focused suite 47 passed; Pass 1 security 13 passed with the
two owner-contamination cases deselected because TEST_ADMIN_DATABASE_URL is
intentionally absent; affected M3 job regressions 44 passed; affected M1/M2 and
Employee regressions 246 passed. Full backend validation was not run in this
chunk. Accepted 0023 remains unchanged; no commit or push was performed.

Chunk 1 focused remediation (October 2026, independent Extra High re-review passed):
ordinary enqueue now rejects unsuccessful terminal controlled relationships
without creating a new plan UUID, job idempotency key or retry budget. Only a
coherent relationship with COMPLETED Action, Task and Job can return to the
existing planner; current clean duplicate proof still permits VALIDATE_INVOICE.
Both active reuse and terminal progression inspect every Task/Action linked to
the latest accepted plan, irrespective of status, and require exactly one of
each with coherent work/Employee/job references. Rejection tests check unchanged
plan/task/action/job/audit counts before and after rollback. Forged-GUC INSERT
tests now forge after SAVEPOINT creation and assert the actual setting directly
before the denied write. Historical RBAC catalog expectations use an independent
literal. No schema, grant, policy or recovery endpoint changed; 0023 and 0024
remain unchanged by this remediation.

Remediation validation: targeted correctness/security selection 29 passed;
complete Chunk 1 suite and historical RBAC tests 70 passed (68 plus 2);
affected M1/M2/M3 regressions 290 passed; Pass 1 non-admin security 13 passed,
with the same two owner-contamination cases deselected for the intentionally
absent TEST_ADMIN_DATABASE_URL. Full backend validation remains deferred.

M3 Slice 5 Pass 2, internal Chunk 2 security remediation (2026-10-02)

S3 follow-up (2026-10-19): Astra closed S1/S2 but blocked acceptance on X1
(NULL protected outcome) and X2 (missing/filtered required certificates). Those
two defects were remediated and the independent Astra re-review returned PASS.
Chunk 2 is accepted; its accepted migration and authority boundary are preserved.

The accepted Chunk 2 baseline is `0025_controlled_employee_database_execution`;
unpublished 0025 was replaced during that remediation. Chunk 3 adds 0026 below.
Accepted 0023, 0024 and 0025 remain unchanged.
The database is the authoritative execution boundary. Python Session.info,
context objects and mutable Action/Task projections do not authorize execution.

The migration-owned `ap_execution` schema contains fixed-search-path, static,
typed functions owned by the restricted NOLOGIN/NOINHERIT
`ap_employee_execution_owner`. The owner has the narrow execution columns and
evidence INSERT grants, authenticated session_user tenant RLS, no table/schema
ownership, no BYPASSRLS, and no persistent CREATE. Migration membership is
SET-only. PUBLIC/API cannot execute the functions; workers receive exactly five
public signatures. Internal helpers are inaccessible. Direct worker UPDATE and
INSERT authority from 0023/0024 is revoked, including Job/Run claims, leases,
completion, failure/recovery fields, gate fields, outputs, validation, exceptions
and audit. Existing tenant-scoped worker reads remain available.

`claim_next_step` derives the ACTIVE AP_WORK_ITEM_STEP ServiceIdentity from
session_user, claims with deterministic ordering/SKIP LOCKED, and writes immutable
Run claim identity and full xid8 transaction provenance. Claim is committed
separately. `execute_claimed_step` requires READ COMMITTED, a different committed
claim transaction, the exact claiming principal (same-tenant A2 cannot
substitute), a live PostgreSQL-time fence and exactly one open Run. It locks Job,
Run, Invoice, WorkItem, Employee, Task and Action, then independently gates,
calculates, projects, audits and completes in one caller-owned transaction.

Protected append-only `controlled_step_executions` binds each handled Action and
Run to its tenant, plan, WorkItem, invoice/version, accepted row version,
authenticated ServiceIdentity, full execution xid8, gate and canonical result.
There is at most one record per Run and per Action. Worker/API have only
tenant-scoped SELECT. New validation plans reference the exact trusted clean
duplicate execution through `prerequisite_execution_run_id`; historical rows
remain nullable and uncertified. Controlled planning never promotes mutable
Action JSON into trusted prerequisite evidence.

The central database gate checks complete relationship cardinality, registered
action/version/task, current Employee/capability, recorded HUMAN initiation
provenance, legal entity, invoice version/row version and blocking exceptions.
The outcome CHECK explicitly rejects UNKNOWN and requires a non-NULL legal
business outcome for ALLOWED; valid DENIED/STALE results retain NULL outcomes.
SQL prerequisite comparisons use NULL-safe IS DISTINCT FROM predicates. Python
discovery uses immutable Run claim provenance and prerequisite links before
gate/outcome selection. Completed database-mediated work requires a certificate;
legacy/null-provenance work remains uncertified. Structure, cardinality and legal
canonical results are validated before freshness selection. X1/X2 regressions
verify integrity failure and rollback even with simultaneous input staleness;
intact outdated proof retains OBSOLETE/STALE behavior.

Exactly CHECK_DUPLICATE v1 and VALIDATE_INVOICE v1 have database implementations
matching the V1 Python calculation semantics. Clean duplicate checking completes
Action/Task/Job and leaves WorkItem WORKING. Duplicate evidence creates/reuses a
DUPLICATE exception and leaves WAITING_FOR_HUMAN. Missing/blank invoice number
produces a warning and WAITING_FOR_HUMAN, without clean proof or a fake exception.
Validation evidence is inserted while Action is RUNNING/ALLOWED; completed
canonical Action output precedes exception creation. Failed validation uses a
SYSTEM exception and WAITING_FOR_HUMAN. Clean validation leaves WorkItem BLOCKED
because the next AP stage is unsupported. Neither control completes AP lifecycle.
Controlled waiting does not write waiting_since or the legacy waiting event.

DENIED produces Action BLOCKED/DENIED, Task WAITING and WorkItem BLOCKED. STALE
produces Action BLOCKED/STALE, Task CANCELLED and WorkItem BLOCKED. Both deliveries
complete Job/Run as handled. Audit attribution is generated by the executor:
AI_EMPLOYEE, authenticated ServiceIdentity, controlled Employee, user NULL.
Business/evidence/audit/history writes precede a fresh final fence and atomic
Run/Job completion. Calculation, evidence, audit, completion, lease or caller
errors roll back the attempt and leave the separately committed claim/open Run.

`execute_claimed_employee_step` is a thin database adapter with bounded technical
errors and no commit. Prototype runner/dispatcher/private handlers reject
unconditionally, including fabricated Python permits. No existing commit
statements were removed: the protected path does not call legacy committing
helpers, preserving unrelated human command transaction ownership. API/human
generic job services retain their existing boundary. Restricted-worker generic
failure/disposition/expired-recovery services use only bounded database functions;
they do not project business state and are not wired to controlled technical
execution errors. No worker daemon, scheduler, outbox or execution API was added.

The new execution-owner bootstrap script records deployment provisioning and
contamination checks; it was not run because local roles were already manually
provisioned. All six test URLs, including A2, are guarded by exact disposable
database/principal checks. Only `ap_employee_test` was migrated/tested; primary
`ap_employee` was not touched. Downgrade refuses protected claim/history/
prerequisite provenance or live jobs; safe empty downgrade restores exact accepted
0024 authority, with no migration deletion or rewriting of historical evidence.

Focused corrected 0025/execution/proof validation after S3 remediation:
243 passed (24 new S3 tests, 210 existing execution tests, 9 migration tests). This
includes actual restricted raw-SQL attacks, A2 substitution, isolation, locks,
fencing, independent attempt rollback failures, corruption classification,
guarded migration lifecycle and SQL/Python calculation parity. Missing-number
validation calculation parity temporarily exposes only the read-only internal
calculation in the disposable fixture and restores its exact ACL; production
validation still requires trusted clean duplicate proof.

Prior security-remediation regressions: 446 passed across Chunk 1, Pass 1 non-admin security,
M1/M2/M3 job lifecycle, freshness/provenance, Employee planning/decisioning,
invoice workflows, tenant RLS, authentication/authorization migrations,
role separation, extraction and document evidence. Two admin-only cases were
deselected. Exact historical security catalogs remain independent literals;
head-level assertions include the new protected history and owner policies.
After default-privilege preflight hardening, the affected head-level RLS,
role-separation, schema, RBAC and candidate-promotion selection also passed
32 tests. Full diff review, Python syntax parsing and `git diff --check` passed.

S3 follow-up affected regressions (2026-10-19): 179 passed, 0 failed, 0 skipped,
2 admin-only cases deselected. This selection covers accepted Chunk 1, Pass 1
restricted-worker authority, job claim/finalization/recovery, Employee
planning/decisioning, M2 freshness/provenance, tenant RLS, schema alignment and
historical RBAC expectations. The 243-test focused PostgreSQL run had 0 failed,
0 skipped and 0 deselected, including the existing SQL/Python parity cases.

The two owner-contamination cases require intentionally absent
TEST_ADMIN_DATABASE_URL and remain unrun. Full backend validation remains
mandatory before Slice 5 closure. No commit or push was performed.
The subsequent Chunk 3 implementation is described below. Slice 5 and M3 remain
incomplete; full backend acceptance remains outstanding.


M3 Slice 5 Pass 2, internal Chunk 3 (2026-10-20)

Astra adjudicated the failure-authority architecture READY FOR IMPLEMENTATION.
Chunk 2 remains accepted. Chunk 3 subsequently received independent acceptance:
M3 SLICE 5 PASS 2 CHUNK 3 INDEPENDENT ACCEPTANCE: PASS. Slice 5 still awaits
independent FINAL acceptance, and M3 is not complete. Final closure validation
for the accumulated Slice 5 tree is recorded below.

The additive source head is `0026_controlled_employee_failure_authority`.
It adds append-only, FORCE-RLS `controlled_failure_observations`,
`controlled_failure_dispositions` and `controlled_worker_reports`, without new
roles or changes to accepted 0023/0024/0025. Workers/API receive scoped SELECT,
never authoritative history DML. The existing execution owner receives only
SELECT/INSERT on the new histories; its existing business-column grants remain
unchanged. Function ACLs expose exactly eight reviewed worker signatures; helpers
remain inaccessible, PUBLIC EXECUTE is revoked, and no schema CREATE persists.

The executor fences and locks Job/Run before its PL/pgSQL exception boundary.
Its protected inner operation preserves accepted success/DENIED/STALE semantics.
Eligible caught database errors roll back all inner business/evidence/audit/job
completion writes. Outside that failed block, the same outer transaction freshly
fences, reacquires business anchors in canonical order, independently verifies the
target, records DATABASE_OBSERVED evidence/audit, and closes the failed Run/Job.
A final PostgreSQL-time fence failure rolls back the complete observation.
Unknown errors, wrong assertions/principals, unsupported isolation, read-only
misuse, caller timeout/cancellation and Python errors do not mint failure truth.

The Python adapter returns a typed ObservedEmployeeFailure without rolling it
back. The caller commits that observation transaction, then invokes fixed database
disposition in a fresh transaction and owns that commit too. No helper commits.
Only protected PREPARATION deadlock SQLSTATE 40P01 can retry: three total attempts,
30/60 seconds, same Job/Plan/Task/Action and a new Run. Execution-stage errors and
other classified database failures dead-letter. Worker reports remain
WORKER_REPORTED diagnostics and cannot authorize any disposition or AP projection.

Fresh expiry creates RECOVERY_OBSERVED evidence and atomically dead-letters;
there is no automatic timeout retry. A same-tenant A2 can recover A's expired claim
while retaining A as claimant and A2 as observer. A2 cannot execute/report A's live
claim. A committed protected failure may be disposed by another authenticated
same-tenant worker. Repeated dispositions reconcile immutable existing results.

Verified terminal targets become Action FAILED, Task FAILED, WorkItem
FAILED_TECHNICAL and Job DEAD_LETTER. Incoherent target/linkage/initiation evidence
withholds AP mutation and records WITHHELD_INTEGRITY plus reconciliation audit.
Corrupt prerequisite proof can still yield technical projection when the target
itself is independently verified. No gate ALLOWED, validation, duplicate clearance,
financial invalidity or APException is fabricated. Run outcomes remain factual.

Durable reconciliation distinguishes handled completion, observed failure,
existing disposition, a still-live claim, expiry and integrity contradiction.
Lost acknowledgement cannot turn committed handled success into technical failure.
Generic worker failure/disposition/recovery paths conservatively recognize
controlled namespaces/linkage/history and cannot bypass protected authority.
Historical unwitnessed controlled failures remain uncertified, with no backfill.
Generic non-controlled durable jobs retain their existing semantics.

Migration preflight asserts accepted 0025 worker/owner ACLs, restricted roles,
memberships, function identities/security/ACLs and absence of CREATE contamination.
Safe downgrade restores accepted function definitions and ACL/policy state.
Downgrade refuses failure/report/disposition history or live dependent state;
it never deletes protected evidence. Existing Chunk 2 history survives a safe
0026 downgrade/re-upgrade. All mutating validation targets guarded ap_employee_test;
primary ap_employee is untouched. TEST_ADMIN_DATABASE_URL was intentionally absent
during this Chunk 3 implementation validation; final closure validation below
includes the manually restored temporary admin prerequisite.

Validation (2026-10-20): the 29-module affected selection passed 728 tests,
0 failed, 0 skipped, with exactly 2 admin-only owner-contamination cases
intentionally deselected. After final target-reference/provenance hardening, an
overlapping eight-module revalidation passed 239 tests, 0 failed, 0 skipped,
0 deselected: 177 Chunk 3 cases and 62 affected schema/RLS/domain regressions.
These are overlapping runs, not an additive total.

The affected selection includes accepted Chunk 2 execution/proof/parity (210 +
24 tests), 0025 migration/security lifecycle (9), Chunk 1 enqueue/capability/
cardinality/replay (68), Pass 1 restricted-worker security (13 non-admin cases),
and generic durable claim/finalization/retry/foundation (9 + 12 + 15 + 6).
It also covers M1/M2 migration heads, role separation, historical RBAC, tenant RLS,
M2 freshness/provenance, invoice correction/promotion/workflow, schema alignment
and closed prototype behavior. Head expectations remain explicit literals.

Chunk 3 tests exercise actual PostgreSQL lock-manager deadlocks and victim
selection, exact 30/60-second backoff and exhaustion, same-intent retries,
success/DENIED/STALE after retry, outer rollback/commit, every independent failure
and projection write boundary, final lease expiry, simultaneous execution of one
claim, failure/recovery and competing recovery/disposition, forged-GUC attacks,
raw DML denial, actor/provenance binding, withheld targets, quarantined planning,
lost acknowledgement, immutable/exclusive history, exact ACLs, safe migration
round trips, preserved Chunk 2 history and destructive-downgrade refusal.

All 49 changed/untracked Python files parsed successfully. New-file whitespace
checks and git diff --check passed. Complete Chunk 3 diff review completed.
Accepted 0023/0024/0025 migration and SQL hashes match the pre-edit baselines.
Final read-only checks reconfirmed all six test principals on ap_employee_test;
the disposable database has zero public tables, no Alembic table and no execution
schema after scoped fixture teardown. No new credentials/roles, permanent env
changes, commits or pushes were made. The primary database was not connected to
or mutated by this work. At that implementation checkpoint, TEST_ADMIN_DATABASE_URL
was intentionally absent and full backend zero-skip validation was deferred to
Slice 5 closure. That validation is now completed below. Chunk 4, Slice 6,
worker daemon/scheduler, outbox, integrations and financial authority are outside
this implementation. No commit or push is authorized or performed.

M3 Slice 5 final closure validation (2026-10-23)

Pass 1 and Pass 2 Chunks 1, 2 and 3 are independently ACCEPTED. At this validation
checkpoint, Slice 5 implementation and closure validation were ready for FINAL
independent acceptance. Final acceptance and deployment subsequently passed as
recorded in the final repository closure entry below. M3 remains incomplete,
and Slice 6 has not started.

The one non-blocking Chunk 3 review recommendation is covered by a new real
PostgreSQL first-disposition race regression, parametrized for RETRY and
DEAD_LETTER. Separate authenticated A/A2 connections are synchronized behind a
held Job lock before either disposition exists. Both callers resolve to one
protected disposition and its winning transaction. Assertions verify exact
audit/projection cardinality, one retry schedule where applicable, no losing
transaction rewrite of Job/terminal AP rows, and unchanged state on replay.
No application or migration implementation changed during closure validation.

All seven explicit test URLs were parsed and authenticated before mutation and
reverified after the suite: migration, runtime, A, A2, B, unmapped and temporary
postgres admin. They all use the same disposable ap_employee_test endpoint.
No URL or password was printed. TEST_ADMIN_DATABASE_URL remains present for
manual removal after acceptance work; Codex did not edit the local env file.

The entire backend suite used normal pytest discovery with testpaths=tests,
including SQLite tests and every configured PostgreSQL case. Final result:
1054 passed, 0 failed, 0 skipped, 0 deselected (118.47 seconds). No exclusions,
xfails or temporary skips were introduced. Both formerly unavailable database
owner-contamination tests executed successfully. The focused preliminary run
also passed those two cases and both new race cases: 4 passed, with no failures,
skips or deselections. These results overlap and are not additive.

Full-suite security/regression subsets: Pass 1 foundation 15; Chunk 1
capability/enqueue/cardinality/replay 68; Chunk 2 execution 210, S3 proof integrity
24 and corrected 0025 migration/security lifecycle 9; Chunk 3 failure authority
179; tenant PostgreSQL RLS 14; database role separation 5; generic durable job
claim/finalization/foundation/retry-recovery 42. All passed. The complete suite
also executed deterministic SQL/Python parity and affected M1/M2 regressions.

Disposable lifecycle tests validated 0022 -> 0023 -> 0024 -> corrected 0025 ->
0026, safe empty downgrade/re-upgrade, exact ACL/function/policy restoration,
legacy and handled history preservation, and refusal to downgrade protected
history or dependent live state. Accepted 0023/0024/0025 source and SQL hashes
remain unchanged. Accepted 0026 was not edited. Function ownership, exact worker
EXECUTE surface, absent PUBLIC leakage, restricted roles, table ownership and
FORCE RLS remain covered by live PostgreSQL assertions.

The accumulated Slice 5 diff and authority chain were reviewed together:
authenticated LOGIN/session_user -> ServiceIdentity/tenant ceiling -> human
capability and authorized durable intent -> protected claim -> database gate and
deterministic handled execution -> protected technical observation -> fixed
retry/recovery/dead-letter disposition and controlled projection/audit. Generic
job routing and closed prototype helpers preserve that boundary; no alternate
worker self-authorization route was found.

All 159 repository Python files parsed successfully; nine affected modules and
the two human OpenAPI routes passed import/schema checks using SQLite config.
The single Alembic head and full Slice 5 down_revision chain were checked
statically. git diff --check and new-file whitespace checks passed. Review of
versionable files found no configured secrets, private keys, archives, temporary
debug code, unrelated refactors or new future-slice implementation.

After scoped fixture teardown, ap_employee_test again has zero public tables,
no Alembic version table and no ap_execution schema; its owner is
ap_employee_migration. Worker/execution-owner role restrictions were rechecked.
Primary ap_employee was never connected to or mutated during closure validation.
At that validation checkpoint, Slice 5 migrations had not been applied to primary;
deployment was deferred until independent FINAL Slice 5 acceptance. No commit or
push occurred during that checkpoint.

M3 Slice 5 final repository closure (2026-10-23)

Slice 5 is CLOSED. Pass 1 and Pass 2 Chunks 1, 2 and 3 are independently ACCEPTED.
Final Slice 5 independent acceptance returned PASS. Implementation, acceptance,
isolated test-cluster validation, primary deployment preflight, deployment and
post-deployment verification are complete. M3 is NOT complete. Slice 6 has NOT
started; this closure adds no future runtime, scheduler, daemon or outbox work.

The accepted local topology separates PostgreSQL role catalogs by environment.
The primary cluster contains ap_employee and no test worker LOGINs. The four
obsolete test identities were removed from that cluster. The independent test
cluster contains ap_employee_test, the actual ap_employee_worker privilege group,
and permanent restricted ap_employee_worker_test_a, ap_employee_worker_test_a2,
ap_employee_worker_test_b and ap_employee_worker_test_unmapped LOGINs with separate
credentials. Its current local endpoint is localhost port 5433, PostgreSQL 17.11,
with UTF8 database encoding and ap_employee_migration ownership. Port 5433 is a
local operational choice, not a production architecture requirement. Real LOGIN
authentication, session_user, RLS, SECURITY DEFINER and exact worker ACL tests are
preserved; no substitute test privilege group was introduced.

After correcting the initially provisioned test database encoding, the isolated
cluster passed fresh migration through accepted head 0026 and safe empty
downgrade. The complete Slice 5 focused selection passed 505 tests, 0 failed,
0 skipped, 0 deselected. Normal entire-backend discovery passed 1,054 tests,
0 failed, 0 skipped, 0 deselected. These overlapping runs are not additive.
Both owner/admin contamination cases and both first-time RETRY/DEAD_LETTER
disposition races executed successfully. Accepted Unicode whitespace execution
and SQL/Python parity passed. No accepted implementation or migration was changed
for the cluster cutover. The test database was left in its normal empty disposable
state, with permanent roles retained.

Primary preflight passed using only authoritative migration configuration.
Accepted 0023_controlled_employee_runtime,
0024_controlled_employee_execution_authority,
0025_controlled_employee_database_execution and
0026_controlled_employee_failure_authority were then applied successfully and
committed once in the successful deployment transaction. Primary ap_employee on
local port 5432 is UTF8, PostgreSQL 17.11, and its single Alembic revision is now
0026_controlled_employee_failure_authority. Earlier prerequisite failures rolled
back completely before the successful deployment; accepted migrations were not
edited to resolve deployment prerequisites.

Post-deployment read-only verification passed for table ownership, tenant-safe
relationships, FORCE RLS, all 111 policies, exact worker/API/execution-owner ACLs,
and immutability triggers. The 22 ap_execution functions include 17 SECURITY
DEFINER functions and exactly eight worker entrypoints. Installed bodies,
signatures, fixed trusted search_path, owners, PUBLIC EXECUTE revocation and
internal-helper restrictions match accepted source. Application tables remain
migration-owned; execution-owner restrictions and migration SET-only membership
(ADMIN false, INHERIT false, SET true) remain intact. Primary has no provisioned
worker LOGINs or ServiceIdentity mappings. No AP work was enqueued or executed
for deployment verification.

Every preexisting business row and original column was preserved: one legacy
WORKING WorkItem, one COMPLETED Task, three COMPLETED legacy Actions, zero Jobs
and zero Runs. Legacy provenance remains NULL and uncertified. All seven new
controlled/history tables began empty; no capability assignment, plan, execution
certificate, failure observation/disposition, diagnostic report, validation,
APException or business projection was fabricated. Only the accepted unassigned
capability-management permission catalog entry was added.

After successful deployment, temporary CREATE ON DATABASE ap_employee for
ap_employee_migration was manually revoked and verified absent. USAGE ON SCHEMA
public WITH GRANT OPTION is intentionally retained as durable migration authority
under the accepted ownership layout. Worker and execution-owner explicit schema
USAGE grants depend on that grant chain; removing its grant option with CASCADE
would remove required explicit grants. No runtime/worker/execution-owner schema
CREATE or broad worker DML authority was introduced.

Final repository closure changes documentation only; accepted implementation,
migrations and tests remain byte-identical to the successfully validated tree.
The retained 505/1,054 results therefore remain applicable without another full
backend run. Local validation/deployment helpers, reports and credential files
remain ignored and outside the Slice 5 commit. This entry accompanies the single
cohesive Slice 5 completion commit. Final commit/push identity is reported by the
closure operation rather than embedding a self-referential commit hash here.

TEST_ADMIN_DATABASE_URL was not printed, edited or removed by Codex. Repository
and deployment closure no longer require its temporary local entry once Git
closure succeeds; it may then be removed manually. Future execution of the two
owner-contamination tests still requires explicit disposable admin credentials.
The other six isolated test connection settings remain required test setup.

M3 Slice 6 Chunk 1 — protected internal outbox (2026-10-24, CLOSED)

Slice 6 preflight is accepted. Chunk 1 implements the protected internal
transactional outbox at source revision 0027_controlled_internal_outbox, descending
from accepted 0026. Accepted migrations and SQL for 0023–0026 remain unchanged.
Initial independent Chunk 1 review returned BLOCKED on optional tenant-GUC
narrowing at the new outbox boundary. The first remediation fixed direct SQL
and fresh-Session adapter behavior. The same-reviewer recheck confirmed the SQL
fix but found that a reused Session's savepoint initialization could overwrite
the restriction before adapter capture. The second remediation passed the final
same-reviewer independent acceptance: PASS. Chunk 1 is accepted and CLOSED;
Slice 6 remains open and M3 is NOT complete.

One migration-owned, FORCE-RLS controlled_outbox table stores reference-only
CONTROLLED_FAILURE_DISPOSITION_REQUIRED v1 intent. An additive observation trigger
creates it atomically with DATABASE_OBSERVED protected failure observation, audit
and technical holding-state closure. Migration backfill validates committed,
undisposed protected observations; already-disposed, handled and diagnostic work
does not acquire new intent. Contradictory source history aborts upgrade.

Four new worker signatures provide claim, fixed consumption, expired-delivery
recovery and status queries. Five private invoker helpers remain inaccessible to
worker/API callers. The existing execution owner runs the bounded public functions;
workers/API retain tenant-scoped SELECT without outbox DML. Consumption reuses
accepted database disposition and commits its projection/audits with acknowledgement.
Business locks precede the outbox row lock. Delivery has a separate three-attempt
budget with 30/60-second backoff; expiry exhaustion quarantines delivery without
authorizing AP retry/dead-letter/projection. Existing disposition wins on recovery.
No arbitrary payload, destination, external transport or new AP intent is exposed.

All four outbox entry points capture the optional caller tenant restriction
before accepted identity normalization. The Python adapter preserves it across
worker bootstrap as well. Absent/empty restrictions use the authenticated
ServiceIdentity tenant ceiling; matching UUIDs are allowed. Different or
malformed nonempty restrictions raise bounded OUTBOX_TENANT_RESTRICTION before
work discovery, consumption, recovery or status disclosure. Accepted 0025
identity semantics, 0023-0026 sources, worker signatures, ACLs and lock order
remain unchanged. Fifty new real-PostgreSQL cases cover raw SQL and adapter
boundaries, all five restriction states, aggregate/detail status, unchanged
business/history/audit/delivery state on denial and subsequent correctly scoped
success.

The shared Session.after_begin callback now uses SQLAlchemy's documented
SessionTransaction.nested flag: trusted tenant GUC restoration occurs only for
new outer transactions. Savepoints preserve the current transaction restriction;
worker-assignment checks still run for both transaction kinds. No accepted
identity function or 0027 SQL/migration source changed in this second remediation.
The exact reviewer counterexample was reproduced before the callback fix.
Twenty-four added PostgreSQL cases prove reused-Session/savepoint denial for
all five adapter operations with mismatched and malformed restrictions, unchanged
delivery/business/history/audit state, correctly scoped same-Session success,
worker/runtime commit and rollback restoration, and nested matching, empty/reset,
mismatched and malformed GUC behavior with authenticated identity/RLS preserved.
All original 50 fresh-Session restriction cases remain in the suite. Repository
inspection found no application savepoint path that depended on broadening an
already-present tenant restriction.

Final isolated PostgreSQL validation retained for accepted Chunk 1:
158 focused outbox tests passed, 0 failed, 0 skipped, 0 deselected;
931 broader affected regressions passed, 0 failed, 0 skipped, 0 deselected;
combined relevant collection: 1,089 passed, 0 failed, 0 skipped, 0 deselected.
The 24 new lifecycle cases also passed first in a separate run; that overlapping
run is not additive. The affected selection retains the previous 652 cases and
adds 279 session/authentication/API regressions because the callback is shared.
These include
restricted A/A2/B/unmapped identities, forged-GUC/direct-SQL attacks, producer and
consumer rollback, real preparation-deadlock RETRY, DEAD_LETTER, concurrent claim/
consumption/recovery, final-fence expiry, migration backfill/refusal/restoration,
both admin owner-contamination cases, Slice 5 execution/proof/failure regressions,
generic job lifecycle, tenant RLS, audit, affected M1/M2 migration tests, browser
session and external identity savepoints, authorization, OIDC and tenant-bound API
requests. This is an expanded affected selection, not a full-backend closure run.
Both admin owner-contamination cases executed and passed.
Full backend validation remains deferred to M3 closure; the historical Slice 5
1,054-test result is not a new full-suite run. Runtime and migration tests used
only verified UTF8 PostgreSQL 17.11 ap_employee_test on isolated port 5433.

Primary was not connected to or migrated in this chunk or its repository closure.
Its expected revision, from accepted deployment status, remains
0026_controlled_employee_failure_authority on ap_employee, port 5432. Migration
0027 has NOT been deployed to primary; deployment remains deferred. The Chunk 2
worker process and Chunk 3 maintenance runtime have NOT started. M3 remains
incomplete; the next implementation task is Slice 6 Chunk 2 — Worker Process.

Repository closure changes acceptance documentation only; the accepted executable
implementation, migration and tests remain unchanged, so no PostgreSQL rerun was
needed. This entry accompanies the single cohesive Chunk 1 completion commit;
the closure operation reports its final commit/push identity separately.
All seven isolated TEST_* connection settings, including TEST_ADMIN_DATABASE_URL,
remain required local M3 security/migration/admin-contamination test infrastructure
and are retained. No credential or environment file is included in the commit.

M3 Slice 6 Chunk 2 — real controlled worker process (2026-10-24, accepted and CLOSED)

Chunk 1 remains accepted and CLOSED. Chunk 2 implements the independently runnable
`python -m app.worker` process. Final same-reviewer independent Chunk 2 acceptance
is PASS; Chunk 2 is CLOSED. M3 is NOT complete. Chunk 3 maintenance/scheduler/outbox
loops have NOT started.

Each process uses one configured worker LOGIN, one database-authenticated ACTIVE
AP_WORK_ITEM_STEP ServiceIdentity and one organization. Existing configured UUIDs
are assertions only. Startup verifies the actual database/session/current role,
membership and restricted role attributes, qualified ServiceIdentity ID/tenant,
registered action/job definitions, protected function ownership/ACL/search paths,
FORCE RLS, lack of worker table/column DML and required 0027 outbox producer.
Catalog compatibility checks require no Alembic-table grant. Wrong identity,
tenant restriction, registry or schema fails closed. Trusted transaction search
paths and qualified identity reads resist temporary-object shadowing. Optional
tenant GUC narrowing survives bootstrap and reused-Session/savepoint calls.

The dedicated READ COMMITTED engine uses pool_size=1, max_overflow=0, bounded
connection/pool waits and a diagnostic application_name/UUID. It never uses the
API pool or migration/admin fallback. One execution is in flight per process.
Claim uses a fresh short Session and caller-owned COMMIT; execution uses a separate
fresh Session/transaction through the accepted controlled adapter. No worker helper
recreates gates, handlers, capabilities, proof checks or business projection.
Handled ALLOWED/DENIED/STALE results commit unchanged. FAILURE_OBSERVED commits
protected observation plus Chunk 1 outbox intent; this worker performs no
disposition. Follow-up intent therefore survives loss of the worker process.

Uncertain claim/execution commit outcomes use a fresh authenticated reconciliation
transaction and accepted database truth. Committed handled/failure/disposition
evidence wins over client uncertainty. Uncaptured execution errors do not create
AP failure facts; unfinished durable claims remain subject to accepted recovery.
Database outages close broken Sessions, back off and revalidate before resuming.
Identity changes fail the process. No new Plan/Task/Action is authorized, and a
clean duplicate check never automatically creates a validation step.

SIGINT/SIGTERM and Windows SIGBREAK stop further claims. Current work may finish
within the shutdown grace; an active query can then be cancelled operationally.
Cancellation/forced termination creates no AP cancellation or worker-certified
technical failure. Transactions/engines close on exit; committed claims remain
recoverable through existing objective expiry semantics. Two synchronized real
processes using the same ServiceIdentity rely on database claim/run fencing,
not process-instance IDs or in-memory locks, for singleton execution.

Non-secret settings bound polling base/max delay and jitter, connection timeout,
shutdown grace and optional UUID instance ID. Defaults poll at 1–10 seconds with
up to 10% jitter, connect within 5 seconds and allow 30 seconds for shutdown.
Process-local STARTING/IDLE/EXECUTING/DATABASE_UNAVAILABLE/STOPPING/FAILED health,
bounded counters and structured logs are diagnostic only. Logs exclude raw
exceptions, credentials, SQL parameters and document/financial payloads. No
persistent heartbeat, external transport, lease sweeper or dispatcher was added.

Initial implementation validation on verified UTF8 PostgreSQL 17.11 ap_employee_test:5433:
53 focused worker tests passed, 0 failed, 0 skipped, 0 deselected;
1,089 affected regressions passed, 0 failed, 0 skipped, 0 deselected;
combined 44-module collection: 1,142 passed, 0 failed, 0 skipped, 0 deselected.
The separate focused run overlaps the combined collection and is not additive.
Coverage includes independent child processes without HTTP, startup/role/schema
denials, real claim/execution/provenance, fresh commit/reconciliation transactions,
four process-crash boundaries, lost acknowledgements, actual backend termination
and reconnect, real shutdown cancellation, synchronized competing processes,
SKIP LOCKED, stale/cross-principal/GUC denials and failure-observation/outbox
durability. Both admin-contamination cases executed and passed. Accepted Slice 5,
Chunk 1, session/RLS, audit, generic job and migration regressions remain green.
This is an affected selection; full backend validation remains for M3 closure.

No migration or role was added. Accepted 0023–0027 migration/SQL sources remain
unchanged. Primary was not connected to or migrated; its expected accepted revision
remains 0026_controlled_employee_failure_authority. Migration 0027 is still NOT
deployed to primary. All seven isolated test credentials remain required and were
retained. Implementation and remediation were validated before repository closure.

M3 Slice 6 Chunk 2 — independent-review remediation (2026-10-24, accepted)

Initial independent Chunk 2 review returned BLOCKED on exactly three findings:
AQ1: import-time settings failures could escape the bounded entry-point handler
and disclose credential-bearing input;
AQ2: valid DISPOSED reconciliation lacked the worker's incorrectly required job_id;
AQ3: a stop during startup/reconnect/preparation could still precede a new claim.
All three implementation remediations are complete. Final same-reviewer independent
acceptance is PASS. Chunk 2 is CLOSED, Chunk 3 has NOT started, and M3 is incomplete.

Worker service imports that transitively load app.db.session and its eager shared
settings now occur inside construction, within main's bounded configuration error
boundary. Immediate worker imports do not instantiate settings. API/runtime
configuration validation is unchanged. Invalid credential URLs, missing worker
credentials and malformed numeric settings exit nonzero with only
WORKER_CONFIGURATION_INVALID, without traceback, raw validation input or secrets.
Six real module-entry subprocess regressions use synthetic markers and connection
tripwires, proving those failures do not attempt any database connection.

Reconciliation validates the actual accepted result shape per kind. HANDLED has
job_id/run_id/gate_decision; LIVE_CLAIM and EXPIRED_CLAIM have job_id/run_id;
FAILURE_OBSERVED uses the accepted typed observation result; DISPOSED uses the
protected disposition-row fields, including run_id/organization_id and audit
references, without inventing a job_id field. IDs are checked against the durable
pending claim as applicable. Unknown/malformed results fail closed. Database
fencing/integrity exceptions remain exceptions, not new result kinds. Real RETRY
and DEAD_LETTER reconciliation regressions verify singleton disposition, unchanged
projection/audits/outbox state, no re-execution and continued worker operation.

New claims have a stop gate after bootstrap and again immediately after connection
preparation, before the claim call. A stop during startup, reconnect/revalidation
or preparation therefore leaves a due Job entirely unclaimed: no attempt, Run or
claim audit. Existing committed in-flight work retains its accepted grace,
cancellation, ambiguity and recovery semantics.

Final remediation validation on the independently verified seven test identities,
all targeting UTF8 PostgreSQL 17.11 ap_employee_test on localhost:5433:
20 new remediation cases passed, 0 failed, 0 skipped, 0 deselected;
73 complete focused worker cases passed, 0 failed, 0 skipped, 0 deselected;
1,089 affected regressions passed, 0 failed, 0 skipped, 0 deselected;
combined 44-module collection: 1,162 passed, 0 failed, 0 skipped, 0 deselected.
The remediation and standalone focused runs overlap the combined collection and
must not be added. Both admin/owner-contamination cases executed and passed.
Existing shutdown/cancellation, reconnect, tenant/RLS/session, claim/execution,
failure/outbox, concurrency, generic routing, audit and migration suites remain
green. Full backend validation remains deferred to M3 closure.

AST/import, credential scan and diff checks passed. All 13 accepted 0023–0027
migration/SQL sources remain unchanged; no schema/role change was required.
Primary was never connected to or mutated and remains expected at accepted 0026;
0027 is still NOT deployed there. No commit or push occurred during implementation
or remediation; repository closure records the final commit/push identity separately.
The isolated test database was left in its normal empty disposable state, with
permanent test roles and all seven test credentials, including TEST_ADMIN_DATABASE_URL,
retained. Source migration head remains 0027_controlled_internal_outbox. Full backend
validation remains deferred to M3 closure. The next task is M3 Slice 6 Chunk 3 —
Maintenance Runtime; it has NOT started in this closure task.

M3 Slice 6 Chunk 3 — maintenance runtime (2026-10-24, accepted and CLOSED)

Chunks 1 and 2 remain accepted and CLOSED. Chunk 3 implements the independently
runnable `python -m app.maintenance` process. Independent Chunk 3 acceptance is
PASS; Chunk 3 is CLOSED. Chunk 4/final M3 closure has NOT started; M3 remains
incomplete.

Each maintenance process uses one PostgreSQL worker LOGIN, one ACTIVE
AP_WORK_ITEM_STEP ServiceIdentity and one organization. It reuses the accepted
worker's bounded configuration, dedicated READ COMMITTED engine/pool, authenticated
bootstrap, tenant narrowing and shutdown/cancellation support. Existing WORKER_*
settings supply polling bounds/jitter, connection/pool timeout, instance UUID and
shutdown grace; no new credential or privileged role is required. Startup also
checks the five accepted maintenance/recovery/outbox function contracts. Invalid
configuration emits only MAINTENANCE_CONFIGURATION_INVALID, without raw inputs,
tracebacks, DSNs or secrets. A diagnostic application_name prefix is the sole
shared worker extension; the execution worker's default behavior is unchanged.

A bounded rotating pass performs at most one execution recovery, one expired
delivery recovery and one outbox delivery. Each protected operation has a fresh
authenticated Session/transaction and caller-owned commit. Outbox claim commits
and releases its Session before consumption starts in a separate transaction.
Consumption reuses the accepted fixed disposition, projection, audit and atomic
acknowledgement;
Python does not select RETRY/DEAD_LETTER, AP projection or retry delays. Accepted
execution recovery creates RECOVERY_OBSERVED evidence and applies its fixed
policy, including integrity-withheld projection when required. Its existing
database router preserves generic timeout semantics: generic Jobs are never
converted into controlled AP failure evidence or controlled outbox work.

Coordination uses nonblocking PostgreSQL transaction-scoped advisory locks, keyed
by SHA-256 of the authenticated tenant plus a fixed responsibility namespace.
There is no randomized Python hash, caller-selected key or global tenant lock.
Each operation holds only its own responsibility lock; commit/rollback/disconnect
releases it. Locks are not held across claim/consume transactions, responsibilities
or polling waits. Advisory coordination is an optimization, never authority.
Accepted row locks, leases and fences remain sufficient with coordination bypassed.
Business locks retain Job -> Run -> Invoice -> WorkItem -> Employee -> Task ->
Action ordering before final outbox fencing; claim takes no business locks.

Uncertain claim/consume commits reconcile in a fresh authenticated transaction
using protected outbox status. Delivered acknowledgement wins; replaced tokens
cannot consume; an uncommitted claim does not consume budget. Expired claims use
the accepted database recovery policy: delivery-only three attempts, 30/60-second
backoff, or reconciliation of an existing disposition/acknowledgement. Quarantine
preserves source evidence and never creates AP failure/projection/retry authority.

Polling is capped, jittered and shutdown-interruptible, with no open transaction
while waiting. Responsibilities rotate and have bounded work to prevent starvation.
Database disconnects close Sessions, back off and revalidate identity/schema before
resuming. Stop gates prevent new maintenance work after startup/reconnect/preparation.
Current bounded transactions may finish or be cancelled operationally; crashes leave
only committed database truth and recoverable leases. No process error manufactures
AP failure. Health states/counters and structured ID-only logs are diagnostic.
An explicit read-only tenant snapshot exposes existing queue/outbox/undisposed
observation counts and ages; it grants no authority and performs no repair.

Validation used all seven verified identities on isolated UTF8 PostgreSQL 17.11,
ap_employee_test on localhost:5433:
72 focused maintenance cases passed, 0 failed, 0 skipped, 0 deselected;
1,162 affected regressions passed, 0 failed, 0 skipped, 0 deselected;
combined 45-module collection: 1,234 passed, 0 failed, 0 skipped, 0 deselected.
The standalone focused run overlaps the combined collection and is not additive.
The affected set includes all 73 accepted worker cases and both admin/owner-
contamination tests, which executed successfully. Coverage includes real processes,
real pre-mutation deadlock RETRY and calculation-failure DEAD_LETTER, original worker
death before maintenance, recovery claimant/observer attribution, advisory ownership,
races with advisory coordination bypassed, lost commit acknowledgements, stale and
expired claims, crash/rollback and quarantine boundaries, actual backend termination,
graceful cancellation, tenant/GUC/savepoint isolation, atomic disposition/ack and
bounded fairness. Accepted outbox, failure, proof, audit, generic-job, RLS and
migration regressions remain green. This is not a full backend run; that validation
remains mandatory for Chunk 4/M3 closure.

Closure static checks passed: 167 Python AST checks, safe imports, credential scan
and git diff checks. Accepted executable/test source remains unchanged in this
documentation-only repository closure; PostgreSQL suites were not rerun.

NON-BLOCKING CHUNK 3 FOLLOW-UP — historical carry-forward, resolved in Chunk 4 below:

A. Maintenance recovery diagnostic attribution. recover_delivery() can log IDs
from self._delivery when the recovered row is not passed explicitly, so a process
with another pending delivery may attribute the diagnostic entry to that delivery.
Authoritative database audit/evidence is correct and unaffected.

B. Recovery-race test synchronization. The execution-recovery subprocess race
launches competitors concurrently without an explicit readiness barrier before
recovery. A deterministic overlap barrier should be considered in Chunk 4.
Existing protected-function concurrency evidence remains accepted.

These two findings do not reopen independent Chunk 3 acceptance. Neither was
remediated in this closure, preserving the exact independently accepted source.

No migration, schema change, new role, external transport or new business scheduling
was added. All 13 accepted 0023–0027 migration/SQL sources remain unchanged; source
head remains 0027_controlled_internal_outbox. Primary was never connected to or
mutated and remains expected at 0026_controlled_employee_failure_authority; 0027
is still NOT deployed there. No primary worker/maintenance process was provisioned
or run. No commit or push occurred during implementation; repository closure records
its final commit/push identity separately. All seven test settings, including the
required TEST_ADMIN_DATABASE_URL, are retained. The disposable database is left in
its normal empty application-schema end state with permanent isolated test roles
preserved.

The remaining M3 work is Slice 6 Chunk 4 — FINAL M3 CLOSURE: full-backend validation
with zero failures/skips/deselections; final crash/concurrency/E2E acceptance;
operational/runtime instructions; decisions on the two non-blocking follow-ups;
the source/primary deployment decision for 0027 and primary deployment verification
only if authorized; final independent Slice 6/M3 acceptance; and final Git closure.
At Chunk 3 repository closure, Chunk 4 had NOT started. M3 remains open;
subsequent final preparation is recorded below.

M3 Slice 6 Chunk 4 — final M3 preparation (2026-10-24, final acceptance pending)

Chunks 1, 2 and 3 are accepted and CLOSED. Final validation/operational readiness
preparation is complete for independent review. M3 is NOT complete: final
independent acceptance, explicitly authorized primary deployment and Git closure
remain pending. No M4 work has begun.

Both carried-forward Chunk 3 findings are resolved in this uncommitted tree:

- recover_delivery() passes its actual validated recovered row to diagnostic
  logging. The formatter handles that reference-only row explicitly, rather than
  using another outstanding self._delivery. A real PostgreSQL two-event regression
  checks the emitted event/Job/Run IDs while a different delivery remains pending.
  No database authority, audit or financial transition was changed.
- Execution-recovery subprocess competitors finish startup, publish distinct
  backend PIDs through atomic readiness files, then await a common release before
  recovery. Both advisory-coordinated and advisory-bypassed variants assert one
  authoritative recovery/observation/disposition and safe losing outcomes.

Seven additional independent-process scenarios cover clean duplicate, duplicate
found, missing-number warning, validation pass/fail, DENIED and STALE. A separate
human request authorizes validation after duplicate clearance; the worker never
creates that continuation. Clean validation remains at the unsupported-next-work
boundary. Exact intent/Run/certificate/exception counts and a subsequent idle
worker/maintenance pass prove no duplicate effect or automatic workflow work.
The operations guide maps the complete A–W E2E/crash/concurrency/security matrix
to executable tests across the accepted runtime.

Final complete backend validation on verified isolated PostgreSQL 17.11 UTF8
ap_employee_test:5433: **1,365 passed, 0 failed, 0 skipped, 0 deselected** in
294.87 seconds (4 minutes 54 seconds). The exact complete command was:

`python -m pytest -q --junitxml=data/validation/m3_final_backend.xml`

The command used the repository virtual environment and normal tests collection,
with no exclusions, skip additions or deselections. All seven explicit TEST_*
connections were parsed and actually authenticated against the same disposable
endpoint with exact expected session_user/current_user and server/database UTF8.
Unit/API configuration used SQLite as normal. Deployment MIGRATION_DATABASE_URL
was unset in the test process; PostgreSQL fixtures installed/restored the verified
TEST_DATABASE_URL within their own migration scope. No credential file was edited.

An initial complete attempt had 1,363 passes and two configuration-test failures
because the validation runner globally supplied MIGRATION_DATABASE_URL, masking
intentional missing-configuration tests. Only that process-environment override
was corrected; all five configuration tests then passed, and the complete suite
was rerun from scratch to the final zero-failure result above. No production code
or test assertion was relaxed for this harness correction.

Focused results: 10 remediation/new E2E cases passed; 10 dedicated 0027 migration
lifecycle cases passed; five configuration revalidation cases passed. Each had
0 failed/skipped/deselected. These runs overlap the complete backend collection
and are not additive. Full-run subsets include 73 worker, 73 maintenance, seven
final one-step process scenarios and 158 protected-outbox cases. Eleven explicit
crash-boundary cases, seven lost-acknowledgement cases and seven core process-race
variants passed. Both admin/owner-contamination cases executed and passed.

Migration checks cover fresh base -> 0027, 0026 -> 0027, valid undisposed-history
backfill, already-disposed exclusion, contradiction/contamination refusal,
protected-history downgrade refusal, safe empty downgrade/re-upgrade, exact
catalog/ACL/function ownership and RLS/FORCE RLS. All 13 accepted 0023–0027
migration/SQL sources remain unchanged against accepted Git state; source has
one head, 0027_controlled_internal_outbox, and no 0028.

Final source/transaction review preserves authenticated ServiceIdentity as the
tenant ceiling and optional GUC as narrowing only; claim commit before fresh
execution/consumption; fresh reconciliation; bounded separate recovery transactions;
and no transaction while polling. Business lock order remains Job -> Run -> Invoice
-> WorkItem -> Employee -> Task -> Action before final outbox fencing. Nonblocking
transaction advisory locks remain coordination only. AP/delivery budgets, 30/60s
backoff, delivery-only quarantine, generic/controlled routing and fail-closed
legacy execution remain unchanged. The only production-code change is the bounded
diagnostic attribution fix.

[M3 runtime operations](M3_RUNTIME_OPERATIONS.md) documents prerequisites, secure
configuration categories, both process commands, shutdown/restart/outage handling,
diagnostic health/snapshots, prohibited operator actions and a post-acceptance
primary deployment/verification plan. Source inspection establishes that 0027
requires no database-level CREATE: existing migration public-schema CREATE,
ap_execution ownership and SET-only execution-owner membership are sufficient.
The migration's own temporary owner CREATE on ap_execution is revoked within its
transaction. Primary database CREATE should remain absent; durable public-schema
USAGE WITH GRANT OPTION remains required. Actual primary prerequisites must be
reverified read-only after acceptance/authorization; they were not queried here.

Primary remains expected at 0026_controlled_employee_failure_authority; 0027 has
NOT been deployed. Schema deployment can occur without a real worker LOGIN, but
primary runtime launch remains deferred until separately authorized restricted
LOGIN/CONNECT/ServiceIdentity provisioning and startup verification. No primary
identity was provisioned and no primary worker/maintenance process was run.

AST/syntax checks passed for 168 Python files; worker/maintenance safe import and
configuration-redaction probes passed; credential scan, source fingerprints and
git diff checks passed. Primary was never connected to or mutated. The disposable
test database returned to its normal empty application-schema end state, preserving
the permanent test roles and all seven TEST_* settings including TEST_ADMIN_DATABASE_URL.
The exact final-preparation tree remains uncommitted/unstaged for final independent
acceptance. No commit, push or primary deployment occurred in this task.

M3 Slice 6 / M3 final operational and repository closure (2026-10-24)

Final independent acceptance is **PASS**. M3 Slice 6 is accepted. M3 Durable
Execution & Controlled Employee Runtime is accepted and **M3 is CLOSED**. There
are no further acceptance-review gates. The previously pending final-preparation
status above is historical and has been superseded by this closure.

Before database work, main, HEAD and origin/main were verified at
bbc0dc1e8a5d3eedc7c19247709564b627ca8170. The three modified tracked and two
untracked Chunk 4 paths were reviewed as scoped final-M3 changes; none was staged.
All 13 accepted 0023-0027 migration/SQL sources matched that accepted commit, with
one source head, 0027_controlled_internal_outbox, and no new migration or role.

Primary target was verified before mutation through
get_settings().require_migration_database_url(), without printing credentials:
localhost:5432, database ap_employee, PostgreSQL 17.11, UTF8, authenticated
session_user/current_user ap_employee_migration, and exactly
0026_controlled_employee_failure_authority. Database owner remained postgres.
The accepted 0027 catalog/authority preflight also passed read-only. There were
zero protected failure observations, dispositions, worker diagnostics, controlled
execution certificates, Jobs, Runs or ServiceIdentity mappings. Thus there were
zero valid undisposed DATABASE_OBSERVED backfill candidates and no contradictory
or unwitnessed protected observation history to migrate. No manual repair occurred.

The repository's Alembic upgrade to head successfully deployed primary from
0026_controlled_employee_failure_authority to 0027_controlled_internal_outbox using
ap_employee_migration. The immediate and subsequent revision checks both returned
exactly 0027. Database CREATE was absent throughout and was never granted or
restored. Required USAGE ON SCHEMA public WITH GRANT OPTION was preserved.
Migration-to-execution-owner membership remained ADMIN=false, INHERIT=false,
SET=true. The migration's temporary execution-owner CREATE on ap_execution was
revoked within its transaction as designed.

Read-only post-migration catalog/security verification passed: migration-owned
controlled_outbox, ENABLE/FORCE RLS, all five exact tenant/authority policies,
tenant-safe foreign keys, singleton source event, NULL-safe checks, due/expiry
indexes and both enabled producer/immutability triggers. All 31 ap_execution
functions have the accepted ownership, signatures, volatility, parallel safety,
trusted search_path and exact ACLs. The original 22 installed function definitions
were unchanged; all nine new function bodies matched accepted SQL. Exactly 12
worker entrypoints are exposed; private helpers and PUBLIC EXECUTE remain denied.
Worker/API direct outbox table/column DML is denied; execution-owner delivery
updates are limited to the reviewed columns. Every application table remains
migration-owned.

Historical backfill result: **zero outbox events**, as expected from zero eligible
sources. No observation, disposition, AP projection or authoritative business
evidence was fabricated. Read-only counts and row/column fingerprints confirmed
all preexisting data across 40 application tables was preserved. Database/schema
ACLs, role attributes and memberships matched the pre-migration snapshot exactly;
there was no privilege drift. Existing database PUBLIC CONNECT/TEMPORARY grants
were preserved unchanged. No isolated-test worker LOGIN or test-specific role/
configuration artifact exists on primary.

Real primary worker LOGIN / ServiceIdentity is still **UNPROVISIONED**. Neither
python -m app.worker nor python -m app.maintenance was launched against primary.
Schema deployment intentionally precedes runtime activation. Dedicated restricted
LOGIN/CONNECT/ServiceIdentity provisioning and startup verification remain later,
separately authorized operational prerequisites. The isolated test cluster was not
modified; all seven TEST_* settings, including TEST_ADMIN_DATABASE_URL, remain
retained for localhost:5433/ap_employee_test.

Complete backend acceptance evidence remains **1,365 passed, 0 failed, 0 skipped,
0 deselected**. The ignored final JUnit report records all 1,365 cases across 54
modules, including both admin/owner-contamination cases. PostgreSQL tests were not
rerun during this deployment/closure task. Final closure checks passed: 168 Python
files parsed, safe imports, credential/artifact scan, accepted migration/source
fingerprints and git diff --check. No credentials, environment files, validation
reports, local PostgreSQL files or M4 code are versioned.

[M3 runtime operations](M3_RUNTIME_OPERATIONS.md) now records deployed source and
primary revision 0027 with runtime activation still deferred. This entry accompanies
the single cohesive final M3 closure commit; the closure operation separately
reports its exact commit/push identity, matching HEAD/origin/main and clean tree.
The next engineering milestone is **M4**. M4 was not started in this task.

M4 Slice 1 — canonical quarantined intake and exact-document identity
(2026-10-25, implementation complete; independent acceptance pending)

M3 remains accepted and CLOSED. M4 preflight passed with no Astra architecture
blocker. Slice 1 is implemented at the new additive source head
`0028_canonical_quarantined_intake`, descending from accepted 0027. The 13 accepted
0023–0027 migration/SQL sources remain unchanged against final M3 commit
7554a419f923def8e43c569dd3c31e3198bcfd9d, accounting for Git checkout line endings.

Four migration-owned tables separate immutable human submission/request identity,
ordered attachment occurrences, fenced staging writes, and tenant-local exact
content arbitration. Existing Document remains the canonical immutable evidence
identity; DocumentLink remains the invoice evidence relationship. No competing
document model, historical hash backfill, security release or invoice authority
is introduced. Submission status is derived from persisted attachment/write truth:
INCOMPLETE, QUARANTINED or REVIEW_REQUIRED.

Transport replay is unique by organization, authenticated user, channel and
idempotency key. A canonical ordered manifest includes server-computed hashes,
lengths and safe metadata; different input under the same key conflicts. Exact
content identity is tenant + SHA-256 + verified length. Same-tenant uploads share
one canonical Document while preserving each legitimate occurrence. Different
tenants remain independent and status does not expose hashes or storage keys.
Unique, actually verified, unlinked historical evidence may be reused without
rewriting it; ambiguous or already invoice-linked historical evidence requires
review. NULL legacy hashes are never certified or guessed.

The orchestrator releases authentication reads before byte I/O, validates/spools
bounded input, commits receipt/attachment reservation, commits an exclusive
five-minute staging lease, writes/verifies bytes, then finalizes in a short fenced
transaction with audit. A failed or uncertain COMMIT never triggers blind object
deletion. Fresh authenticated reads reconcile committed truth; incomplete writes
remain durably tracked. Explicit bounded reconcile_intake handles expired writers,
missing/failed writes and duplicate-losing staging objects. It fences database
finalization, not physical storage publication. Retired CLEANED attempts remain
durably watchable and cleanup proves absence of a retained Document reference;
canonical evidence is never deleted. The AL1 remediation below corrects the
initial terminal-CLEANED assumption. No maintenance loop was added.

Finalization locks attachment -> staging write -> tenant/digest advisory lock;
document identity and invoice-link guards share a document advisory lock. Cleanup
uses the same attachment -> staging order. Real independent-connection tests cover
transport/content races, duplicate cleaners, cleanup versus finalization, and both
orders of quarantine identity versus legacy linking, including observed PostgreSQL
lock waiters. Lease expiry at the final live-time fence rolls back all finalization.

POST /api/v1/organizations/{organization_id}/intake-submissions supports human
WEB/API-style multi-file intake with Idempotency-Key. GET on its submission UUID
returns tenant-authorized attachment, finalization, staging and quarantine status.
The service has no browser dependency; dedicated machine authentication is deferred.
Limits are at most 10 files, 20 MiB per file and 50 MiB of content per submission,
with a 51 MiB streaming multipart-body ceiling. The initial PDF/PNG/JPEG marker
checks were rejected under AL2 and replaced with resource-bounded structural
parsing/decoding, retaining MIME/extension checks. This is not malware
certification. Filenames are bounded normalized display metadata, never storage
keys. The local adapter remains development/test-only and adds bounded streaming
stored-byte inspection; production object storage is not claimed complete.

New content remains UNASSESSED/QUARANTINED, cannot acquire a new DocumentLink, and
creates no Invoice, AP WorkItem, Job, scan, classification or extraction work.
The old invoice-bound HTTP upload is explicitly deprecated and returns 410 after
existing authority/resource checks. Historical reads/extraction remain available;
M2 history tests seed historical attachments separately rather than using that
retired HTTP write path. All new ingestion uses the canonical service.

New tables have ENABLE/FORCE RLS, tenant-safe relationships, immutable identity
guards and narrow runtime column grants. Workers have no new table access or
entrypoints; no privileged role or SECURITY DEFINER function was added. The
invoker trigger has fixed trusted search_path, PUBLIC EXECUTE revoked, VOLATILE /
PARALLEL UNSAFE properties. Existing ap_execution function bodies/ACLs are preserved.

Initial pre-review focused validation: **89 passed, 0 failed, 0 skipped, 0 deselected**
across the two initial intake modules. Initial affected validation: **1,161 passed, 0 failed,
0 skipped, 0 deselected** across 44 modules, including both admin-contamination
cases. These are focused/affected results, not a full-backend closure run; earlier
overlapping runs are not additive. Migration coverage includes fresh base -> 0028,
0027 -> 0028, legacy preservation, empty downgrade/re-upgrade, atomic refusal to
downgrade protected intake evidence, ownership, grants and RLS. Exact source-head
and protected-table assertions were extended, not weakened.

All PostgreSQL mutations used the independently verified isolated
ap_employee_test:5433 PostgreSQL 17.11 UTF8 environment. All seven test settings,
including TEST_ADMIN_DATABASE_URL, remain retained. Primary was not connected to
or modified; its accepted deployment state remains 0027. Migration 0028 is NOT
deployed to primary. Static/import, credential/artifact, accepted-source fingerprint
and diff checks passed. No commit or push occurred.

Slice 1 independent review remains pending; it is not accepted or CLOSED.
Slices 2–6 have not started. M4 remains incomplete.

M4 Slice 1 — independent-review AL1/AL2 remediation (2026-10-25)

Independent acceptance was BLOCKED on exactly AL1 (late writer after cleanup)
and AL2 (marker-only malformed files accepted). The other reviewed Slice 1 areas
remain preserved. Both fixes are implemented in the same unaccepted, undeployed
0028 tree; SAME independent Astra reviewer recheck remains pending.

AL1: database fencing never implied a physical storage publication fence.
CLEANED now records a point-in-time absence check, not a terminal promise that
bytes cannot reappear. The existing staging table gains cleanup_checked_at and
an indexed oldest-check/creation-time ordering. Bounded reconciliation includes
CLEANED indefinitely, rotates across attempts without fresh arrivals monopolizing
the scan, and acquires the existing attachment -> upload locks. A late physical
object transitions CLEANED -> ORPHAN with controlled LATE_WRITE reason, then may
be safely cleaned again. Failure recording also requests cleanup when a late
object is present. If the writer crashes before failure recording, the persisted
CLEANED watch still discovers the object. Empty watches update their check time
without additional audit. Publication authority and leases are not reopened: canonical REFERENCED
objects remain excluded, closed attempts cannot regain leases, and every retry
uses a new exclusive server-owned key.

Deterministic real-PostgreSQL tests pin independent backend connections, pause
immediately before physical publication, commit and independently verify cleanup,
then release the stale writer. Both normal failure-recording and crash-before-
recording variants leave no canonical/attachment publication and are subsequently
cleaned. Additional checks cover fair bounded watches, no empty-poll audit, unique
attempt keys, no lease resurrection, and preservation of a successful retry's
canonical object. The same-key and same-byte races now synchronize immediately
before unique-index or digest-lock arbitration, verify distinct backend PIDs, and
observe real PostgreSQL lock contention before releasing the winning transaction.

Initial AL2 remediation: declared dependencies pypdf>=6.21.2,<7 and Pillow>=13,<14 replace marker-only
acceptance. Tested versions are pypdf 6.21.2 / Pillow 13.0.0. PDF validation uses
strict parsing, catalog/page-tree/count checks, bounded page/stream/token work and
content-stream parsing. PNG/JPEG verification is followed by actual frame decode;
JPEG additionally requires entropy-coded scan data because libjpeg can conceal
an empty scan by filling pixels. Genuine one-page PDF, PNG and JPEG fixtures
replace the earlier pseudo-valid fixtures. Malformed/truncated files, bad xref/
trailer/page structure, missing image data, invalid PNG CRC/chunks, unsupported
formats and MIME/extension mismatches are rejected by that initial test selection.
The same-reviewer recheck subsequently found that partial PDF EOF markers and
nonempty but incomplete JPEG entropy scans could still be accepted through parser
recovery. The further AL2 correction below supersedes that completeness claim.

Parsers run in a fixed isolated Python subprocess with no application credentials,
no shell, no parser output/exception text, a five-second wall limit, four-second
CPU limit and 256 MiB process-memory cap. Windows Job Object limits are exercised
on this host, including a real over-limit allocation test. Linux rlimits are also
implemented but not exercised on this Windows host; unsupported/resource-guard
failure is fail-closed, never an unbounded fallback. Images are limited to 25M
pixels / 20,000 per dimension and one frame; PDFs to 200 pages with additional
object/tree/stream limits. Temporary files are private and removed. Structural
validity still grants no security release; all content remains quarantined.

Remediation focused validation: **123 passed, 0 failed, 0 skipped, 0 deselected**
across three Slice 1 modules. Affected regression rerun: **1,161 passed, 0 failed,
0 skipped, 0 deselected** across 44 modules, including both admin-contamination
cases. All 177 Python files parse, safe imports prohibit DB connections, dependency
checks and credential/artifact scans pass, and git diff --check is clean.
These are not full-backend closure results, and overlapping earlier runs are not
additive. Source head remains 0028, accepted 0023–0027 sources remain unchanged,
primary remains expected at 0027 and was not connected to, and 0028 remains
undeployed. No new role, provider infrastructure, scanner, processing, commit or
push was introduced. Slice 1 remains unaccepted; Slices 2–6 have not started and
M4 remains incomplete.

M4 Slice 1 — same-reviewer PDF/JPEG AL2 follow-up (2026-10-25)

The same reviewer CLOSED AL1 and the concurrency synchronization finding. Those
implementations remain unchanged. Slice 1 acceptance remains pending only on AL2:
pypdf strict mode recovered partial EOF markers, while Pillow/libjpeg concealed
nonempty but incomplete JPEG entropy scans. The bounded follow-up is implemented;
the SAME independent Astra reviewer must recheck it before acceptance.

PDF validation now requires a complete final startxref/numeric-offset/%%EOF
trailer within the bounded final 1 KiB, a positive pointer preceding that trailer,
and only PDF whitespace after the complete marker. It does not require a final
newline or byte-exact ending; arbitrary appended non-whitespace is outside this
intake contract. Existing strict xref/catalog/page-tree/content validation and
resource limits remain in force. The genuine fixture without its final newline
passes; partial EOF cuts of 2, 3 and 5 bytes, missing EOF, invalid startxref and
appended junk fail. Genuine one-page/multipage PDFs and trailing whitespace pass.

JPEG validation replaces the nonempty-scan heuristic with simplejpeg strict
header and full-frame decoding, which rejects libjpeg's recoverable corruption
instead of accepting concealed pixels. Header dimensions must agree with Pillow
before allocation; decoded dimensions must agree afterward. No downscaling or
cropping is requested. Pillow verification/full loading and explicit
LOAD_TRUNCATED_IMAGES=False remain. PNG decisions are unchanged. Tests cover
single-zero, stuffed-byte, short arbitrary and truncated scans retaining EOI,
as well as genuine baseline/progressive RGB, grayscale and CMYK images with
different subsampling and nonuniform, non-MCU-aligned frames. Parent-process
permissive Pillow settings cannot change the isolated decision.

New bounded dependencies are simplejpeg>=1.9,<1.10 and numpy>=2.1,<3; tested
versions are simplejpeg 1.9.0 (bundled libjpeg-turbo 3.1.2) and NumPy 2.5.4.
Official PyPI wheel SHA256 values were verified; dependency consistency and
published advisory metadata were checked. This adds a focused in-process JPEG
binding inside the existing validator child, not an external decoder executable,
shell, system toolchain or production storage dependency. The sanitized child
environment fixes BLAS/OMP threads to one so NumPy does not create a host-sized
thread pool. The five-second wall, four-second CPU and 256 MiB memory limits are
unchanged, as are byte/page/object/stream/pixel limits and discarded parser output.
Missing parser dependencies fail closed. Structural validity still leaves content
UNASSESSED/QUARANTINED and grants no scanning, release or processing authority.

Final validation: parser module **56 passed, 0 failed, 0 skipped, 0 deselected**;
complete three-module Slice 1 focused collection **150 passed, 0 failed,
0 skipped, 0 deselected**; existing 44-module affected collection **1,161 passed,
0 failed, 0 skipped, 0 deselected**, including both admin-contamination cases.
The parser run is included in the focused collection and is not additive. These
are focused/affected results, not a full-backend closure run. All 177 Python files
parse; safe imports prohibit DB connections; dependency checks, versionable
credential/artifact scans and git diff --check pass. Existing framework/Alembic
deprecation warnings remain. Windows limits are exercised; the existing Linux
limit path remains unexercised on this Windows host.

All seven test identities were reverified against isolated ap_employee_test:5433,
PostgreSQL 17.11, UTF8 before mutation. The disposable schema is empty afterward.
No schema/migration/role changes were needed: 0028 remains the single source head,
and all 13 accepted 0023–0027 migration/SQL files remain unchanged. Primary was
not connected to or modified, remains expected at 0027, and 0028 is undeployed.
Slice 1 is not accepted or CLOSED; Slices 2–6 have not started; M4 is incomplete.
No commit or push occurred.

M4 Slice 1 — final independent acceptance and repository closure (2026-10-25)

**Independent acceptance: PASS. M4 Slice 1 ACCEPTED / CLOSED.** The same reviewer
closed AL1 late-publication/orphan reconciliation, AL2 PDF/JPEG structural recovery,
and transport/content race synchronization. No blocking findings remain. This
closure changes documentation only; accepted executable, migration, dependency and
test sources are preserved byte-for-byte and included in one Slice 1 commit.

Accepted scope comprises canonical durable intake submissions; ordered attachment
occurrences/provenance; tenant-local transport idempotency and exact-byte Document
identity; staged storage/database finalization and late-publication reconciliation;
default quarantine; bounded structural PDF/PNG/JPEG validation and web intake;
reusable canonical intake service; authorized status; tenant-safe RLS/ACLs; and
additive migration 0028. Intake creates no liability and permits no processing
before security release.

Final retained evidence: **150 focused passed, 0 failed, 0 skipped, 0 deselected**;
**56 parser tests independently rerun/passed during acceptance**; **1,161 affected
passed, 0 failed, 0 skipped, 0 deselected**, including both admin-contamination cases.
These overlapping validation runs are not additive and are not a full-backend
closure suite. PostgreSQL suites are not rerun for this documentation-only closure.
All 13 accepted 0023–0027 migration/SQL fingerprints remain unchanged; 0028 is the
single source head. Closure static/import/dependency, credential/artifact and Git
diff checks pass. Linux runtime resource-limit enforcement remains unexecuted on
this Windows host and is a non-blocking operational follow-up.

Primary remains deployed at 0027; 0028 deployment is deferred. Neither primary nor
test PostgreSQL is connected to or modified during repository closure. The isolated
test infrastructure/settings remain intact. Production object storage is NOT yet
accepted; scanner/security release is NOT implemented. Slice 3 classification/
extraction has not started; email/machine integration remain later work. Slices 2–6
have not started. **M4 remains INCOMPLETE.** Next: **M4 Slice 2 — Secure Storage,
Scanning and Retrieval**; it is not implemented in this closure.


M4 Slice 2 ? secure storage, scanning and retrieval implementation (2026-10-25)

**IMPLEMENTED; independent acceptance pending. Slice 2 is not accepted or CLOSED.**
Slice 1 remains ACCEPTED / CLOSED and M3 remains CLOSED. One additive migration,
`0029_document_security`, follows the unchanged accepted 0028. All 15 accepted
0023?0028 migration/SQL sources retain their Git fingerprints. Primary remains
expected at 0027; neither 0028 nor 0029 is deployed. No primary connection, worker
provisioning/activation, commit or push occurred in this implementation task.

The provider-neutral DocumentStorage boundary now has a private S3-compatible
adapter. Production/staging fail closed on local fallback, invalid/insecure config,
public bucket ACL/policy or unverifiable privacy. The adapter uses opaque server
keys, conditional nonoverwrite PUT, bounded streaming/spooling, SHA256/checksum
support, provider server-side encryption and verified TLS. Actual bytes/size/hash
are recomputed before scan/retrieval; metadata alone cannot certify content. Slice 1
staging/retired-key watches and retained-reference cleanup remain in force; canonical
evidence is never deleted or silently repaired by retrieval/scanning.

`python -m app.scan_worker` is a purpose-specific process reusing M3 worker engine,
health, polling/backoff, shutdown/cancellation and reconnect primitives. One restricted
LOGIN maps to one active DOCUMENT_SECURITY_SCAN ServiceIdentity and one organization.
It cannot run AP actions or AP failure-outbox maintenance as an authorized principal.
No new database role or queue framework was introduced. Worker configuration failures
are bounded/redacted. Session_user remains the hard ceiling; optional GUC narrowing,
including reused Sessions/savepoints and direct history reads, fails closed.

Canonical content finalization atomically writes a fixed document/policy-v1 scan
BackgroundJob, immutable request and SYSTEM-origin audit. Existing eligible canonical
unassessed content is scheduled on upgrade without fabricated scanner evidence.
A committed short claim precedes storage/scanner I/O outside transactions; a fresh
transaction locks Job then Run, fences the exact claimant/attempt/content/lease,
records immutable assessment and audit, updates the protected current projection,
and closes the Run/Job atomically. Final live-time fencing rolls back all terminal
writes if stale. The original immutable Document UNASSESSED value is preserved;
current security truth resides in the protected assessment/projection, not a caller
flip of a Document flag. All three new tables are migration-owned with ENABLE/FORCE
RLS, composite source/tenant FKs and no API/worker DML. Five exact protected scanner
entrypoints have fixed search_path, restricted function ownership and no PUBLIC
EXECUTE; private helpers remain inaccessible.

The real ClamAV adapter sends verified bytes through bounded loopback INSTREAM,
checks engine/definition provenance before/after, caps response size and uses an
absolute timeout. Version-1 database policy releases CLEAN only with complete
provenance and definitions no older than seven days (one-day forward skew bound).
Prohibited content completes as REJECTED; inconclusive provenance/limits require
review. Technical scanner/storage errors stay quarantined with three total attempts
and durable 30/60-second retry backoff, then SECURITY_ERROR/DEAD_LETTER. Objective
expired-lease recovery can use another eligible same-tenant scanner; stale results
cannot release. Lost commit acknowledgements reuse persisted observations without
rescanning/duplicate audit. Shutdown query cancellation rolls back and preserves
recoverable claims; it does not fabricate a scan/security/AP failure.

Authorized retrieval requires human document.read, tenant ownership, linked-invoice
legal-entity scope, protected release proof and verified bytes. It rechecks authority
in a fresh transaction after I/O, commits audit before streaming and holds no database
transaction during client delivery. Attachment disposition, encoded safe filenames,
trusted MIME, nosniff/no-store/CSP sandbox and disconnect cleanup are enforced.
Missing/corrupt objects return bounded failure without content, with a controlled
retrieval-failure audit. Quarantined/rejected/review/error or uncertified legacy
Documents cannot use ordinary retrieval. Intake status exposes bounded progression,
attempt/retry information; the minimal authenticated `/intake` frontend reads a
receipt and enables download only for RELEASED content. It does not add automatic
planning, classification, extraction, normalization or Invoice/liability creation.

Real local integrations were established without Docker, system services, primary
access or production credentials: official digest-verified ClamAV 1.5.4 with signed
FreshClam databases (tested definition version 28164), and a test-only RustFS 1.0.3
S3-compatible peer. Both ran unprivileged in isolated WSL directories on discovered
loopback ports. Ephemeral test credentials, TLS certificate and encryption key were
generated, never versioned/printed, and removed with the transient service data.
The application is not coupled to RustFS or a production hosting choice. The real
suite verifies HTTPS/private access, AES256 SSE, checksums/nonoverwrite, interrupted
reads/uncertain PUT, tampering detection, clean PDF/PNG/JPEG, the standard harmless
antivirus test pattern in memory, and real storage?scanner?database release?HTTP
retrieval. `scripts/run_document_security_integrations.py` reproduces the isolated
setup from verified cached official packages and signed definitions; operations and
configuration prerequisites are in docs/M4_SECURITY_OPERATIONS.md.

Final Slice 2 focused three-module collection: **117 passed, 0 failed, 0 skipped,
0 deselected**, including **8 real integration tests** (not additive). Coverage also
includes real restricted PostgreSQL identities, purpose separation, both new owner-
contamination cases, exact ACL/RLS/ownership, GUC narrowing, competing claim/finalizer
connections, rollback at each terminal write, final lease expiry, real OS-process
termination boundaries, lost acknowledgements, grace cancellation, retrieval scope
and HTTP safety. Empty downgrade/re-upgrade additionally compares the entire
pre-0029 ownership, table/column/function/schema ACL, RLS-policy and function-definition
catalog; the strengthened lifecycle case was independently rerun: 1 passed, not
additive to the focused collection. The contamination fixture restores the original effective database
ACL after PostgreSQL's owner-change ACL rewrite; no extra privilege is retained.

Affected collection: **1,311 passed, 0 failed, 0 skipped, 0 deselected** across 44
existing affected modules plus all three Slice 1 modules. This includes **1,161
existing affected regressions**, **150 Slice 1 tests**, **712 M3-named tests**, and
73 worker-process / 73 maintenance-process tests; these subsets overlap and are NOT
additive. Both accepted M3 admin-contamination tests executed and passed. The initial
interrupted run is not counted; only the completed collection is evidence. Full
backend milestone closure remains deferred, not claimed by these results. The complete
150-test Slice 1 collection was additionally rerun against the final shared intake
read-model changes: 150 passed, 0 failed, 0 skipped, 0 deselected; it is not additive.

Frontend: **34 passed, 0 failed, 0 skipped**; TypeScript and ESLint pass. Python AST
and connection-prohibited safe imports, dependency consistency/published advisory
metadata, versionable credential/artifact scans and git diff --check pass. The only
new application dependency is bounded boto3 (tested 1.43.118; transitive dependencies
also checked). No credentials, environment files, local service data, test reports or
parser artifacts are versionable. Framework/Alembic/Node deprecation warnings remain.
The existing non-blocking Linux structural-validator resource-limit qualification
remains; running Linux service limits does not certify that parser-specific branch.

All seven test connections were live-verified as isolated ap_employee_test:5433,
PostgreSQL 17.11, UTF8 before mutation, including the postgres test admin. Temporary
real services are stopped and ephemeral keys/data removed; permanent isolated
PostgreSQL roles/configuration, including TEST_ADMIN_DATABASE_URL, are retained.
The disposable application schema returns to the normal empty fixture end state.
Production hosting/IAM/secret-manager/scanner deployment remain explicit future
operational prerequisites; no production cloud credentials are needed for the local
integration proof. **Independent Slice 2 review is next; Slice 3 is NOT started and
M4 is INCOMPLETE.**


M4 Slice 2 - F1 endpoint-policy remediation (2026-10-25)

Independent Slice 2 review BLOCKED on exactly F1: validating only the application's
DOCUMENT_STORE_ENDPOINT did not constrain boto3 endpoint resolution when that field
was absent. AWS_ENDPOINT_URL_S3, AWS_ENDPOINT_URL or shared AWS service/profile
configuration could select HTTP; certificate verification alone does not make an
HTTP request use TLS. Other reviewed Slice 2 areas are not reopened.

**F1 remediated; SAME independent reviewer recheck pending. Slice 2 is not accepted.**
The localized storage constructor now sets the supported client-level botocore
ignore_configured_endpoint_urls=True and explicit use_ssl=True. SDK environment
and shared-config endpoints are ignored, including attempts to set SDK ignore=false.
Only application-validated DOCUMENT_STORE_ENDPOINT may select a custom endpoint;
absent it, normal AWS S3 HTTPS resolution remains in effect. The explicit testing-
only loopback HTTP exception is preserved and cannot be enabled by SDK config.
Credential loading, private-bucket checks, TLS certificate verification, encryption,
checksums, conditional nonoverwrite and scanner/database authority are unchanged.

Rerun evidence: narrow F1 regressions **15 passed, 0 failed, 0 skipped, 0 deselected**;
combined F1 plus existing storage/configuration adapter collection **57 passed,
0 failed, 0 skipped, 0 deselected** (15 is included, not additive). Tests use actual
boto3 clients with synthetic credentials and isolated temporary AWS config files.
Production override probes allow hypothetical HTTP traffic to reach a harmless
loopback peer rather than hiding it behind a universal transport mock; the peer
received zero requests, and actual prepared requests resolved to AWS HTTPS before
being stopped at the test's HTTPS network boundary. Tests also preserve explicit
HTTPS, default AWS endpoints and the deliberate test-only HTTP path. Temporary AWS
config/credential files are removed after each test; developer AWS files are untouched.

The retained pre-F1 evidence remains 117 Slice 2 focused and 1,311 affected passes,
including the 150 Slice 1 cases. Those collections are retained evidence, not claimed
as rerun for this configuration-only fix. The existing real HTTPS/SSE object-store
and scanner suite was rerun: **8 passed, 0 failed, 0 skipped, 0 deselected**, including
roundtrip, privacy, conditional nonoverwrite, tamper detection, uncertain PUT,
TLS/SSE evidence and the storage -> scanner -> protected release -> HTTP retrieval flow.
All seven PostgreSQL identities were reverified against isolated ap_employee_test
on port 5433 before that integration's disposable database fixture. Temporary
services and ephemeral keys/data were removed; the disposable schema is empty.
AST, safe-import, dependency, credential/artifact, diff and migration-integrity
checks pass. These reruns do not constitute a complete backend closure suite.
No scanner, SQL, migration, release, identity, RLS, Job/Run,
retrieval or frontend executable source changed during F1 remediation. All accepted
0023-0028 sources and the unaccepted 0029 migration/SQL files remain unchanged; 0029
is still the single head. Primary was neither connected to nor modified, remains
expected at 0027, and 0028/0029 remain undeployed. Slice 3 is not started; M4 remains
incomplete. Nothing is staged, committed or pushed.


M4 Slice 2 - final independent acceptance and repository closure (2026-10-25)

**Independent acceptance: PASS. F1 CLOSED. M4 Slice 2 ACCEPTED / CLOSED.**
M3 remains CLOSED; M4 is the current, INCOMPLETE milestone; Slice 1 remains CLOSED.
This mechanical repository closure updates CURRENT_STATE only. The accepted
executable, test, dependency and migration tree is preserved without redesign or
functional change. docs/M4_SECURITY_OPERATIONS.md matches the accepted runtime,
security and operational prerequisites and requires no closure edit.

Accepted Slice 2 comprises private production-capable S3-compatible storage;
fail-closed configuration; exact-byte length/SHA256 verification; a provider-neutral
scanner boundary and real ClamAV integration; durable policy-bound scan Jobs/Runs;
immutable security-assessment history; purpose-isolated protected release/rejection;
committed claim, external I/O and fresh fenced finalization; bounded retry/recovery;
lost-ack/crash reconciliation; authorized released-document retrieval; quarantine/
rejected retrieval denial; streaming HTTP safety; RLS/ACL/SECURITY DEFINER controls;
audit; and additive migration 0029. No classification/extraction, automatic liability
creation or later M4 capability is introduced by closure.

F1 is independently CLOSED: SDK-configured custom endpoints are ignored as storage
authority. Application-validated DOCUMENT_STORE_ENDPOINT remains the sole custom
endpoint authority; absent it, normal AWS endpoint resolution uses HTTPS. The
production plaintext override bypass through environment/shared SDK configuration
is closed. The explicit isolated-test HTTP exception remains testing-only.

Retained implementation evidence: 117 focused Slice 2 passed; 1,311 affected passed;
150 Slice 1 regression passed; 8 real integration cases passed. Each reported
collection had 0 failed, 0 skipped and 0 deselected. These collections overlap and
are not additive; they are not a complete backend milestone closure suite.
Initial independent review additionally executed 147 Python tests and 34 frontend
tests successfully, with TypeScript and ESLint passing.

F1 remediation evidence: 57 storage/configuration tests passed, including the 15 F1
regressions. Final same-reviewer recheck independently reran 57 tests with 0 failed,
0 skipped and 0 deselected, plus 3 real HTTPS/SSE object-store tests successfully.
The final independent result is PASS with no remaining blocker. No PostgreSQL or
real integration suite is rerun solely for this documentation-only Git closure.

Source head remains 0029_document_security. All 15 accepted 0023-0028 migration/SQL
fingerprints are unchanged; 0029 remains identical to the accepted review tree.
Primary remains expected at 0027_controlled_internal_outbox; both 0028 and 0029
remain undeployed. Neither database is connected to or mutated during closure;
no production scanner/storage identity is provisioned and no primary runtime is
launched. The seven isolated PostgreSQL test settings, including the required
TEST_ADMIN_DATABASE_URL, are retained. No local secrets, AWS config, TLS private
keys, object-store data, scanner definitions/runtime files or reports are versioned.

Non-blocking operational follow-up remains: Linux structural-parser runtime
resource-limit qualification, existing deprecation warnings, and production
storage/IAM/scanner provisioning at an authorized deployment step. Closure does
not select production hosting, deploy migrations or certify M4 complete.
**Next: M4 Slice 3 - Durable Document Understanding. Slice 3 is NOT started.**


M4 Slice 3 - durable document understanding implementation (2026-10-26)

**IMPLEMENTED; independent acceptance PENDING. Slice 3 is NOT accepted or closed.**
Slice 1 and Slice 2 remain CLOSED; M3 remains CLOSED; M4 remains INCOMPLETE.
The next gate is a fresh GPT-6 Astra / Extra High / Local / Ultra OFF independent
review. Nothing has been staged, committed, pushed or deployed by this task.

Additive migration **0030_document_understanding**, descending from accepted 0029,
adds document-level request, immutable attempt and current-state structures. M2's
InvoiceExtraction still requires an Invoice and human provenance; neither is
fabricated for system processing. Existing ExtractionField and EvidenceAnchor are
reused with an exclusive understanding-Run parent, concrete field status and line
position. Legacy Invoice-linked field/immutability semantics are preserved. No
Invoice, InvoiceVersion or InvoiceLineVersion is created or promoted by this path.

A protected deferred release trigger creates singleton pipeline-1 understanding
intent in the same transaction as valid Slice 2 CLEAN/release evidence and closed
scan Job/Run. Backfill schedules only valid existing released canonical documents;
it creates no historical candidate or security certification. Unreleased documents
cannot be claimed. Purpose DOCUMENT_UNDERSTANDING authenticates session_user through
one ServiceIdentity/organization, separate from scanning/AP/promotion authority.
All new tables are migration-owned with ENABLE/FORCE RLS, no worker table DML,
private helpers, fixed trusted search_path and exactly five reviewed worker-facing
SECURITY DEFINER signatures. Accepted 0023-0029 migration/SQL sources (18 files)
remain byte-identical and have no Git diff from the accepted Slice 2 checkpoint.

`python -m app.understanding_worker` reuses M3's dedicated READ COMMITTED pool,
startup checks, safe process diagnostics, bounded polling/reconnect and shutdown.
A short committed claim precedes verified storage/provider I/O outside database
transactions; a fresh transaction rechecks exact hash/size/release Run, identity,
purpose, pipeline and lease/fence before persisting candidates, projection and
audit atomically. Lock order is Job -> Run -> release state. Final live-time fencing,
same-tenant expiry recovery, lost acknowledgement, rollback and process death are
covered. Three technical attempts use 30/60-second retry delay; quality outcomes
complete for review. Shutdown cancellation leaves durable recovery state without
inventing provider/AP failure. No automatic Plan/Task/Action continuation exists.

The provider-neutral contract has a real local pypdfium2 5.14 / Tesseract 5 integration
with English OCR; Tesseract 5.3.4 and the English model fingerprint were exercised
in the isolated unprivileged WSL test runtime. Usable digital PDF text is preferred;
scanned PDFs and PNG/JPEG photos use bounded rendering/OCR. Common orthogonal
rotations, small skew, multipage context, repeated headers and wrapped descriptions
preserve page/region/snippet/element evidence and transform metadata. Nonzero PDF
crop origins use rendering to preserve viewport coordinates. Distinct invoice
numbers across pages require review without merging invoices. Classification is
INVOICE / SUPPORTING_DOCUMENT / OTHER / UNKNOWN; non-invoices get no financial
field/line candidates. The reader handles bounded labeled vendor/table layouts;
unrecognized layouts/languages and poor input require review, not invented values.

Candidates cover 27 header fields and 12 attributes per line, with raw and
conservatively normalized values. Date/grouping ambiguity, missing, unreadable,
conflicting and review-required conditions are explicit. Printed GSTIN is format
normalization only. Uncertain OCR amounts retain observed text/evidence while
withholding normalized values; confidence remains internal and is absent from the
accountant read model. No tax, vendor, accounting, approval or payment authority is
inferred. Private derivatives are bounded/removed; provider output, input size,
pages, pixels, values, evidence, CPU, memory and wall time have explicit limits.
See [M4 understanding operations](M4_UNDERSTANDING_OPERATIONS.md) for the contract,
provider prerequisites, bounds, transaction/security model and test command.

The authorized understanding GET reuses document.read, current release, tenant and
linked-invoice legal-entity scope checks; it returns bounded status, candidates,
lines and evidence with no-store headers. The /intake view shows concrete quality
states and source evidence. No confidence badges, storage keys, raw OCR dumps,
correction/promotion controls or permanent page-image URLs are exposed.

Pre-remediation validation: **118 focused Slice 3 passed** (51 provider/contract and 67 real
PostgreSQL/process cases). They ran together with **8 real Slice 2 HTTPS/SSE/ClamAV
integration passes**, in one **126 passed / 0 failed / 0 errors / 0 skipped /
0 deselected** collection. The separate affected M1/M2/M3/M4 collection recorded
**1,639 passed / 0 failed / 0 errors / 0 skipped / 0 deselected**. These results are
reported by collection and are not added to historical overlapping runs or labeled
as a full-backend milestone closure run. Both understanding owner/admin
contamination cases and the retained scanner/authority regressions executed.
Real-provider evidence includes digital/scanned PDFs, photos, rotation, skew/faint
input, multipage lines, crop-origin evidence and an alternate vendor/tax-column
layout. Timeout, connection/rate-limit, malformed/partial/oversize response,
unsupported content, storage outage/tamper, fencing and transaction faults are
bounded. The table-header phrase parser respects column spacing rather than
merging separate Tax and Amount columns.

TypeScript, ESLint and **34 frontend tests** pass. Python AST/safe imports,
dependency consistency, credential/artifact scans, diff checks and single-head
checks pass. All seven test identities were live-reverified against isolated
localhost:5433 / ap_employee_test / PostgreSQL 17.11 / UTF8 before mutation and at
completion. Test schema is empty, restricted permanent test roles are retained,
and ephemeral service keys/data, parser derivatives and temporary XML reports are removed.
All seven TEST_* settings, including TEST_ADMIN_DATABASE_URL, remain required
local infrastructure and were not edited or removed.

Primary remains expected at **0027_controlled_internal_outbox**. 0028/0029/0030
remain undeployed; primary was neither connected to nor mutated. Slice 4 trusted
review/promotion, later integration intake and M5+ capabilities have NOT started.
Non-blocking qualification: Windows renderer Job Object and Linux OCR bridge
limits were exercised; end-to-end native Linux renderer limit enforcement remains
an operational platform follow-up. Existing dependency/deprecation warnings remain.
Production runtime/provider/storage identities and deployment require a separate
authorized operational step; this implementation does not activate primary.

M4 Slice 3 - same acceptance gate F1-F4 remediation (2026-10-26)

Independent review BLOCKED on four document-reading defects: right-aligned rate/
amount misassignment (F1), PO references overriding invoice identity (F2), sparse
summary discounts becoming product lines (F3), and digit-bearing wrapped descriptions
being discarded (F4). The first remediation corrected the original probes. The
subsequent SAME-reviewer recheck CLOSED F2-F4 but found an additional F1 sparse-row
misassignment; the final F1 remediation checkpoint below supersedes the original
F1 completion claim. Slice 3 is NOT accepted or closed; Slice 4 has NOT started.

The change is localized to interpretation/extraction. A bounded spatial row/cell
model joins same-row provider fragments, derives column regions from measured
header boxes and consistent body-cell gaps, and preserves ordinary right-aligned
quantity/rate/amount columns. Overlapping, inconsistent or unmeasured financial
geometry withholds normalized amounts and retains explicit review evidence. A
missing printed line total is review-required, never calculated. Strong normalized
invoice titles and bounded field-density evidence identify the document; embedded
PO/delivery/contract references do not override a clear invoice title. Conflicting
document titles remain UNKNOWN/review. Exact sparse footer adjustments are excluded
from purchased lines while structured products such as Freight service are retained.
Description-only continuations may contain digits, preserve both source anchors,
and use geometry/proximity rather than a digit prohibition. Supported page-break
wraps require matching repeated headers and compatible page edges. Uncertain wraps
remain unresolved review rows instead of disappearing. Unsupported layouts are
review-routed; no claim of universal table recognition is made.

Post-remediation collection: **196 focused passed / 0 failed / 0 errors / 0 skipped /
0 deselected**, comprising 44 deterministic layout/classification tests, 32 genuine
digital-PDF provider regressions, the existing 51 provider/contract cases and 69 real
PostgreSQL/process cases. The exact 1,000.00 rate / 2,000.00 amount, TAX INVOICE -
ORIGINAL with PO reference, Discount footer and alphanumeric-wrap probes pass through
the real provider. Existing scanned PDF, PNG/JPEG, rotations, deskew/faint scans,
multipage, crop origins, alternate layout and poor-quality withholding remain green.
The final bounded-line guard was also checked by the 44-case deterministic suite.
The PostgreSQL selection includes new clear/ambiguous spatial candidate persistence
and read-model checks, evidence, rollback, stale/release-loss fencing, both admin/
owner-contamination cases, migration lifecycle and no Invoice/InvoiceVersion/
InvoiceLineVersion creation. Confidence remains absent from the human read model.

Separate affected collection: **352 passed / 0 failed / 0 errors / 0 skipped /
0 deselected**, covering M2 extraction/validation/immutable attempts/promotion/evidence,
M3 job creation and Slice 1 intake/structural/PostgreSQL plus Slice 2 storage/scanner
adapter, endpoint-policy and PostgreSQL regressions. These collections are not
added to overlapping preliminary reruns. The earlier 1,639 broad regressions, eight
real Slice 2 HTTPS/SSE/ClamAV passes and seven AP execution cases at 0030 are retained
pre-remediation evidence, not claimed as rerun here. Shared provider isolation,
storage/scanner and execution-authority code did not change. Full-backend milestone
closure remains deferred. All 34 frontend tests, TypeScript and ESLint pass.

All seven explicit test identities were live-verified against isolated
ap_employee_test / localhost:5433 / PostgreSQL 17.11 / UTF8 before mutation. Normal
fixture teardown leaves the test application schema empty; permanent roles and all
seven local TEST_* settings are retained. AST/safe imports, dependency consistency,
credential/artifact and diff checks pass. All 18 accepted 0023-0029 migration/SQL
files and all three 0030 migration/SQL files remain byte-identical. Head is still
0030_document_understanding; five worker entrypoints and RLS/ACL are unchanged.
The exact tree remains uncommitted and unstaged. Primary was neither connected to
nor mutated; it remains expected at 0027, with 0028-0030 undeployed. M4 is INCOMPLETE.
The native Linux renderer-limit follow-up and existing deprecation warnings remain
non-blocking operational qualifications. No new authority, dependency, role, schema,
LLM call, correction/promotion control or Slice 4 functionality was added.

M4 Slice 3 - final F1 sparse-row remediation (2026-10-26)

The SAME reviewer CLOSED F2, F3 and F4. F1 remained BLOCKED because a description-
region number could fill a missing financial slot during positional calibration:
Paper / 75 / Quantity 2 / blank Rate / Amount 2,000.00 became Quantity 75 and
Rate 2. This was independently reproduced through the real digital provider before
the correction. Additional F1 sparse-row remediation is now implemented; SAME
reviewer recheck is PENDING. Slice 3 is NOT accepted. F2-F4 are not reopened.

Subsequent independent recheck retained two residual F1 findings: tiny endpoint
overlap could still normalize Model 200 as Quantity 200, and Line Amount could
lose the Line token from its occupied header span. The residual remediation
checkpoint below supersedes this earlier F1 completion checkpoint.

Every separator now lies strictly in an empty gap between occupied header boxes.
Calibration may only narrow those gaps after independent header/cell agreement;
numeric syntax and matching cell counts cannot establish populated slots. Direct
header-span occupancy supports unequal-width and left/center aligned headers;
otherwise bounded edge agreement is required. Neighboring occupied header spans
remain hard bounds. Financial assignments repeat these checks even after a valid
calibration. Close tokens independently anchored to different columns are not
concatenated. Numeric text wholly within the description region cannot fill a
financial slot. Missing quantity/rate/amount cells remain holes; any missing core
financial candidate requires review. No rate/amount is reconstructed arithmetically.

The exact reviewer case now retains Description Paper 75, Quantity 2, Unit Price
MISSING, and Total 2000.00, with overall NEEDS_REVIEW. The real-provider matrix
covers 13 sparse/ambiguous variants: missing quantity/rate/amount, boundary and
multiple numeric description tokens, narrow columns, unequal/adjacent headers,
mixed widths, a preceding complete row, overlapping cells, unanchored gap data and
an unanchored Rate after calibration. Clear geometry is read correctly; uncertain
financial attribution withholds normalized values and retains evidence. Original
right-aligned cases and the exact F2-F4 provider regressions remain green.

Final focused collection: **225 passed / 0 failed / 0 errors / 0 skipped /
0 deselected**, comprising 58 layout unit tests, 45 real digital-PDF layout cases,
51 existing provider/contract cases and 71 real PostgreSQL/process cases. This
supersedes the earlier 196-case focused checkpoint; overlapping preliminary runs
are not added. Two new genuine worker/provider cases, including a sparse row after
a complete row, prove missing Rate and review state survive durable Job/Run,
fenced finalization, candidate persistence and authorized reads. Both contamination
cases, rollback, stale/release-loss fencing, lifecycle, evidence and no Invoice/
InvoiceVersion/InvoiceLineVersion creation remain green. All 34 frontend tests,
TypeScript and ESLint pass; MISSING/NEEDS_REVIEW survive the read model without
numeric confidence. No API/frontend executable change was needed.

Separate affected collection freshly rerun for this final F1 correction:
**352 passed / 0 failed / 0 errors / 0 skipped / 0 deselected**. It covers M2
extraction/validation/immutable attempts/promotion/evidence, M3 job creation,
Slice 1 intake/structural/PostgreSQL and Slice 2 adapter/endpoint-policy/PostgreSQL
regressions. No new executable change followed the final validation. The earlier
1,639-case broad result, eight real Slice 2 HTTPS/SSE/ClamAV passes and seven AP
execution cases remain retained historical evidence, not new reruns. Full-backend
milestone closure is still deferred.

All seven test identities were live-verified against ap_employee_test on isolated
localhost:5433, PostgreSQL 17.11, UTF8. Normal teardown leaves the application
schema empty; permanent test roles and all seven TEST_* settings remain intact.
AST/safe imports, dependency consistency, credential/artifact scans and diff checks
pass. All 18 accepted 0023-0029 migration/SQL fingerprints match the retained
acceptance manifest; all three 0030 migration/SQL files are byte-identical to the
reviewed starting tree. Head remains 0030; five worker signatures, RLS, release,
ServiceIdentity and financial authority are unchanged. No schema/role/dependency
was added. The exact tree remains unstaged/uncommitted. Primary was neither
connected to nor mutated and remains expected at 0027; 0028-0030 are undeployed.
Slice 4 has NOT started; M4 remains INCOMPLETE. SAME reviewer recheck is pending,
not an acceptance PASS. Existing deprecations and native Linux renderer resource-
limit validation remain non-blocking qualifications.

M4 Slice 3 - F1 boundary-overlap/header-span residual remediation (2026-10-26)

The latest SAME-reviewer recheck kept F2-F4 CLOSED and retained two F1 findings:
endpoint-only overlap could normalize a Model 200 description fragment as Quantity,
and Line Amount could be recognized using only Amount's span. Both residual
remediations are implemented; SAME-reviewer recheck remains PENDING. Slice 3 is
NOT accepted; this is not a claim of universal F1 closure. Slice 4 has NOT started.

Numeric membership now requires meaningful measured overlap/center placement or
bounded right alignment. Ratios of cell/header widths replace the endpoint shortcut;
a center margin at the description-facing edge rejects a sliver intersection.
The short right-alignment case still requires overlap, bounded center distance,
neighbor bounds and unique edge proximity. These rules remain active after
calibration. A majority-description boundary fragment with existing description
text can retain that text while the competing financial field is AMBIGUOUS.
The exact real-PDF Model 200 probe preserves Description Model 200, withholds
Quantity, retains Unit Price 1000.00 and Total 2000.00, and requires review.
Clear Quantity 200, ordinary right-aligned values, missing-cell holes, font sizes,
column widths and PDF coordinate scales are covered separately. No arithmetic or
LLM repair fills absent values.

Known two-word headers use all measured token boxes: Line Amount, Unit Price/Rate,
Tax/Net/Gross Amount, Line Total, Item Description and HSN/SAC Code. Adjacency is
bounded by character widths and shared baseline overlap. Recognized partial or
contradictory headers have no usable separator, instead of trusting a last token.
Tests verify full occupied spans and that calibration only narrows valid gaps
without crossing any printed header token. Single Rate/Amount/Qty/Quantity and
widely separated Tax and Amount remain distinct supported cases.

During validation, the existing final-fence fixture twice expired its 300ms lease
before reaching the projection trigger. Its test-only delay now waits until the
actual PostgreSQL deadline with a five-second setup window and a bounded wait.
The projection sequence marker and exact rollback assertions are unchanged; the
isolated final-fence test passes. No production lease, SQL, authority or clock
behavior was changed. This fixture correction is included in the recheck tree.

Final complete focused collection: **284 passed / 0 failed / 0 errors / 0 skipped /
0 deselected**: 88 layout unit tests, 72 real digital-PDF layout cases, 51 existing
provider/contract cases and 73 real PostgreSQL/process cases. It includes 13 new
boundary variants (description/financial position, touching/sliver/ambiguous center,
font sizes, Qty/Quantity widths and coordinate scales), 14 real full-header-span
cases, plus partial-header/baseline/gap guards. Original right-aligned widths,
Paper 75/missing Rate, sparse/ambiguous rows and exact F2-F4 regressions remain green.
Two new genuine worker cases prove Model 200 is retained while normalized Quantity
is absent through Job/Run, fenced finalization, immutable candidates and authorized
reads, with Rate 1000.00, Total 2000.00 and NEEDS_REVIEW. No Invoice/InvoiceVersion/
InvoiceLineVersion is created. Both contamination cases and the final live-time
rollback fence pass in the final complete collection.

An initial combined run had 283 passes and one original-F1 provider invocation
returning no pages; that failure's cause was not established. The unchanged case
passed in isolation, and the unchanged complete collection then passed all 284.
No automatic test retry, exclusion, parser-limit increase or provider fallback was
added. Preliminary/isolated reruns are not added to the final collection count.

Fresh affected collection: **352 passed / 0 failed / 0 errors / 0 skipped /
0 deselected**, covering the established M2 extraction/evidence/promotion, M3 job
creation and Slice 1/2 intake/storage/security regression selection. All 34 frontend
tests, TypeScript and ESLint pass. API/read-model checks retain AMBIGUOUS and review
states without numeric confidence or new promotion controls. The earlier 1,639,
real Slice 2 integration and AP-execution results remain historical evidence, not
new reruns or full-backend closure. No source/test change followed final validation.

All seven test identities were live-verified before mutation and at completion:
isolated ap_employee_test / localhost:5433 / PostgreSQL 17.11 / UTF8. Normal teardown
left the public application schema empty; permanent test LOGINs and all seven TEST_*
settings remain intact. AST/safe imports, dependency consistency, credential/artifact
and diff checks pass. All 18 accepted 0023-0029 migration/SQL fingerprints and the
three frozen 0030 files remain unchanged; source head is still 0030. Worker SQL,
signatures, RLS, release and ServiceIdentity authority are unchanged. Only the reader,
directly required tests/fixtures and status/operations docs changed in this task.
Nothing is staged, committed, pushed or deployed. Primary was not connected to or
mutated and remains expected at 0027; 0028-0030 remain undeployed. SAME reviewer
recheck is pending; Slice 3 is unaccepted, Slice 4 unstarted and M4 incomplete.
Existing deprecations and native Linux renderer-limit validation remain non-blocking
qualifications alongside the recorded earlier no-page provider invocation.

M4 Slice 3 - final independent acceptance and mechanical repository closure (2026-10-26)

**Independent acceptance: PASS. M4 Slice 3 ACCEPTED / CLOSED. F1-F4 CLOSED.**
M4 Slice 1 and Slice 2 remain CLOSED; M3 remains CLOSED. M4 Slice 4 is NOT STARTED;
M4 overall remains INCOMPLETE. Earlier implementation/recheck entries above retain
their historical pending or blocked status; this entry records final acceptance.

Accepted scope is durable document understanding for real digital/scanned PDFs and
PNG/JPEG sources through the real local PDFium/Tesseract integration. It includes
document-level immutable candidate history, classification, bounded header and line
candidates, page/region evidence, and conservative poor-quality/ambiguity handling.
Machine results remain candidates only: no automatic Invoice, InvoiceVersion or
InvoiceLineVersion creation or promotion. Existing durable BackgroundJob/Run
execution provides fenced finalization, bounded retry and recovery. Source bytes
remain immutable; no arithmetic reconstruction or LLM repair fills financial holes.

The SAME independent reviewer reproduced **284 focused passes / 0 failed / 0 errors /
0 skipped / 0 deselected**: 88 unit, 72 real-layout, 51 provider/contract and 73
PostgreSQL cases. Independent exact boundary/full-header probes and a genuine worker
run confirmed safe ambiguity through persistence and authorized reads. All 34
frontend tests, TypeScript and ESLint also passed during final acceptance.

The implementation-side **352 passed** affected regression collection remains
separately reported; it was not independently rerun in final acceptance. Earlier
1,639-case broad regressions, eight real Slice 2 integrations and seven AP execution
cases at 0030 remain historical evidence, not new final-acceptance executions.
Overlapping collections and preliminary reruns are not added together. Mechanical
closure uses lightweight checks only; the acceptance suite is not rerun for these
documentation-only status changes.

Non-blocking qualifications remain explicit:

- One earlier no-page provider invocation has unknown cause. It did not recur in
  five unchanged invocations or the complete final 284-case acceptance run. Zero-page
  input safely returned technical/provider failure with no candidates, and the
  contract rejected extracted financial candidates without pages.
- Native Linux renderer resource-limit qualification remains future runtime work.
- Existing deprecation warnings remain.

Source migration head remains **0030_document_understanding**. Primary remains
expected at **0027_controlled_internal_outbox**; **0028-0030 remain undeployed**.
Primary is neither connected to nor mutated for mechanical closure. Accepted
0023-0029 fingerprints and all three reviewed 0030 files remain unchanged.
Only documentation acceptance/status wording changes during closure; the accepted
executable tree, tests and authority controls remain unchanged. Full staged diff
inspection found one pre-existing extra blank line at EOF in
`app/understanding/limits.py`; it is retained to preserve the accepted source bytes.
This is a whitespace-only closure hygiene note, not a Slice 3 acceptance blocker.
No Slice 4 work is performed. The repository is ready for
**M4 Slice 4 - Trusted Review and Promotion**
after the accepted tree and closure documentation are committed and pushed.

M4 Slice 4 - implementation checkpoint (2026-10-26)

**IMPLEMENTED / INDEPENDENT REVIEW PENDING; not accepted.** M4 Slices 1-3
remain CLOSED, Slice 5 has not started, and M4 remains INCOMPLETE. Source head is
`0031_trusted_review_promotion` with exact parent `0030_document_understanding`.
Primary remains expected at `0027_controlled_internal_outbox`; 0028-0031 have
not been deployed there. Primary was never connected to or changed for this work.

The human review head, immutable revisions and immutable promotion receipts
preserve Document -> machine attempt/candidate/evidence -> human review ->
authoritative InvoiceVersion/line provenance. A deliberate human command creates
the first Invoice/Version 1 only inside its successful transaction. An eligible
reopen uses the current version as baseline and a later promotion appends N+1 to
the fixed Invoice identity. Every selected machine line has an explicit outcome;
human assertions and source citations never alter machine evidence. Source
references and exact fact/line mappings have independent PostgreSQL guards.
Optional printed facts remain nullable; bank candidates remain non-authoritative.
The document-review arithmetic check applies only when subtotal, aggregate tax
and total are resolved and no other amount component is present or uncertain.
Otherwise composition is recorded as not deterministically verified. Existing
M2 arithmetic and version copy behavior remain in force on their existing paths.

The review/promote API and accountant workspace are implemented with human RBAC,
tenant/entity scope, current release, strong review and Invoice tokens, bounded
requests/responses, private/no-store responses, idempotency and a durable receipt
for lost acknowledgements. Three new tenant tables have FORCE RLS, narrow API
grants and no worker grants. The database generates each new InvoiceVersion
transaction marker and seals its line snapshot after the creating transaction.
Canonical DocumentLink creation requires the matching same-transaction promotion
and current security release. No promotion BackgroundJob, worker role, automatic
AP action, approval/payment control or domain-event dispatcher was added. The
focused contract is documented in `M4_REVIEW_OPERATIONS.md`.

Final focused collection: **120 passed / 0 failed / 0 errors / 0 skipped /
0 deselected** (4 static and 116 real PostgreSQL cases), including real local
PDF understanding through review/promotion, races on distinct backends,
process death and lost acknowledgement, rollback, direct DML, line seal,
RLS/authority contamination, existing M2 copy, classification, citations,
machine-line completeness and conservative amount composition. Affected
regression collection: **1,931 passed / 0 failed / 0 errors / 0 skipped /
0 deselected**, with isolated real HTTPS storage, scanner and OCR integrations.
That broad run preceded a final, Slice-4-only tightening of arithmetic
applicability; the final 120-case focused run used and verified the tightened SQL.
Frontend: **44 passed**, TypeScript, ESLint and optimized Next.js build passed.
Python AST for 27 changed files, safe imports, `pip check`, single Alembic head,
credential/artifact scan and `git diff --check` passed. Existing dependency
warnings remain; no native browser interaction or production launch is claimed.

All seven TEST identities were live-verified before mutation and at completion:
localhost:5433 / `ap_employee_test` / PostgreSQL 17.11 / UTF8 with the expected
distinct roles. Teardown left zero public application tables and no Alembic
marker. All 21 accepted 0023-0030 migration/SQL files retain their captured
raw SHA256 and accepted Git content. New 0031 source SHA256 values are:
`c792611de68001cc2cfa8deaff87c131f7d0550e524060f29c9e3707e67fb114`
(migration), `ea9233552b2450cd3dc3e65157faf32aa7bd0cf60ed89b9b3dcff8fdb580b67d`
(upgrade SQL), and `69db35d567f9423afa5c4526b7f9ffd1dafbb49d84b59422225c33753b10b107`
(downgrade SQL). Implementation remains uncommitted and unstaged for fresh
independent review. Primary migration and runtime activation require separate
authorization; Slice 4 is not accepted by this implementation checkpoint.

M4 Slice 4 - F1/F2 same acceptance gate remediation (2026-10-26)

Independent acceptance reported BLOCKED for two findings: F1 authoritative
line-set completeness after early constraint execution, and F2 the selected
existing-Invoice workspace token. **Both remediations are IMPLEMENTED / SAME
REVIEWER RECHECK PENDING. Slice 4 is not accepted.** Earlier implementation
counts and hashes above remain historical. M4 remains incomplete and Slice 5
has not started. No repository closure, commit, push or primary deployment occurs.

F1: 0031 now installs review_line_complete on every InvoiceLineVersion INSERT.
For review-sourced versions it queues the existing consequence guard, which
compares the exact ordered authoritative line IDs/positions with the immutable
promotion mapping. The receipt guard already proves its included review-line
identities, scope and facts. A later line insertion revalidates membership even
after SET CONSTRAINTS ALL IMMEDIATE drained the earlier events. An unmapped extra
line fails at INSERT when checks remain immediate; deferring that new event again
makes COMMIT fail. Invalid line sets never persist. Missing, extra, duplicate and
wrong-reviewed-identity cases fail. Normal and forced-immediate valid transactions,
including legitimate final mapped lines assembled before consequence completion,
pass. Existing UPDATE/DELETE and post-commit/legacy-NULL line sealing remain.
Direct entry, human correction and extraction-based M2 versions do not require a
review receipt. Downgrade removes the new trigger and retains populated refusal.

F2: the authorized review projection returns the selected target Invoice ID,
row-version token and current version even while head.invoice_id is NULL. The
workspace retains and submits that server token through save and confirmation.
Missing existing-target token returns 428; wrong/stale token or stale authoritative
baseline returns 412. Reload alone never silently replaces the reviewed baseline.
An explicit unbound-target reconciliation uses the existing reopen operation to
append a current-authority baseline revision, checking review and Invoice tokens
and retaining local edits for reference. The head remains unbound until successful
promotion. Existing membership, permissions, organization, legal-entity, lifecycle,
idempotency and immutable-history controls remain. New-Invoice promotion requires
no existing-target token. No new PostgreSQL role, worker authority or dependency
was added. See M4_REVIEW_OPERATIONS.md for the database and test procedure.

Final complete Slice 4 collection: **139 passed / 0 failed / 0 errors / 0 skipped /
0 deselected** (135 real PostgreSQL cases and 4 static contracts). It includes
the raw restricted-runtime SET CONSTRAINTS ordering matrix, exact bypass,
commit-time requeue, mapping/line sealing, fresh upgrade/empty downgrade/re-upgrade,
populated refusal, promotion faults, concurrency, lost acknowledgement, canonical
linking, RLS/contamination and selected-target API behavior. Preliminary targeted
runs are not added to this final count. Relevant M2/API regression selection:
**229 passed**. Relevant M3/Slice 1-3 selection: **409 passed**, including isolated
real HTTPS storage/scanner and local OCR integrations. Both regression collections
had zero failures, errors, skips and deselections. The earlier 1,931-case result is
historical and was not repeated for these scoped changes.

Frontend: **46 library tests and 3 actual workspace browser tests passed**.
Headless Chrome exercised the optimized Next workspace with a scoped synthetic
API: existing target/server token/N+1 receipt; stale target/local edits/reload and
explicit reconciliation; new Invoice without existing token. The separate real
PostgreSQL/API cases prove the backend contract. TypeScript, ESLint and optimized
Next.js build passed. AST for 27 changed Python files, safe imports, pip check,
credential/artifact/whitespace scans, git diff --check and single Alembic head
passed. Existing dependency warnings remain; no production launch is claimed.

All seven test identities were verified before mutation and again after final
teardown: localhost:5433 / ap_employee_test / PostgreSQL 17.11 / UTF8 with exact
expected roles. The public application schema is empty and the Alembic marker is
absent. All 21 accepted 0023-0030 migration/SQL fingerprints remain unchanged.
Source remains 0031, with no 0032. New 0031 SHA256:
`c792611de68001cc2cfa8deaff87c131f7d0550e524060f29c9e3707e67fb114`
(migration), `919fbf563b33c088c4563d4bc607b438a399f34f8d0496da1939543be60a3e6e`
(upgrade SQL), `75712bf713b9c4d526d4b8e81a9896ed8d82dd52d16f85ffb9f515f2fd2a657c`
(downgrade SQL). All implementation/remediation work remains unstaged,
uncommitted and unpushed at the original HEAD. Primary was never connected to or
mutated; it remains expected at 0027, with 0028-0031 undeployed. The corrected
uncommitted tree is ready for the SAME Astra reviewer's recheck.

M4 Slice 4 - final independent acceptance and mechanical repository closure (2026-10-26)

**M4 SLICE 4 INDEPENDENT ACCEPTANCE: PASS. Slice 4 ACCEPTED / CLOSED.
F1 CLOSED. F2 CLOSED.** M4 Slices 1-3 remain CLOSED. Slice 5 is NOT STARTED;
M4 overall remains INCOMPLETE. Earlier pending/blocked entries retain their
historical status; this entry records the same independent Astra reviewer's
final acceptance and the mechanical closure of that accepted tree.

Accepted Slice 4 provides immutable human review revisions, explicit human-only
promotion, human assertions without fabricated machine evidence, classification
review, line inclusion/exclusion and human-added lines. One source Document has
one promoted Invoice identity. The first Invoice is created only during successful
promotion, together with authoritative InvoiceVersion/InvoiceLineVersion rows,
canonical DocumentLink, immutable receipt, audit and current pointers. Line
sealing and exact final mapping remain enforced under immediate/deferred
constraint timing. Concurrency tokens, idempotency and lost-ack recovery protect
retries and competing changes. Deliberate existing-Invoice selection supplies the
server-authoritative token for N+1 promotion, with missing-token 428, stale/wrong
token 412 and explicit baseline reconciliation. F1 authoritative line completeness
and F2 existing-Invoice token propagation are independently confirmed CLOSED.

Final independent recheck evidence: **44 selected automated cases passed
(42 PostgreSQL and 2 static), plus 4 independent database probes**. The reviewer
also confirmed **46 frontend library tests**, TypeScript, ESLint and optimized
Next.js build PASS. F1/F2 interaction, mapping exactness, constraint timing, line
sealing, M2 compatibility, existing-Invoice N+1 promotion and explicit reconciliation
passed with no remediation-induced blocker. All seven TEST identities were
verified; the disposable schema was left empty and primary was never contacted.
These are reviewer-reported acceptance results, not fresh closure executions.

Non-blocking qualifications remain: existing dependency warnings; the final
reviewer did not independently rerun the broader historical collections; browser
workspace tests use a synthetic API boundary while backend promotion correctness
was independently proven with PostgreSQL. The implementation-side 139 focused,
229 M2/API, 409 M3/Slice 1-3 and earlier 1,931-case results remain separately
recorded historical evidence and are not added to the final independent count.

Mechanical closure changes only acceptance/status documentation. Accepted
executable implementation, frontend behavior, tests, RLS/ACL and authority logic
remain unchanged. Closure uses lightweight parse/import, single-head, migration
fingerprint, credential/artifact and diff checks; it does not rerun acceptance.
All 21 accepted 0023-0030 migration/SQL fingerprints and the three final 0031
fingerprints remain unchanged. Source head remains **0031_trusted_review_promotion**
with no 0032. Primary remains expected at **0027_controlled_internal_outbox**;
**0028-0031 remain undeployed**. Primary is neither connected to nor mutated during
closure. The accepted Slice 4 tree is packaged with commit message
`Complete M4 Slice 4 trusted review and promotion` for repository closure.
No Slice 5 implementation or primary deployment is part of this task.
