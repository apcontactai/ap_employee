# M4 Slice 5 resumption reconciliation (2026-10-28)

Historical reconciliation checkpoint. Subsequent authorized implementation is
recorded in [M4_INTAKE_CHANNEL_OPERATIONS.md](M4_INTAKE_CHANNEL_OPERATIONS.md);
remaining-work statements below describe the reconciliation boundary, not the
current implementation. Neither checkpoint authorizes deployment.

Scope: reconciliation only. **PARTIAL / NOT ACCEPTED / NOT DEPLOYMENT-READY.**
No missing Slice 5 functionality is completed here. Accepted primary state remains
the separately verified 0032 deployment; no primary connection is made in this task.

## Checkpoints and preservation

- Accepted main baseline: `0e6c835ad3c95ec12ead703db29ca57be83335b9`
  (`Record verified primary 0032 deployment`), initially clean and equal to
  origin/main and live remote main, ahead/behind 0/0.
- New branch: `m4-slice5-resumption-0033`, in a dedicated sibling worktree.
- Original partial tree: detached at
  `b98e71216df4cb03b64b5322444a4458d96b3604`. Its HEAD, status, index,
  staged/unstaged patches, untracked inventory and file hashes were captured
  before reconciliation. It remains the recovery copy; no files are deleted,
  renamed, staged, cleaned, reset, stashed or checked out there.
- Snapshot and verification evidence are retained outside Git. No credentials,
  message bytes, database artifacts or sensitive local paths are included here.

## Every changed/untracked original file

| Original path | Class | Disposition |
|---|---|---|
| `app/domain/intake.py` | A: legitimate partial implementation | Patch ported; canonical receipt actor/provenance extension. |
| `app/domain/models.py` | A | Patch ported; ServiceIdentity binding fields and email model registration. |
| `app/services/intake.py` | A | Patch ported; shared algorithm with restricted service persistence. |
| `app/domain/email_intake.py` | A | Ported; route/receipt/part models. |
| `app/services/intake_principal.py` | A | Ported; session-derived service identity and bounded SQL persistence. |
| `alembic/versions/0032_supported_email_machine_intake.py` | A | Renumbered to `0033_supported_email_machine_intake.py`, parent `0032_review_runtime_authority`. |
| `alembic/versions/sql/0032_supported_email_machine_intake.sql` | A | Renumbered to `0033_supported_email_machine_intake.sql`; provisional status made explicit. |
| `alembic/versions/sql/0032_ingress_authority.sql` | A | Renumbered to `0033_ingress_authority.sql`; partial authority SQL retained. |
| `alembic/versions/sql/0032_email_jobs.sql` | A | Renumbered to `0033_email_jobs.sql`; partial durable email SQL retained. |
| `scripts/run_intake_channel_tests.py` | A | Entry point retained; obsolete in-process test import/execution replaced by accepted fresh TEST runner. Explicit test selection required while channel tests are absent. |
| `docs/M4_SLICE5_IMPLEMENTATION_BLOCKED.md` | B: historical incident/report | Not ported as current operational guidance. Preserved in original tree/snapshot; accepted remediation docs already record the resolved incident. |
| `docs/CURRENT_STATE.md` incident banner delta | C: superseded | Not ported. Current accepted resolved state retained and a new reconciliation checkpoint added. |

No category D (accidental/unrelated) files were found. No original file was deleted.

## Overlap resolution and migration chain

The three modified application files have identical accepted-base blobs at the
old Slice 4 checkpoint and current main; their patches apply without conflict.
Accepted main wins for `alembic/env.py`, migration-target configuration/tooling,
session/settings code, 0032 authority repair, tests and resolved production state.
None of those guard/session/settings or accepted migration sources is overwritten.

The only source head is `0033_supported_email_machine_intake`, with parent exactly
`0032_review_runtime_authority`. Its three existing upgrade SQL filenames and
references are consistently renumbered. No accepted 0023-0032 file is edited.
The existing authority-repair source-contract test changes only its head/file
inventory expectation and adds the 0033 -> 0032 parent assertion; the original
0032 -> 0031 assertion and frozen original/new function checks remain exact.
There was no partial Slice 5 manifest or channel test module to renumber.

The preserved downgrade referenced a nonexistent SQL file. Its reference is now
`0033_supported_email_machine_intake_down.sql`, still absent and explicitly
unfinished. No downgrade implementation or fabricated migration acceptance is
added by reconciliation. Do not deploy or claim lifecycle acceptance for 0033.

## Authority, canonical intake and financial boundaries

`app.services.intake.submit_intake` remains the single shared canonical storage,
exact-byte identity, validation, replay and quarantine algorithm. Human calls
retain their TenantContext/RBAC boundary; service calls use a separate
ServiceIntakePrincipal and SQL context derived from the authenticated database
session. No HumanPrincipal fallback, fake user row, financial promotion, vendor
inference or Invoice creation is added. Service-origin Documents start UNASSESSED;
the accepted scan/release path remains separate. Exact-byte replay is not business
duplicate detection. Subject/body and sender-authentication metadata remain
non-authoritative context, not financial trust.

The retained SQL does not assume that migration owns the database. It preserves
restricted roles and introduces no database ownership transfer or broad role.
The accepted postgres-owned topology, public owner pg_database_owner and mandatory
TEST/PRIMARY physical-connection boundary remain the baseline. Partial SQL uses
the existing execution-owner pattern; its temporary ap_execution schema CREATE
for function ownership transfer is revoked in the same upgrade script.
This is not a claim that all partial SQL authority paths are already validated.

Machine fields establish only the intended issuer/subject/audience binding shape
on ServiceIdentity. Trusted OIDC verification, token/org/service agreement,
MACHINE_INTAKE endpoint wiring and status/recovery are not implemented yet.
There are no local ad-hoc API keys, impersonation or external IdP acceptance claims.

Email models/SQL use a tenant-bound route and route/transport-epoch/provider-ID
replay identity, one canonical submission per message, and immutable receipt/part
history. EMAIL_INTAKE job claim/fence/recovery SQL is partial. The intended adapter
boundary remains provider-neutral with verified TLS, bounded MIME and supported
PDF/PNG/JPEG attachments only, no remote attachment fetches or tenant derivation
from From/subject/body, and no financial trust from SPF/DKIM/DMARC. Actual adapter,
TLS/MIME behavior and real provider acceptance remain unimplemented/unproven.
No M5-M13 feature scope is added.

## Remaining implementation and validation limits

- Downgrade SQL and full forward/lifecycle/data-preservation validation are absent.
- Channel unit/PostgreSQL acceptance modules named by the old runner are absent.
- Machine HTTP/OIDC integration, email provider adapter, bounded MIME parser,
  worker/registry integration, frontend and acceptance coverage remain unfinished.
- The preserved SQL replacement of execution-owned `enqueue_document_scan`
  still needs ownership/SET ROLE validation under restricted migration authority;
  job-type/registry/constraint and ingress policy integration also need completion.
  These were unvalidated partial-work issues, not completed by reconciliation.
- No primary workers or service identities are provisioned. No real-provider or
  external-IdP interoperability evidence is claimed. Do not paste credentials;
  provider/IdP configuration and evidence belong in the subsequent implementation.

Only focused AST/import, migration-chain/fingerprint, migration-target safety and
existing canonical intake regressions are appropriate here. The channel runner
requires all seven retained TEST identities, including TEST_ADMIN_DATABASE_URL,
and delegates to the accepted sanitized subprocess entry point. Never switch
targets after application/settings import or use cache clearing as the boundary.
No mutating 0033 lifecycle test is claimed while its downgrade/SQL remain partial.
Detailed results are recorded at reconciliation completion below.

## Focused reconciliation results

- **73 passed**, covering the existing migration-target safety suite (including
  the exact cached-primary-settings incident regression), authority-repair source
  contract and canonical intake unit/API regressions. No channel-specific test
  module was present in the preserved partial tree; no such coverage is claimed.
- **236 Python sources** parsed with BOM-aware decoding; **10 affected/integration
  modules** imported with database/socket connections prohibited. Existing accepted
  BOM/line-ending representations were preserved.
- All **seven retained TEST identities** were verified live on
  loopback:5433/ap_employee_test, PostgreSQL 17.11, UTF8, with expected role flags.
  TEST_ADMIN_DATABASE_URL remains required and unchanged. The accepted TEST
  identity gate also passed on a real read-only migration-role connection.
- Focused execution went through the reconciled entry point and the unchanged
  accepted fresh sanitized subprocess runner. The test catalog/schema/role
  topology was unchanged. Guard-negative/fake migration calls exercised rejection
  before mutation; no real mutating migration was executed, and 0033 was not applied.
- Single source head: **0033_supported_email_machine_intake**, parent exactly
  **0032_review_runtime_authority**. All **49 accepted migration/SQL sources through
  0032** remain byte-identical, including every accepted 0023-0032 source. Accepted
  guard, session/settings and fresh-runner sources remain unchanged.
  Some guard/runner/test files have ordinary LF/CRLF checkout differences from
  the accepted worktree; their normalized Git content matches exactly and those
  files were not edited by reconciliation. Migration/SQL hashes use raw bytes.
- Diff/whitespace, secret and artifact checks passed. Generated schema trailing
  whitespace was normalized without changing SQL meaning. No primary connection,
  deployment, commit, push or new provider/IdP acceptance evidence was produced.

**READY TO CONTINUE IMPLEMENTATION** refers only to the reconciled partial tree.
It does not close Slice 5 or claim migration lifecycle, channel security/provider
acceptance or deployment readiness. The incomplete work listed above remains for
the next implementation task; the original recovery worktree remains untouched.
