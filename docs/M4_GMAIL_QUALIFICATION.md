# M4 Slice 5 real Gmail qualification (28 October 2026)

Subsequent checkpoint: real Auth0 qualification also passed on 28 October 2026.
See [M4_AUTH0_QUALIFICATION.md](M4_AUTH0_QUALIFICATION.md). Machine-prerequisite
pending statements below describe the earlier Gmail checkpoint; both external
prerequisites are now cleared, while independent review remains pending.

**PASS - REAL_MAILBOX_INTEGRATION_REQUIRED CLEARED for the tested operating
contract.** This does not close Slice 5 or M4. Independent review and
REAL_MACHINE_IDP_INTEGRATION_REQUIRED remain pending. No primary connection,
0033 production deployment, commit or push occurred.

The existing privately configured isolated Gmail account was used without copying
or displaying its username/password. One synthetic message was sent to that same
test account with a harmless 518-byte PDF from `tests.intake_documents.PDF`.
No operational/customer/vendor mail was used. Existing INBOX messages were not
fetched or ingested; the new test route began immediately before the qualification
UID. No provider messages were deleted, moved, expunged or marked by the collector.

## A-AD qualification results

| Item | Result |
|---|---|
| A. Configuration | Six provider fields privately configured; types/presence and expected Gmail/993/INBOX checked. Test-only database/principal/route values supplied in memory, not persisted as credentials. |
| B. TLS | Real IMAP and SMTP TLS 1.3; default trusted certificate chain and hostname verification enabled, no insecure override/fallback. |
| C. Authentication | Real protected IMAP LOGIN and SMTP authentication succeeded; no credential values exported. |
| D. Selection | Actual adapter selected INBOX readonly; BODY.PEEK used for source. |
| E. Route | One synthetic org, one active EMAIL_INTAKE ServiceIdentity, one tenant-exclusive route; retained dedicated test LOGIN ap_employee_worker_test_b. No new roles. |
| F. Database | All seven retained identities live-verified; loopback:5433/ap_employee_test, PostgreSQL 17.11, UTF8. TEST_ADMIN_DATABASE_URL retained. Runtime's own physical connection also verified. |
| G. Migration | Fresh empty TEST schema upgraded through 0033 using the accepted explicit TEST runner and Alembic's own physical-connection gate. Accepted sources unchanged. |
| H. Message | One synthetic self-delivered Gmail message with bounded non-financial body and one 518-byte safe PDF. Real SMTP delivery; no APPEND/emulator/local message substituted as provider evidence. |
| I. Discovery | Actual ImapMailbox + EmailWorker.discover observed the real message and created one receipt/job. |
| J. Transport | UIDVALIDITY 1, UID 7, plus the configured route/mailbox identity. Message-ID search only located the controlled message; it was never replay authority. |
| K. Receipt | Exactly one durable InboundMessage; server correlation shared with its initial/current job. |
| L. Job/run | One EMAIL_INTAKE job and one committed run, completed CANONICALIZED. Receipt/job existed PENDING in an independently queried connection before process shutdown and source processing. |
| M. MIME | Real Gmail-fetched bytes passed through the implemented isolated bounded parser. Source fingerprint matched the provider source; body remained bounded context. |
| N. Parts | Path 1.1 / order 1: BODY_CONTEXT, 100 bytes. Path 1.2 / order 2: SELECTED PDF, 518 bytes, bound to one canonical attachment occurrence. |
| O. Canonical path | The actual shared app.services.intake.submit_intake was observed once, with the actual provider-parsed inputs. No replacement Document algorithm or mocked provider response. |
| P. Submission | Exactly one INTEGRATION / EMAIL submission, actual ServiceIdentity, nullable human user absent, linked to the receipt. |
| Q. Document | Exactly one EMAIL / INTEGRATION Document, UNASSESSED and QUARANTINED; exact-byte private test storage readback passed. No security projection/assessment exists before scanning. |
| R. Scan intent | One DOCUMENT_SECURITY_SCAN job/request, PENDING. No scanner was executed and no CLEAN/release was attested by the email service. |
| S. Financial | All 41 other financial/domain tables empty before/after; no Invoice/version/vendor/review/promotion/approval/bank/accounting/payment consequence. Review, scanner, understanding and AP execution calls denied to email LOGIN. |
| T. Replay | Actual Gmail rediscovery of the same epoch/UID passed through the protected producer: received 0, replayed 1. Receipt/submission/Document and all row counts unchanged. |
| U. Restart | Discovery process exited after receipt/job commit; another OS process resumed/reused that PENDING receipt. A further fresh process rediscovered it after completion and returned IDLE, with no repeated consequence. |
| V. Retention | Same Gmail source remained present with identical hash after restart, processing, replay and full TEST DB cleanup. Operational rule: retain it while qualification/recovery remains unresolved. No general provider SLA claim. |
| W. Privacy | Captured output and durable audit/general events checked for credentials, addresses, full subject/body, filename, storage reference and sensitive metadata fields; no exposure. Processing info events were redirected to private in-memory capture, never emitted as general output. No raw MIME/attachment artifacts in Git. |
| X. Defects/fixes | No product implementation defect or code change. Qualification-only check incorrectly expected an UNASSESSED security projection row; corrected to zero projection/assessment rows, Document UNASSESSED, scan PENDING. Committed receipt/history reused, never reset or resent. |
| Y. Regressions | No implementation fix, so no broad regression rerun. Actual Gmail flow, guarded TEST lifecycle, purpose exclusions, singleton/replay and privacy assertions passed. |
| Z. Cleanup | Safe immutable receipt/part/submission/Document/job/run/scan ledger and bounded audit evidence captured outside Git. Only verified synthetic TEST fixtures removed; guarded downgrade to starting empty state completed. All seven identities, owner and role memberships restored/unchanged. Gmail source retained. |
| AA. Primary | Never connected to or mutated; known accepted deployment stays 0032. No 0033 production authorization inferred. |
| AB. Mailbox blockers | None for this tested contract. Separate real machine IdP prerequisite remains pending. |
| AC. Findings | Retention result is observed and operating-rule scoped. Canonical storage here was a private ephemeral TEST filesystem, not a new S3/scanner-release qualification. A harness expectation failure triggered automatic temporary-file cleanup after successful readback; verification continued against preserved durable DB/Gmail evidence, without reprocessing or replacing canonical data. |
| AD. Verdict | PASS; REAL_MAILBOX_INTEGRATION_REQUIRED CLEARED. Slice 5 remains unaccepted/uncommitted, pending independent review and real machine IdP qualification. |

## Safe identifiers and fingerprints

- Receipt: `4ce0a394-4aaa-4a07-ad9a-13c271e94c76`.
- EMAIL_INTAKE job: `91a0c59b-adad-4d01-ab75-a0ee45a7532f`.
- Run: `474f521f-0ab6-4cdb-aaa9-8d842e6b6dea`.
- IntakeSubmission: `1001b483-4840-4ba3-9272-52243b76f389`.
- Document: `952152b6-3833-471e-b621-8304f363b063`.
- Source MIME SHA256: `df4f76dddfa12911a91d2c8ff3475968beee0d0005f3008497c892eb967b7170`.
- Parse-plan SHA256: `d2f1807f99af83972af31280a137d2dc863c13aa628d680dea15ea60169644b4`.
- Synthetic PDF SHA256: `44d692862ee646df6024b75992e5118e7b9c032ff858ccc68a17728a14db8e9b`.

Private qualification harness, safe JSON results and curated immutable ledger are
retained outside repositories under the operator's Codex attachments evidence
folder. They contain no copied credentials or raw source. The actual Gmail message
remains the retained source for independent review; do not permanently delete it
while this qualification/recovery evidence is unresolved.

Google's [Gmail IMAP/SMTP protocol documentation](https://developers.google.com/workspace/gmail/imap/imap-smtp)
documents the service endpoints. Authentication, TLS, delivery, UID identity,
processing and retention results above are direct observations from this run,
not inferences from that documentation.

Final repository verification passed: all 49 accepted migration/SQL source hashes
and all five 0033 hashes match the pre-task checkpoint. Application files and
migration-target guards are unchanged. Only this report, CURRENT_STATE.md,
M4_INTAKE_CHANNEL_OPERATIONS.md and M4_INTAKE_CHANNEL_EVIDENCE.md changed. Credential
scan and whitespace/diff checks pass. The original preserved tree's 316 source
hashes, HEAD, index, status and staged/unstaged diff hashes remain unchanged;
accepted main remains clean. The resumption index is unchanged, with all work
unstaged/uncommitted/unpushed.


## B2 remediation executable requalification (28 October 2026)

The preceding original checkpoint is historical. B2 changed the worker/MIME
execution path and introduced bounded leased scratch retention. A targeted real
Gmail proof on the revised code PASSED using the same retained synthetic source
UIDVALIDITY 1 / UID 7, without new delivery or source deletion. A hard exit after
provider-fetched MIME parsing left an owned spool. Fresh retention, simulated
expiry, restart cleanup without durable-state changes, actual provider refetch,
canonical recovery and transport replay passed: one submission/Document/scan
intent, two durable EMAIL attempts, no human or financial consequences. Successful
context exit cleaned immediately; provider source remained available separately.

REAL_MAILBOX_INTEGRATION_REQUIRED remains CLEARED for the same operator retention
contract. This is neither permanent local MIME retention nor a Gmail SLA claim.
Detailed safe evidence and revised executable fingerprints are referenced in
[M4_SLICE5_B123_REMEDIATION.md](M4_SLICE5_B123_REMEDIATION.md).
Independent reviewer reacceptance remains pending; no primary/0033 deployment,
commit or push occurred.

## B2 slot-generation fix requalification (28 October 2026)

The first B2 spool requalification above did not test the POSIX stale-handle /
reused-path race later found by the same reviewer. That design is superseded by
the permanent-lock, generation-bound v2 implementation in
[M4_SLICE5_B2_GENERATION_REMEDIATION.md](M4_SLICE5_B2_GENERATION_REMEDIATION.md).

Targeted real Gmail requalification PASSED again on the actual changed v2 code.
It reused retained UIDVALIDITY 1 / UID 7 without delivery, deletion or mutation.
Verified provider bytes passed through the current MIME/spool/parser path. Actual
hard exit, recent retention, simulated one-hour expiry, restart cleanup without
durable-state changes, provider refetch, canonical recovery and transport replay
passed: one submission, one UNASSESSED/quarantined Document, one pending scan
intent and two EMAIL runs, with no human or financial consequence. Normal cleanup
was immediate. The source remained available under the same operator contract.

Credential-free evidence at
`C:\Users\dell\.codex\attachments\m4_slice5_b2_generation_fix_20261028\gmail`
includes the actual executable hashes observed before and after qualification,
qualification_result.json and a curated immutable receipt/job/Document ledger.
No raw MIME, credentials, tokens or provider binding values were copied into the
evidence. TEST was restored empty. The separate real-POSIX concurrency regression
and Windows lease tests qualify filesystem safety; a Gmail happy path alone does
not establish that invariant. REAL_MAILBOX_INTEGRATION_REQUIRED remains CLEARED
for the tested contract, with no general Gmail retention SLA claim.
Independent acceptance remains BLOCKED pending the same reviewer's recheck.


## B2 v3 structural final-executable qualification (29 October 2026)

The reusable-slot/sibling-lock designs are independently rejected; prior proofs
above are historical and scoped to their executable snapshots. The structural
v3 generation-directory/capability implementation passed a targeted real Gmail
proof again on its final hashes. The same retained synthetic UIDVALIDITY 1 / UID 7
was fetched over verified TLS; no delivery or source deletion occurred. An actual
hard exit after provider MIME parsing left an owned generation. Fresh retention,
synthetic one-hour marker ageing, restart cleanup without durable-row changes,
actual refetch and canonical recovery/replay passed: one submission/Document/scan
intent, two EMAIL runs, no human/financial consequence. Normal cleanup was
immediate. The expiry drill did not change the system clock or wait an hour.

Final spool SHA256:
`ca391d0c2ed896ac2a77e0b7108f57febb1d8e93a7f0b91e6bc483851bb7a9f4`.
All four exercised executable hashes were captured and unchanged across the run.
See M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md and its credential-free private evidence
folder. TEST was restored empty; Gmail source remains retained separately from
local scratch expiry. REAL_MAILBOX_INTEGRATION_REQUIRED remains CLEARED for this
operating contract. Auth0 is unchanged/CLEARED; no live rerun. Slice 5 remains
INDEPENDENT ACCEPTANCE BLOCKED pending fresh reviewer acceptance.
