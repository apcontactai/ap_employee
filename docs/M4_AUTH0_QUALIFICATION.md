# M4 Slice 5 real Auth0 machine qualification (28 October 2026)

**PASS - REAL_MACHINE_IDP_INTEGRATION_REQUIRED CLEARED.** Real Gmail qualification
remains PASS. Both external integration prerequisites are now cleared. Slice 5
remains **IMPLEMENTED / INDEPENDENT REVIEW PENDING**, not accepted/closed. M4
remains incomplete. No commit, push, primary connection or 0033 production
deployment occurred.

The protected operator configuration supplied six required fields. Their values,
client ID/secret, token URLs, actual issuer/audience/subject and JWTs are omitted
from this report. Tokens existed only in process memory. Actual subject authority
came from the repository verifier's validated result, not an assumed client-ID
format. No interactive human identity or locally minted JWT qualified this gate.

## A-AM results

| Item | Evidence / result |
|---|---|
| A. Configuration | All six required protected Auth0/machine fields present and syntactically valid; HTTPS endpoint origins agree and secret-bearing URL shapes rejected. No values displayed/copied. |
| B. Provider/discovery TLS | Live Auth0 discovery over verified HTTPS; discovery issuer exactly matches configuration and configured token endpoint matches discovered metadata. API verifier's own TLS context enforces certificate/hostname verification. |
| C. Token acquisition | Actual Auth0 client_credentials request with protected client credentials and configured audience returned a Bearer JWT. No token response/raw token persisted or printed. |
| D. Safe shape | Required iss/sub/aud/iat/exp present; RS256, signing-key identification present, audience is one string, validated nonempty subject. Only booleans/type/lifetime evidence retained. |
| E. Cryptography | Actual app.security.oidc.OidcTokenVerifier passed; actual machine API independently fetched live discovery and JWKS and verified the token. No verification/dependency override or fake provider response. |
| F. Issuer | Exact configured/discovered/token issuer agreement. No prefix/substring relaxation. |
| G. Audience | Exact configured API audience matched the real token. No alternate Auth0 audience/API was provisioned merely for the test. |
| H. Subject | Exact externally validated subject used for binding; not guessed or printed. Actual client-credentials flow and validated token provenance establish non-human identity. |
| I. Binding | One primary active MACHINE_INTAKE ServiceIdentity bound to actual issuer/subject/audience; actual protected database LOGIN-derived identity agrees. No new roles. |
| J. Tenant ceiling | Primary LOGIN ap_employee_worker_test_a, ServiceIdentity, organization, validated external identity and request path/header agree; wrong path/header/body tenant attempts denied. |
| K. TEST identity | All seven retained identities verified live; loopback:5433/ap_employee_test, PostgreSQL 17.11, UTF8. Runtime's own physical connection also verified. TEST_ADMIN_DATABASE_URL retained. |
| L. TEST migration | Fresh guarded TEST upgrade through 0033; Alembic verifies its own physical connection before mutation. Accepted migration sources unchanged. |
| M. Real HTTP | Actual dedicated machine app served loopback TCP HTTP via uvicorn; actual httpx multipart request carried the real Auth0 Bearer token and returned 202. No TestClient/auth dependency substitution. |
| N. Shared intake | app.services.intake.submit_intake called by actual HTTP routes, with actual ServiceIntakePrincipal. Observers forwarded unchanged to the real implementation. |
| O. Submission | Exactly one Auth0-backed INTEGRATION/API submission with ServiceIdentity provenance and no human user. Document source is API_INTEGRATION; historical human API semantics unchanged. |
| P. Document | One canonical Document, UNASSESSED/QUARANTINED, INTEGRATION actor and no human creator, exact harmless 518-byte PDF. |
| Q. Scan intent | One pending DOCUMENT_SECURITY_SCAN job/request; no scan run, assessment, security projection or release. |
| R. Human exclusion | Actual MachinePrincipal observed; canonical principal is ServiceIntakePrincipal/MACHINE_INTAKE. User, OrganizationMembership and ExternalHumanIdentity tables remain empty; no human resolution/mount. |
| S. Financial | All 44 other non-intake domain/authority tables remained empty; no Invoice/version/vendor/review/promotion/approval/bank/accounting/payment consequence. Review/scanner/understanding/AP SQL authority denied to machine LOGIN. |
| T. Replay | Same real token, key and semantic request returned 202 with identical receipt; primary submission count remained one. |
| U. Conflict | Same key with changed bounded synthetic metadata returned controlled 409; no second primary submission. |
| V. Lost response | First actual 202 acknowledgement payload deliberately ignored; caller recovered the committed receipt by retrying the same key over actual authenticated HTTP. This safely models lost acknowledgement, not an induced network outage. |
| W. Wrong tenant | Real valid token against another synthetic org/path returned 403; cross-tenant receipt access 403; caller-controlled organization metadata 400. |
| X. Wrong audience | Same real externally signed token was rejected by actual verifier with deliberately different expected audience. This is not a separately issued alternate-audience Auth0 token. Existing deterministic negative HTTP audience case rerun separately. |
| Y. Wrong issuer | Real Auth0 exact issuer positive proof plus rerun existing deterministic wrong-issuer rejection. No fake second external issuer claimed as real-provider evidence. |
| Z. Subject uniqueness | Attempted same actual issuer/subject binding on another org/LOGIN failed with uq_machine_subject unique constraint; exactly one actual-subject mapping remained. |
| AA. Revocation | TEST-only ServiceIdentity status set INACTIVE; same still-valid token passed cryptographic verification but new intake returned 403. Primary status restored ACTIVE; receipt GET then 200. Auth0 credentials unmodified. |
| AB. Receipt isolation | Own receipt 200/no-store; random receipt 404; cross-tenant access 403; same-org different-client control receipt 404. Control details are qualified below. |
| AC. Routes | Exactly POST integration intake and GET integration status registered; review/promotion/vendor/Invoice/approval/payment/accounting/human correction/schema routes unavailable. Forbidden mutation probes 404. |
| AD. Timing | Real lifetime/expires_in 86400 seconds. Repository verifier enforces signature/iss/aud/iat/exp/nbf on every request; no expiry wait or clock relaxation. Existing expiry/not-before negatives rerun. |
| AE. Privacy | Tokens remained in memory, provider values omitted, HTTP access logs disabled; actual general logs/audit checked against raw token, subject, all private provider values and storage reference. No Authorization/Bearer/private metadata leakage. |
| AF. Storage/scan | Real isolated S3-compatible service over verified TLS, AES256 server-side encryption and exact-byte readback; existing reviewed local service harness cleaned up afterward. No scanner release invoked/claimed. |
| AG. Fixes | No application, migration, authority or authentication source changes; qualification observers/harness remain outside Git. Only focused documentation updated. |
| AH. Checks | Real Auth0 HTTP/security/replay/revocation/route/storage assertions pass. Six supplementary deterministic cases pass: wrong issuer, audience, subject, expiry, not-before, plus unchanged rate/single-upload boundary. These fixtures are not the external-token evidence. |
| AI. Cleanup | Curated secret-free immutable ledger/audit retained outside Git; only globally verified owned synthetic fixtures removed. Guarded downgrade and final seven-identity check restore empty TEST schema, no version/execution schema, original owner and role topology. HTTP listener and isolated services stopped. |
| AJ. Primary | Never connected to/read/mutated/provisioned. Known accepted primary deployment remains 0032; no 0033 deployment authorized. Original preserved Slice 5 tree untouched. |
| AK. Blockers | None remaining for this machine-IdP qualification or the previously cleared mailbox prerequisite. Independent acceptance/deployment remain separate steps. |
| AL. Findings | One additional internal isolation-control receipt used an explicitly synthetic unissued subject; it is not another externally authenticated Auth0 client. Token lifetime was not artificially waited out; no alternate Auth0 audience was provisioned. Local loopback HTTP is qualification only, not production ingress deployment. |
| AM. Verdict | PASS - REAL_MACHINE_IDP_INTEGRATION_REQUIRED CLEARED. Both real external prerequisites cleared; Slice 5 still awaits independent review and remains unstaged/uncommitted/unpushed. |

## Control fixtures and counts

The real externally authenticated primary created **one** submission. Replays,
conflict, wrong-tenant/body requests and revocation added no primary submission.
For the required same-org cross-client isolation probe, a second retained TEST
LOGIN used the actual protected shared canonical service to create an **internal
control receipt** with a clearly synthetic unissued subject. No JWT or external
Auth0 identity was fabricated for that control. Its ServiceIdentity was then
inactive. The real primary token could not read that control receipt.

Thus the temporary overall database held two submissions/attachment occurrences,
but one Document, content identity and pending scan intent: exact bytes reused
the canonical Document. These intentional control rows are not replay duplicates.
No User, membership, external human identity or financial fact was introduced.

The actual API used its default verifier with live provider discovery/JWKS. Only
transparent observers recorded principal type, calls and outcomes. They did not
replace token verification or provider responses. The rate limiter/body bound
were unchanged; requests were paced within 30/minute instead of stressing Auth0.

## Safe identifiers

- Primary submission: `977cdcfd-9d82-4204-905d-25c764e1b7bf`.
- Document: `ffbd613b-3b98-4c35-aa4f-277a75645310`.
- Synthetic PDF SHA256: `44d692862ee646df6024b75992e5118e7b9c032ff858ccc68a17728a14db8e9b`.

The private evidence folder contains credential-free harness source, safe claim-
shape/results, bounded audit events and curated fixture ledger. It contains no
raw tokens, provider binding values, credential copies or signing keys. The
provider-side client application/credentials were not changed or revoked.

The request follows Auth0's documented [client-credentials audience contract](https://support.auth0.com/center/s/article/value-of-the-audience-attribute-in-access-token-requests-and-its-significance).
Actual issuance, verification and HTTP outcomes above were observed in this run;
they are not inferred from provider documentation.

## Final preservation checkpoint

Credential-free detailed evidence is retained outside Git at
`C:\Users\dell\.codex\attachments\m4_slice5_real_auth0_20261028_170614`.
The qualification_result.json, deterministic_negative_result.json,
final_test_state.json and repository_final_verification.json record the actual
provider/HTTP assertions, six supplementary tests, restored TEST state and
repository preservation respectively.

All 49 accepted migration/SQL sources (including all 27 sources for 0023-0032)
and all five 0033 source hashes remain unchanged. Application/authentication and
migration-target sources are unchanged. Only this report and CURRENT_STATE.md,
M4_INTAKE_CHANNEL_OPERATIONS.md, M4_INTAKE_CHANNEL_EVIDENCE.md and the historical
checkpoint note in M4_GMAIL_QUALIFICATION.md changed during qualification.
The resumption HEAD, branch and index remain unchanged with no staged changes.
The original preserved tree's 316 source hashes, detached HEAD, index, status
and staged/unstaged diffs match its preservation checkpoint. Accepted main is
clean and unchanged. Protected-value/artifact scans and git diff --check pass.
