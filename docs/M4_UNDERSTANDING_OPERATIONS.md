# Document understanding: candidate-only pipeline 1

**M4 Slice 3 ACCEPTED / CLOSED; F1-F4 CLOSED.** Final independent acceptance
reproduced 284 focused passes (88 unit, 72 real-layout, 51 provider/contract,
73 PostgreSQL), plus 34 frontend passes, TypeScript and ESLint. At that historical
Slice 3 acceptance checkpoint, Slice 4 was not started, source head was 0030 and
primary was expected at 0027 with 0028-0030 undeployed. Acceptance itself did not
activate or deploy a runtime. Current state (27 October 2026): Slices 1-4 CLOSED;
authority repair 0032 CLOSED after independently accepted, committed/pushed,
separately authorized deployment and successful post-verification. Source and
primary are at `0032_review_runtime_authority`; database owner remains postgres.
Slice 5 is PAUSED / READY TO RESUME AS 0033 after state-sync closure and separate
authorization. M4 remains INCOMPLETE; no worker activation is implied.

Run `python -m app.understanding_worker` independently of HTTP. One dedicated
restricted PostgreSQL LOGIN maps immutably to one active ServiceIdentity with
purpose `DOCUMENT_UNDERSTANDING`, in one organization. Use the existing worker
group and restricted execution owner; no new privilege group or broad role is
introduced. A scanning identity cannot understand documents, and an understanding
identity cannot release documents, execute AP actions, consume AP disposition
outbox work, or promote invoice truth. Do not run or provision this on primary
without a separate operational authorization.

Configure the existing `WORKER_DATABASE_URL`, `WORKER_SERVICE_IDENTITY_ID` and
`WORKER_ORGANIZATION_ID` securely. The latter two are startup expectations checked
against authenticated database truth, not caller-granted authority. The dedicated
READ COMMITTED engine, bounded pool, signals, safe diagnostics and reconnect
behavior reuse the M3 process foundation. Missing/invalid configuration emits a
bounded startup error without credential values or traceback.

## Durable source and transaction contract

0030 adds document-level request, attempt and projection tables. M2's existing
InvoiceExtraction remains Invoice-linked/human-requested and is not fabricated for
system work. ExtractionField and EvidenceAnchor are reused through an exclusive
document-understanding attempt parent; the legacy Invoice parent and seven-field
rules remain intact. Neither InvoiceVersion nor InvoiceLineVersion is written.

A deferred protected trigger schedules one pipeline-1 request/job in the same
transaction as a valid Slice 2 release. Deferral is necessary because scan_finish
closes its Job/Run after writing the release projection. The producer verifies the
complete committed transaction state, exact content and CLEAN assessment; it does
not equate a status label with release proof. Historical valid released canonical
documents receive intent only. Quarantined/uncertified historical documents receive
neither understanding intent nor fabricated results. Repeated release notifications
reuse the same request. Empty downgrade is supported; intent/history prevents a
destructive downgrade.

Each cycle recovers at most one objectively expired understanding Run, then claims
at most one due eligible job. Claim commits before verified storage reads, PDF
rendering or OCR. No database transaction spans provider I/O. Finalization uses a
fresh authenticated transaction, locks Job then Run then the release state, and
revalidates the exact source hash/size/release Run, purpose, claim transaction,
attempt, claimant, lease and pipeline. The final live-time fence rolls back the
whole result if the lease expired during persistence. Release loss withholds all
provider candidates and records a bounded BLOCKED outcome. Revoked sources do not
starve other eligible jobs. Reconciliation reuses committed history after lost
acknowledgement. Same-tenant recovery records both claimant and observing identity;
another identity cannot finish the original claim.

Technical I/O/provider failures retain immutable attempts and retry after 30/60
seconds, at most three attempts. Lease is 240 seconds; registered execution timeout
is 180 seconds. Ordinary quality/unsupported-layout outcomes complete for review
instead of repeatedly retrying an unreadable photograph. Graceful stop finishes
bounded in-flight work; expiry of the shutdown grace cancels active database work
and the local provider. Cancellation leaves the durable claim for objective
recovery and does not fabricate a provider observation or AP failure. Process death
cannot discard committed asynchronous intent. No automatic next AP step is created.

All new tables are migration-owned with ENABLE/FORCE RLS. Workers have no table
DML; five reviewed SECURITY DEFINER entrypoints authenticate session_user, purpose
and optional tenant narrowing. PUBLIC EXECUTE is revoked, helpers remain private,
and trusted fixed search_path places pg_temp last. The execution owner receives
candidate persistence and release-proof reads, not scanner mutation or accounting
ownership. Lifecycle audit contains bounded IDs/codes/classification, never OCR
text, source bodies, provider exceptions or credentials. Stale reconciliation is
source-derived and deduplicated under the Job lock; empty polling has no audit.

## Real provider and bounds

The initial provider uses PDFium embedded text for usable digital PDF pages and
Tesseract 5 with the English trained model for scans and PNG/JPEG photographs.
The pypdfium2 adapter and Tesseract versions plus an English model fingerprint are retained in
the provider label. This is a local, provider-neutral boundary; no cloud API key,
LLM, scanner override or external transport is required. Maintain/patch these
dependencies as part of the runtime. OCR is fallible machine evidence, never
verification or promotion authority. Supported label/table reading is conservative;
unrecognized layouts/languages require review rather than invented values.

Set `DOCUMENT_UNDERSTANDING_TESSERACT` to the trusted absolute Tesseract executable
and `DOCUMENT_UNDERSTANDING_TESSDATA` to its trusted data directory. No executable,
model path, command, tenant, destination or financial rule comes from a document.
The optional `DOCUMENT_UNDERSTANDING_WSL_DISTRIBUTION` selects the fixed stdlib WSL
bridge for isolated Windows testing; paths then refer to that unprivileged Linux
environment. Native deployments do not require WSL. No service, public listener,
firewall change or administrator install is performed by the application. Storage
credentials should grant verified GET and required bucket-security reads only,
scoped to the worker's organization; never reuse API write/delete credentials.

Source bytes are never changed. Private temporary derivatives are removed after
each call. The fixed Python subprocess inherits no DB/provider credentials, uses
no shell, discards parser output/errors, and installs 256 MiB/process and 30 CPU
second limits before importing parsers. Its Windows Job Object bounds child count
and kills native children on exit; Linux uses rlimits. The isolated Linux OCR
bridge independently bounds memory, CPU, file size and per-call wall time even if
the Windows parent disappears. Overall provider wall time defaults to 120 seconds
(maximum 150); each OCR invocation is limited to 12 seconds. Input is at most
20 MiB, 20 pages, 25 million pixels/image and 20,000 pixels/dimension. PDF render
is capped at 8 million pixels/page. TSV is bounded to 2 MiB, normalized output to
512 KiB, with at most 200 lines, 27 headers, 12 attributes/line, four anchors/field
and 400 characters/value/snippet. Over-limit documents require review; they do not
silently lose pages or create invoice truth.

Orientation search covers 0/90/180/270 degrees; a bounded aspect-preserving
projection search handles common small skew. Derivative coordinates are mapped
back to normalized source page space (top-left origin, intrinsic EXIF display
orientation for photographs). Page method, rotation and skew are retained. Wrapped
descriptions and repeated table headers preserve source evidence; different invoice
numbers across pages produce MULTIPLE_DOCUMENTS with no merged financial candidate.

Classification is INVOICE / SUPPORTING_DOCUMENT / OTHER / UNKNOWN. Only an invoice
produces financial candidates. Fields retain observed text, conservative normalized
values and page/box/snippet/element anchors. Ambiguous dates/grouping, conflicting
values, missing content and unreadable regions remain explicit. Printed GSTIN is
format-normalized only; no tax or supplier verification occurs. Uncertain OCR
amounts retain their observed text/evidence for review while withholding the
normalized value. Confidence is internal diagnostic metadata only. Future pipeline
versions require an explicit authorized migration/reprocessing contract; no reprocess,
correction or promotion endpoint is introduced here.

Document titles and bounded invoice-field density identify invoices; embedded PO,
delivery-note and contract references do not override a clear invoice title.
Competing document titles require review. Table interpretation joins fragments on
the same visual row and places separators only in empty gaps between measured
header extents. Calibration can narrow those gaps only after independent cell/
header agreement; a matching count of numeric tokens never proves populated slots.
Financial assignments are revalidated against occupied header spans, neighboring
header bounds and bounded edge alignment even after calibration. This supports
ordinary left/center/right aligned values and unequal-width headers without
moving a separator through a label. Token grouping also respects independently
anchored column regions when printed spaces are narrow. Numbers wholly inside
the description region stay there; they cannot fill a missing financial slot.
Known two-word labels (including Line Amount, Unit Price/Rate, Tax/Net/Gross
Amount, Line Total, Item Description and HSN/SAC Code) contribute the union of
all their token boxes. Phrase recognition requires a shared baseline and a gap
bounded by measured character widths. Partially understood/overlapping headers
have no usable separator; they require review instead of trusting a last token.

A numeric endpoint merely touching a financial label does not establish column
membership. Meaningful occupied-span overlap, a center margin at the description-
facing edge, or bounded right alignment is required. These checks use ratios of
measured cell/header widths, not a fixed pixel exception. They remain active after
calibration. A boundary fragment with a majority in the description region and
existing description text can remain description evidence while the competing
financial field is ambiguous; other uncertain attribution retains source evidence.
Overlapping, contradictory or unmeasured financial geometry withholds normalized
values and preserves review evidence. Missing quantity/rate/line-total slots remain
missing or explicit review data and require review; adjacent values never slide
into those holes. No arithmetic reconstructs an absent rate or amount.

Exact sparse adjustment/footer rows are separated from purchased items; structured
products such as Freight service retain their quantity/rate/amount cells. Closely
spaced description-only rows can contain digits and retain both source anchors
when merged. A page-break continuation requires matching repeated headers and
compatible page-edge geometry. Uncertain continuation text is retained as an
unresolved review row. Evidence/value/line limits still apply; unsupported layouts
remain review outcomes. These rules do not calculate or promote financial truth.

## Read surface and validation

`GET /api/v1/organizations/{organization_id}/documents/{document_id}/understanding`
reuses document.read, current security release, tenant and linked-invoice legal-entity
authorization. It returns bounded candidate fields, lines, concrete problem states
and evidence, with no-store headers. No storage keys, full OCR dump, confidence
badges or provider secrets are exposed. `/intake` can show these candidates for a
released attachment; it has no correction or promotion controls.

Run `python -B scripts/run_authority_repair_tests.py tests/test_m4_understanding_layout.py tests/test_m4_understanding_layout_real.py tests/test_m4_understanding_provider.py tests/test_m4_understanding_postgresql.py -q` after securely configuring
the seven TEST_* database URLs and the explicit local OCR settings. All seven are
live-verified as ap_employee_test:5433 / PostgreSQL 17.11 / UTF8 before mutation;
the tests require the real provider and never skip or substitute fakes for it.
Deterministic providers separately exercise faults and process crash boundaries.
Fixtures are generated, synthetic and non-sensitive. Keep TEST_ADMIN_DATABASE_URL
for both owner-contamination cases. Real Slice 2 HTTPS/SSE/ClamAV regressions use
accepted fresh runner with `--real-security`. Older in-process understanding
runner entry points do not establish the new explicit migration-target boundary
by themselves. See `PRIMARY_AUTHORITY_REMEDIATION.md`. No primary connection
is needed for these tests. Repair 0032 was independently accepted and subsequently
deployed and post-verified on primary on 27 October 2026; see
`PRIMARY_AUTHORITY_REMEDIATION.md`. This test guidance authorizes no primary action.

Current-host evidence covers the Windows renderer Job Object and Linux Tesseract
bridge bounds. End-to-end native Linux renderer enforcement remains an operational
platform validation follow-up; do not claim it was executed on this Windows host.

Final acceptance retained one non-blocking operational/test qualification: an earlier
no-page provider invocation had unknown cause and did not recur in five unchanged
invocations or the complete 284-case independent run. Zero-page input returned safe
technical/provider failure with no candidates; extracted financial candidates
without pages were rejected by the contract. Existing deprecation warnings also
remain non-blocking. The separately reported implementation-side 352 regressions
and historical broader collections were not independently rerun in final acceptance.
