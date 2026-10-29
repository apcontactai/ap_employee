# M4 operational intake

Status (2026-10-29): **M4 Slice 6 ACCEPTED / CLOSED. M4 CLOSED.** Independent
Slice 6 and final M4 acceptance are PASS. Repository closure does not authorize
primary deployment or runtime activation. M5 has not started. See the latest
`CURRENT_STATE.md` closure checkpoint for retained independent evidence.

Slice 6 connects the accepted intake, security, understanding and trusted-review
boundaries. Independent Slice 6/M4 acceptance and primary deployment are separate
gates. No migration, new worker authority or financial mutation command is added.

## Finance workflow

Open **Document intake** in the authenticated organization shell. Submit PDF,
PNG or JPEG files using the existing web command (10 files maximum, 20 MiB each,
50 MiB combined). Server structural validation and permission checks remain
authoritative. The response supplies the durable canonical submission ID.

An uncertain upload acknowledgement retains the same files and Idempotency-Key
in memory for an explicit **Retry same upload**. Do not assume failure means the
server did not commit. After a page refresh, use persisted intake history to
locate committed receipts before starting another upload. Request keys and
business state are not stored in localStorage. Repeated exact bytes retain the
accepted tenant-safe Document identity; transport receipts remain distinct.

History lists web, email and machine/API canonical receipts. **Needs attention
only** is a server-derived filter for recorded storage/security problems,
exhausted understanding retries and unfinished trusted review. It is a bounded M4
attention view, not the M8 exception engine. Email transport failures before
canonical intake remain visible through the retained AP email receipt surface.

Open a receipt to see attachment-level staging/security state and current durable
understanding Job status, attempts, retry timing, outcome and classification.
Refresh explicitly to read newly committed changes. The receipt URL preserves
only its identifier and reloads server state; possession of that URL grants no
access. Errors are shown as unavailable, never as an empty work queue. Responses
from older browser reads cannot replace a newer selection/filter response.

Source retrieval still requires exact current scan/release proof. The bounded
**View understanding** surface exposes immutable machine candidates, uncertainty,
line candidates and page/region evidence. It exposes no unrestricted OCR output,
storage key or invented confidence. Machine interpretation is not invoice truth.

**Open trusted review workspace** enters the accepted Slice 4 workspace. Saving
appends a human review revision. Explicit promotion uses its existing review and
Invoice tokens, idempotency and authority gates; a stale token never silently
rebases edits. After promotion, receipt status identifies the authoritative
Invoice and the version created by that promotion. Later corrections continue
through the accepted immutable N+1 review/version contract.

## Read contract and authority

Human organization routes:

- `GET /api/v1/organizations/{org}/intake-workflow`
- `GET /api/v1/organizations/{org}/intake-workflow/{submission_id}`

Both require active human membership, `document.read` and `invoice.review`, the
same permission pair as the accepted review queue. Upload-only users retain the
existing upload and known-receipt APIs. Machine credentials confer no human
workflow access. Server tenant context and FORCE RLS remain mandatory.

The list accepts `limit` (1–25, default 20), `offset` (0–1,000,000) and
`attention_only`. Each request examines at most 100 ordered receipts, each with
at most 10 attachments. `next_offset` counts examined receipts, including scope
and attention exclusions; an empty page with a cursor is not end-of-history.
The entire receipt is withheld when any linked Invoice or current human review
entity/selected target is outside the caller's scope. Detail performs the same
scope checks. No unrestricted state dump, provider details, candidate payloads,
financial amounts, command keys or mutation tokens are returned by this summary.

Normal financial/document responses and handled authentication, validation and
service/dependency errors on these paths use private/no-store, no-cache and
nosniff headers. Generic unhandled HTTP 500 responses can bypass this coverage
through the outer framework error response and lack those headers. The independent
probe exposed no sensitive content; this remains accepted non-blocking follow-up
debt, not an implemented generic-error privacy guarantee. No executable fix is
included in repository closure. Downloads and evidence retain separate resource
authorization. No command can advance the pipeline from this read model.

## Validation and recovery boundaries

Use the established guarded fresh-process TEST runner and all seven explicit
TEST URLs. It verifies physical loopback port 5433, `ap_employee_test`, PostgreSQL
17.11, UTF8 and exact roles before mutation. Do not use generic primary settings.
Configure the already qualified local OCR executable/data paths as described in
`M4_UNDERSTANDING_OPERATIONS.md`.

Focused seam selection:
`python -B scripts/run_intake_channel_tests.py tests/test_m4_intake_workflow_postgresql.py -q`

The real-service seam additionally requires the established isolated service
harness:
`python -B scripts/run_intake_channel_tests.py --real-security tests/test_m4_intake_workflow_real_postgresql.py -q`

The latter exercises private HTTPS/SSE object storage, ClamAV, local PDF/OCR
provider execution, durable worker boundaries and explicit human promotion for
each channel. Email delivery and machine token issuance are controlled fixtures
in these seam tests; prior real Gmail/Auth0 qualification remains separately
recorded evidence. Browser tests use the optimized Next app and a synthetic API;
they do not substitute for PostgreSQL or provider qualification.

Transport replay, incomplete staging, uncertain writes, scanner retries/dead
letters, provider retries, ambiguity, stale leases, process death and lost commit
acknowledgements remain governed by the accepted Slices 1–5 workers and commands.
No new recovery scheduler, source replacement, scan override, automatic promotion
or supplier communication is introduced. See `CURRENT_STATE.md` for the actual
validation checkpoint and remaining qualifications.
