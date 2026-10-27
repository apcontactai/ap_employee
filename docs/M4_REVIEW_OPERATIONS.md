# M4 Slice 4: trusted human review and promotion

Status: Slice 4 ACCEPTED / CLOSED. Independent Slice 4 acceptance PASS;
F1/F2 CLOSED. M4 is incomplete. Slices 1-3 remain closed; Slice 5 is
PAUSED / READY TO RESUME AS 0033 after state-sync closure and separate authorization.

Current repair source head: `0032_review_runtime_authority`, parent
`0031_trusted_review_promotion`. The accepted Slice 4 implementation remains
unchanged. Historically, accidental early deployment left primary cleanly at
0031 with postgres owning the database; its owner-equality proxy blocked review
runtime. Repair implementation did not contact primary. The separately authorized
0031 -> 0032 deployment succeeded on 27 October 2026 and post-deployment
verification passed. Primary is now at `0032_review_runtime_authority`, still
postgres-owned. The repair is implemented, independently accepted (Astra PASS),
committed/pushed, deployed, verified and CLOSED; the authority incident is resolved.
The accepted function and restricted human runtime read-only guard smoke passed.
Function identity/ACL/properties, roles, memberships, privileges, RLS, policies
and application data were unchanged. No primary review data or promotion was
created by the smoke; ordinary human authorization remains mandatory.
Complete pre-deployment backup, isolated restore and FORCE-RLS completeness passed;
recovery evidence remains retained. WAL archiving/PITR remains off: snapshot-only.
Slice 5 resumes only in a separate task with migration 0033. See
[PRIMARY_AUTHORITY_REMEDIATION.md](PRIMARY_AUTHORITY_REMEDIATION.md).

## Trust and history

The implemented boundary is immutable Document -> immutable understanding attempt
and candidate/evidence -> immutable human review revisions -> explicit human
promotion -> immutable authoritative InvoiceVersion and InvoiceLineVersion.
AI never promotes itself. No worker purpose, capability, job, APWorkItem, outbox
delivery, financial approval or downstream action is created by promotion.

`document_reviews` is a per-organization/Document mutable head: current revision,
positive row version, and fixed Invoice association after first promotion.
`document_review_revisions` stores bounded schema-version-1 reviewed snapshots.
`document_promotions` is the immutable idempotency/provenance receipt. It carries
a reference-only domain-event identity; there is no event dispatcher.

Review JSON is not arbitrary provider metadata. Python rejects unknown fields;
PostgreSQL independently checks its allowlist, types, limits, source attempt,
Document, candidate fields/lines, evidence, baseline version/lines, vendor,
legal entity and target Invoice references. Database-generated SHA256 fingerprints
use deterministic recursive JSON serialization. No machine observation is updated.

Value bases distinguish MACHINE_CANDIDATE, HUMAN_SOURCE_READING, HUMAN_ASSERTION,
and EXISTING_AUTHORITY. Deliberate vendor/legal-entity choices are marked
AUTHORIZED_CONTEXT. Human citations identify the actual source Document, bounded
page, normalized source-page box and bounded visible text. They are protected
review provenance, never fabricated machine EvidenceAnchors. Human assertions
have no asserted machine evidence. Missing/unreadable optional values remain absent.

## Classification, lines and readiness

Humans may correct INVOICE / SUPPORTING_DOCUMENT / OTHER / UNKNOWN without
rewriting machine classification. Non-invoice dispositions create no Invoice.
A later explicit INVOICE revision must still satisfy ordinary promotion controls;
non-invoice machine attempts do not acquire invented candidate fields.

Every machine line in the selected attempt must remain represented exactly once:
INCLUDED, EXCLUDED_BY_HUMAN, or UNRESOLVED. Stable review-line identities are
independent of display/promoted positions. Omission from a client array is rejected
by PostgreSQL. Added lines have human origin; excluded observations remain intact.
Unresolved lines and materially financial line uncertainty block promotion.
Dedicated merge/split workflows and multiple-invoice-file splitting are excluded.
One source Document can establish only one promoted Invoice association.

Readiness is derived and recomputed at promotion. Required facts are supplier
printed name, invoice number/date, alphabetic three-letter currency, an exactly
representable nonnegative total, deliberately selected existing same-organization
Vendor, INVOICE classification, sufficient source completeness and final reason.
Applicable authorization, release, provenance, financial uncertainty, concurrency
and source-completeness controls are independent blockers. Optional facts can
remain NULL with explicit unresolved states; optional missing data is not verified.

The document-review amount check applies subtotal + aggregate tax = total only
when all operands are resolved, source review is complete and other amount fields
(discount, freight, other charges, rounding, taxable amount and printed tax
components) are recorded MISSING. Presence or uncertainty of those components
leaves composition NOT_DETERMINISTICALLY_VERIFIED.
Printed values remain unchanged, and a resolved trusted total can still promote.
No universal composition equation or tax determination is inferred. A failing
applicable simple equation blocks. The older M2 path retains its accepted rule.

## Authoritative consequence and subsequent correction

Opening/saving review never creates Invoice. First explicit promotion creates
Invoice with NEEDS_REVIEW lifecycle, Version 1, included line snapshots, source
DocumentLink, receipt, audit and both current pointers in one transaction.
NEEDS_REVIEW here retains outstanding workflow responsibility; source review is
separately PROMOTED. No approval/readiness-for-payment assertion follows.

An existing Invoice can be selected deliberately at initialization, with invoice.read,
same organization/entity, baseline and eligible lifecycle checks. No matching is
performed. Eligible later corrections reopen from current authority and append N+1
on that same identity. Old versions remain intact. No-change promotion is rejected.
Existing version-bound freshness mechanisms identify prior results as stale.
Approved/completed cancellation and later AP workflow integration are excluded.

Before first promotion onto a selected existing Invoice, the head remains unbound.
The authorized projection returns target_invoice_id, target_invoice_row_version
and target_invoice_current_version_id from that selected Invoice. The workspace
retains and submits that server token. A missing existing-target token is 428;
an incorrect/old token or changed authoritative baseline is 412. A newly loaded
token does not silently rebase a saved review. When the target baseline changed,
explicit reconciliation uses the existing reopen operation to append an immutable
revision based on current authority, with its review and Invoice tokens checked.
The workspace preserves local edits for comparison/reference. Entity, membership,
permission and lifecycle controls also apply to this unbound target flow.

Printed facts extend the existing version model: supplier/buyer printed identity,
references, discount/freight/charges/taxable and tax-component amounts, rounding,
terms/due date, printed HSN/SAC/IRN/place. Printed line tax rate and PO reference
extend lines. GSTIN/IRN/HSN/tax/PO facts do not assert statutory or matching results.
Bank candidates do not become authoritative bank instructions. Existing M2 header
correction and extraction promotion copy every new printed fact and line attribute.

## Concurrency, retry and crashes

Mutations use the existing document advisory lock, review-head locking and exact
strong If-Match tokens; existing Invoice authority changes also lock Invoice and
check its expected row version/baseline. A stale command returns 412, missing token
428, malformed token 400. There is no silent merge or automatic source rebase.

Commands persist bounded Idempotency-Key identities and canonical fingerprints.
Promotion uniqueness covers organization/promoter/key, reviewed revision, resulting
version, initial Document association and the fixed eventual Invoice. Same key and
same intent returns the committed receipt before rejecting old expected tokens.
Different intent is 409. New keys cannot bypass singleton consequences.

After commit with response loss, retry the same request/key. The original receipt
identifies the version created by that request, even if a later version is current.
No source bytes are deleted or repaired, and no background promotion is scheduled.
All business writes/audit/pointers commit together. Independent material-denial
auditing follows the accepted rollback-before-audit-commit pattern.

## Database integrity and authority

All three new tenant tables have ENABLE/FORCE RLS and a fail-closed organization
policy. Ownership stays with ap_employee_migration. API runtime has SELECT/INSERT
and only current_revision_id/row_version/invoice_id/updated_at UPDATE on the head.
No worker or execution-owner access is granted. Revisions/receipts reject UPDATE
and DELETE. Invoker trigger functions are qualified, have fixed search paths and
no PUBLIC execution; no new PostgreSQL role or security-definer promotion exists.

The runtime profile fails closed for elevated identity, wrong owners, RLS/policy
drift, schema CREATE, role membership drift and unexpected table/column grants,
including direct grants to worker LOGINs. Authentication remains the existing
human API boundary: database credentials do not independently authenticate a
browser User. Neither caller-supplied actor fields nor ServiceIdentity are accepted
as HTTP human authority. Live membership/permissions/scope are rechecked by the
service and database guards; this does not introduce a new RBAC revocation protocol.

Canonical source linkage requires current exact release evidence, the matching
promotion/version/review/Invoice and the same transaction. A released Document
alone is not linkable. Deferred checks reject incomplete consequences and invalid
current pointers. The accepted 0028 guard function/source is unchanged; 0031
replaces only the canonical link-trigger path and restores it on safe downgrade.

PostgreSQL generates InvoiceVersion.creation_transaction_id from pg_current_xact_id()
in a trigger. Supplying a non-NULL marker is rejected. Lines can be inserted only
in their parent's creating live transaction. Late insertion, UPDATE and DELETE
are rejected. Historical NULL transaction provenance never authorizes additions.
The direct-entry public service retains its commit/rollback boundary; a small
non-committing internal builder permits legitimate initial lines before commit.

For review-sourced versions, every authoritative line INSERT additionally queues
review_line_complete, a DEFERRABLE INITIALLY DEFERRED constraint trigger that
reuses the consequence guard. The final ordered set of line IDs and positions
must equal the immutable receipt mapping, whose insertion already validates each
reviewed identity and value. This event is queued even after earlier constraint
events were drained with SET CONSTRAINTS ALL IMMEDIATE. If constraints remain
immediate, an extra line fails at that INSERT; if deferred again, it fails at
commit. No invalid set can commit. UPDATE/DELETE remain prohibited, and direct
entry, human correction and extraction-sourced M2 versions have no review-mapping
requirement. The new trigger is removed on a safe 0031 downgrade.

## API and accountant workspace

Organization API operations: GET document-reviews; GET/POST/PUT documents/{id}/review;
GET revision list/detail; POST reopen/promote; GET invoices/{id}/versions/{version}.
Existing understanding/content endpoints remain. Sources returned to review are
pinned to its selected machine attempt. A newer attempt is indicated explicitly.

Queue/history require document.read + invoice.review. Saves require document.read
+ invoice.correct. New Invoice promotion additionally requires invoice.create;
existing targets additionally require invoice.read. Non-NULL legal entities require
active explicit same-organization scope, and promotion cannot move an existing
Invoice between entities. Transitional NULL entity semantics remain unchanged.
Browser sessions retain CSRF; all identity/tenant headers remain managed server/client
boundaries. Requests reject unknown fields. Review bodies, values, citations, lines,
queue and history are bounded; responses are private/no-store. No raw provider
payload, storage key, confidence score or full OCR dump is added.

The intake queue opens /intake/review/[documentId]. The workspace shows released
source viewer/download, machine values/evidence, reviewed values and basis,
classification/context, line inclusion/exclusion/addition, readiness and optional
omissions. Saving appends history; promotion requires confirmation and a final
reason. Stale comparison preserves local edits. Network uncertainty retains the
pending request identity. Receipts/history and eligible versioned correction are
available. No approval/payment or Command Center controls were introduced.

## Migration, historical data and validation

Existing released/understood Documents become review-eligible without backfilled
human records or Invoices. New printed facts and creation-transaction provenance
remain NULL on historical versions. Empty downgrade/re-upgrade is supported.
0031 downgrade refuses reviews, promotions, new authoritative facts or protected new
version history; refusal rolls back its temporary owner-visibility DDL.

0032 downgrade restores only the frozen original guard and preserves populated
history; on a postgres-owned database it intentionally restores the old outage.

For current validation, run `python -B scripts/run_authority_repair_tests.py`
or select `tests/test_review_runtime_accepted_regressions_postgresql.py` for the
complete review assertions under both owner profiles. Set the explicit
`DOCUMENT_UNDERSTANDING_TESSERACT` and `DOCUMENT_UNDERSTANDING_TESSDATA` paths
(and the WSL distribution for this Windows test setup). The runner requires
explicit TEST credentials, launches a fresh sanitized process with fixed TEST
migration mode, and verifies all seven actual connections
before mutation:
localhost:5433, ap_employee_test, PostgreSQL 17.11, UTF8, and each expected role.
Never substitute primary, postgres/template databases or an unverified URL.
The disposable schema must be empty afterward. Owner-only fixture cleanup is
separate from the actual restricted-runtime behavior under test.

Final validation counts are recorded in the accompanying CURRENT_STATE entry.
Known existing dependency deprecation warnings are not suppressed as fixes.
The F1/F2 remediation adds actual workspace interaction tests using headless Chrome
against the optimized Next server and a scoped synthetic API. Run
`node --test tests/document-review-workspace.test.mjs` from frontend with explicit
TEST_FRONTEND_URL (loopback), TEST_BROWSER_EXECUTABLE, and an available Playwright
module (TEST_PLAYWRIGHT_MODULE may identify the host-supplied installation).
The independent PostgreSQL/API cases validate that API contract against real
restricted-runtime transactions; the browser cases do not connect to a database.
No production launch qualification is claimed. The same independent Astra reviewer
confirmed final acceptance PASS and F1/F2 CLOSED: 44 selected automated cases
(42 PostgreSQL, 2 static), 4 independent database probes, 46 frontend library tests,
TypeScript, ESLint and optimized build PASS. Broader historical collections were
not independently rerun in the final recheck. Browser workspace tests use the
synthetic API boundary described above; backend correctness was independently
proven with PostgreSQL. These qualifications and existing dependency warnings are
non-blocking. At that historical closure checkpoint, Slice 5 was not started.
It is now paused as recorded above. Slice 4 remains ACCEPTED / CLOSED and M4
remains incomplete. The historical mechanical closure changed only status documentation and performed
lightweight hygiene/integrity checks, without another acceptance-suite run.
