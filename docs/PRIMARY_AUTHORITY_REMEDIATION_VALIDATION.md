# Authority remediation implementation validation

Current checkpoint: 2026-10-27. **Independent Astra acceptance: PASS.**
0032 is **IMPLEMENTED / INDEPENDENTLY ACCEPTED / COMMITTED AND PUSHED /
DEPLOYED / POST-DEPLOYMENT VERIFIED / CLOSED**. Primary is at
`0032_review_runtime_authority`, still owned by `postgres`. Both owner profiles,
migration-target protections and cached-settings incident prevention remain accepted.
The separately authorized production deployment succeeded on 27 October 2026;
post-verification and the restricted runtime read-only guard smoke passed.
Roles/memberships, privileges, RLS, policies and application data were unchanged.
Complete pre-deployment backup, isolated restore and FORCE-RLS completeness passed;
recovery evidence is retained. WAL archiving remains OFF; recovery is snapshot-only.
See `PRIMARY_AUTHORITY_REMEDIATION.md` for the current closure/deployment record.

The implementation-stage evidence below is retained as historical evidence.
Its unstaged/uncommitted/no-push statements describe that earlier checkpoint.
Initial mechanical closure packaged the frozen repair and status documentation;
it did not rerun acceptance, connect to primary, deploy, or resume Slice 5.
The reviewer's non-blocking findings and original-tree raw-snapshot limitation
are retained in `PRIMARY_AUTHORITY_REMEDIATION.md`. Those closure start/end
comparisons do not create a new independent pre-repair raw snapshot.

## Historical implementation A–AI checkpoint (before deployment)

| Item | Result |
| --- | --- |
| A. Isolated checkpoint | `D:\AI Employee\ap_employee_authority_repair`, detached at `b98e71216df4cb03b64b5322444a4458d96b3604`. Started clean at accepted Slice 4, single 0031 head, no 0032. |
| B. Original Slice 5 preservation | All 316 tracked/untracked source-file SHA256 values, HEAD, status and staged diff match the original snapshot. No original files were edited, renamed, staged, reset, stashed or cleaned. |
| C. Target modes | Explicit process-only TEST/PRIMARY; no implicit target or runtime/settings/dotenv URL fallback. Unused ini URL default removed. |
| D. Physical connection | Alembic's own driver connection checked in READ ONLY before configure/hooks/version DDL, then the same physical connection used for the atomic write transaction. |
| E. Incident regression | PASS: cached primary-shaped application settings retained, later TEST configuration supplied, fake primary physical identity rejected before any migration hook or write transaction. No real primary connection. |
| F. TEST rejects primary | PASS: wrong URL port/database/host/role and wrong actual server identity fail closed; correct 5433/test identity passes. |
| G. PRIMARY authorization | Parsing and fake-connection checks PASS: deliberate confirmation binds target identity and exact starting/destination revisions. Missing confirmation, wrong destination, stale/missing/multiple starting revisions rejected. No real PRIMARY execution. |
| H. Migration | Only new `0032_review_runtime_authority`, parent exactly `0031_trusted_review_promotion`; no 0033. Accepted sources untouched. |
| I. Invariant | Replaces database-owner equality proxy with explicit owner profiles plus direct runtime/infrastructure authority exclusions. |
| J. Function properties | Same OID, zero args/void, migration owner, plpgsql, INVOKER, VOLATILE, UNSAFE, fixed search path and exact execution ACL. Other options checked, including STRICT/leakproof/cost/support metadata. |
| K. Owner profiles | Only restricted migration owner or named postgres LOGIN superuser. Arbitrary/runtime/worker/execution owners rejected. |
| L. Additional topology | Runtime cannot own/reach DB owner, have any outgoing membership, receive incoming members, or CREATE in DB/public/ap_execution. Expected schema owners required. Normal PUBLIC CONNECT/TEMP and public USAGE retained. |
| M. Upgrade preconditions | Exact frozen original body and metadata/ACL plus surrounding restricted roles, memberships, schema ownership, protected table RLS/ownership, exact review policies/grants and no runtime history UPDATE/DELETE. Fifteen tampering cases rejected without replacement/version advancement. |
| N. Postconditions | Exact new body, same function identity/properties/ACL; exact surrounding relation/column/policy/function/schema/database/membership/constraint/trigger catalog equality. |
| O. Downgrade | Exact frozen original body/options restored without empty-history requirement or data writes. Populated row fingerprints unchanged. Restores the known outage on postgres-owned topology, intentionally. |
| P. Profile A | PASS: migration-owned disposable database. |
| Q. Profile B | PASS: postgres-owned disposable database with explicit migration CONNECT, public CREATE and USAGE WITH GRANT OPTION, no DB CREATE, same object ownership. |
| R. Contamination | PASS: 27 runtime contamination variants under each profile plus 4 unsupported owner cases (58 negative cases), and 15 migration precondition tampering cases. |
| S. Human review/promotion | PASS under both profiles: read, initialize, save, promotion, idempotency, existing-Invoice N+1, history, human-only authority, machine/service exclusion, RLS, line sealing, canonical links and concurrency. |
| T. M2 | All 47 selected migration/RLS cases covered successfully after one obsolete current-revision assertion was updated; broad unit/API and both-profile Slice 4 M2 correction regressions also passed. |
| U. M3 | All 858 selected M3 cases covered successfully: 857 passed in the broad run; the one API fixture depending on inherited development authentication was made explicit and passed the focused rerun. No authority assertion was relaxed. |
| V. M4 Slice 1 | 54 PostgreSQL cases PASS; intake/structural unit/API selection also PASS. |
| W. M4 Slice 2 | 67 PostgreSQL and 8 real S3/TLS/SSE/ClamAV cases PASS; adapter/storage-policy selection also PASS. |
| X. M4 Slice 3 | 73 PostgreSQL cases PASS with explicit real OCR configuration; real provider/layout/F1–F4 unit selection also PASS. |
| Y. M4 Slice 4 | 244 accepted assertions at 0032 PASS across both profiles; 46 frontend library cases PASS. |
| Z. Lifecycle | Fresh subprocess base→0032, 0032→0031, 0031→0032 and cleanup→base PASS. Empty exact catalog restoration and populated history downgrade/re-upgrade PASS under both profiles. |
| AA. Static/security | 232 Python AST parses, 117 connection-prohibited application imports, pip dependency consistency, source/credential/artifact scans, whitespace checks and one Alembic head PASS. |
| AB. Accepted fingerprints | All 46 captured sources through 0031 remain raw-byte-identical, including all 24 sources in 0023–0031. Historical Git content equality also checked. |
| AC. New fingerprints | SHA256 values below. |
| AD. Documentation | Focused remediation/design, this validation record and raw manifest; CURRENT_STATE, roadmap, database roles and review operations updated. |
| AE. Test final state | All 7 live identities reverified at test port 5433, PG 17.11 UTF8; owner migration, public owner pg_database_owner, no public tables/version table, no ap_execution schema; exact DB/schema ACLs and memberships restored. Runtime/migration/worker LOGINs restricted; worker/execution owner groups NOLOGIN/NOINHERIT and unprivileged. Isolated peer services stopped by harness. |
| AF. Primary | During repair implementation, never connected to, queried, migrated, smoke-tested or used by application. The then-current incident baseline was clean 0031, postgres-owned, review/promotion inactive; 0032 was not yet deployed. This historical state was superseded by the verified deployment above. |
| AG. Blockers | None remaining. |
| AH. Non-blocking findings | Existing Python/Alembic/Node dependency or module warnings; historical checkout hash representations differ by line endings, addressed without changing accepted sources. Browser workspace/build not rerun because this repair changes no frontend behavior; library tests passed. |
| AI. Acceptance | Independent Astra PASS. Reviewed executable state was frozen for mechanical closure; deployment was separately pending at that historical checkpoint and subsequently passed as recorded above. |

## Executed selections and accounting

Counts below are not added into a misleading total; several selections overlap.

- Broad unit/API/adapter/real OCR/layout selection: **509 passed**.
- Final migration-target/source/role-separation contract selection: **42 passed**
  (includes all **30 target-safety cases** and **3 source-contract cases**).
- Final dedicated PostgreSQL repair selection: **78 passed**.
- Accepted Slice 4 replay at 0032 under both owner profiles: **244 passed**.
- M2 plus repair PostgreSQL run: 117/118 initially passed; its only failure was
  a literal 0031 expected current revision. The corrected M2 module's **6 cases
  passed** in the subsequent broad run. Thus all **47 M2/RLS cases** were covered
  successfully; the other 71 cases in that initial run were the earlier version
  of the repair selection, superseded by the final 78-case run.
- Broad M3 plus that six-case M2 module: **863/864 passed** initially. Subtracting
  the six M2 cases gives 857/858 M3. Its sole failure was a test fixture that had
  inherited development authentication from local configuration. The fixture now
  explicitly enables test human-header authentication through its settings
  dependency; strict rejection/transaction assertions are unchanged.
- Final Slice 1–3 plus real security selection and the corrected M3 API case:
  **203 passed** (54 intake + 67 scanner + 73 understanding + 8 real security +
  1 M3 rerun). The preceding invocation lacked the explicit OCR settings for six
  real-worker cases; the corrected complete invocation passed.
- Frontend library selection after installing the existing unchanged lockfile
  with scripts disabled: **46 passed**. Its first invocation lacked React in
  the new worktree; no package or lockfile changes were made.
- Safe imports denied `Engine.connect` and socket connections while importing
  **117 application modules**. All **232 repository Python sources** parsed.
  `pip check` found no broken requirements.

PostgreSQL suites ran sequentially on the disposable cluster. Non-DB selections
could run separately while a PostgreSQL suite was active. Every mutating suite
was launched after all seven explicit test identities were live-verified, with
the new fresh sanitized subprocess runner. Real peer credentials/certificates
were temporary; no credential or generated database artifact is retained.

## Lifecycle and restoration

The supported fresh migration entry point executed these commands, each in its
own sanitized TEST Alembic process and after seven-identity verification:

```text
python -B scripts/run_test_migration.py upgrade 0032_review_runtime_authority
python -B scripts/run_test_migration.py downgrade 0031_trusted_review_promotion
python -B scripts/run_test_migration.py upgrade 0032_review_runtime_authority
python -B scripts/run_test_migration.py downgrade base
```

The first command started from zero public tables and no Alembic version table.
After the last command, controlled disposable-fixture cleanup asserted that only
the empty Alembic version table remained, verified the migration connection
read-only, then removed that empty fixture table on the same verified physical
connection. Final read-only checks matched the pre-lifecycle database owner,
database/public-schema ACLs and memberships exactly. Public table inventory was
empty; the seven identities and restricted application role flags were rechecked.
This procedure touched no primary connection.

The restored baseline is Profile A. Database ACLs give its migration owner
CREATE/CONNECT/TEMPORARY, PUBLIC TEMPORARY, and the runtime/four worker LOGINs
CONNECT. Public-schema ACLs give PUBLIC USAGE and pg_database_owner USAGE/CREATE.
There is no explicit runtime CREATE authority. The migration role's only outgoing
membership is execution-owner with ADMIN=false, INHERIT=false, SET=true. The four
worker LOGINs retain worker-group membership with ADMIN=false, INHERIT=true,
SET=true; runtime has no incoming or outgoing membership. Built-in pg_monitor
memberships are unchanged. Profile B's explicit migration schema grants and no
database CREATE were asserted during each postgres-owner case, then restored to
this complete baseline.

## Raw source SHA256

These are raw file-byte hashes, not normalized PostgreSQL function-body hashes.

| New source | SHA256 |
| --- | --- |
| `alembic/versions/0032_review_runtime_authority.py` | `52d7bca83dbaecfdd2076901ae81aa0e4ec95d4337d707cb8135e1730e84d602` |
| `alembic/versions/sql/0032_review_runtime_authority.sql` | `22ad0b6cc724fa620813323b9a1cc234da72debd4dd2489ec7b885cfee1905fd` |
| `alembic/versions/sql/0032_review_runtime_authority_down.sql` | `e5dd00f385c33023b5755f0e6191eb2bfd31352230f05df99993fd2c9607e6f5` |
| `alembic/env.py` | `888ee7dbc83318b4c23114f781c7f1bbce52e8fec19482ef9c45fbd20d76d510` |
| `alembic.ini` | `3388f250413844948fe6a52221d311ed7843925ac20796a52c941cf0c4cc80e3` |
| `app/db/migration_target.py` | `0b9546973e1d7ea77bb8cb6905059645d42d82acf2690f334666b27ae10b446f` |
| `scripts/run_authority_repair_tests.py` | `bdd40bd3c1521f6beaee4a4b8dc6d7e2e82e3692fac1bbe7ced94083e686c445` |
| `scripts/run_test_migration.py` | `28cef78cc3dddad819f7a56de1847c59eb0f432b43abf691f9738b33e66de49f` |

The normalized, boundary-whitespace-preserving PostgreSQL body fingerprints are:

- Frozen original 0031 body:
  `3fe7f32987cc017a9550cc2c98681ef5e7d7cfb1fcc51eeb3d67be138e3da671`.
- Repaired 0032 body:
  `32ced695f52c699acbf338fced75dd4a8a06c55fc0b861d85a03270eb88936dd`.

All accepted 0023–0031 raw fingerprints below are unchanged from the clean repair
checkpoint. The full 46-source manifest is
[PRIMARY_AUTHORITY_REMEDIATION_FINGERPRINTS.json](PRIMARY_AUTHORITY_REMEDIATION_FINGERPRINTS.json).
Tests separately compare accepted Git content, and preserve the historical
mixed LF/CRLF manifest's content hashes without modifying any accepted source.

| Accepted source, unchanged | SHA256 |
| --- | --- |
| `alembic/versions/0023_controlled_employee_runtime.py` | `7e633cda1e0f6dcfd3305eb4419b6303bb6307879e98d879b1fe35a901e28159` |
| `alembic/versions/0024_controlled_employee_execution_authority.py` | `cb49b6bff6efc9c1b1f90a81b217eeb8d5946ac0edc334ed8c4cfd7a584a1892` |
| `alembic/versions/0025_controlled_employee_execution_state_authority.py` | `9024407d59969b296faafbf104f818b038b27105a453c843abfbfbb5483ce579` |
| `alembic/versions/0026_controlled_employee_failure_authority.py` | `2d5a9f6faa91122462c18a7cd6595287fa9f15765d7aa2b51dd341f725ffab6b` |
| `alembic/versions/0027_controlled_internal_outbox.py` | `9de3b0b97beaa6c271e4a9921fb7559c3b255c9ce709ef91454856e55d69a4fe` |
| `alembic/versions/0028_canonical_quarantined_intake.py` | `6fc403a614fb65c3958278ad44e02ce4e2b9474b146990ac3ed8007ba8afa6aa` |
| `alembic/versions/0029_document_security.py` | `eb3638e1a21758501f8542f852a4656ffb2d3d72612849167af649c0eaccd18a` |
| `alembic/versions/0030_document_understanding.py` | `8cb4e363e8e883a0a6e50122f7ba36126e61892c3d9b231c9742f72b9ad76e33` |
| `alembic/versions/0031_trusted_review_promotion.py` | `c0b1b37e8bee6bfca7a7975b28f3a9837e038cbd2db331198214fc1523cfd0b8` |
| `alembic/versions/sql/0025_database_execution.sql` | `ebb0e14eab9fae0edf94ad3eefe4d5b2cb0296afae6580a318ab2425143d999f` |
| `alembic/versions/sql/0026_controlled_failure.sql` | `8695284983e60705645687b779df33c912aba736673786c391a7792492a26a4e` |
| `alembic/versions/sql/0026_executor.sql` | `4755d195d68bea85e495b3ccfe5b76161e078ea329dd85e00938deda3d72e4ef` |
| `alembic/versions/sql/0026_failure_schema.sql` | `0e1f1d911dcee7af8d9c57fc7836353003a4d9d93af1a5f7e3b7461aa2f69039` |
| `alembic/versions/sql/0026_generic_failure.sql` | `3609d255c5ea2f3b617923a5943b0b411fcf61818eb41c4743d4242119f80294` |
| `alembic/versions/sql/0026_recovery.sql` | `135ba2746963276c97c7ca5cdf2cf45322a3ec4803a10a64c3108f638a53694b` |
| `alembic/versions/sql/0027_internal_outbox.sql` | `8f216fbf41f56b56a74abb471ed037c0a4269fbe540ffca0ebf13dde6400517b` |
| `alembic/versions/sql/0027_outbox_schema.sql` | `56c9c8f21f9f2764c101ca106c1223e230e7fc996a1a3b83a076ed84c57eae7c` |
| `alembic/versions/sql/0028_canonical_intake.sql` | `0fedc8f051b001319f5940b6d894eb777635862b82d2e456c3cfe19554c44692` |
| `alembic/versions/sql/0029_document_security.sql` | `3f3beb92499e6a71ab87d1665942c32b9ab622135a51612d03eecb1e8d33d502` |
| `alembic/versions/sql/0029_document_security_down.sql` | `0eee846b0f8b50c0f87327eacc952c2de4a16c5b8b2f22364c049407eb23d24b` |
| `alembic/versions/sql/0030_document_understanding.sql` | `7b90a5cc9f1239d83cfcdd4d7108b52831f5ede8365ac32f7ea7ba0ca34ad4fd` |
| `alembic/versions/sql/0030_document_understanding_down.sql` | `da7b5d54211fe54fc48076448a08e738eb2d29e18f49fa16b1511406a9962f35` |
| `alembic/versions/sql/0031_trusted_review_promotion.sql` | `ac1c033ecbd5efac208a7467a2aea721f6f6e6b524ec8ab31e362bf56121a06c` |
| `alembic/versions/sql/0031_trusted_review_promotion_down.sql` | `7aecb7dd07f9762fe7922383634a17c0dd0964f19359916e2f18bbfd6e475e36` |

At the historical implementation/initial closure checkpoint, primary deployment
had not been performed. It subsequently passed with post-deployment verification
on 27 October 2026. Repair 0032 is now CLOSED; Slice 5 is PAUSED / READY TO RESUME
AS 0033 after repository state-sync closure and separate authorization.
