# M4 Slice 5 B1/B2/B3 remediation - independent recheck pending

Historical checkpoint: the same reviewer subsequently CLOSED B1 and B3 but
reproduced an active-generation deletion race in this first B2 design on POSIX.
The v1 cleanup-safety claims below are superseded by
[M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md](M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md).
Slice 5 remains INDEPENDENT ACCEPTANCE BLOCKED pending that recheck.

Slice 5 remains **IMPLEMENTED / INDEPENDENT REVIEW BLOCKED; REMEDIATION /
INDEPENDENT RECHECK PENDING**. This record does not accept/close Slice 5 or M4.
No commit, push, deployment or primary connection is authorized/performed.
Both real external prerequisites remain CLEARED. Targeted Gmail requalification
after the executable change passed; Auth0 execution was unchanged and not rerun.

## B1: tenant-complete downgrade evidence

The old guard queried FORCE-RLS background_jobs without a tenant context. A
committed EMAIL_INTAKE job without route/service/receipt rows could be invisible.
The downgrade now first checks session_user and current_user are both the
restricted migration identity, then creates a SELECT-only policy restricted to
that identity and job_type EMAIL_INTAKE. It sees all tenants for this evidence
class only. The policy exists only inside the transactional downgrade: a refusal
rolls it back; an empty downgrade explicitly drops it before destructive steps.
There are no added grants, role attributes, ownership transfers or RLS bypasses.
Job-run evidence has a required parent job, so detecting every EMAIL job protects
its runs as well. Existing route, receipt, part, binding and integration-submission
refusal remains intact. Accepted migrations 0023-0032 are frozen.

## B2: historical scratch design withdrawn

Both the initial disposable-lock design and the subsequent permanent-sibling-lock
variant were independently rejected on POSIX. Their safety guarantees are
withdrawn; earlier execution counts below are historical checkpoints, not proof
of generation-safe deletion. B1/B3 remain independently CLOSED. Current B2
architecture/evidence and fresh independent recheck status are in
[M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md](M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md).

## B3: exact head security contract

The actual PostgreSQL 17.11 catalog was inspected before changing expectations.
The exact FORCE-RLS table set now includes email_intake_routes, inbound_messages
and inbound_message_parts. Each has exactly five expected policies. Names,
roles, command, permissive/restrictive mode and exact USING/WITH CHECK expressions
are asserted separately; SELECT has no WITH CHECK, ALL has both. The existing
scan/state policy count includes two ingress extensions and audit inventory
includes its ingress extension. No assertion became a subset check or skip.
No schema/policy implementation change was needed for B3.

## Validation checkpoints

Initial focused result: **22 passed, 64 deselected**, covering seven spool tests,
eight both-owner downgrade/head-policy cases and seven real process-crash
boundaries. Job-only refusal plus subsequent empty downgrade/reupgrade passes
under both migration-owned and postgres-owned TEST profiles. The exact security
contract passes under both profiles. The after-parse, plan, storage and
canonical-commit crash probes verify cleanup leaves receipt/canonical counts
unchanged before recovery and one submission/Document/scan consequence afterward.

Static checkpoint: **253 AST checks, 18 connection-prohibited fresh imports**,
dependency consistency and one Alembic head 0033 pass. Six accepted guard/session/
configuration sources are unchanged. Final regression, provider-impact, fingerprint and preservation results follow.


## Final affected validation

- **727 distinct affected cases green across the matrix and targeted rerun**:
  initial run 719 passed and eight failed before product assertions because OCR
  executable/data configuration was omitted from the fresh harness. The existing
  trusted cached Tesseract/model paths were verified, supplied only to the private
  fresh harness, and exactly those eight cases reran/passed (329 deselected).
  No source/security assertion was weakened to resolve this configuration issue.
- Matrix includes 0033 fresh/empty/populated-human lifecycle, job-only and
  route-bearing refusal, exact policy restoration, both owner profiles, complete
  Slice 5 email/machine suites, head RLS inventory, migration target incident
  regressions, M3 authority and M4 Slices 1-4 authority/security/history checks.
- **17 final spool + real integration cases passed**, comprising seven Windows
  spool cases and ten real isolated storage/scanner cases. Actual email and API
  intake used private S3-compatible storage, verified TLS/SSE and ClamAV through
  accepted scan release with no financial consequence. An initial WSL listener
  connection refusal occurred before pytest; a clean retry passed with unchanged
  TLS/tooling. No accepted runner was edited.
- Real local digital/scanned OCR and review/promotion cases passed in the eight
  corrected-configuration reruns. Other human/history, RLS, immutable financial
  evidence, fencing/concurrency, contamination and machine checks passed in the
  main matrix. These overlapping runs are not additive case totals.
- Actual POSIX flock probe passed shared/exclusive active protection, normal
  cleanup, hard exit, fresh retention, stale orphan removal and idempotency.
- Final Windows spool privacy check additionally verifies deferred cleanup emits
  only its fixed warning code, without content/paths. No frontend behavior changed;
  frontend build was not rerun for this remediation.

## External executable impact and targeted Gmail proof

B2 changed email_worker.py, mime.py and mime_runner.py and added spool.py. Their
before/after executable hashes are retained in remediation_source_fingerprints.json
outside Git, so the old Gmail executable checkpoint alone was insufficient.
Targeted real verified-TLS Gmail requalification **PASSED** on this revised path.
It reused the already-retained synthetic source UIDVALIDITY 1 / UID 7; no new
message was delivered and the source was not deleted or altered.

Actual provider bytes matched the original source hash. A committed receipt/job
preceded provider MIME parsing. A fresh worker process hard-exited after the
actual parser returned, leaving marked source/result/candidates. A recent orphan
was preserved. The test aged only that synthetic marker by one hour to exercise
expiry without waiting or changing the system clock. Fresh worker startup
removed it without changing any application-table count. Lease/run recovery,
actual Gmail refetch and canonical retry then produced exactly one submission,
one Document and one pending scan intent, with two durable EMAIL job attempts.
Normal spool cleanup was immediate. Real transport rediscovery/replay added no
canonical consequence; provider source remained available; no human/financial
consequence or private general-log content occurred. TEST was restored empty.

REAL_MAILBOX_INTEGRATION_REQUIRED remains **CLEARED** for this tested retention
operating contract. Local scratch expiry is separate from provider retention.
Auth0/machine verifier, API, shared canonical intake and service-runtime sources
are unchanged by remediation. No material Auth0 execution change occurred, so
REAL_MACHINE_IDP_INTEGRATION_REQUIRED remains **CLEARED** without a live rerun.

## Fingerprints and review state

All 49 accepted migration/SQL sources, including all 27 for 0023-0032, remain
byte-identical. Six accepted guard/session/configuration sources remain unchanged.
0033 migration/upgrade sources are unchanged; only its unaccepted downgrade SQL
changed. Its new SHA256 is
`2f01a291c062cca7d1dbd1d0583c0804a5de6f268b49ca010c216373d01455e8`.
M4_INTAKE_CHANNEL_FINGERPRINTS.json records all five current 0033 hashes.

Detailed private, credential-free evidence is retained outside Git under
`C:\Users\dell\.codex\attachments\m4_slice5_b123_20261028_182702`:
observed_policies.json, run logs, static_result.json, posix_spool_result.json,
gmail/qualification_result.json and its curated immutable evidence ledger,
final_test_state.json and repository_final_verification.json. No raw MIME,
attachments, tokens or credentials are retained in these evidence records.
The synthetic Gmail source remains retained at the provider.

This was a historical pre-review execution checkpoint. B1/B3 are now CLOSED;
B2 structural remediation still requires fresh independent acceptance. No Slice 5 READY/CLOSED claim is made.
The tree stays unstaged/uncommitted/unpushed; primary was never contacted and
0033 was not deployed. Final TEST state is empty, with all seven identities,
original database/public-schema owners and retained role topology verified.


## Final repository checkpoint and file list

Final eight-case Windows spool suite passes, including fixed-code-only logging
when an actual filesystem operation fails with a private diagnostic. Unknown
unowned content is preserved without emitting it. Final source/secret/whitespace
verification passes: original 316 source hashes, detached HEAD, status, index and
staged/unstaged diff hashes match the preserved checkpoint. Accepted main is
clean and unchanged; the resumption HEAD/branch/index are unchanged with an empty
staged diff. All task changes remain unstaged. No credentials, compact JWTs,
private keys or generated database/source artifacts were found in Git-eligible
sources or the new evidence. Existing unrelated implementation work is preserved.

Exactly these 15 paths changed relative to the pre-remediation checkpoint:

- `alembic/versions/sql/0033_supported_email_machine_intake_down.sql`
- `app/email_ingress/mime.py`
- `app/email_ingress/mime_runner.py`
- `app/email_ingress/spool.py`
- `app/email_worker.py`
- `docs/CURRENT_STATE.md`
- `docs/M4_GMAIL_QUALIFICATION.md`
- `docs/M4_INTAKE_CHANNEL_EVIDENCE.md`
- `docs/M4_INTAKE_CHANNEL_FINGERPRINTS.json`
- `docs/M4_INTAKE_CHANNEL_OPERATIONS.md`
- `docs/M4_SLICE5_B123_REMEDIATION.md`
- `tests/test_m4_email_spool.py`
- `tests/test_m4_ingress_downgrade_evidence_postgresql.py`
- `tests/test_m4_intake_channels_postgresql.py`
- `tests/test_postgresql_tenant_rls.py`
