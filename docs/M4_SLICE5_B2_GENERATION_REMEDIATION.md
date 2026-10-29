# Historical B2 v2 attempt - independently rejected

B1 and B3 are independently CLOSED. Slice 5 remains **INDEPENDENT ACCEPTANCE
BLOCKED** pending fresh review of the structural replacement documented in
[M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md](M4_SLICE5_B2_STRUCTURAL_REMEDIATION.md).

The v2 implementation used reusable slot-NN data paths and supposedly permanent
sibling lease-NN files. It validated the opened lock's inode and generation nonce
once, then deleted by reusable pathname. That design is rejected. Fresh review
paused a cleaner after metadata validation, unlinked/recreated only lease-00,
let repository cleanup reclaim A and allocate active B at the reused data path,
then resumed the stale cleaner. B's directory/source/candidate/result/marker were
deleted. Real POSIX flock and filesystem operations were used.

The nine earlier v2 POSIX checks, 169 backend checks, ten isolated integration
checks and Gmail proof were historical execution checkpoints, not proof of this
missing invariant. The post-validation lock-replacement window was absent from
those tests. Claims that one-time lock inode/nonce validation made later pathname
deletion generation-safe are withdrawn. Repeated stat checks are not the repair.

The historical full report is retained privately with this task's before-state
and source fingerprints. The replacement changes object authority and data
representation; it does not reopen accepted B1/B3 or authorize deployment.
Primary remains uncontacted; all work stays unstaged/uncommitted/unpushed.
