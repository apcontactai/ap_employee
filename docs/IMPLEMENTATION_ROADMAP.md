AI Accounts Payable Employee — Final V1 Implementation Roadmap

Status: Authoritative Implementation Roadmap
Target: Final V1 — December 2026
Product: AI Accounts Payable Employee
Purpose: Convert the locked Final V1 product, architecture, security model, and audited current repository into a dependency-aware implementation sequence.

1. Roadmap Authority

This roadmap defines the order in which Final V1 should be built.

It must be read together with:

docs/FINAL_V1_PRODUCT_SPEC.md
docs/ARCHITECTURE.md
docs/SECURITY_AND_AUTHORITY.md
docs/CURRENT_STATE.md

Authority hierarchy:

FINAL_V1_PRODUCT_SPEC.md
        ↓
WHAT must exist

ARCHITECTURE.md
        ↓
HOW it should work

SECURITY_AND_AUTHORITY.md
        ↓
WHO/WHAT may do what

CURRENT_STATE.md
        ↓
WHAT actually exists today

IMPLEMENTATION_ROADMAP.md
        ↓
IN WHAT ORDER we transform today into Final V1

The roadmap must never be interpreted as evidence that a capability is already implemented.

2. Implementation Objective

Transform the current AP automation prototype into a secure, reliable and commercially usable:

AI Accounts Payable Employee

capable of operationally handling supported AP work from intake through:

INTAKE
  ↓
DOCUMENT UNDERSTANDING
  ↓
AUTHORITATIVE INVOICE CREATION
  ↓
VENDOR IDENTIFICATION
  ↓
DUPLICATE / RISK CONTROLS
  ↓
PO / NON-PO PROCESSING
  ↓
PO / GRN / CONTRACT MATCHING
  ↓
GST / ITC / E-INVOICE
  ↓
TDS
  ↓
MSME / MSE
  ↓
EXCEPTION RECOVERY
  ↓
COMMUNICATION
  ↓
APPROVAL
  ↓
ACCOUNTING HANDOFF
  ↓
PAYMENT READINESS / PRIORITIZATION
  ↓
RECONCILIATION

while maintaining:

HUMAN AUTHORITY
DETERMINISTIC FINANCIAL CORRECTNESS
TENANT ISOLATION
AUDITABILITY
RECOVERABILITY
CONTROLLED AI AUTONOMY
3. Roadmap Principle

Implementation proceeds through dependency-aware vertical slices.

We will not:

create dozens of empty tables first;
build the entire backend before testing workflows;
build the entire frontend at the end;
add Final V1 capabilities on top of architecture known to be temporary;
mark scaffolding as completed functionality.

Each meaningful slice should include, where applicable:

DOMAIN
DATABASE
MIGRATION
SERVICE
BACKGROUND ACTION/JOB
API
AUTHORIZATION
AUDIT
TESTS
FRONTEND
4. Definition of Done

A capability is not DONE because:

a model exists;
a migration exists;
an enum exists;
an endpoint exists;
an AI prompt exists;
a UI exists;
a happy-path demo works.

A Final V1 capability is DONE only when its supported scope is:

IMPLEMENTED
+
CONNECTED
+
AUTHORIZED
+
AUDITED
+
TESTED
+
RECOVERABLE
+
VISIBLE/USABLE where appropriate
5. Migration Philosophy

The current repository contains useful foundations and historical development evidence.

Migration follows:

UNDERSTAND CURRENT BEHAVIOR
        ↓
INTRODUCE TARGET STRUCTURE
        ↓
MIGRATE / BACKFILL SAFELY
        ↓
MOVE BEHAVIOR
        ↓
VERIFY
        ↓
REMOVE / RETIRE LEGACY PATH

Do not destroy data or working behavior merely to obtain a clean architecture.

6. Roadmap Overview
M0  Repository & Database Stabilization
 ↓
M1  Identity, Tenancy & Authority Foundation
 ↓
M2  Versioned AP Data Foundation
 ↓
M3  Durable Execution & Controlled Employee Runtime
 ↓
M4  Production Intake & Document Intelligence
 ↓
M5  Vendor Intelligence, Duplicate & Risk Controls
 ↓
M6  Procurement & Matching Engine
 ↓
M7  India Compliance Engine
 ↓
M8  Exception Recovery & Communications
 ↓
M9  Approval Engine & Segregation of Duties
 ↓
M10 Accounting Handoff & Integration
 ↓
M11 Payment Readiness & Prioritization
 ↓
M12 AP Command Center & Conversational Employee
 ↓
M13 Production Hardening & Launch Qualification

These milestones are dependency groups, not rigid waterfall phases.

Some work can overlap after its required foundations are stable.

7. Cross-Cutting Tracks

The following continue across multiple milestones:

TESTING
SECURITY
AUDIT
FRONTEND
OBSERVABILITY
MIGRATIONS
DOCUMENTATION
PERFORMANCE
FAILURE RECOVERY

They are not postponed until launch hardening.

M0 — Repository & Database Stabilization
8. Objective

Create a reliable engineering baseline before major architecture migration.

We should not build Final V1 on top of an environment where database permissions, migrations, tests and repository state cannot be trusted.

9. M0 Scope
Repository Hygiene

Audit and clean inappropriate repository artifacts including:

environment files in snapshots;
ZIP snapshots;
real invoice/customer-like data;
generated artifacts;
secrets;
unnecessary dependency/build output.

Update .gitignore where necessary.

Do not delete useful historical material without understanding it.

Working Tree

Resolve the current uncommitted Employee/runtime changes deliberately.

The known uncommitted migration/code must be:

REVIEWED
→ RETAINED / REWORKED / RETIRED
→ COMMITTED DELIBERATELY

rather than accidentally becoming part of unrelated future work.

Database Privileges

Resolve current PostgreSQL runtime permission failures.

Introduce repeatable privilege management for:

tables;
sequences;
future migrations;
application runtime role.

Avoid relying on repeated manual grants.

Migration Health

Verify:

migrations run from clean database;
migrations reach current head;
ORM and migration schema agree;
migration 0006 status is understood;
destructive migration behavior is reviewed;
migration rollback/forward strategy is understood.
Test Baseline

Establish a reliable test command and current baseline.

Identify:

PASSING
FAILING
STALE
INVALID

tests.

Do not preserve stale tests merely to make a number look good.

10. M0 Acceptance Criteria

M0 is complete when:

repository working tree is understood and deliberate;
no known secret-bearing artifact is intentionally tracked;
database runtime permissions work repeatably;
clean PostgreSQL migration succeeds;
current migration head is authoritative;
test baseline is known;
development backend can reliably access PostgreSQL;
no destructive reset was used as a shortcut;
current baseline is committed.
M1 — Identity, Tenancy & Authority Foundation
11. Objective

Establish the security foundation before adding consequential AP automation.

This milestone prevents us from building approval, bank, accounting and AI actions on spoofable development identity.

12. M1 Domain Model

Introduce/refine:

Organization
LegalEntity
Registration

User
OrganizationMembership

Role
Permission
RolePermission

Delegation

ServiceIdentity

Use the simplest robust model that satisfies the locked architecture.

13. Authentication

Implement production-target authentication architecture.

Requirements:

real authenticated identity;
server-side identity validation;
no arbitrary identity headers as production authority;
secure frontend session;
authenticated backend requests.

Exact provider may remain configurable/provider-neutral.

14. Membership & Scope

Backend resolves:

IDENTITY
→ ORGANIZATION MEMBERSHIP
→ LEGAL ENTITY SCOPE

server-side.

15. RBAC

Implement explicit permission evaluation.

Initial permission catalog should cover the domains we are about to build without attempting to predict every future permission.

16. Tenant Isolation

Implement defense-in-depth:

organization-scoped repositories;
relational tenant integrity;
cross-tenant tests;
PostgreSQL RLS where appropriate;
secure transaction tenant context.
17. Database Roles

Separate schema/migration authority from normal application runtime authority.

The runtime should not casually own all schema objects.

18. Initial Frontend Authentication

Replace public/mock organization/user identity configuration with authenticated user/session context.

Add basic organization/legal-entity context where necessary.

19. M1 Acceptance Criteria

Status: COMPLETE — final independent acceptance audit passed all 10 criteria on 2026-09-23.

M1 is complete when:

a user must genuinely authenticate;
backend derives identity server-side;
spoofed user/org headers cannot establish authority;
membership is verified;
basic RBAC works;
legal-entity scope exists;
tenant A cannot access tenant B data in security tests;
frontend uses authenticated identity;
authorization decisions are auditable where material;
PostgreSQL-specific security tests exist where required.

All ten criteria above are satisfied in the finished M1 working tree. This
milestone result records implementation acceptance only; it does not imply a
configured production identity provider, production deployment readiness, or
completion of Final V1.

M2 — Versioned AP Data Foundation
20. Objective

Build the authoritative financial-data foundation before implementing deep AP controls.

This milestone prevents GST, matching and approvals from being built against mutable prototype invoice fields and then rebuilt later.

Status: M2 COMPLETE — FINAL INDEPENDENT ACCEPTANCE PASSED

The M2 implementation now includes the stable Invoice aggregate, immutable
InvoiceVersion and InvoiceLineVersion snapshots, safe existing-invoice
backfill, controlled N+1 corrections, Document/DocumentLink evidence,
immutable extraction attempts and candidate fields, explicit human
candidate-to-authority promotion, and version-bound validation and
append-only reconciliation. Current workflow gates and the prototype Employee
planner/interpreter reject stale or unprovable proof. The invoice UI separates
current authority from AI candidates and historical derived results. The
source migration head is `0018_m2_derived_result_provenance`.

M2 uses exact source InvoiceVersion IDs and modeled input checks for derived
result freshness. It does not introduce a generic fingerprint system. Line
snapshots and their copy-on-correction behavior exist; current create,
correction and promotion APIs remain header-oriented. Deeper line authoring,
future match/compliance dependencies, durable runtime and the complete Final
V1 lifecycle remain later work. Correction records actor, reason and changed
fields, but does not yet attach a correction-specific document reference.
This implementation status does not declare
the broader Final V1 product complete or production-ready.

21. Invoice Aggregate

Evolve toward:

Invoice
  ↓
current_version_id
  ↓
InvoiceVersion
  ↓
InvoiceLineVersion

Invoice becomes stable identity/lifecycle.

Financial facts live in immutable authoritative versions.

22. Existing Invoice Backfill

Existing prototype invoices require safe migration.

For each valid existing invoice:

CURRENT INVOICE FACTS
        ↓
INITIAL AUTHORITATIVE InvoiceVersion

Preserve historical information.

Do not delete old data as a shortcut.

23. Corrections

Replace direct authoritative-field mutation with:

Invoice Version N
       ↓
AUTHORIZED CORRECTION
       ↓
Invoice Version N+1

Record:

actor;
reason;
evidence;
changes.
24. Invoice Lines

Introduce authoritative line-level representation required by:

PO matching;
GRN matching;
GST;
accounting;
reconciliation.
25. Documents

Evolve document architecture toward immutable:

Document
DocumentLink

with:

hash;
source;
security status;
storage reference;
metadata.
26. Extraction Versioning

Evolve extraction toward:

ExtractionRun
ExtractionField
EvidenceAnchor

A retry creates a new attempt.

A completed extraction cannot later become failed because downstream processing failed.

27. Promotion Model

Implement explicit candidate → authoritative promotion.

AI extraction does not directly write authoritative invoice facts.

Automatic promotion requires deterministic/trusted corroboration and configured policy.

28. Input Fingerprints

Introduce version/fingerprint infrastructure for derived results.

A result should know which relevant inputs produced it.

29. Stale Result Invalidation

A correction must be capable of invalidating relevant:

validation;
duplicate result;
match;
compliance evaluation;
approval;
accounting proposal;
payment proposal.

Not every change invalidates everything.

Dependencies should be explicit.

30. Invoice Lifecycle Migration

Introduce the target lifecycle direction without prematurely freezing every late-stage state.

Retire legacy state semantics deliberately.

Do not keep expanding the old PostgreSQL invoice enum indefinitely.

31. M2 Frontend Slice

Create the first real invoice workspace foundation showing clearly separated:

SOURCE DOCUMENT
EXTRACTION CANDIDATE
AUTHORITATIVE INVOICE VERSION

Do not yet attempt the entire Command Center.

32. M2 Acceptance Criteria

M2 is complete when:

authoritative invoice facts are versioned;
corrections create new versions;
invoice lines exist;
existing invoices are safely migrated/backfilled;
extraction attempts are immutable;
completed extraction cannot be corrupted by downstream failure;
AI extraction remains untrusted;
promotion is explicit;
important derived results can bind to current inputs;
stale results can be detected/invalidated;
frontend can distinguish evidence/candidate/authoritative truth;
migrations and PostgreSQL tests pass.
M3 — Durable Execution & Controlled Employee Runtime
33. Objective

Turn the current Employee prototype into a durable, policy-gated operational runtime.

This is the foundation for safe autonomy.

34. Durable Background Jobs

Implement PostgreSQL-backed durable jobs.

Support:

PENDING
RUNNING
RETRY
COMPLETED
DEAD_LETTER
CANCELLED

with:

lease owner;
lease expiry;
attempts;
run-after;
timeout;
idempotency;
structured failure;
run history.
35. Worker

Create production-style worker execution using PostgreSQL locking such as:

FOR UPDATE SKIP LOCKED

where appropriate.

36. Scheduler

Implement scheduling foundation for:

retry;
stale lease recovery;
reminders;
future compliance deadlines;
integration polling.
37. Transactional Outbox

Implement outbox infrastructure for reliable:

DOMAIN COMMIT
+
FOLLOW-UP ASYNC WORK
38. Employee Runtime

Retain conceptually:

Employee
→ WorkItem
→ WorkPlanRevision
→ Task
→ EmployeeAction

but redesign current runtime semantics.

39. Work State

Implement explicit operational states such as:

NEW
RUNNING
WAITING_FOR_INFORMATION
WAITING_FOR_VENDOR
WAITING_FOR_HUMAN
WAITING_FOR_APPROVAL
WAITING_FOR_EXTERNAL_DEPENDENCY
BLOCKED
COMPLETE
FAILED_TECHNICAL
CANCELLED

Exact names may be refined.

40. Registered Action Definitions

Replace the prototype registry with typed action definitions containing:

semantic version;
input schema;
output schema;
risk;
preconditions;
capability;
permission;
policy;
SoD;
human authority;
idempotency;
timeout;
retry policy;
audit requirements.
41. Action Gate

Every action must pass:

TYPE VALIDATION
→ CURRENT INPUT/PRECONDITION
→ EMPLOYEE CAPABILITY
→ TENANT
→ RBAC
→ POLICY
→ SOD
→ HUMAN AUTHORITY IF REQUIRED
→ HANDLER
→ RESULT
→ AUDIT
42. Deterministic Workflow Graph

Mandatory controls are determined by deterministic workflow logic.

AI does not decide whether mandatory controls can be skipped.

43. Bounded Planner

Initially keep planning heavily deterministic.

AI may later:

classify;
prioritize;
choose among safe alternatives;
explain;
propose bounded recovery.

It never receives unrestricted autonomy.

44. Fix Existing Runtime Defects Through Redesign

The redesigned runtime must eliminate known issues including:

stuck WORKING tasks;
missing exception action handler;
unreachable initial processing action;
stale historical action completion;
invoice/work-state drift;
incorrect completion audit;
incoherent exception transitions.
45. Runtime Idempotency & Concurrency

Worker crashes/retries must not silently duplicate consequential operations.

Use:

idempotency;
row versions;
locks;
leases;
input fingerprints;
transaction boundaries.
46. M3 Acceptance Criteria

M3 is complete when:

work survives API process restart;
background jobs survive worker restart;
temporary failure retries safely;
dead-letter behavior exists;
stale leases recover;
WorkItem/Task/Action states remain coherent;
action gates actually enforce permissions/policy;
historical actions are version-aware;
mandatory workflow controls cannot be skipped by AI;
runtime audit accurately records execution;
concurrency/retry tests exist.
M4 — Production Intake & Document Intelligence
47. Objective

Build reliable AP document intake and understanding across supported channels.

Current closure checkpoint (2026-10-29): **M4 Slices 1–6 ACCEPTED / CLOSED.
M4 final independent acceptance: PASS. M4 — CLOSED.** Accepted source head is
`0033_supported_email_machine_intake`, parent `0032_review_runtime_authority`;
no Slice 6 schema migration was needed. The accepted operational intake flow and
independent validation evidence are recorded in `CURRENT_STATE.md` and
`M4_OPERATIONAL_INTAKE.md`. Repository closure does not authorize primary
deployment or runtime activation. **M5 — Vendor Intelligence, Duplicate & Risk
Controls** is the next engineering milestone and has NOT STARTED; it requires a
separately bounded task.

Historical implementation checkpoint (2026-10-29): **M4 Slice 6 — IMPLEMENTED /
INDEPENDENT ACCEPTANCE PENDING. M4 — INCOMPLETE.** Slices 1–5 remain ACCEPTED / CLOSED.
Slice 6 connects web upload, persisted cross-channel intake history and attention,
security/understanding evidence, trusted review and explicit promotion visibility
through bounded scope-checked reads and the existing authenticated frontend.
No schema change was needed: source remains `0033_supported_email_machine_intake`,
parent `0032_review_runtime_authority`; accepted migrations and target guards are
unchanged. Full/corrective PostgreSQL, real local service/provider and frontend
validation is recorded in `CURRENT_STATE.md` and `M4_OPERATIONAL_INTAKE.md`.
Independent Slice 6/final M4 acceptance and primary deployment remain separate
gates. No M5 work, commit, push or primary activation is included.

Historical Slice 5 closure checkpoint (2026-10-29): **M4 Slices 1-5 are ACCEPTED / CLOSED.**
Slice 5 final independent acceptance is PASS: B1 CLOSED, B2 STRUCTURALLY CLOSED,
B3 CLOSED; Gmail and machine IdP prerequisites CLEARED; genuine Slice 5
regressions/unclassified failures zero. The accepted source head is
`0033_supported_email_machine_intake`, parent exactly `0032_review_runtime_authority`.
Acceptance/closure do not authorize primary deployment or worker activation.
**Slice 6 is NOT STARTED; M4 remains INCOMPLETE** pending its remaining scope and
final M4 acceptance. Next implementation work is M4 Slice 6, to be separately
bounded before implementation. See the latest closure checkpoint in
`CURRENT_STATE.md`; the older checkpoint below is historical and superseded
as to Slice 5 status.

Historical checkpoint (2026-10-27): Slices 1-4 remain ACCEPTED / CLOSED.
The authority repair `0032_review_runtime_authority` is IMPLEMENTED,
INDEPENDENTLY ACCEPTED (Astra PASS), COMMITTED/PUSHED, DEPLOYED,
POST-DEPLOYMENT VERIFIED and CLOSED. Its TEST/PRIMARY target protections,
cached-settings incident prevention and both owner profiles remain accepted.
Historically, the accidental early deployment left primary at 0031 and the
postgres-owner equality proxy blocked review runtime; repair implementation
did not contact primary. Separately authorized deployment and post-verification
passed on 27 October 2026. Primary is now at 0032, still owned by postgres;
the restricted runtime read-only guard smoke passed, with authority/RLS/history
controls and application data unchanged. The incident is resolved. Complete
pre-deployment backup, isolated restore and FORCE-RLS completeness passed;
recovery evidence is retained, but WAL archiving/PITR remains off (snapshot-only).
Slice 5 is PAUSED / READY TO RESUME AS 0033 after repository state-sync closure
and separate implementation authorization. Its partial original tree is preserved.
Slice 6 remains NOT STARTED; M4 remains INCOMPLETE. See
`PRIMARY_AUTHORITY_REMEDIATION.md` and `M4_REVIEW_OPERATIONS.md`.

48. Web Upload

Productionize web upload with:

authentication;
tenant scope;
size limits;
type/content verification;
hashing;
quarantine;
security scanning;
immutable storage;
idempotency.
49. Email Intake

Implement supported AP email intake.

Persist:

InboundMessage
sender
recipient
message ID
thread ID
attachments
timestamps

Prevent repeated processing of the same message/attachment.

50. API Intake

Provide authenticated/idempotent intake for supported integrations.

51. Secure Object Storage

Replace local filesystem as production document storage.

Architecture remains provider-neutral until provider selection.

52. Document Classification

Implement classification of supported document types.

AI may classify, but output is structured and validated.

53. Extraction Pipeline

Move extraction fully into durable background execution.

Support:

DOCUMENT
→ CLASSIFY
→ EXTRACT
→ NORMALIZE
→ VERIFY
→ PROMOTE / REVIEW
54. Recovery

Support:

provider retry;
alternate extraction strategy;
malformed response recovery;
low-confidence review;
unsupported document handling;
missing-information path.
55. Evidence

Capture useful field/line evidence for the workspace.

56. M4 Frontend Slice

Build operational intake UX:

upload;
processing status;
extraction evidence;
review queue;
correction flow.
57. M4 Acceptance Criteria

M4 is complete when supported invoices can enter through web/email/API, survive retries, be stored securely, classified, extracted, normalized and promoted/reviewed without relying on one synchronous HTTP request.

M5 — Vendor Intelligence, Duplicate & Risk Controls
58. Objective

Establish trustworthy vendor identity and major early fraud/duplicate controls.

59. Vendor Domain Expansion

Add supported:

legal identity;
GSTIN;
PAN context;
contacts;
payment terms;
MSE/MSME evidence;
identifiers;
source/version metadata.
60. Vendor Identification

Use trusted identifiers first.

AI may propose ambiguous matches.

Ambiguous identity requires review rather than silent association.

61. Vendor Onboarding

Implement controlled onboarding for unknown vendors.

Sensitive information requires appropriate authority.

62. Trusted Bank Accounts

Implement:

VendorBankAccount
VendorBankChangeRequest

with restricted authority and history.

63. Bank-Change Control

Invoice-provided bank differences produce:

RISK SIGNAL
→ HOLD
→ VERIFICATION
→ AUTHORIZED DECISION

not automatic master-data replacement.

64. Duplicate Detection

Expand deterministic/risk duplicate signals:

document hash;
vendor/invoice number;
GSTIN/invoice number;
IRN where available;
amount/date/vendor;
PO relationships;
near-duplicate signals.
65. Duplicate Disposition

Probable duplicates create evidence-backed hold/decision flow.

Never silently delete source evidence.

66. Risk / Anomaly Foundation

Introduce explainable supported anomaly signals.

Avoid opaque AI fraud scores as the sole decision mechanism.

67. M5 Frontend Slice

Add:

vendor evidence;
duplicate findings;
bank-change warning;
risk/hold decision package.
68. M5 Acceptance Criteria

M5 is complete when the system can reliably identify/propose vendors, detect major duplicate patterns, protect trusted bank information, hold suspicious changes and present evidence-backed human decisions.

M6 — Procurement & Matching Engine
69. Objective

Support serious PO and non-PO invoice processing.

70. Procurement Domain

Implement:

PurchaseOrder
POLine

Receipt / GRN
ReceiptLine

Contract
ContractVersion

as needed for supported V1 scenarios.

71. Procurement Import

Create canonical import interfaces so procurement data can come from:

ERP/accounting connector;
API;
controlled CSV/import path where necessary.
72. PO Classification

Determine:

PO
NON_PO
AMBIGUOUS

with evidence.

73. Two-Way Matching

Implement Invoice ↔ PO matching.

Support:

line identity;
quantity;
price;
tax;
charges;
currency;
tolerance.
74. Three-Way Matching

Implement Invoice ↔ PO ↔ GRN matching.

Support:

partial receipts;
multiple receipts;
partial invoices;
remaining quantity;
remaining value.
75. Tolerances

Use versioned/configured deterministic tolerance policies.

76. Contract Matching

For supported cases, evaluate non-PO/contract-backed invoices against relevant contract terms.

77. Non-PO Processing

Build a legitimate non-PO path using:

contract;
category;
cost context;
vendor history;
policy;
approval requirements.
78. Match Evidence

Persist immutable MatchRun and line-level findings tied to input versions.

79. M6 Frontend Slice

Invoice workspace gains:

PO;
GRN;
contract;
line matching;
variances;
tolerance explanation.
80. M6 Acceptance Criteria

M6 is complete when supported PO invoices can be 2-way/3-way matched with partial scenarios and tolerances, and supported non-PO invoices have a controlled path rather than generic failure.

M7 — India Compliance Engine
81. Objective

Implement versioned deterministic compliance for the explicitly supported Final V1 Indian AP scenarios.

82. Rule Infrastructure

Implement:

ComplianceRule
ComplianceRuleVersion
RuleEvaluation

with:

effective dates;
source references;
evaluator version;
test vectors;
release/review information.
83. GST

Implement supported deterministic:

GST registration checks;
place-of-supply logic;
CGST/SGST/IGST treatment;
arithmetic;
invoice particulars;
mismatch findings.
84. E-Invoice

Implement supported:

applicability;
IRN validation;
evidence consistency;
supplier status/exemption handling.
85. GSTR-2B / IMS / ITC

Implement external source ingestion/reconciliation for the explicitly supported launch path.

Possible results include:

MATCHED
MISSING
MISMATCHED
AMENDED
PENDING
REVIEW_REQUIRED
86. TDS

Implement deterministic supported TDS scenarios using:

effective rule;
transaction classification;
taxable base;
threshold;
cumulative context;
PAN/status;
certificates/exceptions where supported.

AI may assist classification only.

87. MSME / MSE

Implement:

trusted status/evidence;
relevant dates;
effective-dated deadline calculation;
exposure/risk;
payment-priority signal.
88. Compliance Scope Register

For every engine, explicitly document:

SUPPORTED
NOT SUPPORTED
REQUIRES HUMAN REVIEW

Do not claim universal Indian-law coverage.

89. Compliance Test Vectors

Each rule version requires authoritative deterministic test scenarios.

Edge cases must be tested against the intended effective date.

90. M7 Frontend Slice

Workspace and Command Center gain:

GST status;
ITC/2B/IMS status;
e-invoice status;
TDS result;
MSME risk;
evidence/rule explanation.
91. M7 Acceptance Criteria

M7 is complete when supported statutory scenarios are deterministic, effective-dated, evidence-backed, tested and explainable, with uncertainty routed to human review rather than guessed by AI.

M8 — Exception Recovery & Communications
92. Objective

Make the Employee useful when reality is messy.

Bad or incomplete invoices should not simply become FAILED.

93. Exception Taxonomy

Implement first-class categories for supported:

missing information;
vendor ambiguity;
duplicate risk;
PO mismatch;
GRN mismatch;
GST;
TDS;
MSME;
bank change;
approval;
external dependency;
unsupported input.
94. Recovery Strategies

Before escalation, attempt safe applicable recovery:

RETRY
NORMALIZE
CROSS-REFERENCE
FETCH SOURCE
WAIT
REQUEST INFORMATION
ALTERNATE EXTRACTION
95. Decision Packages

Human escalation should contain:

what happened;
why;
evidence;
financial impact;
policy/rule;
what AI already tried;
exact decision required;
recommended next action.
96. Communications

Implement:

Communication
Thread
Draft
Send Decision
Delivery Result
Reply

as the simplest robust model.

97. Communication Policy

Support:

DRAFT_ONLY
HUMAN_APPROVAL_REQUIRED
AUTO_SEND_ALLOWED

for explicit communication classes.

98. Vendor/Internal Replies

Replies should correlate to the relevant:

invoice;
exception;
work item;
communication thread.

A valid reply can resume waiting work.

99. Aging & Escalation

Scheduler handles:

unanswered vendor request;
overdue internal response;
exception aging;
escalation.
100. M8 Frontend Slice

Build:

exception queue;
decision package;
communication thread;
approve/edit/send communication;
waiting status.
101. M8 Acceptance Criteria

M8 is complete when recoverable problems are retried automatically, business ambiguity becomes actionable work rather than generic failure, communication is controlled/audited, and replies can resume the workflow.

M9 — Approval Engine & Segregation of Duties
102. Objective

Replace unsafe direct approval with policy-driven human authority.

103. Approval Domain

Implement:

ApprovalRequest
ApprovalStep
ApprovalDecision
OverrideDecision
104. Approval Package

Approval request binds to:

InvoiceVersion;
current controls;
exceptions;
compliance;
match results;
policy version;
financial impact.
105. Approval Routing

Determine approvers from configured policy.

Inputs may include:

amount;
legal entity;
category;
PO/non-PO;
risk;
exception;
department/cost context.
106. Approval Limits

Enforce authority server-side.

107. Segregation of Duties

Implement relevant restrictions including supported:

PREPARER ≠ APPROVER
BANK CHANGER ≠ BANK APPROVER
BANK APPROVER ≠ PAYMENT AUTHORIZER

according to policy.

108. Delegation

Implement explicit scoped/time-bound delegation.

109. Approval Invalidation

Material authoritative changes supersede stale approvals where required.

110. Overrides

Authorized overrides require reason/evidence/audit.

AI cannot override financial controls.

111. M9 Frontend Slice

Build:

approval queue;
decision package;
approve/reject/request-information;
delegation visibility;
SoD explanation;
approval history.
112. M9 Acceptance Criteria

M9 is complete when no ordinary tenant user can approve merely by being authenticated, approval is version-bound, limits and SoD are enforced, delegation works, and every decision is auditable.

M10 — Accounting Handoff & Integration
113. Objective

Turn approved AP work into reliable accounting-system output.

114. Canonical Accounting Model

Build ERP-neutral:

AccountingPosting
AccountingPostingLine

or the simplest equivalent representation.

115. First Production Connector

Select based on target/pilot customer needs.

Do not choose solely because implementation is easiest.

116. Connector Boundary

Implement:

IntegrationConnection
IntegrationOperation
InboundIntegrationEvent

with secret references and capabilities.

117. Posting Idempotency

Before external posting, persist operation/idempotency state.

Unknown outcome must be reconciled before retry.

118. Accounting Reconciliation

Persist:

INVOICE
↔
ACCOUNTING POSTING

result separately from other reconciliation types.

119. Controlled Fallback

Where appropriate, support a controlled CSV/export path through the same canonical accounting representation.

120. Integration Health

Expose:

connection state;
failures;
aging operations;
reconciliation status.
121. M10 Frontend Slice

Add:

accounting readiness;
posting status;
integration result;
retry/reconciliation status;
integration health.
122. M10 Acceptance Criteria

M10 is complete when an approved supported invoice can produce an idempotent canonical accounting posting, reach the first production integration/fallback path, survive timeout ambiguity and reconcile the external result.

M11 — Payment Readiness & Prioritization
123. Objective

Complete the AP Employee's responsibility up to controlled payment preparation without autonomous funds release.

124. Payment Readiness

Evaluate current:

approval;
accounting state;
compliance;
unresolved holds;
trusted bank status;
due date;
payment terms;
MSME risk.
125. Due Dates

Calculate deterministic due dates from trusted terms and relevant dates.

126. Prioritization

Payment priority may consider:

due date;
overdue state;
MSME deadline;
discount opportunity;
business policy;
critical vendor;
hold/risk.

Priority should be explainable.

127. Payment Proposal

Create version-bound:

PaymentProposal

with:

invoice;
amount;
due date;
bank reference;
priority;
holds;
evidence.

127.1 AP Payment Scenario Engine / Control Twin

Build a bounded, deterministic payment-decision simulation capability on top of authoritative payment-readiness, prioritization, policy and compliance facts.

Support Final V1 scenarios such as:

simulating payment of one or more invoices on a different date;
bounded payment deferral;
bounded cash-preservation targets over a defined period;
comparison of alternative payment timing choices.

Scenario evaluation should calculate supported consequences including:

amount potentially deferred;
affected invoices;
newly overdue invoices;
MSE/MSME or other supported deadline conflicts;
lost early-payment discounts;
payment-policy conflicts;
critical-vendor restrictions;
blocked or unsafe recommendations;
cases requiring human review.

Persist the simplest robust version-aware representation needed for reproducibility, drill-down, evidence and stale-result detection, such as:

PaymentScenario
PaymentScenarioResult

Scenario inputs and results must be tied to the authoritative invoice, policy, compliance and engine versions used for the calculation.

Scenario generation is read-only decision support with respect to real AP financial state. It must not modify invoice payment readiness, approvals, accounting postings, real PaymentProposals or payment state.

The deterministic domain engine owns financial and control calculations. An LLM may later translate authorized natural-language requests into structured scenario parameters or explain deterministic results, but must not invent scenario calculations or authoritative facts.

Scenario access must respect organization and legal-entity scope, RBAC, tenant isolation and applicable data-access authority.

Do not expand Final V1 into general treasury management, general cash-flow forecasting, bank-balance forecasting, autonomous payment scheduling or authorization, supplier-risk prediction or dynamic discount negotiation.

128. Payment Authorization

Actual release of customer funds remains human-authorized.

No Final V1 feature may silently cross this boundary.

129. Payment Reconciliation

Where payment outcome data is available, reconcile payment ↔ invoice separately.

130. M11 Frontend Slice

Build:

payment-ready queue;
holds;
priorities;
proposal details;
MSME urgency;
explanation;
bounded payment-scenario input and results;
scenario consequence summary with invoice-level drill-down;
scenario evidence and stale-result indication.
131. M11 Acceptance Criteria

M11 is complete when the system can determine whether an invoice is safely payment-ready, explain why, prioritize it, prepare a controlled proposal, simulate supported payment-timing scenarios with reproducible invoice-level consequences and evidence, detect stale scenario results, and preserve human payment authorization.

M12 — AP Command Center & Conversational Employee
132. Objective

Turn the accumulated backend capability into the experience of managing an AI Employee rather than operating disconnected invoice forms.

This milestone completes the UX rather than beginning it; frontend slices have already been built throughout earlier milestones.

133. Command Center

Provide operational overview including:

EMPLOYEE STATUS
PROCESSED TODAY
STRAIGHT-THROUGH PROCESSING
NEEDS YOUR ATTENTION
APPROVALS
EXCEPTIONS
COMPLIANCE RISK
PAYMENT READINESS
INTEGRATION HEALTH
RECENT ACTIVITY
134. Attention Queue

Unify human-required work across:

invoice review;
vendor ambiguity;
bank change;
matching;
compliance;
exception;
communication;
approval;
integration failure.
135. Invoice Workspace Completion

Final workspace includes:

DOCUMENTS
AUTHORITATIVE DATA
EXTRACTION / EVIDENCE
VENDOR
PO / GRN / CONTRACT
MATCHING
GST / ITC / E-INVOICE
TDS
MSME
RISK
EXCEPTIONS
COMMUNICATIONS
APPROVALS
ACCOUNTING
PAYMENT READINESS
EMPLOYEE ACTIVITY
AUDIT
136. Persisted Activity Feed

Activity is generated from real persisted work/actions/events.

Never fake “AI thinking” in the UI.

137. Conversational Queries

Users may ask questions such as:

Why is this invoice blocked?

What invoices need my attention?

Why did the Employee flag this duplicate?

What is the GST mismatch?

Which invoices are approaching MSME deadlines?

What did the Employee already try?

Answers must be grounded in authorized persisted data.

138. Conversational Actions

Supported actions use the same registered-action and authorization system as every other interface.

Chat is not a privileged backdoor.

139. Evidence UX

Where extraction evidence supports it, allow users to understand where important invoice facts came from.

140. M12 Acceptance Criteria

M12 is complete when a finance user can operate the Final V1 primarily through the Command Center/attention workflow, understand what the Employee is doing, inspect evidence and safely request supported conversational actions.

M13 — Production Hardening & Launch Qualification
141. Objective

Stop adding broad features.

Make the supported product trustworthy.

142. Security Hardening

Review:

authentication;
RBAC;
tenant isolation;
RLS;
SoD;
bank changes;
secrets;
storage;
APIs;
rate limits;
headers;
CSRF/CORS;
dependency vulnerabilities;
logs;
integration credentials.
143. Concurrency Testing

Test realistic races including:

simultaneous correction;
duplicate approval;
extraction retry;
worker retry;
ERP timeout;
reconciliation;
duplicate intake;
bank change.
144. Failure-Recovery Testing

Test:

API CRASH
WORKER CRASH
AI TIMEOUT
DATABASE RETRY
ERP TIMEOUT
EMAIL FAILURE
STORAGE FAILURE
STALE LEASE
DUPLICATE WEBHOOK
NETWORK INTERRUPTION

No silent financial corruption.

145. Tenant Isolation Testing

Attempt deliberate cross-tenant attacks against:

APIs;
documents;
jobs;
integrations;
frontend read models;
conversational queries.
146. Compliance Verification

Review supported statutory scenarios and test vectors.

Verify rule effective dates and source references.

147. E2E Business Scenario Suite

Create realistic end-to-end scenarios including at minimum:

clean PO invoice

partial GRN invoice

price mismatch

quantity mismatch

valid non-PO invoice

unknown vendor

duplicate invoice

low-quality document

missing information

GST mismatch

2B/IMS mismatch

e-invoice issue

TDS case

MSME deadline risk

bank-change attempt

approval escalation

vendor communication

ERP timeout/recovery

invoice correction after checks

invoice correction after approval

payment-ready invoice
148. Performance

Measure real bottlenecks before introducing infrastructure complexity.

Test:

invoice intake;
extraction concurrency;
queue throughput;
Command Center queries;
large invoice lists;
document access;
integration operations.
149. Observability

Production monitoring must cover:

API;
workers;
scheduler;
jobs;
DB;
storage;
AI providers;
integrations;
authentication;
security anomalies.
150. Backups & Restore

Verify:

automated backups;
secure retention;
actual restore test;
document/database recovery consistency.

A backup that has never been restored is not sufficient proof of recovery.

151. Release Hygiene

Before launch:

remove stale dev-only authority paths;
remove mock production data paths;
remove insecure debug configuration;
verify secrets;
verify migrations;
verify dependency scanning;
verify environment configuration.
152. Final Known-Defect Gate

Target:

Zero known Critical defects.

And:

Zero known High defects affecting financial correctness, tenant isolation, authentication/authorization, approval authority, compliance decisions, bank controls, accounting operations, payment readiness or audit integrity.

Other known defects require explicit disposition before launch.

153. M13 Acceptance Criteria

M13 is complete only when the supported Final V1 scope passes:

SECURITY
FUNCTIONAL
POSTGRESQL
CONCURRENCY
FAILURE RECOVERY
COMPLIANCE
INTEGRATION
FRONTEND
E2E
BACKUP / RESTORE

launch gates.

154. Architecture Milestones vs Feature Milestones

Do not confuse:

FOUNDATION COMPLETE

with:

PRODUCT COMPLETE

For example:

M3 may provide a strong Employee runtime, but it is not valuable enough commercially until AP skills from M4–M11 operate through it.

Likewise, M7 may provide strong compliance engines, but they do not constitute an AI Employee without intake, recovery, approval and handoff.

155. Parallelization Rules

Parallel work is allowed only when dependencies are stable.

Examples:

After M2 stabilizes, parts of:

document UI;
vendor work;
job/runtime work

may overlap.

After procurement data contracts stabilize, frontend matching UX may progress alongside backend matching cases.

After rule infrastructure stabilizes, different compliance engines may be developed independently.

Do not parallelize two implementations that are both redesigning the same core aggregate.

156. Frontend Strategy

Do not wait until M12 to build the frontend.

Frontend evolves with each vertical slice.

Conceptually:

M1 → authenticated shell
M2 → invoice/evidence foundation
M4 → intake/review
M5 → vendor/risk
M6 → matching
M7 → compliance
M8 → exceptions/communications
M9 → approvals
M10 → accounting
M11 → payment readiness
M12 → unified Command Center + conversational layer
157. AI Strategy

Do not maximize AI usage.

Use AI where it adds value.

AI

Use for:

unstructured document understanding;
classification;
bounded ambiguity resolution;
explanation;
communication drafting;
bounded planning;
conversational interpretation.
Deterministic Code

Use for:

money;
taxes;
matching;
thresholds;
due dates;
compliance;
permissions;
policy;
states;
authorization.
158. Autonomy Strategy

Increase autonomy only when the underlying action is safe.

Progression:

OBSERVE
 ↓
RECOMMEND
 ↓
PREPARE
 ↓
EXECUTE LOW-RISK AUTHORIZED ACTION
 ↓
RECOVER AUTOMATICALLY

Consequential actions retain appropriate human authority.

159. Straight-Through Processing

A major product metric is:

Safe Straight-Through Processing Rate

Meaning:

Percentage of supported invoices that reach the appropriate approval/accounting/payment-ready stage without unnecessary human processing.

This metric must never be improved by weakening controls.

160. Human Work Metric

Track human interventions by reason.

Examples:

EXTRACTION
VENDOR
PO/GRN
COMPLIANCE
BANK
APPROVAL
MISSING INFORMATION
SYSTEM FAILURE

This tells us where automation should improve.

161. Reliability Metrics

Track:

processing success;
retry success;
dead-letter rate;
job age;
integration failures;
exception age;
approval age;
communication response time.
162. Quality Metrics

Where practical track:

extraction accuracy;
vendor-match accuracy;
duplicate precision/recall;
match correctness;
compliance test coverage;
human correction frequency.
163. Security Metrics

Track relevant:

authorization denials;
cross-tenant attempts;
sensitive configuration changes;
bank-change attempts;
privileged actions;
integration authentication failures.
164. Scope Discipline

Final V1 explicitly does not require:

autonomous customer-bank fund release;
every Indian ERP;
international compliance;
every industry edge case;
generic multi-agent infrastructure;
other AI Employee products;
native mobile apps;
microservices for their own sake;
custom foundation-model training;
voice AI;
autonomous sensitive vendor/bank-master changes.

Do not allow these to consume the December V1 schedule.

165. ERP Selection Checkpoint

Do not delay connector architecture.

Do delay the final provider-specific implementation decision until enough target/pilot customer information exists.

Before M10 implementation begins, explicitly choose:

FIRST PRODUCTION ACCOUNTING / ERP PATH

and document supported operations.

166. Infrastructure Selection Checkpoint

Before productionizing M1/M4/M13 infrastructure, explicitly choose:

hosting;
OIDC provider;
object storage;
secret management;
encryption/KMS;
monitoring/error tooling;
production deployment architecture.

Architecture remains provider-neutral until then.

167. Compliance Scope Checkpoint

Before each M7 engine is considered complete, define exact supported launch scenarios.

Do not implement an undefined requirement called:

ALL GST

or:

ALL TDS
168. Pilot Readiness Checkpoint

Before onboarding a real pilot customer:

Required minimum foundations include:

AUTHENTICATION
TENANT ISOLATION
SECURE DOCUMENT STORAGE
SECRET MANAGEMENT
AUDIT
BACKUPS
SAFE AI BOUNDARIES
CONTROLLED ACTIONS

plus the exact AP workflow promised to that pilot.

169. Real-Money Boundary

No development milestone automatically authorizes handling real payment release.

Any future expansion beyond payment preparation requires a separate explicit product/security decision.

170. Documentation Updates

After each milestone:

Update:

docs/CURRENT_STATE.md

to reflect actual reality.

Update architecture/security documents only if a genuine architectural decision changed.

Do not rewrite authoritative documents casually after every implementation detail.

171. Git Discipline

Each bounded implementation slice should normally end with:

TEST
↓
REVIEW DIFF
↓
VERIFY NO UNRELATED CHANGES
↓
COMMIT
↓
PUSH

Commit messages should describe actual completed behavior.

Avoid giant unrelated commits.

172. Codex Workflow

For implementation work:

YOU + CHATGPT
      ↓
DEFINE ONE BOUNDED OBJECTIVE
      ↓
SELECT CODEX MODEL + REASONING
      ↓
CODEX READS AUTHORITATIVE DOCS
      ↓
CODEX INSPECTS RELEVANT CODE
      ↓
IMPLEMENT
      ↓
TEST
      ↓
REPORT
      ↓
CHATGPT / USER REVIEW
      ↓
COMMIT

Do not send Codex broad prompts such as:

Build Final V1.

173. Codex Usage Policy

Use the least expensive reasoning/model combination that can safely complete the task.

General direction:

MECHANICAL / SIMPLE
→ cheaper model + Light

NORMAL IMPLEMENTATION
→ appropriate coding model + Medium

DIFFICULT DOMAIN / MIGRATION / DEBUGGING
→ strong model + High

MAJOR ARCHITECTURE / SECURITY / EXTREME DEBUGGING
→ strong model + High or Extra High only when justified

Model choice and reasoning level should be decided independently for each task.

174. Extra High Rule

Do not use Extra High merely because a task is important.

Use it when the reasoning complexity itself justifies the additional usage.

A well-specified important task may still need only Medium or High.

175. Manual Work Rule

Do not spend Codex usage on work we can safely perform directly in this chat, such as:

planning;
ordinary documentation;
product decisions;
straightforward text edits;
interpreting Codex reports.

Reserve Codex for repository work where direct inspection/execution materially helps.

176. Current Starting Point

At roadmap creation time:

FINAL_V1_PRODUCT_SPEC.md      DONE
ARCHITECTURE.md               DONE
SECURITY_AND_AUTHORITY.md     DONE
CURRENT_STATE.md              DONE
IMPLEMENTATION_ROADMAP.md     THIS DOCUMENT

Full-repository audit has already been performed.

No further giant repository audit should be performed before implementation unless repository reality materially changes.

177. First Implementation Milestone

The first coding milestone is:

M0 — Repository & Database Stabilization

This is intentionally narrow.

We do not begin by building GST, PO matching, authentication, Command Center or payment logic.

First establish a reliable repository/database/test baseline.

178. First Implementation Slice

M0 itself should be divided into bounded tasks.

Recommended initial order:

M0.1
Establish exact Git / working-tree / migration state

M0.2
Resolve repository hygiene and sensitive artifacts

M0.3
Fix PostgreSQL application-role privileges repeatably

M0.4
Validate clean migration path and ORM/schema consistency

M0.5
Establish trustworthy test baseline

M0.6
Commit stabilized baseline and update CURRENT_STATE

Do not combine all six into one giant Codex task.

179. Why M0 Comes First

Current known problems include:

dirty working tree;
uncommitted Employee foundation/migration;
ZIP artifacts;
possible sensitive files;
PostgreSQL privilege failures;
migration uncertainty;
stale test/document claims.

Starting architecture migration before stabilizing these creates unnecessary risk.

180. Roadmap Success Condition

This roadmap succeeds if by the end of Final V1 development the repository has moved from:

EARLY AP PROTOTYPE

to:

A COHERENT, SECURE, TESTED,
RECOVERABLE AND COMMERCIALLY
USABLE AI ACCOUNTS PAYABLE EMPLOYEE

without repeatedly rebuilding foundational systems.

181. Final Build Principle

At every implementation decision, ask:

Does this move us toward the locked Final V1 architecture, or merely make the old prototype more elaborate?

Prefer the former.

At every automation decision, ask:

Can this work be automated safely without weakening financial, security or human-authority controls?

If yes, automate it.

If not, produce the best possible evidence-backed human decision package.
