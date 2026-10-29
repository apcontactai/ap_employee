# M4 Slice 5 B2 structural filesystem-authority remediation

29 October 2026. Slice 5 remains **INDEPENDENT ACCEPTANCE BLOCKED** until fresh
independent review accepts this remediation. B1 and B3 remain independently
CLOSED. No commit, push, deployment or primary connection occurred. Both external
prerequisites remain CLEARED, with final-executable Gmail evidence recorded below.

## A-B. Root cause and why another check does not fix it

V2 treated a replaceable sibling lock-file pathname as authority over a reusable
slot data pathname. Fresh review paused a cleaner after successful locking,
inode validation and generation-A metadata read, replaced ONLY lease-00, then
legitimately reclaimed A and created active B under another lock inode. Resuming
A deleted B through the reused data path. The frozen blocked source reproduces
this failure in the new deterministic test: B's directory and all files vanish.
No filesystem/lock result is mocked; only scheduling is controlled.

Stat/nonce validation followed by pathname mutation and unlink still contains a
scheduling window. The replacement changes the authority object and IO binding;
validation is not the source of deletion authority.

## C-F. Replacement and supported OS invariant

Each admission creates a fresh gen-UUID directory. Names are never intentionally
reused; identity additionally binds the actual directory inode/file ID, so a
name/token alone is insufficient even for forced pathname recreation. There are
no child/sibling lock files and no reusable slot data paths.

On qualified Linux, the generation directory is opened with O_DIRECTORY /
O_NOFOLLOW and flocked directly. Parent/parser shared protection and cleaner
exclusive protection therefore refer to the directory object that contains the
private data. Replacing any lease filename cannot create another lock authority
for that same object. Payload open/stat/unlink operations are relative to this
open directory descriptor. Saved file capabilities reject operations after their
directory closes; no exposed /proc/self/fd/N alias can adopt a reused fd number.
An already-open stream remains tied to its original file object, never B.

A separate flock on the root directory inode serializes bounded admission and
final directory-entry removal. It does not authorize payload deletion by name.
An observed renamed/recreated generation entry fails closed. Even substitution
after the last validation cannot redirect unlinkat: it still acts only in A.
A valid substituted B retains its own marker, and rmdir cannot remove a nonempty
replacement. Cooperating removal of B's marker must acquire the same namespace
lock. Thus no check-to-unlink scheduling gap transfers private-data authority.

On native Windows NTFS, generation and ancestor handles omit FILE_SHARE_DELETE.
Active parent/parser handles prevent cleaner DELETE access. Cleaner DELETE
handles prevent admission of an active lease and pin the target against rename.
Final removal is marked on that exact open handle with FileDispositionInfo,
before close; there is no close/reopen/pathname-delete window. A Global kernel
mutex keyed by the root's volume/file ID serializes admission across Windows
sessions. Filesystem lock-filename replacement cannot replace this kernel object.
The parent hands the parser both nonce and actual filesystem ID before any IO.

The POSIX basis is [Linux flock open-description locking](https://man7.org/linux/man-pages/man2/flock.2.html)
and [directory-relative openat semantics](https://man7.org/linux/man-pages/man2/open.2.html).
The Windows basis is [CreateFile sharing/directory handles](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew),
[handle-based disposition](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-setfileinformationbyhandle)
and [kernel object namespaces](https://learn.microsoft.com/en-us/windows/win32/termserv/kernel-object-namespaces).
These references explain the primitives; the results below are actual tests.

Threat/concurrency scope: cooperating repository processes, crashes, stale open
descriptors, pathname reuse and the reviewed external child/sibling lock-file
mutation. Tests also exercise directory rename/recreation, including after all
checks. POSIX locks are advisory; this is not a claim against an omnipotent
administrator rewriting arbitrary private payloads or force-closing another
process's internal descriptors. Unknown identity is not authority to delete.
Supported environments are native local Linux and native Windows NTFS; do not
mix Linux and Windows actors in one namespace through DrvFS. NFS/SMB/remote
mounts are unqualified. Primitive failures fail closed, while deployment must
also honor this filesystem/locking-domain contract.

## G-N. Real adversarial proof

The latest reviewed attack is red on the frozen v2 implementation and green on
v3. In v3 the attempted second reclaimer cannot reclaim directory A while the
paused cleaner owns A's actual directory lock. B can legitimately be allocated
at a separate generation path and retains every byte, marker and directory
identity when A resumes. This blocks the unsafe step rather than manufacturing
a fake successful reclamation under an incompatible lock.

The POSIX suite also covers stale open-before-lock authority after A is removed;
active and idle B; actual parent process death while the real bounded MIME parser
holds A; delayed actual A parsing while B exists; late parser token/ID denial;
two real cleaners (exactly one reclamation); replaced/renamed child lock objects;
metadata replacement; hardlinks; changed directory link count; symlinks; directory
rename/recreation; actual fd-number reuse after capability close; and directory
substitution after the final check but before the first actual unlinkat. B's
directory/source/candidate/result/marker and generation identity survive.

Only scheduling barriers are injected. File opens, flock calls, allocations,
rename/unlink, process death and parser IO run normally. No database/provider
credentials or local JWT fixtures are involved in this POSIX proof.

## O-Q. Bounds, retention and maintenance

Admission is serialized and limited to 64 generation entries. Namespace scanning
examines at most 128 entries plus one overflow probe; per-generation enumeration
allows 13 flat payload/marker names plus one overflow probe. No recursive/general
temp scan or unbounded startup work is introduced. Unknown entries consume the
bounded namespace budget. Full/overflowed admission fails closed.

Normal cleanup is immediate when safe authority is available. Marked inactive
crash-left scratch becomes eligible after one hour and is reclaimed at the next
startup/idle-processing/allocation sweep. Active parent or parser protection
applies at any age. Downtime postpones sweeping until restart. Recent work stays.
Malformed/ambiguous data is untouched and produces only a fixed, rate-limited
maintenance-required warning. It is an operational fault requiring action, not
an implicit permanent archive. Stop all users/parsers of the namespace; inspect
only the dedicated private v3 root with bounded listing; establish ownership and
exact filesystem identity privately; record a content-free disposition and use
normal operator authority for individually verified removal/quarantine. Do not
edit markers to force expiry or broad-delete temp. V1/v2 roots are not adopted;
stop their incompatible processes before separately inspecting old leftovers.
See M4_INTAKE_CHANNEL_OPERATIONS.md for the maintenance contract.

## R-X. Durable state, preservation and external integration

Cleanup never changes InboundMessage, BackgroundJob/Run, canonical submission or
Document identity, quarantine, scan intent or financial tables. The changed
scratch representation does not change transport identity/idempotency/fencing.
B1 job-only/route refusal and empty downgrade, both owner profiles, and B3's exact
table/policy/USING/WITH CHECK contracts are rerun unchanged. No B1/B3 or migration
source edits are part of this task.

The spool/MIME executable fingerprint changes materially, so the retained real
Gmail synthetic source requires targeted final-hash requalification. The test
uses the existing protected configuration, verified TLS, actual retained source,
hard exit after real parsing, recent retention, synthetic expiry, fresh restart
cleanup with all durable counts unchanged, actual refetch/canonical recovery and
transport replay. It sends/deletes no message. It is scoped provider-source
availability, not a general SLA or permanent local MIME retention claim.
Auth0/machine/verifier/shared canonical sources do not change; no live Auth0
rerun is justified. Both external prerequisites remain CLEARED unless actual
final evidence forces reopening.

## Y-AD. Final evidence and status

Final verification PASSED. This implementation report is not independent
acceptance. All work remains unstaged/uncommitted/unpushed; primary was never
contacted and there is no deployment authorization.

- **12 real POSIX adversarial cases passed**, including the actual parser,
  post-final-check substitution and actual kernel fd-number reuse. The frozen
  blocked source fails the latest attack with B's directory deleted; the final
  implementation passes. No lock/IO results are fabricated.
- **173 backend cases passed, no skips**: 12 Windows spool/capability checks,
  46 MIME/protocol cases, 71 real PostgreSQL channel/security/recovery cases,
  eight both-owner B1/B3 preservation cases, three lifecycle/history cases,
  30 migration-target cases and three accepted-source contracts. This includes
  hard exits, restart/sweep, singleton/replay/fencing, quarantine/scan intent,
  human/history preservation and no financial consequences.
- **254 Python AST checks and 18 fresh connection-prohibited imports passed**;
  dependency consistency and one Alembic head 0033 passed. No new dependencies.
- All **49 accepted migration/SQL sources**, including 27 for 0023-0032, all
  **five current 0033 sources**, accepted target/config/session guards, B1/B3
  implementation/tests and machine/canonical executable sources are unchanged.
- Final-hash targeted real Gmail qualification PASSED: verified TLS, retained
  synthetic source UIDVALIDITY 1 / UID 7, actual MIME hard exit, fresh retention,
  expiry/restart cleanup without durable changes, actual refetch/recovery and
  replay. One canonical submission/Document/pending scan intent, two EMAIL runs;
  no human/financial effect. No delivery/deletion. The drill aged only the owned
  synthetic marker, not the system clock. Source remains retained at Gmail.
  Earlier pointer-alias checkpoint evidence is historical; final evidence is
  explicitly under gmail_final and binds the hashes below.
- Auth0/shared canonical sources are unchanged; no live Auth0 rerun occurred.
  Both external prerequisites remain CLEARED for their qualified contracts.
- Final TEST state: loopback 5433 / ap_employee_test / PostgreSQL 17.11 / UTF8,
  no application relations/Alembic table/ap_execution schema, original database
  owner ap_employee_migration and public owner pg_database_owner; retained role
  flags/memberships and all seven physical identities verified. TEST_ADMIN URL
  retained privately; no credentials changed or exposed.
- Secret/artifact scans and git diff --check passed. Original 316 source hashes,
  detached HEAD, index, status and both diff hashes remain unchanged. Accepted
  main is clean; resumption HEAD/branch/index unchanged with no staged changes.

Final qualified executable SHA256 values:

| Source | SHA256 |
|---|---|

| app/email_worker.py | `5516f6c3578832bb214c6c1459cb56271c81b6fb96f6d7f801acaf15d29e186c` |
| app/email_ingress/mime.py | `b00a54fbdae2914e4293cfaa56339e66651c9a95b86d5840dbcc5afd80f34498` |
| app/email_ingress/mime_runner.py | `2fd1de3a4373f786639d23e3744a7014cf2af7d113b44cd614016597f4aaea7b` |
| app/email_ingress/spool.py | `ca391d0c2ed896ac2a77e0b7108f57febb1d8e93a7f0b91e6bc483851bb7a9f4` |

Private credential-free evidence is retained outside Git at
`C:\Users\dell\.codex\attachments\m4_slice5_b2_structural_20261029_040026`:
latest_attack_before.log, posix_matrix_final.log, posix_final_result.json,
backend_final.xml/backend_result.json, static_result.json,
gmail_final/qualification_result.json and its curated ledger,
final_test_state.json and repository_final_verification.json. No provider
credentials, tokens, raw Gmail MIME or attachment contents are retained in these
records. Public synthetic fixtures in test case identifiers are not mailbox data.

Exactly these 13 paths changed relative to the task's pre-mutation checkpoint:

- `app/email_ingress/mime.py`
- `app/email_ingress/mime_runner.py`
- `app/email_ingress/spool.py`
- `docs/CURRENT_STATE.md`
- `docs/M4_GMAIL_QUALIFICATION.md`
- `docs/M4_INTAKE_CHANNEL_EVIDENCE.md`
- `docs/M4_INTAKE_CHANNEL_OPERATIONS.md`
- `docs/M4_SLICE5_B123_REMEDIATION.md`
- `docs/M4_SLICE5_B2_GENERATION_REMEDIATION.md`
- `docs/M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md`
- `tests/posix_email_spool_cases.py`
- `tests/test_m4_email_spool.py`
- `tests/test_m4_intake_channels_postgresql.py`

No known implementation/test blocker remains for B2. Fresh independent reviewer
acceptance is still required; Slice 5 remains INDEPENDENT ACCEPTANCE BLOCKED,
not READY/CLOSED/deployed. No commit, push, primary connection or deployment.
