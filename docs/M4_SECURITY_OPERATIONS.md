# Document security runtime

This is the M4 Slice 2 operational contract. It does not deploy any database,
provision a primary worker or choose production hosting. Primary remains at the
previously accepted 0027 revision; source migrations 0028 and 0029 are undeployed.

## Authority and transactions

`python -m app.scan_worker` runs one `DOCUMENT_SECURITY_SCAN` ServiceIdentity for
one organization, authenticated by one dedicated PostgreSQL worker LOGIN. It
uses the existing `ap_employee_worker` privilege group and restricted execution
owner. AP-purpose workers cannot attest scans; scan-purpose workers cannot call
the AP executor or internal AP failure outbox as an authorized consumer.

Canonical content finalization atomically creates one scan request, BackgroundJob
and SYSTEM-origin schedule audit for document/policy v1. Upgrade schedules only
existing canonical, unassessed content; it never backfills scanner observations.
Historical Documents outside canonical intake are preserved without certification.
The immutable Document's original `UNASSESSED` field remains historical provenance;
the protected `document_security_state` projection supplies current security truth.

The process commits a short protected claim, releases its Session, verifies actual
object bytes against the canonical SHA256/size, scans outside database transactions,
then opens a fresh authenticated transaction. Protected finalization locks Job then
Run, checks claimant/attempt/live lease/content/policy, and atomically appends the
assessment, projection, terminal Run/Job state and audit. A final live-time fence
rolls everything back if the result becomes stale. No AP financial projection occurs.
The restricted scanner principal is trusted to attest external observations;
ordinary workers/API callers cannot submit them through direct table DML.

Version 1 releases only CLEAN ClamAV observations with engine/definition identifiers
and a definition timestamp no older than seven days, allowing at most one day of
forward clock skew. PROHIBITED is handled/rejected, not a technical job failure.
Inconclusive or untrustworthy provenance requires review and remains quarantined.
Technical failures retry the same Job at 30/60 seconds, with at most three Runs;
exhaustion remains SECURITY_ERROR/DEAD_LETTER. The scan lease is 120 seconds. These
are scan-specific values, independent of AP execution/outbox attempt budgets.

Lost acknowledgements reconcile in fresh transactions. Persisted results win and
are reused without rescanning or duplicating audit. Expired claims are objectively
recovered through the same purpose-scoped runtime; a different eligible same-tenant
scanner may recover, while the old claimant is fenced. Recovery never claims CLEAN.
One scan is in flight per process; multiple processes use database SKIP LOCKED and
Job/Run locks. Restart requires no manual data repair for ordinary process crashes.
Shutdown stops new claims, retains the existing worker's query cancellation/grace
behavior, and lets bounded in-flight storage/scanner I/O finish or fail closed.
Database uncertainty is never inferred to be a scanner/security finding.

## Storage configuration

Use `DOCUMENT_STORE_BACKEND=s3` in staging/production. Local filesystem storage is
explicitly development/testing only; errors never fall back to local storage.
Configure the following through a secret environment/manager, never Git:

- `DOCUMENT_STORE_BUCKET`, `DOCUMENT_STORE_REGION`.
- Optional `DOCUMENT_STORE_ENDPOINT` for an S3-compatible provider; HTTPS is required.
  This is the sole custom-endpoint authority. Client-level
  `ignore_configured_endpoint_urls=True` disables SDK endpoint injection through
  `AWS_ENDPOINT_URL_S3`, `AWS_ENDPOINT_URL` and shared AWS config (both service and
  profile endpoints), even if SDK environment/profile ignore settings say false.
  With no application endpoint, normal AWS service resolution uses `use_ssl=True`.
  An explicit application endpoint still takes precedence and must satisfy the
  application policy; only the explicit loopback/testing exception permits HTTP.
  `verify=True` verifies TLS certificates; it does not upgrade an HTTP URL.
  These supported semantics are documented in the [AWS endpoint configuration
  reference](https://docs.aws.amazon.com/sdkref/latest/guide/feature-ss-endpoints.html).
- `DOCUMENT_STORE_ACCESS_KEY_ID`, `DOCUMENT_STORE_SECRET_ACCESS_KEY`, optional
  `DOCUMENT_STORE_SESSION_TOKEN`, or the SDK's deployment credential chain.
- Optional `DOCUMENT_STORE_CA_BUNDLE` for an explicitly trusted private CA. TLS
  verification cannot be disabled. `DOCUMENT_STORE_ALLOW_INSECURE_LOCAL_TEST` is a
  loopback/testing-only exception, unused by the real HTTPS acceptance tests.
- Bounded `DOCUMENT_STORE_CONNECT_TIMEOUT_SECONDS` (default 3) and
  `DOCUMENT_STORE_READ_TIMEOUT_SECONDS` (default 10); at most two SDK attempts.

The configured private bucket must support conditional `PutObject If-None-Match`,
SHA256 checksums, AES256 server-side encryption, and the SDK's HEAD/GET/DELETE and
bucket ACL/policy-status operations. Startup rejects public ACLs, public policy,
or privacy that cannot be verified. A genuinely absent bucket policy is accepted
with a private ACL. No public ACL or signed/public URL is generated. Deployment
must prohibit external public-access changes, insecure transport and unintended
overwrites through provider IAM/bucket controls; adapter checks do not replace IAM.

Use separate least-privilege storage credentials:
the API intake/reconciler needs conditional writes, reads and bounded staging
cleanup; a scanner process must have GET access only to its authenticated
organization's key prefix and no PUT/DELETE authority. Both need read access to
bucket security configuration, which does not grant access to document bytes.
The local integration peer's ephemeral bootstrap credentials are test-only and
are not a production IAM template. Raw storage keys are opaque server-generated tenant/attempt UUIDs,
not filenames. Never expose a general delete endpoint. Canonical retained objects
are not staging cleanup candidates. Keep the established Slice 1 retired-key watch:
a late publication is durably rediscovered and cleanup still proves reference absence.

All reads used for scanning/retrieval recompute actual SHA256 and size; provider
metadata is not proof. Transfers use bounded chunks and at most 20 MiB per file;
spooling keeps at most 1 MiB in memory. Missing/corrupt evidence blocks release or
retrieval. Canonical content is not silently repaired or substituted.

## Scanner configuration

Set existing `WORKER_DATABASE_URL`, `WORKER_SERVICE_IDENTITY_ID` and
`WORKER_ORGANIZATION_ID` expectations for the dedicated scanner LOGIN. The last
two are checked against authenticated database truth; they do not confer authority.
Existing worker poll/backoff, instance and shutdown settings remain bounded.

`DOCUMENT_SCANNER_HOST` is restricted to literal loopback, default `127.0.0.1`;
`DOCUMENT_SCANNER_PORT` defaults to 3310. There is no disabled-to-clean mode.
`DOCUMENT_SCANNER_TIMEOUT_SECONDS` defaults to 30 (maximum 60), with one absolute
protocol deadline; connect timeout defaults to 3 (maximum 10). The adapter sends
INSTREAM bytes only, never a document filename or shell command, and caps replies.
Engine errors/timeouts/unavailable/malformed replies are bounded technical outcomes;
resource-limit or missing provenance conditions remain inconclusive. Raw findings,
parser responses and exception strings are discarded from API/audit/log output.

Run a maintained ClamAV daemon with signed, current definitions under an isolated
unprivileged account/container. Clamd TCP is unauthenticated: bind only to loopback
and isolate local access operationally. The daemon needs neither database nor object
store credentials. Configure engine byte/time/recursion/file/thread limits appropriate
to the intake limit and make limit findings visible (not silently CLEAN). Keep daemon
timezone UTC so the VERSION definition timestamp is interpreted consistently. The
application checks VERSION before/after each scan and rejects changes/invalid replies.

## Retrieval and status

`GET /api/v1/organizations/{organization_id}/documents/{document_id}/content`
requires authenticated human `document.read`, tenant ownership and all applicable
linked-invoice legal-entity scopes. Quarantined, rejected, review/error and legacy
uncertified Documents cannot use ordinary retrieval. Authorization and the exact
protected release proof are checked before storage I/O and again after verification.
No database transaction spans the client stream. Audit commits before the first byte;
bounded retrieval-integrity failures are audited without document content.

Responses use verified content length, trusted MIME, attachment disposition, encoded
safe filename, nosniff, no-store and CSP sandbox headers. Disconnect closes the spool.
Intake status exposes bounded scan progression/retry metadata without keys, hashes or
raw signatures. `/intake` provides authenticated receipt status and released-only
download through the existing cookie/organization API boundary. It adds no extraction,
classification, automatic invoice creation or security override.

## Isolated real integration validation

The tests require real services and fail if absent; fakes never substitute or skip
mandatory integration cases. Use the accepted fresh-process TEST runner on Windows:
`python -B scripts/run_authority_repair_tests.py --real-security tests/test_m4_security_real_integrations.py -q`.
Supply all seven private TEST_* database URLs in the invoking process. The runner
verifies the seven live test identities and launches a sanitized child with explicit
TEST migration mode. The older `run_document_security_integrations.py` entry point
provides the service harness but does not establish the new migration boundary
by itself. See `PRIMARY_AUTHORITY_REMEDIATION.md`; no primary deployment is authorized.

The runner uses unprivileged `Ubuntu-24.04` WSL, not Docker or a machine service. Its
prerequisites are official packages in the WSL user's private
`~/.cache/ap-employee-slice2-test/` directory:

- `clamav.deb`: official ClamAV 1.5.4 linux x86_64 package;
  SHA256 `28d6efc5b4423e7830c3559339552eb53870a9eac51ac4efb37d60530d329886`.
- `rustfs.deb`: official RustFS 1.0.3 linux x86_64 GNU package;
  SHA256 `e600177ee71b6a847b7d13016034a3bdc3d41df2262a18fa999061bb945c6524`.
- `definitions/main.cvd` and `definitions/daily.cvd`, updated and signature-verified
  by official FreshClam. For a privately extracted package configure its
  `CVDCertsDirectory` and `CVD_CERTS_DIR` to the packaged `usr/local/etc/certs`.

Sources: [ClamAV official release](https://github.com/Cisco-Talos/clamav/releases/tag/clamav-1.5.4),
[RustFS official release](https://github.com/rustfs/rustfs/releases/tag/1.0.3).
The runner rechecks package digests before extraction/execution, generates ephemeral
test-only credentials, an isolated TLS certificate and encryption key, binds to
discovered loopback ports, disables console/telemetry/update checks and imposes OS
resource limits. No system install, public listener, firewall change, antivirus
exclusion, real malware or production secret is needed. The standard harmless
antivirus test pattern exists only in an in-memory fixture. Finally it stops only
its verified processes and removes its ephemeral data/keys. Cached signed definitions
and official packages may remain as test infrastructure outside the repository.
RustFS is an integration peer, not a selected production hosting provider.

The seven existing TEST_* PostgreSQL URLs are independently live-verified as
ap_employee_test:5433, PostgreSQL 17.11, UTF8 before mutation. They are retained,
including TEST_ADMIN_DATABASE_URL. Primary configuration is never used. An already
isolated equivalent test environment can instead supply explicit
`TEST_DOCUMENT_STORE_ENDPOINT`, `TEST_DOCUMENT_STORE_BUCKET`,
`TEST_DOCUMENT_STORE_ACCESS_KEY_ID`, `TEST_DOCUMENT_STORE_SECRET_ACCESS_KEY`,
`TEST_DOCUMENT_STORE_CA_BUNDLE`, and `TEST_DOCUMENT_SCANNER_PORT` securely to
`tests/test_m4_security_real_integrations.py`. No credentials belong in this document.

The complete backend closure suite remains a later M4 closure obligation. No part
of this operational setup authorizes primary deployment or real worker activation.
