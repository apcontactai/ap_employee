# M4 Slice 5: supported email and machine intake operations

Status: local implementation; both real-provider prerequisites CLEARED;
independent acceptance BLOCKED pending B2 generation-safety recheck.
Accepted baseline: `0e6c835ad3c95ec12ead703db29ca57be83335b9`.
Primary remains at accepted `0032_review_runtime_authority`; this task never connects
there. Source head is unaccepted `0033_supported_email_machine_intake`, parent
exactly 0032. No 0034, deployment, commit or push is included. M4 is incomplete;
Slices 1-4 and the authority remediation remain closed. Slice 6 is not started.

## One canonical intake truth

Human WEB/API, tenant email, and authenticated machine intake call
`app.services.intake.submit_intake`. Its structural validation, ordered occurrence
fingerprint, organization-scoped exact-byte identity, storage lease/finalization,
quarantine and scan intent remain shared. Service persistence is a narrow
`ap_execution.intake_write` boundary, revalidating the database-authenticated
ServiceIdentity at every phase. It does not accept tenant authority from request
metadata. No fake User or membership is created. Historical human `channel=API`
remains human; new submissions use `origin=INTEGRATION`, no user ID, an actual
ServiceIdentity, and new Document source EMAIL or API_INTEGRATION. Reusing exact
bytes preserves the original Document creator/source. Business duplicate logic
remains deferred to M5.

Email text, addresses, SPF/DKIM/DMARC, subject and attachments are untrusted
provenance. They cannot update vendors/banks, create Invoice authority, approve,
review, promote, account or pay. Integration LOGINs have no review/promotion or
scanner-release authority. Only the existing accepted downstream technical
processing path may act after quarantine. No body instructions enter promotion.

## Provisioning and separate processes

Provisioning is deployment work requiring separate authorization. This task
creates no primary LOGINs. Reuse the restricted LOGIN convention in
`scripts/postgresql/m3_worker_service_login.sql`: fresh LOGIN, only the existing
ap_employee_worker membership, no ownership, schema/database CREATE, superuser,
BYPASSRLS, role administration or financial grants. Never rerun the privilege-group
bootstrap against an accepted cluster. Migration 0033 creates no roles. Its
migration authority works with both migration-owned and infrastructure-postgres-
owned databases. Public schema ownership and accepted 0032 are unchanged.

One email process uses one LOGIN, one active EMAIL_INTAKE ServiceIdentity, one org
and one ACTIVE/DRAINING mailbox route. Mailbox identity and inbound address are
globally exclusive and immutable along with the route's organization/provider.
Rotation may replace the processor within the same organization while preserving
original receipt/service/run history. No global collector and no tenant selection
from message content exists. Operator provisioning must establish a provider source
retention guarantee before setting `source_retention_confirmed=true`; default is
false. Never set this flag merely to make startup pass.

Email command: `python -B -m app.email_worker`.
Required private configuration uses `EMAIL_INTAKE_` with DATABASE_URL,
SERVICE_IDENTITY_ID, ORGANIZATION_ID, ROUTE_ID, MAILBOX_IDENTITY, HOST, USERNAME,
PASSWORD, and optionally PORT (993), MAILBOX (INBOX), APP_ENVIRONMENT (production).
The database URL is the dedicated service LOGIN, never the human runtime URL.
Password/URL values belong only in approved private configuration; do not log them.

Machine command: `uvicorn app.machine_api:app` on an explicitly configured private
or authenticated TLS ingress. Required `MACHINE_INTAKE_` keys: DATABASE_URL,
SERVICE_IDENTITY_ID, ORGANIZATION_ID, ISSUER, AUDIENCE, DISCOVERY_URL. Optional
ALLOWED_ALGORITHMS defaults RS256 and APP_ENVIRONMENT defaults production. Startup
requires the actual database identity/purpose/org and configured issuer/audience
to agree. Each MACHINE_INTAKE ServiceIdentity has an immutable unique issuer/subject
binding and audience. Use a new binding/LOGIN for rotation; revoke by INACTIVE.
OIDC uses existing trusted signature/discovery/JWKS/expiry verification primitives.
No local API key, human fallback, cookie or X-User-ID is accepted. Actual external
IdP interoperability was qualified with real Auth0; see M4_AUTH0_QUALIFICATION.md.

Both processes use accepted DOCUMENT_STORE_* configuration and private object
storage. Production refuses a local filesystem backend. There is no fallback from
failed S3/TLS/security checks to local storage. Local storage is test/development
only. Neither service starts a scanner or impersonates its purpose.

## Email provider, durability and recovery

The provider-neutral Mailbox interface exposes bounded discovery and source fetch.
The concrete IMAP adapter uses certificate/hostname-verified TLS, readonly SELECT,
UIDVALIDITY plus UID, INTERNALDATE provenance, and BODY.PEEK. It never flags,
expunges, moves, sends mail or downloads remote attachment URLs. Discovery advances
at most 25 UID positions per poll, including gaps, with a two-second process poll.
Identity is route + epoch + UID, not RFC Message-ID, filename or content hash.

Receipt plus EMAIL_INTAKE Job are committed before fetching/parsing source. Claims
create a BackgroundJobRun with a committed transaction ID; parse/storage/finalize
phases require the same live service, route, job, run, attempt and lease. No DB
transaction spans provider/parser/object I/O. Claims are timeout 300 seconds with
330-second lease, three attempts, and 30/60-second retry backoff. Recovery closes
expired runs and fences old workers. Source/plan changes or disappearance become
explicit terminal failures. A lost completion acknowledgement reconciles the
original run; a lost canonical response reuses the same receipt submission.
Concurrent collectors/claims and canonical commands are serialized by database
uniqueness/row/advisory locks, not process-local assumptions.

Raw MIME is temporary, never a permanent archive. V3 uses the dedicated private
OS-temp directory `ap-employee-email-spool-v3`. At most 64 repository generations
are admitted, each in a fresh `gen-<UUID>` directory; there are no reusable data
slots or child/sibling lock files. A generation is the actual open directory
object plus its nonce and filesystem ID, not a reusable pathname.

On qualified local Linux filesystems, parent and parser flock the generation
directory inode itself. Source/candidate/result file capabilities perform openat
against that live directory descriptor; cleanup performs unlinkat against it.
Closed capabilities reject IO, including when the kernel reuses the old fd number.
No reusable `/proc/self/fd/N` path is exposed as a file capability. Directory rename cannot redirect those operations to another
generation. Exclusive generation locking excludes active participants. A separate
flock on the namespace directory serializes bounded admission and final parent
entry removal. It never authorizes payload deletion by a reused data path.
A valid substituted generation retains its own marker; rmdir refuses nonempty
replacements, while cooperating marker removal holds the namespace lock.

On qualified local Windows NTFS, open generation/ancestor directory handles omit
FILE_SHARE_DELETE. Shared parent/parser handles exclude cleaner DELETE access;
cleaner handles exclude new active leases. Final deletion is marked on the exact
cleaner handle before close, without reopening its pathname. Namespace admission
uses a Global kernel mutex keyed by the root's actual volume/file ID. A child
lock filename cannot replace a kernel mutex or a held directory handle.

Parent-to-parser handoff binds the actual directory ID and nonce. A delayed
parser cannot adopt B through A's old name or token. Stale/open-unlinked directory
FDs fail closed. The exact external lease-filename replacement reviewed against
v2 has no authority in this protocol. Supported concurrency includes repository
processes, crashes, stale descriptors and that external lock-file mutation.
POSIX flock is advisory: no claim covers an administrator arbitrarily rewriting
the entire locked data namespace. Observed directory/metadata replacement,
unexpected links, bad ownership or malformed markers fail closed. Unsupported
primitives fail closed; NFS/SMB/DrvFS/remote filesystem behavior is not qualified.
A namespace belongs to one qualified locking domain: do not share a Windows v3
root with Linux/WSL actors through a mounted Windows temp path. Native local
Windows NTFS and native local Linux scratch were qualified separately. The code
rejects unavailable primitives; it does not certify arbitrary mount semantics.

Normal completion/handled exceptions clean immediately. A crash-left marked
inactive generation becomes eligible one hour after creation and is reclaimed
on the next startup, idle/processing tick or parser allocation. Active parent or
parser protection applies at any age. Service downtime delays cleanup until
restart. Provider source retention is a separate operating contract.

A sweep reads at most 128 namespace entries plus one overflow probe and at most
14 flat entries per generation (13 allowed names plus overflow). It never scans
the general temp directory or recurses. Admission counts under namespace
exclusion; 64 generations or namespace overflow fail closed as PARSER_UNAVAILABLE.
A crash before a complete marker leaves no MIME but can consume capacity.

Malformed/unmarked/unknown objects are retained without deletion and emit only
`email_spool_maintenance_required`, rate-limited to once per minute per process;
normal cleanup failures emit the fixed `email_spool_cleanup_deferred` code.
No paths, source, filenames, marker content or credentials enter these warnings.
These codes require operator action, not indefinite silent retention: stop all
workers and parser children using the namespace; inspect ONLY the dedicated v3
root privately with a bounded listing; identify each affected generation from
filesystem identity/ownership and private incident records; record a content-free
maintenance disposition and remove/quarantine only individually verified objects
under the operator's normal retention authority. Never edit a marker to trick
automatic expiry, never broad-delete temp, and never expose private files in chat
or general logs. Investigate the alert before restarting a capacity-blocked worker.

V1/v2 and historical unmarked `ap-email-*` scratch are not adopted or swept by v3.
Stop incompatible old workers/parsers before private, individually authorized
maintenance of those old roots. Cleanup never fabricates completion, changes
receipt/job/canonical truth or deletes provider source. Only supported attachment
bytes reach canonical storage.
The provider must retain full source for all unresolved processing/manual recovery.
If it cannot, reliable production acceptance is blocked pending a reviewed durable
raw-envelope design. SOURCE_UNAVAILABLE never silently becomes success.

Unexpected UIDVALIDITY sets reconciliation_required and pauses discovery. Stop the
collector, preserve receipts and provider source, and have an operator reconcile
old/new mailbox identities and choose an explicit new high-water mark. Never reset
cursor/epoch or clear the flag automatically. No broad replay/backfill is offered.
DRAINING stops discovery while allowing pending work. INACTIVE prevents claims.

Manual recovery is migration-operator-only `ap_execution.email_requeue(receipt)` on
a DEAD_LETTER receipt. It retains the original Job/Run history, creates a new job
and increments bounded recovery generation (maximum 100). It retains original
transport identity, parse plan, part paths/order, source reference and canonical
submission singleton. Re-provisioning a replacement worker cannot replay a second
canonical command for the same email. Do not delete protected evidence to retry.

## MIME policy and outcomes

Hard bounds: raw 72 MiB, depth 8, 100 MIME nodes, aggregate headers 256 KiB,
10 supported candidates, 20 MiB each, 50 MiB aggregate, body 64 KiB UTF-8,
subject 1000 bytes; fixed parser child wall 10 seconds, CPU 8 seconds, memory
512 MiB. Unsupported resource-limit platforms fail closed. Candidate bytes are
never truncated. A fresh parser subprocess inherits no application credentials
and cannot open network connections. Windows Job Object / Linux rlimits enforce
resource bounds.

Multipart mixed/alternative/nesting, base64, quoted-printable, folded headers and
encoded filenames are supported. Duplicate singleton headers, invalid transfer
encoding and structural defects are MALFORMED_MIME. Bounds yield EMAIL_LIMIT.
Exact 8bit/binary octets are preserved. Final PDF/PNG/JPEG validation reuses Slice 1,
including encrypted/malformed/type/extension rejection. Invalid siblings receive
explicit INTAKE_* dispositions while valid siblings may proceed. Unsupported types
are UNSUPPORTED_TYPE. Attached message/rfc822 is NESTED_MESSAGE_UNSUPPORTED, with
no recursive canonical submission. Ordinary forwarded attachments work.

Explicit attachments and inline PDFs are candidates. Inline images exceeding
32 KiB or 256x256 are candidates; smaller HTML-referenced CID images are
INLINE_CONTEXT, uncertain small inline images INLINE_AMBIGUOUS. Neither label is
a financial classification. All leaf occurrences retain deterministic path/order,
safe filename, claimed type/disposition/CID, observed size and nullable canonical
attachment binding. Part identity/plan/history are immutable. One email produces
at most one canonical submission, with all selected attachment occurrences.

Body-only/link-only/empty/unsupported-only messages finish NO_SUPPORTED_ATTACHMENT
without a submission, Document or Invoice. Other bounded outcomes include
PROVIDER_AUTH_CONFIG, PROVIDER_UNAVAILABLE (retry), SOURCE_CHANGED,
SOURCE_UNAVAILABLE (dead letter), PARSER_UNAVAILABLE, INTAKE_UNAVAILABLE,
CANONICAL_INCOMPLETE (bounded retry), and HISTORICAL_REVIEW_REQUIRED. No remote URL
is fetched. Claimed From/Sender/Reply-To/To/Cc and Message-ID/references are bounded
private context. IMAP exposes no independently trusted SPF/DKIM/DMARC facility, so
authentication provenance is explicitly UNAVAILABLE. Sender-supplied
Authentication-Results is ignored. A future adapter may supply independently
trusted bounded provenance; this never grants financial/malware trust.

## Machine HTTP protocol

POST `/api/v1/organizations/{org}/integrations/intake-submissions` uses Bearer,
X-Organization-ID, Idempotency-Key and multipart `files`. GET the same path plus
`/{submission_id}` recovers this client's receipt only. Signature-verified
issuer/subject/audience, active DB binding, process ceiling, path and tenant header
must agree. Duplicate authority headers, cookies, human headers and unknown form
metadata fail closed. The request body is bounded before parsing (51 MiB envelope)
and canonical limits remain 10 files/20 MiB each/50 MiB total. No idempotency key is
accepted from a URL/body override.

Only source_system (80 chars) and external_reference (128 chars), without controls,
are accepted; neither is interpreted or fetched. Metadata participates in command
fingerprint. Same key/same exact ordered command recovers one receipt; changed
command is 409; different key/same bytes preserves separate transport receipts
while reusing canonical exact-byte identity. Lost-response recovery repeats the
same POST/key or uses receipt GET. Incomplete canonical writes remain recoverable
through shared intake reconciliation, never through a second identity algorithm.

Rate ceiling is 30/minute, burst 5 per configured process/service client. A process
allows one upload and a database session advisory lock excludes simultaneous
uploads from duplicate processes sharing the same ServiceIdentity. Deploy one
process per client; use the authenticated ingress's shared rate limiter before
horizontal replicas if needed. 429 means retry with bounded backoff and same key.
401 invalid/missing token, 403 binding/tenant/revocation, 400 malformed intake,
413 bounds, 409 replay conflict, 503 IdP/storage/database/validation unavailable.
No raw token/issuer responses, SQL diagnostics or provider secrets are returned.

## Human visibility, privacy and authority

Human document.read APIs expose `/email-intake-route`, `/inbound-messages` (keyset
pagination up to 25) and `/inbound-messages/{id}` under the selected organization.
They expose bounded private context, ordered dispositions, job progress/retry and
canonical receipt link, never raw source/storage/provider credentials. No machine
or email worker may impersonate a human for these APIs. Responses are no-store.
The /intake UI shows inbox/copy action, recent receipts, explicit dispositions and
escaped plain context, then opens the existing canonical status/security view.
Quarantined documents remain non-downloadable. No mailbox administration UI or
active HTML rendering is introduced.

Three new tables are migration-owned with ENABLE and FORCE RLS. Human SELECT is
tenant-bound; service ceilings derive from session_user's active purpose/org,
not merely a writable tenant GUC. Workers have no direct DML. Security-definer
operations are execution-owner-owned with fixed search_path and no PUBLIC
execution; private helpers remain non-executable by workers. Worker, execution,
migration and human authority classes are retained. Review/promotion ACLs, RLS,
immutable financial history and line sealing are unchanged. Audit events contain
codes, server correlation/receipt/job/run IDs and bounded safe metadata, never
message subject/body/address lists, bearer tokens, passwords or raw provider data.
Metric counters are bounded by static event code, not caller-controlled labels.

## Migration and test operation

Never migrate from cached application settings or change targets after imports.
Use the accepted fresh TEST runner and explicit seven retained TEST_* URLs,
including TEST_ADMIN_DATABASE_URL. Every identity must live-prove loopback port
5433, database ap_employee_test, expected role, PostgreSQL 17.11 and UTF8 before
mutation. Alembic independently verifies its own physical connection before DDL.
Example after securely configuring TEST values:

```
python -B scripts/run_intake_channel_tests.py tests/test_m4_intake_channels.py tests/test_m4_intake_channels_postgresql.py tests/test_m4_intake_channels_lifecycle_postgresql.py -q
```

0033 preconditions assert frozen accepted 0032 review_runtime definition/metadata
and surrounding authority. Postconditions reassert that function and ingress
ownership/FORCE RLS. Upgrade adds only technical ingress structures/authority;
no financial data backfill or ownership transfer. Downgrade refuses any protected
route, receipt, part, service binding, integration submission or EMAIL job. The
downgrade adds a transaction-scoped SELECT-only policy for EMAIL_INTAKE jobs,
limited to migration session/current identity, to see job-only evidence across
tenants under FORCE RLS. Refusal rolls that policy back; an empty downgrade drops
it immediately after the check. No runtime grants/RLS bypass/owner change. With
only historical human data it restores exact frozen 0032 scan function/policies
and accepted authority; no review/history rows are deleted. Accepted 0023-0032
sources remain byte-identical. Lifecycle and security tests use disposable TEST
only and restore empty application schema and the original owner/ACL topology.

## Evidence and remaining external prerequisites

Synthetic MIME fixtures, real local RSA/JWKS verification, controlled HTTP/provider
contracts, real isolated PostgreSQL, browser fixtures, private S3-compatible
storage/TLS/SSE, ClamAV and local Tesseract evidence are distinguished in the
implementation evidence report. Local JWT/discovery fixtures prove deterministic
security behavior; they do not prove external IdP interoperability. Synthetic
Mailbox objects prove durability; they do not prove real delivery/authentication.

On 28 October 2026 the privately configured isolated Gmail mailbox passed real
qualification. **REAL_MAILBOX_INTEGRATION_REQUIRED is CLEARED** for the tested
operating contract. Verified-TLS IMAP/SMTP, actual provider MIME, canonical intake,
quarantine/scan intent, process restart, transport replay and source retention
through TEST cleanup passed. The source message is retained in Gmail; it must not
be permanently deleted while qualification/recovery remains unresolved. This is
observed source availability under the stated operating rule, not a provider SLA.
See [M4_GMAIL_QUALIFICATION.md](M4_GMAIL_QUALIFICATION.md).

On 28 October 2026 real Auth0 client-credentials qualification also passed.
**REAL_MACHINE_IDP_INTEGRATION_REQUIRED is CLEARED**. The real externally issued
RS256 token traversed live HTTPS discovery/JWKS and the actual dedicated machine
HTTP app, binding its validated subject exactly to the test ServiceIdentity/LOGIN
and tenant. Canonical intake/quarantine/scan intent, replay/conflict, wrong tenant,
receipt isolation and local disable/re-enable passed without human/financial
consequence. Real isolated S3/TLS/SSE storage was exercised; no scan release ran.
See [M4_AUTH0_QUALIFICATION.md](M4_AUTH0_QUALIFICATION.md) for the explicit separation
between real-token results, deterministic negatives and internal isolation control.

Both external prerequisites are cleared. Independent review/acceptance and
production deployment/provisioning remain separately pending. Do not guess Auth0
subject formatting from client ID: bind only the actual validated token subject.
Machine API verification does not require storing client credentials on its
server; this qualification's acquisition credentials stayed in protected operator
configuration, and access tokens stayed in process memory.

Do not paste credentials into review, create ad-hoc API keys or fabricate evidence.
0033 production deployment and service provisioning remain separately pending.
