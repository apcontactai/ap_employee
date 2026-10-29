# M4 Slice 5 implementation evidence (2026-10-28)

Slice 5 remains **INDEPENDENT ACCEPTANCE BLOCKED** pending fresh independent
review of the structural B2 replacement. B1 and B3 are independently CLOSED.
Both external prerequisites remain CLEARED. The rejected v2 lock-file guarantees
are withdrawn; its earlier counts below are historical execution checkpoints.
Current architecture/evidence is in M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md.

| Item | Evidence / result |
|---|---|
| A. Checkpoint | Continued the reconciled `m4-slice5-resumption-0033` worktree at accepted `0e6c835ad3c95ec12ead703db29ca57be83335b9`; no restart/reconciliation repeat. |
| B. Migration | `0033_supported_email_machine_intake`, parent exactly `0032_review_runtime_authority`; upgrade and downgrade complete; no 0034. |
| C. Principal | Distinct immutable ServiceIntakePrincipal; every protected phase validates actual session LOGIN, active ServiceIdentity, purpose and organization. |
| D. Human preservation | Existing TenantContext/RBAC and human WEB/API fingerprints/semantics retained. Historical API is not relabeled machine. |
| E. Provenance | INTEGRATION submissions have actual service ID, no human user. New Document source EMAIL/API_INTEGRATION; exact-byte reuse preserves original creator/source. |
| F. Route | Tenant-exclusive stable mailbox/address, immutable route identity, ACTIVE/DRAINING/INACTIVE, cursor/epoch, processor replacement history. |
| G. Ceiling | One process/LOGIN/ServiceIdentity/org/route; no tenant selection from message or metadata; writable tenant-GUC expansion rejected. |
| H. Adapter | Provider-neutral interface, readonly verified-TLS IMAP, bounded UID polling and BODY.PEEK; no shared collector, remote URL fetch or message mutation. |
| I. Transport | Database uniqueness on route + UIDVALIDITY + UID; RFC Message-ID is provenance. Epoch reset pauses discovery for operator reconciliation. |
| J. Receipt | Durable inbound message, correlation, original service, provider/server timestamps, source reference, bounded private context, immutable parse plan and job/recovery links. |
| K. Context | Subject 1000 bytes, body 64 KiB UTF-8, bounded sender/recipient/thread fields and truncation flags. Plain escaped UI only. |
| L. Sender authentication | Sender Authentication-Results ignored. IMAP has no independent trusted result facility; SPF/DKIM/DMARC provenance explicitly UNAVAILABLE, never financial trust. |
| M. Parser | Isolated fresh child, 72 MiB raw / depth 8 / 100 nodes / 256 KiB headers / 10 candidates / 20 MiB each / 50 MiB total / 10s wall / 8s CPU / 512 MiB. Explicit defects and limits. |
| N. Selection | PDF/PNG/JPEG candidates use canonical Slice 1 validation; malformed, encrypted, extension/type mismatch and configured size rejection remain explicit dispositions. Valid siblings continue. |
| O. Inline | Small HTML-referenced CID images (32 KiB and 256x256) are INLINE_CONTEXT; uncertain small images INLINE_AMBIGUOUS; explicit/substantial images and inline PDFs are candidates. |
| P. Forwarding | Ordinary forwarded supported attachments work; attached message/rfc822 is NESTED_MESSAGE_UNSUPPORTED, not recursively submitted. |
| Q. Empty/unsupported | Body/link/empty/unsupported-only messages finish NO_SUPPORTED_ATTACHMENT, retaining receipt/history/dispositions without submission/Document/Invoice. |
| R. Occurrences | Immutable deterministic MIME paths and order, bounded filename/type/disposition/CID/size, nullable canonical occurrence binding; identical attachments remain separate occurrences. |
| S. Jobs | EMAIL_INTAKE BackgroundJob/Run, minimal versioned payload, correlation shared with receipt, committed claim provenance; generic job producer cannot mint it. |
| T. LOGIN | Existing worker privilege group only; restricted purpose-specific retained test LOGINs. No new role class, CREATE ROLE migration, primary provisioning or human impersonation. |
| U. Replay | Receipt singleton and one canonical submission per email, independent of replacement ServiceIdentity. Concurrent rediscovery/collectors covered. |
| V. Recovery | Three attempts, 30/60s retry, 330s live lease, expired-run recovery, terminal dead letter and migration-operator-only new recovery generation; original jobs/runs retained. |
| W. Crash windows | Transaction rollback before receipt commit; hard process disappearance during fetch, parse, after plan, storage, after canonical commit and after completion commit. Replacement recovers one consequence; lost acknowledgement reconciles original run. |
| X. Canonical reuse | Both actual channel paths call submit_intake; no alternate document identity/validation/storage/finalization implementation. |
| Y. Scan scheduling | Internal producer extended for narrow integration intent; no worker EXECUTE on producer and no scan claim/release or human review/promotion authority granted to intake services. |
| Z. OIDC | Existing verifier validates signature/discovery/JWKS/issuer/audience/expiry; issuer/subject/audience bind explicitly to MACHINE_INTAKE ServiceIdentity. Local cryptographic fixtures only. |
| AA. Machine principal | Dedicated non-human principal and app lifespan; no cookie, HumanPrincipal fallback, fake membership/User or local API keys. |
| AB. Machine ceiling | Token, binding, process, path and tenant header must agree; cross-client receipt reads and tenant-GUC expansion denied; revocation immediate. |
| AC. Surface | Separate `app.machine_api:app`; POST multipart and own-receipt GET only. No financial/review/provider configuration surface. |
| AD. Idempotency | Same client/key/ordered command recovers same receipt; changed bytes/metadata conflicts; different key/same bytes reuses canonical Document. |
| AE. Metadata | Only source_system (80) and external_reference (128), no controls, no authority fields, no fetch/interpretation. Included in command fingerprint. |
| AF. Lost response | Same command/key or receipt GET recovers truth; shared canonical reconciliation handles staging; no blind compensating deletion after uncertain commit. |
| AG. Bounds | 30/minute, burst 5 per configured single process; one upload per client plus cross-process DB advisory exclusion; bounded request/multipart/canonical sizes and controlled 429/413. |
| AH. RLS/ACL | Three new migration-owned ENABLE/FORCE RLS tables; session-derived service scope, no direct worker DML, 13 exact protected-function owners/properties/ACLs, no PUBLIC execution. Existing review/financial authority unchanged. |
| AI. Audit/privacy | Bounded receipt/replay/part/claim/recovery/canonical/machine-conflict/denial events; static-code counters. No subject/body/addresses/filename/token/secret in general metadata or logs. |
| AJ. Human API | document.read-gated route/list/detail, tenant-bound keyset pagination, bounded part/status/retry/canonical links, no-store, no raw source/storage/provider keys. |
| AK. Frontend | /intake inbox/copy, recent receipts, dispositions, escaped context, source channel and canonical status; existing retrieval/understanding/review retained. Real optimized UI browser tests. |
| AL. History | Existing human receipts and populated immutable review/Invoice/line history survive upgrade/downgrade/re-upgrade; no financial backfill or historical rewrite. |
| AM. Lifecycle | Fresh base -> 0033, 0032 -> 0033, empty downgrade/re-upgrade, protected integration-evidence refusal, populated human-history safe downgrade/re-upgrade; both owner profiles. |
| AN. MIME fixtures | 46 unit/contract tests including malformed corpus, supported/scanned/encoded/folded/quoted-printable/raw-transfer forms, nested/inline/unsupported/encrypted, count/depth/header/file/aggregate/raw bounds and provider/TLS contract. |
| AO. Machine fixtures | Real local RSA verification with synthetic discovery/JWKS, multipart, replay/conflict/metadata, wrong issuer/audience/subject/expiry, wrong tenant, revocation, cross-client reads, duplicate headers, sizes/rate/advisory exclusion. No external IdP acceptance claim. |
| AP. Email durability | Real isolated PG plus actual subprocess crash/fencing/retry/plan/receipt/requeue/worker replacement tests; all no Invoice/promotion consequence assertions retained. |
| AQ. Machine security | Service purpose, principal, SQL/RLS/ACL, direct DML, own-receipt scope, replay/concurrency, audit and human-only review/promotion exclusion verified. |
| AR. Real mailbox | **PASS / REAL_MAILBOX_INTEGRATION_REQUIRED CLEARED**, 28 October 2026. Actual Gmail verified-TLS authentication/delivery, provider MIME, tenant-bound canonical intake/quarantine/scan intent, restart/replay and source retention through TEST cleanup passed. See M4_GMAIL_QUALIFICATION.md; no general SLA claim. |
| AS. Real machine IdP | **PASS / REAL_MACHINE_IDP_INTEGRATION_REQUIRED CLEARED**, 28 October 2026. Actual Auth0 client-credentials token, live HTTPS/JWKS verification, dedicated machine HTTP intake, replay/conflict, wrong tenant/receipt scope and TEST-side revocation passed. See M4_AUTH0_QUALIFICATION.md; deterministic negatives/control fixtures are explicitly separated. |
| AT. Slice 1 | 40 canonical unit + 54 PostgreSQL regressions pass: exact-byte identity, historical ambiguity, staging/reconciliation, storage/commit errors, concurrent writers and structural validity. |
| AU. Slice 2 | 42 adapter + 67 PostgreSQL + 8 real integration regressions pass; actual channel-to-real storage/scanner cases also pass. Quarantine, release and retrieval authority retained. |
| AV. Slice 3 | All 73 PostgreSQL regressions pass, including actual digital/scanned OCR paths; understanding remains candidate-only. |
| AW. Slice 4 | 242 accepted tests replayed at 0033 under both owner profiles plus all 22 retained contamination cases. The obsolete postgres-is-contamination case is replaced by accepted owner profiles; lifecycle tested separately. M2 correction, financial history/line sealing, human concurrency and idempotency remain green. |
| AX. Real downstream | Real isolated private S3-compatible storage over verified TLS with SSE, ClamAV and local Tesseract/PDFium evidence. Both actual email and machine service paths progress from quarantine through accepted scanner release without financial effects. |
| AY. Focused count | 121 backend Slice 5 cases: 46 unit, 70 PostgreSQL authority/durability/security, 3 lifecycle, 2 actual storage/scanner integration. Five new frontend cases (3 API unit + 2 browser): 126 focused total. |
| AZ. Affected regressions | 698 unique backend regressions: 117 unit/source/target/adapter, 54 Slice 1 PG, 67 Slice 2 PG, 73 Slice 3 PG, 264 Slice 4/profile/contamination, 8 existing real integrations, 115 M3 authority. Separately 49 existing frontend checks (46 unit + 3 browser). Repeated smoke runs are not added to unique totals. |
| BA. Frontend validation | 49 total unit tests, five total browser tests, TypeScript and ESLint pass. Optimized Next webpack build passes with system certificates; default Turbopack font fetch failed in this environment. Dependency/lockfiles unchanged. |
| BB. Static/security | Python AST, fresh connection-prohibited imports, pip check, single head, raw accepted hashes, unchanged target guards, credential/artifact/whitespace checks and original-tree preservation pass. See final checkpoint below. |
| BC. Accepted fingerprints | All 49 accepted migration/SQL files unchanged, including all 27 files spanning 0023-0032. Raw SHA256 inventory in M4_INTAKE_CHANNEL_FINGERPRINTS.json. |
| BD. 0033 fingerprints | Migration, three upgrade SQL sources and downgrade SQL raw SHA256 recorded in that manifest; no 0034. |
| BE. Documentation | CURRENT_STATE and focused operations/evidence/fingerprint records updated. Reconciliation document explicitly historical. Accepted primary/remediation truth retained. |
| BF. Tree | Work remains unstaged, uncommitted, unpushed on resumption branch. Original preserved tree unchanged; accepted main remains clean. |
| BG. Primary | Never connected to, read, migrated, provisioned or mutated by this task. Known accepted deployment remains 0032; 0033 has no deployment authorization. |
| BH. Blockers | B1/B3 independently CLOSED; B2 structural remediation requires fresh independent recheck. Both external prerequisites remain CLEARED. See M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md. |
| BI. Findings | Baseline npm audit reports four high and one critical advisory (including Next); no dependency/lockfile changes. Existing Alembic/Starlette/Node deprecations remain. Dependency findings require separate triage before production readiness is claimed. |
| BJ. Readiness | B1/B2/B3 remediation requires independent recheck. Both real external prerequisites are cleared; neither Slice 5 nor M4 is closed. No commit/push/deployment performed. |

Counts identify unique cases, not repeated execution totals. The 323-case broad
regression run and 266-case post-fix focused run overlap in eight Slice 4 smoke
cases. The 163-case unit/source/target run includes 46 new Slice 5 cases and 117
accepted regressions.

Downgrade catalog verification retains exact role, command, policy, ACL, ownership,
function and RLS assertions. Only PostgreSQL's two known equivalent renderings of
the existing constant varchar-array-to-text-array casts normalize; additions,
conditions, NULL checks and role/privilege changes do not normalize. Upgrade
preserves original USING and WITH CHECK independently; downgrade restores both,
including command, permissiveness and original roles. Review_runtime remains the
accepted 0032 body/metadata throughout.

Final test cluster cleanup: all seven identities verified; loopback 5433 /
ap_employee_test / PostgreSQL 17.11 / UTF8; database owner ap_employee_migration,
public schema owner pg_database_owner; zero application relations, no ap_execution
schema and no Alembic version table. Retained worker role flags/memberships and
CREATE exclusions restored. The final 75-case PostgreSQL/lifecycle/real-channel
run passes, alongside all 46 focused unit cases. Primary is not
queried to establish this claim; all test commands use explicit sanitized TEST
configuration and the accepted physical-connection migration guard.

Final static checkpoint: **250 Python AST checks**, **17 fresh connection-prohibited
imports**, pip dependency consistency, single Alembic head 0033, credential/artifact
scan and whitespace/diff checks PASS. All 49 accepted migration/SQL hashes and
all 27 accepted 0023-0032 hashes match. Original 316 source hashes, detached HEAD,
index bytes, status and staged/unstaged diff fingerprints match the preservation
snapshot. Accepted main remains clean at the baseline. The resumption index is
empty; all implementation files remain unstaged/uncommitted. No push, production
connection or deployment occurred. The temporary browser listener has stopped.


B1/B2/B3 remediation checkpoint (28 October 2026): transaction-scoped narrow
migration job visibility repairs populated downgrade refusal; leased/marked
bounded MIME scratch expires safely after hard process death; exact head RLS
inventory/expressions include all three ingress tables. The 727-case affected
matrix is green across the initial 719 passes and eight OCR-configuration rerun
passes. Seventeen final spool/real storage/scanner cases and a POSIX lease/crash
probe pass. Targeted real Gmail qualification on the changed executable path
passes; Auth0 path is unchanged. See M4_SLICE5_B123_REMEDIATION.md for limitations,
cleanup, source hashes and preservation. Independent reacceptance is pending.


29 October 2026 structural B2 checkpoint: 12 actual POSIX adversarial cases and
173 affected backend cases pass. Generation-directory authority, fd-relative
file capabilities and Windows directory handles replace the rejected v2 design.
Final-executable Gmail proof passes; Auth0 execution is unchanged. B1/B3 remain
independently CLOSED; Slice 5 remains INDEPENDENT ACCEPTANCE BLOCKED pending
fresh independent acceptance. See M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md.
