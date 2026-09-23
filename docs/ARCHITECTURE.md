AI Accounts Payable Employee — Final V1 Architecture

Status: Authoritative Target Architecture
Target: Final V1 — December 2026
Product: AI Accounts Payable Employee
Architecture style: Modular Monolith
Purpose: Define how the Final V1 product specified in FINAL_V1_PRODUCT_SPEC.md is to be built.

1. Architecture Authority

FINAL_V1_PRODUCT_SPEC.md defines WHAT Final V1 must do.

This document defines HOW Final V1 is intended to work.

The current source code defines what is implemented today. Existing implementation must not silently override the product specification or this architecture.

A capability described here is not considered implemented merely because its model, enum, interface, schema, or placeholder exists.

2. Architectural Objectives

Final V1 architecture must optimize for:

FINANCIAL CORRECTNESS
+
SECURITY
+
CONTROLLED AUTONOMY
+
AUDITABILITY
+
RECOVERABILITY
+
EXPLAINABILITY
+
MAINTAINABILITY
+
DELIVERABILITY

The architecture must be serious enough for real AP operations while remaining practical for a small team building V1.

We will not introduce infrastructure complexity merely because it is theoretically ideal.

3. System Architecture

Final V1 remains a modular monolith.

                 ┌──────────────────────────────┐
                 │      Next.js Frontend        │
                 │      AP Command Center       │
                 └──────────────┬───────────────┘
                                │
                     Authenticated API
                                │
                                ▼
┌──────────────────────────────────────────────────────────────┐
│                 FastAPI Modular Monolith                     │
│                                                              │
│ Identity / RBAC / Tenant Security                            │
│ Documents / Intake                                           │
│ Invoice Domain                                               │
│ Vendor Domain                                                │
│ Procurement / PO / GRN / Contracts                           │
│ Extraction                                                   │
│ AP Controls                                                  │
│ Compliance                                                   │
│ Policy Engine                                                │
│ Employee Runtime                                             │
│ Exceptions                                                   │
│ Approvals                                                    │
│ Communications                                               │
│ Accounting                                                   │
│ Payments                                                     │
│ Integrations                                                 │
│ Jobs                                                         │
│ Audit                                                        │
│ Read Models                                                  │
└──────────────────────────┬───────────────────────────────────┘
                           │
                           ▼
                     PostgreSQL
                           │
              ┌────────────┼─────────────┐
              ▼            ▼             ▼
          API process   Worker(s)     Scheduler
              │            │             │
              └────────────┼─────────────┘
                           │
       ┌───────────────────┼─────────────────────┐
       ▼                   ▼                     ▼
 Document Storage      AI Providers        Integrations
                                           Email / ERP /
                                           GST / etc.

The API, workers and scheduler use the same application/domain modules and database.

4. What We Will NOT Introduce for V1

Unless measured requirements later justify them, Final V1 will not introduce:

microservices;
Kafka;
distributed agent infrastructure;
generic multi-agent frameworks;
infrastructure-heavy event systems;
unnecessary service decomposition.

Redis or another external broker may be introduced later only if PostgreSQL job processing becomes a demonstrated limitation.

5. Core Authority Model

The system has three distinct authorities.

AI Reasoning

AI may perform:

document understanding;
classification;
unstructured interpretation;
vendor-match suggestions;
bounded planning;
exception explanation;
summarization;
communication drafting.

AI does not automatically become business truth.

Deterministic Engines

Deterministic code owns:

financial arithmetic;
tax calculations;
PO/GRN matching;
tolerances;
duplicate hard rules;
deadlines;
compliance rules;
approval thresholds;
policy evaluation;
permissions;
state transitions;
idempotency;
authorization gates.
Human Authority

Authorized humans retain authority over:

consequential approvals;
material ambiguity;
sensitive master-data changes;
vendor bank changes;
policy overrides;
high-risk compliance decisions;
payment authorization.
6. Fundamental AI Trust Boundary

The following invariant is mandatory:

AI extraction is untrusted and may never silently overwrite authoritative invoice or master data.

The trust chain is:

IMMUTABLE SOURCE DOCUMENT
          ↓
AI EXTRACTION CANDIDATE
          ↓
NORMALIZED CANDIDATE
          ↓
DETERMINISTIC / TRUSTED VERIFICATION
          ↓
PROMOTION DECISION
          ↓
AUTHORITATIVE BUSINESS DATA

LLM confidence alone can never authorize promotion.

7. Domain Modules

The backend should be divided into clear domain modules.

Identity

Responsible for:

authentication identity;
organization membership;
roles;
permissions;
service identities;
delegation;
approval authority;
segregation of duties.
Tenancy

Responsible for:

tenant boundaries;
tenant-scoped repositories;
relational tenant integrity;
PostgreSQL RLS defense-in-depth;
cross-tenant protection.
Documents

Responsible for:

intake;
document identity;
quarantine;
validation;
malware/security scanning;
hashing;
storage;
document relationships;
retention;
evidence anchors.
Invoice

Responsible for:

stable Invoice identity;
authoritative invoice versions;
invoice lines;
corrections;
lifecycle;
promotion of trusted facts.
Vendor

Responsible for:

vendor identity;
GST/PAN context;
contacts;
payment terms;
MSE/MSME information;
trusted bank accounts;
onboarding;
sensitive change requests;
vendor history.
Procurement

Responsible for:

purchase orders;
PO lines;
receipts/GRNs;
receipt lines;
contracts;
contract versions;
external procurement revisions.
Extraction

Responsible for:

AI/provider execution;
extraction attempts;
extracted fields;
line extraction;
evidence;
confidence;
normalization;
recovery attempts.
Controls

Responsible for deterministic AP controls including:

validation;
duplicate detection;
PO matching;
GRN matching;
contract matching;
anomaly checks;
financial comparisons.
Policy

Responsible for customer-specific business rules including:

approval policies;
PO tolerances;
vendor policies;
communication policies;
payment policies;
duplicate policies.
Compliance

Responsible for product-maintained statutory rules including:

GST;
ITC/GSTR-2B/IMS;
e-invoice;
TDS;
MSME/MSE.
Approvals

Responsible for:

approval requests;
approval steps;
routing;
limits;
delegation;
segregation of duties;
human decisions;
overrides.
Exceptions

Responsible for:

business ambiguity;
missing information;
risk holds;
discrepancy cases;
recovery;
human decision packages.
Communications

Responsible for:

communication drafts;
send authorization;
vendor/internal threads;
responses;
communication history.
Employee Runtime

Responsible for:

Employee
→ WorkItem
→ Plan
→ Task
→ Controlled Action
→ Result
→ Next Decision
Accounting

Responsible for:

canonical accounting payload;
accounting handoff;
posting status;
accounting reconciliation.
Payments

Responsible for:

payment readiness;
prioritization;
payment proposals;
payment holds;
bounded AP payment-scenario simulation;
deterministic scenario consequence calculation;
scenario staleness and evidence traceability.

The payment-scenario capability is decision support only. Scenario execution must not mutate actual invoice, approval, accounting, payment-readiness or payment-proposal state.

Natural-language requests may be translated into structured scenario parameters, but authoritative financial, policy and compliance consequences are calculated by deterministic domain logic.

Actual funds release remains human-authorized in Final V1.

Integrations

Responsible for:

connector interfaces;
external connections;
normalized inbound events;
external operations;
idempotency;
connector health.
Jobs

Responsible for:

durable background processing;
leases;
retries;
scheduling;
recovery;
dead-letter handling.
Audit

Responsible for immutable evidence of important activity and decisions.

Read Models

Responsible for frontend-optimized projections such as:

Command Center;
attention queue;
invoice workspace;
approvals;
exceptions;
compliance;
payment readiness;
activity feed.
8. Core Data Model

The target domain includes, where appropriate:

Organization
LegalEntity
Registration

User
OrganizationMembership
Role
Permission
Delegation
ServiceIdentity

Employee
APWorkItem
WorkPlanRevision
APTask
EmployeeAction

InboundMessage
Document
DocumentLink

ExtractionRun
ExtractionField
EvidenceAnchor

Invoice
InvoiceVersion
InvoiceLineVersion
FieldPromotion

Vendor
VendorIdentifier
VendorRegistration
VendorContact
VendorBankAccount
VendorBankChangeRequest

PurchaseOrder
POLine
Receipt / GRN
ReceiptLine
Contract
ContractVersion

CheckRun
MatchRun
GSTReconciliation

Policy
PolicyVersion

ComplianceRule
ComplianceRuleVersion
RuleEvaluation

APException

ApprovalRequest
ApprovalStep
ApprovalDecision
OverrideDecision

Communication

AccountingPosting
PaymentProposal
PaymentScenario
PaymentScenarioResult

IntegrationConnection
IntegrationOperation
InboundIntegrationEvent

BackgroundJob

AuditEvent
OutboxEvent

Not every concept must immediately become its own table.

The simplest robust representation should be chosen during each implementation slice.

9. Data Standards

Every tenant-owned record must have:

organization_id

unless a record is deliberately global.

Use:

UUID identifiers;
UTC timestamps;
PostgreSQL NUMERIC / Python Decimal for authoritative money;
row versions on important mutable aggregates;
immutable history for financial facts.

Never use floating-point values for authoritative financial calculations.

10. Invoice Identity vs Invoice Version

Invoice represents the stable business identity.

It contains information such as:

organization;
legal entity;
current authoritative version;
lifecycle;
row version.

Financial invoice facts should not be continuously overwritten on this record.

InvoiceVersion

InvoiceVersion represents an immutable authoritative snapshot.

A version contains relevant header information and relationships.

Corrections create:

Invoice Version N
        ↓
CORRECTION
        ↓
Invoice Version N+1

Version N remains preserved.

InvoiceLineVersion

Line items belong to the relevant authoritative invoice version.

They are not silently rewritten when a correction occurs.

11. Corrections and Invalidation

A human correction creates a new InvoiceVersion.

It records:

actor;
authority;
reason;
evidence;
fields changed;
timestamp.

Dependent results may become stale.

Example:

Invoice V2
   ↓
GST Check
PO Match
Approval

Then:

Invoice corrected → V3

The V2 checks cannot automatically be treated as valid for V3.

Relevant:

checks;
matches;
compliance evaluations;
approvals;
accounting payloads;
payment proposals

must be invalidated/recomputed where their inputs changed.

12. Input Fingerprints

Important evaluations should store an input fingerprint.

The fingerprint may include:

invoice version;
document-set fingerprint;
vendor/master-data version;
PO revision;
GRN revision;
contract version;
legal entity;
registration;
policy version;
compliance-rule version;
deterministic engine version.

A result is current only when its relevant fingerprint matches current inputs.

13. Documents Are Immutable

A stored source document is immutable after successful ingestion.

A replacement scan or additional attachment creates another Document.

Old documents remain evidence.

Documents should contain:

cryptographic hash;
storage reference;
content metadata;
scan/security status;
tenant;
source;
timestamps.
14. Extraction Runs Are Immutable Attempts

An extraction attempt belongs to an immutable document.

Example:

Document A
 ├─ ExtractionRun 1 → provider timeout
 ├─ ExtractionRun 2 → completed, low confidence
 └─ ExtractionRun 3 → completed using recovery strategy

A completed extraction must never later become FAILED because downstream processing failed.

15. Extraction Evidence

Extracted fields should retain:

raw value;
normalized value;
confidence;
page;
evidence/source text;
coordinates where available;
provider/model;
extraction version;
timestamp.

Line extraction should retain equivalent evidence.

16. Field Promotion

Extraction never writes authoritative InvoiceVersion data directly.

Promotion is a separate operation.

Possible evidence for automatic promotion includes:

exact trusted GSTIN match;
trusted vendor master;
trusted PO value;
deterministic arithmetic;
known identifiers;
customer-configured promotion policy.

LLM confidence alone is insufficient.

Ambiguous fields require review.

17. Invoice Lifecycle vs Work Lifecycle

These are separate state machines.

Invoice lifecycle

Represents the business/financial lifecycle.

Architectural direction:

CAPTURED
   ↓
ASSESSING
   ↓
AWAITING_INFORMATION
   ↓
ON_HOLD
   ↓
AWAITING_APPROVAL
   ↓
READY_FOR_ACCOUNTING
   ↓
POSTED_TO_ACCOUNTING
   ↓
READY_FOR_PAYMENT
   ↓
PAYMENT_PROPOSED
   ↓
RECONCILING
   ↓
CLOSED

Not every invoice visits every state.

CANCELLED / VOIDED may exist as controlled terminal outcomes.

Exact late-stage accounting/payment/reconciliation states may be refined when those integrations are implemented.

The architectural invariant is more important than the exact names.

APWorkItem lifecycle

Represents operational responsibility.

Direction:

NEW
 ↓
RUNNING
 ├─ WAITING_FOR_INFORMATION
 ├─ WAITING_FOR_VENDOR
 ├─ WAITING_FOR_HUMAN
 ├─ WAITING_FOR_APPROVAL
 ├─ WAITING_FOR_EXTERNAL_DEPENDENCY
 ├─ BLOCKED
 ├─ COMPLETE
 ├─ FAILED_TECHNICAL
 └─ CANCELLED

A technical failure of a WorkItem does not mean the invoice itself is financially invalid.

18. Employee Runtime

Keep:

Employee
    ↓
WorkItem
    ↓
Plan
    ↓
Task
    ↓
Controlled Action
    ↓
Result
    ↓
Continue / Wait / Ask / Escalate / Complete

But redesign the current prototype implementation.

19. Deterministic Workflow First

The Final V1 Employee is not an unrestricted LLM agent.

Mandatory AP controls come from a deterministic workflow graph.

Example:

invoice requires duplicate check
invoice requires vendor check
invoice requires GST evaluation

AI cannot decide:

“I'll skip GST because this looks fine.”

Mandatory controls are mandatory.

20. Bounded AI Planning

AI planning is useful only when multiple safe/legal next actions exist.

The runtime:

determines mandatory workflow requirements;
determines currently legal actions;
exposes only those actions;
optionally asks AI to classify/rank/propose among them;
validates the proposed plan deterministically;
executes one durable controlled action;
records the result;
determines the next step.

Cycle/retry budgets prevent infinite loops.

21. Registered Actions

Every executable Employee action must be registered in code.

Each definition includes:

action name
version
typed input
typed output
risk class
preconditions
required Employee capability
required human permission if applicable
policy requirements
approval requirements
idempotency semantics
timeout
retry policy
handler
audit requirements

Examples:

CLASSIFY_DOCUMENT
EXTRACT_DOCUMENT
IDENTIFY_VENDOR
CHECK_DUPLICATE
MATCH_PO
MATCH_GRN
CHECK_CONTRACT
CHECK_GST
RECONCILE_GST
CHECK_EINVOICE
CHECK_TDS
CHECK_MSME
CHECK_ANOMALY
REQUEST_INFORMATION
PREPARE_APPROVAL
SEND_AUTHORIZED_COMMUNICATION
PREPARE_ACCOUNTING_POST
PREPARE_PAYMENT_PROPOSAL
22. Action Gate

Every action follows:

PROPOSED ACTION
      ↓
INPUT VALIDATION
      ↓
CURRENT VERSION / PRECONDITIONS
      ↓
EMPLOYEE CAPABILITY
      ↓
TENANT / RBAC
      ↓
POLICY
      ↓
SEGREGATION OF DUTIES
      ↓
HUMAN AUTHORITY IF REQUIRED
      ↓
EXECUTE REGISTERED HANDLER
      ↓
IMMUTABLE RESULT
      ↓
AUDIT

The LLM cannot bypass this process.

23. AI Runtime Restrictions

The LLM does not receive:

arbitrary SQL;
unrestricted shell access;
unrestricted network access;
direct database mutation;
direct ERP mutation;
direct payment authority.

AI uses narrow read capabilities and proposes typed registered actions.

24. Policy Architecture

Customer policies and statutory compliance rules are related but distinct.

Customer Policies

Examples:

approval thresholds;
PO tolerance;
vendor controls;
bank-change policy;
communication policy;
payment policy;
duplicate policy.

Use:

Policy
→ immutable PolicyVersion

Versions have effective dates.

25. Compliance Architecture

Compliance rules are product-maintained deterministic rules.

Use:

ComplianceRule
→ ComplianceRuleVersion
→ RuleEvaluation

Each version should retain:

effective dates;
jurisdiction/context;
authoritative source references;
parameters;
deterministic evaluator version;
review/release information.
26. Compliance Rule Governance

A compliance rule does not change merely because an AI model or developer suggests a new interpretation.

Rule changes require:

AUTHORITATIVE SOURCE
        ↓
RESEARCH / INTERPRETATION
        ↓
IMPLEMENTATION
        ↓
TEST VECTORS
        ↓
REVIEW
        ↓
VERSIONED RELEASE

AI/Codex may assist.

They do not independently become statutory authority.

27. GST Architecture

GST engine should support applicable:

registrations;
supplier/buyer GST context;
place-of-supply;
tax arithmetic;
CGST/SGST/IGST logic;
HSN/SAC controls;
invoice particulars;
mismatch detection.

Calculations are deterministic.

28. ITC / GSTR-2B / IMS

External GST information is imported as its own source data.

Internal invoices are reconciled against it.

Possible results:

MATCHED
MISSING
MISMATCHED
AMENDED
PENDING
REQUIRES_REVIEW

Never overwrite the internal invoice merely to make it match external GST data.

29. E-Invoice

E-invoice evaluation uses effective-dated applicability rules.

Where supported, evaluate:

applicability;
IRN;
QR/evidence;
invoice consistency;
supplier status/exemption.
30. TDS

TDS calculations are deterministic.

Inputs may include:

transaction classification;
vendor/payee status;
date;
threshold;
cumulative amount;
PAN/status;
certificate/exception;
taxable base.

AI may suggest transaction classification.

It cannot calculate authoritative liability by itself.

Cumulative calculations must use transactionally consistent data.

31. MSME/MSE

Use trusted vendor status/evidence.

The engine determines relevant deadlines and risk using effective-dated rules.

Results feed:

exceptions;
alerts;
payment prioritization;
Command Center.
32. Exceptions

Business exceptions are first-class domain objects.

Examples:

MISSING_INFORMATION
DUPLICATE_RISK
PO_MISMATCH
GRN_MISMATCH
GST_EXCEPTION
TDS_EXCEPTION
VENDOR_EXCEPTION
BANK_CHANGE
APPROVAL_EXCEPTION
COMPLIANCE_EXCEPTION

Exceptions contain:

evidence;
severity;
financial impact;
owner;
recommended action;
status;
resolution.
33. Recovery Before Human Escalation

The Employee should first attempt safe recovery.

Examples:

retry temporary AI failure;
alternate extraction;
retrieve PO;
retrieve GRN;
normalize known fields;
request missing information;
wait for external dependency.

Only genuinely unresolved decisions should reach humans.

34. Technical Failure vs Business Exception

Technical failure:

provider unavailable
network timeout
storage error
ERP unavailable
worker crash

Business exception:

missing PO
quantity mismatch
ambiguous vendor
bank change
GST discrepancy

These must never be represented as the same thing.

35. Communications

Communications are controlled actions.

AI may draft.

Sending depends on policy.

Possible modes:

AUTO_SEND_ALLOWED
HUMAN_APPROVAL_REQUIRED
DRAFT_ONLY

Low-risk communication may auto-send only if explicit customer policy allows that class.

Every sent communication is persisted and auditable.

36. Approval Architecture

Use:

ApprovalRequest
      ↓
ApprovalStep(s)
      ↓
ApprovalDecision(s)

Approval is bound to the relevant invoice version and decision package.

Material invoice changes supersede/invalidate stale approvals where necessary.

37. Approval Authority

Approval requires more than tenant membership.

Evaluate:

identity
membership
permission
legal-entity scope
approval limit
delegation
policy
segregation of duties
current invoice version
38. Segregation of Duties

The architecture must support controls such as:

preparer cannot approve their own work where prohibited;
bank changer cannot authorize related payment;
unauthorized vendor changer cannot approve sensitive changes;
delegated authority is explicit and time-bound.
39. Bank-Change Architecture

Invoice bank details are evidence, not trusted vendor-master data.

Flow:

DIFFERENT BANK DETECTED
       ↓
BANK CHANGE REQUEST
       ↓
PAYMENT HOLD
       ↓
INDEPENDENT VERIFICATION
       ↓
AUTHORIZED HUMAN DECISION
       ↓
NEW TRUSTED BANK VERSION

No automatic trusted bank replacement.

40. Background Job Architecture

For V1 use PostgreSQL as the durable queue.

Avoid Redis/Celery initially unless actual requirements justify them.

BackgroundJob should support:

type;
organization;
payload references;
correlation ID;
idempotency key;
status;
attempt count;
run_after;
timeout;
lease owner;
lease expiry;
structured failure;
run history.
41. Job States

Conceptually:

PENDING
RUNNING
RETRY
COMPLETED
DEAD_LETTER
CANCELLED

Workers claim jobs using PostgreSQL locking such as:

SELECT ... FOR UPDATE SKIP LOCKED

where appropriate.

42. Scheduler

The scheduler handles:

stale lease recovery;
deadline checks;
approval reminders;
vendor reminders;
MSME/MSE deadline monitoring;
scheduled reconciliation;
integration polling where required.

Only one scheduler instance should own a given scheduled responsibility at a time through appropriate locking.

43. Retry Architecture

Temporary failures receive bounded retries with backoff.

Unknown external outcomes must never be blindly repeated.

Example:

POST ERP
   ↓
TIMEOUT
   ↓
UNKNOWN WHETHER ERP ACCEPTED IT
   ↓
QUERY BY IDEMPOTENCY/EXTERNAL KEY
   ↓
RECONCILE

not:

TIMEOUT → POST AGAIN
44. Idempotency

Important operations require explicit idempotency.

Examples:

invoice intake;
extraction;
communication sending;
approval submission;
ERP posting;
payment proposal export;
external callbacks.
45. Concurrency

Use appropriate combinations of:

row versions;
optimistic concurrency;
SELECT FOR UPDATE;
unique constraints;
idempotency keys;
job leases;
atomic transactions.

Frontend mutations should use version-aware commands such as ETags/If-Match where appropriate.

46. Transaction Boundaries

Services should not casually commit halfway through one business operation.

Important use cases should define transaction boundaries.

Examples:

Human correction
lock current invoice
verify row version
create InvoiceVersion
invalidate dependent results
audit
create outbox/jobs
COMMIT
Approval
lock ApprovalRequest + Invoice
verify version
verify authority / SoD
append decision
evaluate completion
transition if appropriate
audit
outbox
COMMIT
47. Transactional Outbox

Material domain transactions write an OutboxEvent atomically with the business change.

Workers process outbox events after commit.

This prevents:

DB COMMITTED
BUT
JOB/EVENT LOST
48. Integration Architecture

Core AP logic must remain provider-neutral.

AP DOMAIN
     ↓
CANONICAL MODEL
     ↓
CONNECTOR INTERFACE
     ↓
TALLY / ZOHO / ERP / EMAIL / GST / OTHER

The first production accounting connector will be selected based on target/pilot customer requirements.

49. Integration Records

Use concepts such as:

IntegrationConnection
IntegrationOperation
InboundIntegrationEvent

An IntegrationOperation retains:

payload fingerprint;
idempotency key;
attempts;
external ID;
result;
timestamps.
50. Connector Authority

Connectors do not directly mutate arbitrary core business state.

They submit normalized commands/events through the same domain rules used by first-party operations.

51. Authentication

Production V1 uses real authentication.

The implemented provider-neutral boundary uses OIDC Authorization Code + PKCE
with state and nonce validation for browser login, opaque server-managed browser
sessions with CSRF protection, and independently validated OIDC bearer tokens.
Validated issuer/subject pairs map exactly to existing local users before
membership and authorization are evaluated.

The development `X-User-ID` adapter is explicitly gated to development/testing
and cannot establish production authority. The production identity provider is
still a deployment choice and must be configured and validated before launch.

52. Session/API Security

Expected architecture:

USER
 ↓
OIDC LOGIN
 ↓
SECURE SESSION / TOKEN
 ↓
BACKEND TOKEN VALIDATION
 ↓
SERVER-SIDE MEMBERSHIP
 ↓
AUTHORIZATION

Organization/user IDs supplied by the browser are never treated as proof of identity.

The frontend bootstraps from authenticated `/me` data. When exactly one active
organization membership is selected, a bound client derives the organization
route prefix and the single `X-Organization-ID` context header from that same
membership and rejects caller-supplied authority headers. The backend remains
the authority boundary and revalidates active membership, RBAC and tenant
context for every protected organization request. Duplicate raw authority
headers fail closed before authority is established.

53. RBAC

Permissions should be explicit.

Examples:

invoice.read
invoice.correct
vendor.read
vendor.propose_change
vendor.approve_bank_change
approval.decide
payment.prepare
payment.authorize
policy.manage
audit.read
integration.manage

Exact permission set will evolve.

54. Tenant Security

Use defense in depth:

AUTHENTICATION
+
SERVER AUTHORIZATION
+
TENANT-SCOPED REPOSITORIES
+
RELATIONAL TENANT INTEGRITY
+
POSTGRESQL RLS
+
CROSS-TENANT TESTS

RLS is not the sole security mechanism.

55. PostgreSQL RLS

RLS should be evaluated/implemented as defense-in-depth for tenant-owned production data.

Use transaction-local tenant context.

Application DB roles must not accidentally possess BYPASSRLS.

RLS behavior must be tested against PostgreSQL.

56. Secure Document Storage

Production documents should use secure object storage.

Architecture remains provider-neutral until infrastructure selection.

Required capabilities include:

encryption;
tenant-controlled access;
short-lived signed access where appropriate;
retention;
hashes;
backup/durability;
security scanning workflow.
57. Secrets

Secrets belong in a managed secret system/environment appropriate to deployment.

Database records should contain secret references where practical.

Secrets must not appear in:

Git;
frontend bundles;
logs;
ZIP snapshots;
API errors.
58. Audit Events

Important audit events are append-only.

Record:

actor type;
actor ID;
action;
entity;
correlation ID;
causation ID;
prior/new state where relevant;
evidence;
policy/rule version;
AI model/action version where relevant;
authorization result;
timestamp.

Actor types include:

HUMAN
AI_EMPLOYEE
DETERMINISTIC_ENGINE
INTEGRATION
SYSTEM
59. Audit Integrity

Normal application operations must not update/delete audit history.

Database permissions and append-only enforcement should protect evidence.

Cryptographic daily audit anchoring into immutable external storage is desirable hardening but does not block earlier core V1 milestones unless required by a customer/security requirement.

60. Observability

Final V1 needs:

structured logs;
correlation IDs;
tracing;
error monitoring;
queue health;
worker health;
database health;
integration health;
AI-provider health;
alerts.

Sensitive financial information and secrets must be appropriately redacted.

61. Command Center Architecture

The frontend should consume backend read models designed for AP operations.

Do not reconstruct business state from a generic invoice list.

Read models should support:

Command Center overview
Attention queue
Activity queue
Invoice workspace
Approval queue
Exception queue
Compliance queue
Payment-readiness queue
Audit timeline
Integration health
62. Invoice Workspace

One invoice workspace should expose:

DOCUMENT
AUTHORITATIVE INVOICE
EXTRACTION CANDIDATES
FIELD EVIDENCE
MATCHES
CONTROLS
COMPLIANCE
EXCEPTIONS
COMMUNICATION
APPROVALS
EMPLOYEE ACTIVITY
AUDIT
63. Frontend Mutations

Frontend commands should be typed and version-aware.

Long-running operations return accepted work/action identifiers rather than holding HTTP connections open.

Use server updates through an appropriate mechanism such as:

SSE
+
polling fallback

for V1.

WebSockets are unnecessary unless later requirements justify them.

64. Frontend Security

Frontend must not own:

authorization rules;
financial calculations;
workflow rules;
policy rules;
tenant authority.

Those remain server-side.

65. Conversational AI

Users may ask the Employee questions over authorized AP information.

AI receives only data the requesting identity is authorized to access.

Answers should be grounded in persisted AP data/evidence.

66. Conversational Actions

A chat request never bypasses normal authority.

USER REQUEST
     ↓
AI INTERPRETATION
     ↓
REGISTERED ACTION
     ↓
NORMAL ACTION GATE
     ↓
AUTHORIZED?
     ↓
EXECUTE / REFUSE / REQUEST APPROVAL
67. Accounting

The AP domain produces a canonical accounting representation.

The connector translates that representation for the selected accounting/ERP platform.

Posting is:

idempotent;
auditable;
recoverable;
reconcilable.
68. Payment Architecture

The system may:

determine payment readiness;
prioritize invoices;
create payment proposals;
prepare controlled exports/instructions.

Actual release of funds remains human-authorized in Final V1.

69. Reconciliation Architecture

Different reconciliations remain explicit:

DOCUMENT ↔ EXTRACTION
INVOICE ↔ VENDOR
INVOICE ↔ PO
INVOICE ↔ GRN
INVOICE ↔ CONTRACT
INVOICE ↔ GST
INVOICE ↔ ACCOUNTING
PAYMENT ↔ INVOICE

Do not hide these inside one generic mutable reconciliation JSON blob.

70. Implementation Strategy

This architecture must not be implemented by creating every possible model/table first.

Implementation proceeds through dependency-aware vertical slices.

Example:

AUTH + TENANT FOUNDATION
        ↓
DOCUMENT INGESTION
        ↓
VERSIONED INVOICE + EXTRACTION
        ↓
CONTROLLED EMPLOYEE RUNTIME
        ↓
VENDOR / DUPLICATE
        ↓
PO / GRN
        ↓
COMPLIANCE
        ↓
APPROVAL
        ↓
ACCOUNTING / PAYMENT READINESS

Each slice includes:

DOMAIN
DATABASE
SERVICE
API/JOB
SECURITY
AUDIT
TESTS
FRONTEND where relevant

before being considered complete.

71. No Empty-Scaffolding Progress

The existence of:

model
enum
migration
route
service
UI component

does not make a capability DONE.

A capability is complete only when its end-to-end behavior works, is secured, tested and integrated according to its acceptance criteria.

72. Migration Strategy From Current Prototype

Do not destroy current records as a shortcut.

Where architecture changes:

introduce new structure
        ↓
backfill safely
        ↓
preserve old evidence
        ↓
migrate behavior
        ↓
verify
        ↓
retire legacy path

The existing invoice status enum should not be endlessly expanded.

Move deliberately toward the new lifecycle model.

73. Current Employee Architecture

The existing Employee/WorkItem/Task/Action code is a prototype foundation.

Keep the concept.

Do not preserve broken implementation merely to avoid refactoring.

Known issues from the repository audit—including action gating, failed-task recovery, planner behavior, stale historical actions and split invoice/work-item state—must be corrected as part of the new runtime.

74. Current Extraction Architecture

Keep:

Extraction separate from authoritative invoice data.

Replace/refactor:

mutable extraction failure semantics;
synchronous long-running request dependence;
lack of line/evidence depth;
lack of robust recovery;
missing input fingerprints.
75. Current Workflow Architecture

The existing legacy invoice state machine is not the Final V1 architecture.

Do not spend months perfecting the old state machine.

Migrate deliberately to the authoritative domain/work model defined here.

76. Current Frontend

The current mock/localStorage dashboard is not a production foundation for product behavior.

Visual components may be reused where useful.

Business state must come from authenticated backend read models.

77. Compliance Scope

Final V1 includes:

GST
ITC / GSTR-2B / IMS
E-INVOICE
TDS
MSME/MSE

But we must explicitly define and test the statutory scenarios supported at launch.

We will not market Final V1 as automatically covering every possible interpretation and edge case of Indian law.

78. Compliance Maintenance Ownership

Our product organization owns compliance-rule maintenance.

AI/Codex may assist:

research;
implementation;
test generation;
comparison.

But authoritative rule releases require human review and source verification.

79. ERP Decision

The architecture remains ERP-neutral until target/pilot customer requirements determine the first production connector.

Do not prematurely hard-code the core product around one ERP.

80. Infrastructure Provider Decision

The architecture remains provider-neutral for:

hosting;
OIDC;
object storage;
KMS/encryption;
secrets;
monitoring.

Concrete providers are selected during the relevant platform milestone.

81. Communication Default

AI may draft communications.

Automatic sending is permitted only for explicitly configured low-risk communication classes.

Otherwise human approval is required.

82. Duplicate / Rejected Invoice Disposition

Duplicate, rejected and suspicious invoices are not deleted.

They retain:

source document;
evidence;
decision;
actor;
history.

They move through explicit hold/disposition/resolution workflows.

83. Core Architectural Invariants

These invariants must not be silently weakened.

Invariant 1

AI extraction is untrusted.

Invariant 2

LLM confidence alone cannot promote authoritative financial/master data.

Invariant 3

The LLM cannot bypass permissions, policies, deterministic controls or human authority.

Invariant 4

Consequential financial actions require appropriate authorization.

Invariant 5

Financial calculations are deterministic.

Invariant 6

Business ambiguity is not generic technical failure.

Invariant 7

Historical financial evidence is preserved.

Invariant 8

Changes invalidate stale dependent decisions.

Invariant 9

Tenant isolation is enforced server-side and defense-in-depth.

Invariant 10

External retries cannot blindly duplicate consequential operations.

Invariant 11

Sensitive vendor bank changes require independent verification.

Invariant 12

Actual payment release remains human-authorized in Final V1.

Invariant 13

Compliance rules are effective-dated, versioned and evidence-backed.

Invariant 14

Employee autonomy exists only through registered controlled actions.

Invariant 15

No capability is considered implemented merely because scaffolding exists.

84. Architecture Change Rule

If implementation reveals that this architecture cannot satisfy an important requirement efficiently:

Do not silently work around the architecture.

Raise an explicit architectural decision.

Then choose:

CHANGE IMPLEMENTATION
CHANGE ARCHITECTURE
CHANGE PRODUCT REQUIREMENT

with the reason recorded.

85. Final Architecture Standard

The architecture exists to support one outcome:

A secure, explainable, recoverable and highly automated AI Accounts Payable Employee capable of performing meaningful real-world AP work for Indian businesses while retaining deterministic financial correctness and appropriate human authority.

We are not optimizing for the smallest possible prototype.

We are also not building enterprise infrastructure for its own sake.

We are building the simplest architecture capable of safely delivering the Final V1 product specification.
