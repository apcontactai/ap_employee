AI Accounts Payable Employee — Final V1 Product Specification

Status: Authoritative Final V1 Product Definition
Target launch: December 2026
Product: AI Accounts Payable Employee
Market focus: Indian businesses
Document purpose: Define exactly what the Final V1 product must become and prevent implementation from drifting into a basic invoice-processing application.

1. Product Mission

The company's long-term mission is:

Build AI employees that perform real business jobs.

The first AI Employee is the AI Accounts Payable Employee.

Final V1 must not be an invoice parser, chatbot, invoice dashboard, LLM wrapper, or collection of disconnected AP utilities.

It must behave as an operational AI employee capable of taking responsibility for a substantial portion of the Accounts Payable job.

The product should receive AP work, understand what needs to happen, perform work it is authorized to perform, use deterministic systems for financial/compliance decisions, recover from routine problems, communicate where permitted, request human decisions where necessary, and maintain a complete evidence-backed history of what happened.

2. Final V1 Product Promise

The product promise is:

Give the AI Employee an invoice, and it takes responsibility for determining what it is, who it belongs to, whether it is legitimate, whether it matches what was ordered and received, whether its tax and compliance treatment is correct, what information is missing, who needs to act, when it needs to be paid, and what should happen next—performing safe routine work itself and bringing humans only the decisions that genuinely require them.

The customer should manage AP.

They should not have to manually perform every AP operation themselves.

3. Primary Product Objective

The primary operational objective is to maximize:

Safe Straight-Through Processing

Meaning:

The percentage of invoices that progress from intake to an approval-ready, accounting-ready, or payment-ready state without unnecessary human processing.

This must never be achieved by weakening controls.

The product optimizes for:

AUTOMATION
+
CORRECTNESS
+
CONTROL
+
EXPLAINABILITY
+
RECOVERABILITY

not automation alone.

4. Core Product Principles
4.1 AI is not financial authority

AI may understand, classify, reason, explain, recommend and plan.

AI does not gain financial authority simply because an LLM is confident.

4.2 Deterministic systems own deterministic financial decisions

Where a result can and should be determined using rules/calculations, deterministic code owns the authoritative calculation.

Examples include:

monetary arithmetic;
tax calculations;
due dates;
approval thresholds;
PO variance calculations;
duplicate hard rules;
permission checks;
state transitions;
matching tolerances;
payment deadlines.
4.3 Humans retain consequential authority

Consequential actions require appropriate human authorization.

Examples include:

final invoice approval where policy requires it;
material policy overrides;
sensitive vendor-master changes;
vendor bank-detail changes;
high-risk compliance decisions;
payment authorization.
4.4 AI extraction is untrusted

AI-extracted information must never silently overwrite authoritative business data.

The system must distinguish:

SOURCE DOCUMENT
AI EXTRACTED DATA
NORMALIZED DATA
VERIFIED/TRUSTED DATA
AUTHORITATIVE BUSINESS DATA

Promotion between trust levels must be explicit and auditable.

4.5 Business problems are not system failures

Missing, ambiguous or inconsistent business information should not automatically produce generic FAILED states.

The system must distinguish:

BUSINESS EXCEPTION
MISSING INFORMATION
HUMAN DECISION REQUIRED
EXTERNAL DEPENDENCY
TEMPORARY SYSTEM FAILURE
PERMANENT TECHNICAL FAILURE
4.6 Every important decision must be explainable

The system should be able to answer:

What happened?

Why did it happen?

Which evidence was used?

Which rule/policy applied?

Was the decision AI-generated, deterministic or human?

Who authorized it?

4.7 Least privilege

Every human, AI Employee and integration receives only the authority necessary for its role.

4.8 Controlled autonomy

The AI Employee must not operate through an unrestricted LLM loop.

It operates through registered, typed, permission-controlled actions.

5. End-to-End AP Lifecycle

The target lifecycle is:

INVOICE / AP DOCUMENT ARRIVES
            ↓
INTAKE
            ↓
DOCUMENT SAFETY + CLASSIFICATION
            ↓
DOCUMENT NORMALIZATION
            ↓
EXTRACTION
            ↓
CONFIDENCE + EVIDENCE
            ↓
VENDOR IDENTIFICATION
            ↓
VENDOR / MASTER-DATA CHECKS
            ↓
DUPLICATE DETECTION
            ↓
PO / NON-PO CLASSIFICATION
            ↓
        ┌───┴────┐
        ↓        ↓
       PO      NON-PO
        ↓        ↓
      PO MATCH   CONTRACT/POLICY
        ↓        ↓
      GRN MATCH  EXPENSE CONTEXT
        └───┬────┘
            ↓
GST / ITC / E-INVOICE CONTROLS
            ↓
TDS CONTROLS
            ↓
MSME/MSE CONTROLS
            ↓
FRAUD / ANOMALY CONTROLS
            ↓
PAYMENT TERMS / DUE DATE
            ↓
POLICY EVALUATION
            ↓
EXCEPTION / RECOVERY ENGINE
            ↓
COMMUNICATION / INFORMATION COLLECTION
            ↓
APPROVAL PACKAGE
            ↓
AUTHORIZED HUMAN APPROVAL
            ↓
ACCOUNTING / ERP HANDOFF
            ↓
PAYMENT PRIORITIZATION
            ↓
PAYMENT-READY
            ↓
AUTHORIZED PAYMENT PROCESS
            ↓
RECONCILIATION
            ↓
COMPLETED

Not every invoice travels through exactly the same branches.

The Employee chooses the appropriate controlled workflow according to invoice type, customer configuration and policy.

6. Intake

Final V1 must support multiple practical invoice-intake methods.

Required
AP Email Inbox

The customer can connect or forward invoices to an AP inbox.

The system must associate:

sender;
recipients;
subject;
body;
attachments;
received timestamp;
message/thread identifiers;
processing history.

Duplicate email delivery must not create duplicate AP work.

Web Upload

Authorized users can upload invoices and supporting documents.

API / Integration Intake

External systems can create AP work through authenticated APIs/integrations.

Desirable after core required intake works

Supplier portal and additional communication channels may be added if implementation time permits, but they are not allowed to destabilize the core V1.

7. Document Intelligence

The system must handle realistic invoice documents rather than only clean digital PDFs.

Required document scenarios include:

digital PDFs;
scanned PDFs;
images;
multi-page invoices;
rotated documents;
low-quality scans;
unusual vendor layouts;
invoices plus supporting documents;
multiple attachments;
non-invoice attachments;
incomplete documents.

The system should classify documents before blindly treating everything as an invoice.

8. Document Security

Uploaded documents are untrusted input.

Final V1 requires appropriate controls including:

file-size limits;
permitted file types;
content/type validation;
malware/security scanning where appropriate;
secure object/document storage;
tenant-isolated access;
controlled document retrieval;
document hashing;
encryption in transit;
encryption at rest where appropriate;
retention/deletion policy;
audit trail.

Production documents must not depend on a developer's local filesystem.

9. Document Identity and Deduplication

Every document should receive a durable identity.

The system should calculate cryptographic content hashes.

Duplicate detection must identify the same document received through different channels.

Example:

vendor email
+
employee upload
+
API submission

must not silently create three independent liabilities.

10. Extraction

Final V1 extraction should understand invoice-level and line-level information.

Potential fields include, where applicable:

Identity
vendor name;
legal name;
vendor GSTIN;
buyer entity;
buyer GSTIN;
invoice number;
invoice date;
document type;
PO/reference numbers.
Financial
currency;
subtotal;
discount;
freight;
other charges;
taxable value;
CGST;
SGST;
IGST;
cess where relevant;
rounding;
total.
Payment
payment terms;
due date;
bank information appearing on the document.
India-specific
HSN/SAC;
IRN;
e-invoice information;
place/supply information where relevant.
Line items
description;
product/service reference;
HSN/SAC where available;
quantity;
unit;
unit price;
discount;
taxable amount;
tax;
line total;
PO-line references where available.
11. Extraction Evidence

Important extracted fields should retain:

raw value
normalized value
confidence
document
page
source text / evidence
location where available
extraction method
model/provider
extraction version
timestamp

Users should eventually be able to inspect why the system believes a field has a particular value.

12. Extraction Recovery

A normal extraction failure must trigger controlled recovery where useful.

Possible sequence:

PRIMARY EXTRACTION
       ↓
problem detected
       ↓
RETRY / ALTERNATIVE STRATEGY
       ↓
normalization
       ↓
cross-reference known vendor / PO / history
       ↓
safe resolution?
   ┌──────┴──────┐
   YES           NO
    ↓             ↓
continue      determine missing/
              ambiguous information
                    ↓
             request information
                    OR
               human review

Technical failure must retain:

failure reason;
attempt history;
provider/model;
retry count;
next retry;
evidence/log reference.

A successfully completed extraction must never later be relabeled as extraction failure merely because downstream workflow processing failed.

13. Vendor Intelligence

Vendor management is a core subsystem.

Vendor profiles should support relevant information such as:

identity;
legal/trading name;
GSTIN;
PAN where required/authorized;
addresses;
contacts;
payment terms;
MSE/MSME status;
trusted bank accounts;
tax/TDS context;
historical invoices;
associated POs/contracts;
usual invoice patterns;
risk indicators;
communication history;
onboarding status.
14. Vendor Identification

The Employee should determine whether an invoice belongs to:

KNOWN VENDOR
POSSIBLE EXISTING VENDOR
NEW VENDOR
AMBIGUOUS VENDOR

Vendor identification may combine:

GSTIN;
trusted identifiers;
exact name;
normalized name;
fuzzy name matching;
address;
bank information;
historical relationship;
PO/contract information.

AI may recommend a vendor match.

High-confidence deterministic identifiers should dominate where available.

15. Vendor Onboarding

Unknown vendors should enter a controlled onboarding process.

The AI Employee may collect and prepare information.

It must not silently create trusted financial master data.

Sensitive fields require appropriate verification/authorization.

16. Bank-Change Protection

A bank-detail change is a high-risk event.

Invoice-provided bank information must not automatically replace trusted vendor-master bank information.

Required flow:

NEW/DIFFERENT BANK DETAILS DETECTED
              ↓
COMPARE TRUSTED MASTER
              ↓
BANK CHANGE ALERT
              ↓
BLOCK PAYMENT READINESS
              ↓
INDEPENDENT VERIFICATION
              ↓
AUTHORIZED HUMAN DECISION
              ↓
UPDATE TRUSTED MASTER IF APPROVED

Risk signals should include combinations such as:

new bank account;
urgent payment;
recently changed vendor information;
unusually high amount;
identity inconsistency;
unusual communication pattern.
17. Duplicate Detection

Duplicate detection must use multiple signals.

Required signals should include, where available:

document hash;
vendor + invoice number;
GSTIN + invoice number;
IRN;
amount/date/vendor;
PO + amount;
near-duplicate invoice numbers;
similarity to previous documents;
same invoice received through different channels.

Results should distinguish:

NO DUPLICATE INDICATOR
POSSIBLE DUPLICATE
PROBABLE DUPLICATE
STRONG/CONFIRMED DUPLICATE

The system must retain the evidence supporting the result.

18. PO / Non-PO Classification

Every relevant invoice should be classified into an appropriate processing path.

PO
NON_PO
AMBIGUOUS

Ambiguous classification must be resolved through evidence, information collection or human review.

19. PO Matching

PO invoices require structured matching.

Final V1 should support:

2-way matching
PURCHASE ORDER
↕
INVOICE
3-way matching
PURCHASE ORDER
↕
GOODS/SERVICE RECEIPT / GRN
↕
INVOICE

Matching should occur at header and line level where data permits.

Compare:

item;
description/reference;
quantity;
unit;
unit price;
discount;
taxable value;
taxes;
total;
freight/charges;
receipt quantity.
20. Matching Tolerances

Customers must be able to configure tolerance policies.

Examples:

price variance %
quantity variance
absolute monetary variance
tax variance
rounding tolerance
freight tolerance

Tolerance rules must be versioned and auditable.

The system must explain:

EXPECTED
ACTUAL
DIFFERENCE
TOLERANCE
RESULT
21. Partial Deliveries and Partial Invoicing

The system must not assume:

one PO = one GRN = one invoice

It must be designed for:

partial receipts;
multiple GRNs;
partial invoicing;
multiple invoices against one PO;
remaining quantities/values.
22. Non-PO Processing

Non-PO invoices are valid business objects, not automatic failures.

The system should evaluate available:

vendor context;
contract;
expense category;
department;
project/cost center;
customer policy;
historical treatment;
approval requirements.

Where information is unavailable, it should request or escalate precisely what is needed.

23. Contract and Policy Matching

The Employee should be able to compare invoices with applicable contracts/policies where the customer supplies them.

Examples:

agreed rates;
billing frequency;
payment terms;
allowed expenses;
maximum values;
contract period;
required references.

Unstructured contracts may use AI for interpretation.

Consequential policy enforcement should be converted into controlled structured decisions wherever practical.

24. Policy Engine

Customer-specific rules must not be buried inside prompts.

Policies require explicit records.

Examples:

approval policy
PO variance policy
vendor policy
bank-change policy
communication policy
payment policy
GST policy
TDS policy
duplicate policy

Each policy evaluation should retain:

policy ID
policy version
effective dates
inputs
result
reason
timestamp
25. India Compliance Architecture

Compliance must be implemented as a versioned, effective-dated rules system.

Never assume today's law/rule/API behavior remains permanent.

Compliance rules should support concepts such as:

rule type
jurisdiction
effective_from
effective_to
version
source/reference
inputs
calculation
decision
explanation

External statutory information must be periodically reviewed and updated.

26. GST Controls

Final V1 must provide meaningful GST invoice controls appropriate to supported customers and invoice scenarios.

Possible controls include:

GSTIN consistency;
tax arithmetic;
CGST/SGST/IGST consistency;
taxable-value reconciliation;
invoice particulars;
supplier/customer GST context;
HSN/SAC consistency where applicable;
place-of-supply logic where relevant;
GST mismatch detection;
ITC-related risk/eligibility workflow.

AI may interpret unstructured context.

Deterministic rules must own authoritative calculations.

27. GSTR-2B / IMS / ITC Reconciliation

Where applicable to the supported customer configuration, Final V1 should reconcile internal invoice records against available GST-side information.

Conceptual states include:

MATCHED
MISSING
MISMATCHED
AMENDED
PENDING
REQUIRES_REVIEW

The system should show:

internal invoice;
corresponding external GST record;
differences;
expected treatment;
required action;
evidence.

This subsystem must remain adaptable as GST systems/processes evolve.

28. E-Invoice Compliance

Where e-invoicing applies, the system should evaluate applicable invoice information and evidence.

Possible checks include:

expected applicability;
IRN;
e-invoice identifiers;
QR-related information;
invoice consistency;
supplier status/exemption where supported.

Applicability logic must be effective-dated and configurable/versioned.

29. TDS Engine

Final V1 must include a deterministic, date-aware TDS decision/calculation engine appropriate to the supported customer scope.

Inputs may include:

transaction/payment nature;
vendor/payee classification;
date;
cumulative amount;
applicable threshold;
PAN/status where required;
certificate/exception information where relevant;
taxable base;
applicable statutory rule.

Outputs should include:

TDS applicable?
applicable rule
rate
base
calculated amount
reason
evidence
rule version

LLM classification must not itself calculate authoritative tax liability.

30. MSME/MSE Compliance

Vendor master must support relevant MSE/MSME information and supporting evidence.

The system should:

identify applicable vendors;
calculate applicable payment deadlines;
monitor invoices approaching deadlines;
flag overdue exposure;
prioritize appropriately;
quantify relevant exposure where supported;
explain the basis.

The dashboard should proactively surface deadline risk.

31. Fraud and Anomaly Controls

Final V1 must include AP risk detection.

Signals may include:

duplicate indicators;
vendor bank change;
new vendor + high value;
unusual amount;
invoice-number anomalies;
identity mismatch;
GST inconsistency;
unusual payment terms;
repeated values immediately below approval thresholds;
unusual PO/invoice combinations;
suspicious historical deviations.

The system must distinguish:

RISK SIGNAL

from:

PROVEN FRAUD

unless evidence actually establishes fraud.

Risk output should include:

signal;
severity;
evidence;
recommended control.
32. Due-Date and Payment-Term Intelligence

The Employee should determine:

invoice due date;
payment terms;
discount opportunities where available;
overdue status;
upcoming deadline;
relevant MSE/MSME constraints;
disputes/holds.
33. Payment Prioritization

The Employee should prepare a payment-ready queue.

Factors may include:

due date;
overdue status;
early-payment discount;
MSE deadline;
approval status;
fraud/compliance hold;
vendor criticality;
disputes;
customer payment policy;
cash constraints where integrated.

Possible output:

PAY_NOW
PAY_THIS_WEEK
SCHEDULED
HOLD
BLOCKED

Every recommendation needs a reason.

33.1 AP Payment Scenario Engine / Control Twin

Final V1 should provide a bounded payment-decision simulation capability that allows authorized users to evaluate the consequences of hypothetical AP payment timing decisions before any real financial action occurs.

The capability is decision support only.

It must not:

release funds;
change actual payment state;
change invoice payment-readiness state merely because a scenario was generated;
modify an approval;
modify an accounting posting;
modify a real PaymentProposal;
bypass a hold, compliance control, policy or authorization requirement;
silently convert a simulated recommendation into an executable payment action.

Supported Final V1 scenarios should include:

simulating payment of one or more invoices on a different date;
evaluating bounded payment deferral;
evaluating a bounded cash-preservation target over a defined period;
comparing the consequences of alternative payment timing choices.

Scenario calculations should use authoritative, version-aware AP facts where applicable, including:

invoice amount;
legal entity;
payment terms;
due date;
overdue status;
early-payment discount and expiry;
MSE/MSME payment deadline;
payment-readiness state;
approval state;
accounting state where relevant;
holds and unresolved exceptions;
fraud/compliance restrictions;
vendor/payment policy;
configured vendor criticality;
other supported deterministic payment constraints.

The deterministic engine should calculate consequences such as:

amount potentially deferred;
affected invoices;
newly overdue invoices;
deadline or compliance conflicts;
lost early-payment discounts;
payment-policy conflicts;
critical-vendor restrictions;
invoices that cannot be safely recommended for the proposed scenario;
cases requiring human review.

Aggregate scenario results must remain drillable to the exact affected invoices, source facts, policy/compliance results and evidence that produced them.

Scenario results must be reproducible and traceable to the authoritative input versions, policy/rule versions and relevant engine versions used for the calculation. A scenario must be identifiable as stale when authoritative inputs on which it depends have changed.

Natural-language interaction may translate an authorized user's request into structured scenario parameters and may explain deterministic results. The LLM must not invent invoice facts, financial calculations, compliance outcomes or policy consequences.

Scenario access must respect organization and legal-entity scope, RBAC, tenant isolation and applicable data-access authority. A scenario may not expose or aggregate invoices the requesting principal is not authorized to access.

Final V1 does not expand this capability into:

general treasury management;
general cash-flow forecasting;
bank-balance forecasting;
autonomous payment scheduling;
autonomous payment authorization;
supplier-risk prediction;
dynamic discount negotiation;
optimization using unsupported or speculative financial assumptions.

The purpose is to answer bounded AP questions such as:

"What happens if we pay Vendor X five days later?"

"How much of this week's payment-ready amount could potentially be deferred without violating the supported configured controls?"

"Preserve approximately Rs. 75 lakh this week and show the AP consequences."

Every scenario recommendation must preserve human consequential authority and provide reasons and evidence.

34. Payment Boundary

Autonomous release of customer funds is not required for Final V1.

V1 may:

determine readiness;
recommend payment timing;
prepare payment proposals;
prepare payment batches/instructions;
integrate with downstream systems where safe.

Actual consequential payment authorization must remain appropriately human-controlled.

35. Approval Engine

Approval must be policy-driven.

Required capabilities:

roles;
approval limits;
amount thresholds;
department-specific approval;
multi-level approval;
multiple approvers where required;
segregation of duties;
delegation;
rejection;
send-back;
comments;
override with reason and authority;
complete approval audit history.

A tenant member is not automatically an approver.

36. Human Decision Packages

When human attention is necessary, the Employee should not merely display an error.

It should prepare:

WHAT HAPPENED
WHY IT MATTERS
EVIDENCE
FINANCIAL IMPACT
APPLICABLE RULE/POLICY
WHAT AI ALREADY DID
EXACT DECISION REQUIRED
RECOMMENDED NEXT ACTION

Example:

PO PRICE VARIANCE

PO price:       ₹480/unit
Invoice price:  ₹490/unit
Variance:       +2.08%
Tolerance:      2.00%

GRN quantity matches.
Duplicate checks passed.
GST checks passed.

Decision required:
Approve variance / reject / request clarification
37. Exception Engine

Exceptions require first-class records.

Each exception should contain:

type;
severity;
status;
source;
evidence;
affected invoice/work item;
financial impact where applicable;
recommended action;
owner;
opened time;
due/escalation time;
resolution;
resolver;
resolution evidence.

Example states:

OPEN
INVESTIGATING
WAITING_FOR_INFORMATION
WAITING_FOR_VENDOR
WAITING_FOR_HUMAN
RESOLVED
DISMISSED
38. Recovery Before Escalation

The Employee should attempt safe recovery before involving humans.

Examples:

retry temporary AI failure;
use alternate extraction strategy;
match vendor through trusted identifiers;
retrieve PO automatically;
retrieve missing GRN;
normalize invoice number;
use known vendor context;
request a missing document;
wait for an external integration;
retry a temporary ERP failure.

Humans should receive genuinely unresolved decisions, not preventable machine failures.

39. Communication Engine

Final V1 should support controlled AP communications.

Examples:

missing PO;
missing supporting document;
unreadable invoice;
discrepancy clarification;
vendor information request;
internal approval reminder;
invoice-status communication.

Each communication should record:

work item
invoice/vendor
recipient
reason
draft/source
authorization mode
actual sent content
timestamp
thread
response

Communication policies should define when:

AI MAY SEND
HUMAN MUST APPROVE
AI MAY ONLY DRAFT
40. AI Employee Runtime

The Employee runtime should use:

EMPLOYEE
    ↓
WORK ITEM
    ↓
PLAN
    ↓
TASK
    ↓
REGISTERED ACTION
    ↓
POLICY/PERMISSION GATE
    ↓
EXECUTION
    ↓
RESULT
    ↓
DECISION
    ↓
CONTINUE / WAIT / ASK / ESCALATE / COMPLETE

It must not be an unrestricted autonomous loop.

41. Registered Actions

Every action available to the Employee should have a formal definition.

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
PREPARE_PAYMENT
RECONCILE_PAYMENT

Each action definition should specify:

inputs;
output schema;
permission;
risk classification;
policy requirements;
preconditions;
handler;
retry policy;
timeout;
idempotency semantics;
audit requirements.
42. Permission Gate

Before executing an action:

ACTION PROPOSED
      ↓
PRECONDITIONS
      ↓
POLICY
      ↓
PERMISSIONS
      ↓
RISK/AUTHORITY
      ↓
AUTHORIZED?
  ┌──────┴──────┐
 YES            NO
  ↓              ↓
EXECUTE       BLOCK /
              REQUEST HUMAN

The LLM cannot override this gate.

43. Planning

AI may assist in choosing the next safe action.

However, deterministic workflow requirements must constrain planning.

The planner cannot skip required controls because an LLM believes an invoice is safe.

44. Version-Aware Work

A historical completed action does not permanently prove that the current invoice version passed that action.

Validation/matching/compliance results must bind to relevant versions or fingerprints of their inputs.

Example:

Invoice V3
Validation against Invoice V2

cannot be treated as current validation.

Human corrections must invalidate/recompute dependent checks where necessary.

45. Work State

The exact final state machine will be defined in architecture, but the work model must represent concepts including:

NEW
WORKING
WAITING_FOR_INFORMATION
WAITING_FOR_VENDOR
WAITING_FOR_HUMAN
WAITING_FOR_APPROVAL
BLOCKED
READY_FOR_ACCOUNTING
READY_FOR_PAYMENT
RECONCILING
COMPLETED
FAILED_TECHNICAL
CANCELLED

Invoice state and Employee work state must not be treated as the same concept.

Their relationship must be explicit.

46. Accounting / ERP Integration

Final V1 must include at least one practical production-grade accounting/ERP integration path selected according to initial target customers.

The core domain must not become tightly coupled to one vendor.

Use:

AP DOMAIN
    ↓
CANONICAL ACCOUNTING MODEL
    ↓
CONNECTOR
    ↓
ACCOUNTING / ERP SYSTEM

A controlled CSV/API fallback may exist where useful.

47. Accounting Handoff

The system should prepare appropriate accounting data such as:

vendor;
invoice;
lines;
taxes;
TDS;
dimensions/cost centers where available;
references;
due date;
supporting evidence.

Accounting posting must be auditable and idempotent.

48. Reconciliation Types

Do not overload one generic “reconciliation.”

The architecture should distinguish:

DOCUMENT ↔ EXTRACTION
INVOICE ↔ VENDOR
INVOICE ↔ PO
INVOICE ↔ GRN
INVOICE ↔ CONTRACT
INVOICE ↔ GST DATA
INVOICE ↔ ACCOUNTING
PAYMENT ↔ INVOICE

Each reconciliation should have structured results.

49. Background Jobs

Production processing must not depend on long-running HTTP requests.

Final V1 requires durable asynchronous/background execution for appropriate work.

Required capabilities:

queue;
workers;
retries;
backoff;
timeout;
job leases;
stale-job recovery;
idempotency;
dead-letter/failure handling;
scheduled jobs;
observability.
50. Concurrency

Important operations must be safe under concurrent execution.

Examples:

duplicate email delivery;
repeated extraction request;
double approval click;
two workers;
repeated integration callback;
network retry;
duplicate reconciliation;
repeated accounting posting.

Use appropriate combinations of:

idempotency keys;
database uniqueness;
row/version locking;
optimistic concurrency;
atomic transactions;
leases;
outbox/event patterns where justified.
51. Authentication

Production V1 requires real authentication.

Development identity headers are not production authentication.

The system should support secure user identity and sessions/tokens appropriate to the chosen deployment architecture.

52. Authorization and RBAC

Required concepts include:

organization membership
role
permission
approval authority
delegation
service/integration identity
AI Employee authority

All authorization is enforced server-side.

Frontend hiding is never considered authorization.

53. Tenant Isolation

Tenant A must never access Tenant B's:

invoices;
vendors;
documents;
extractions;
policies;
users;
approvals;
work items;
communications;
accounting information;
audit data.

Tenant boundaries should be protected by application design, database integrity where appropriate, authorization and automated tests.

54. Segregation of Duties

The authorization system must support separation of incompatible responsibilities.

Examples may include:

sensitive vendor change vs approval;
bank change vs payment authorization;
invoice preparation vs final approval.

Actual customer policy determines the required matrix.

55. Audit Trail

Every material event should answer:

WHO
WHAT
WHEN
WHY
INPUT
OUTPUT
PREVIOUS STATE
NEW STATE
EVIDENCE
POLICY/RULE VERSION
MODEL VERSION where relevant
AUTHORIZATION

Events should distinguish:

AI proposed
deterministic system calculated
policy permitted
human decided
integration executed
56. Audit Integrity

Audit history is financial evidence.

The product must avoid casual mutation/deletion of historical evidence.

Corrections should generally produce new history rather than rewrite old history.

57. Observability

Production V1 requires:

structured logging;
request/work-item correlation IDs;
application error monitoring;
worker health;
queue monitoring;
database health;
integration health;
AI-provider failure metrics;
retry monitoring;
alerts for material failures.
58. Operational Metrics

The product should measure:

invoices received
processing time
straight-through-processing %
human-touch %
extraction recovery rate
duplicate detection
exception rate
exception aging
approval aging
vendor-response aging
GST mismatch rate
MSE deadline risk
integration failure rate
payment-ready aging

These metrics help both the customer and our engineering team.

59. AP Command Center

The main frontend should be an AP operations control center.

It should immediately answer:

What is the AI Employee doing?

What needs my attention?

What is blocked?

What is approaching a deadline?

What financial/compliance risks exist?

Example:

AP EMPLOYEE                         ● WORKING

Today
────────────────────────────────────────────
147 invoices processed
118 required no manual processing
12 waiting for approval
7 waiting for vendor information
4 compliance exceptions
2 high-risk alerts
60. Primary Navigation

Final navigation should likely include:

Overview
Work / Activity
Invoices
Vendors
Approvals
Exceptions
Compliance
Payments
Integrations
Audit
Policies / Settings

Exact information architecture may evolve during UX design.

61. Attention Queue

The highest-value UI is:

Needs your attention

Humans should see only work requiring their involvement.

Each item should state:

issue;
severity;
amount;
deadline;
AI analysis;
evidence;
decision required.
62. Invoice Workspace

The invoice workspace should combine:

DOCUMENT
+
EXTRACTED/TRUSTED DATA
+
CHECKS
+
MATCHING
+
COMPLIANCE
+
EXCEPTIONS
+
COMMUNICATION
+
APPROVAL
+
AI EMPLOYEE ACTIVITY
+
AUDIT TIMELINE

Users should not need ten unrelated pages to understand one invoice.

63. Evidence UX

Where feasible:

Click an extracted value → show where it came from in the invoice.

Click a mismatch → show both compared sources.

Click a compliance result → show rule and calculation.

Click an AI decision → show relevant evidence and resulting controlled action.

64. Employee Activity Feed

The UI should make actual Employee activity visible.

Example:

10:31 Received invoice INV-291
10:31 Classified document
10:32 Identified Shree Components
10:32 Extracted 18 lines
10:32 Matched PO-5518
10:33 Matched GRN-991
10:33 GST checks passed
10:33 TDS evaluated
10:33 Detected quantity variance
10:33 Prepared human decision package
10:34 Waiting for Finance Manager

Every displayed activity must correspond to actual persisted work/events.

No fake “AI is thinking” theatre.

65. Conversational Interaction

The Employee should support useful natural-language interaction over authorized AP data.

Examples:

Why is invoice INV-291 blocked?

Which invoices may breach MSE payment deadlines this week?

What are we waiting for from ABC Ltd?

Show GST mismatches requiring review.

Why did you classify this invoice as non-PO?

What happened to invoice INV-552?

Answers must be grounded in authorized structured data and evidence.

66. Conversational Actions

Users may request actions conversationally.

Example:

Ask the vendor for the missing PO.

This must still produce:

INTENT
↓
REGISTERED ACTION
↓
PERMISSION/POLICY CHECK
↓
EXECUTION

Chat must never bypass the core security/control system.

67. Minimum Manual Work

The desired operating model removes routine human work.

Humans should normally not have to:

manually enter invoice data;
compare ordinary totals;
manually search for known POs;
manually compare GRNs;
manually calculate routine tax treatment;
manually determine ordinary approval routing;
manually monitor every due date;
maintain separate spreadsheet trackers;
repeatedly chase standard missing information.

Humans should focus on:

genuine ambiguity;
material exceptions;
approvals;
policy changes;
sensitive master-data changes;
high-risk decisions.
68. Customer Onboarding

Customer onboarding should configure:

organization/legal entities;
GST registrations;
users;
roles;
approval matrix;
AP inbox;
vendor master;
accounting integration;
PO/GRN sources;
matching tolerances;
payment terms;
compliance configuration;
communication policies;
Employee authority/autonomy.
69. Multi-Entity Foundation

Architecture should not assume one organization always has exactly one legal entity/GST registration.

Support an extensible structure such as:

ORGANIZATION
   ↓
LEGAL ENTITIES
   ↓
REGISTRATIONS / LOCATIONS

Advanced multinational functionality is not required in V1.

70. Data Integrity

Financial values must use exact numeric representations such as Decimal/appropriate database numeric types.

Never use binary floating-point arithmetic for authoritative financial calculations.

Important business records require constraints and integrity protection.

71. Rule Versioning

A result must remain explainable months later.

Therefore:

Invoice evaluated September 2026

must retain the rule/policy version used in September 2026 even if the rule changes later.

72. Model Versioning

AI-produced artifacts should record relevant model/provider/version information where available.

Changing AI providers/models must not destroy historical explainability.

73. Integration Architecture

External systems must communicate through explicit connector interfaces.

An external provider failure should produce an integration failure/retry—not corrupt AP business state.

Integration operations must be idempotent where consequential.

74. Failure Model

Technical failure classes should include concepts such as:

TEMPORARY_PROVIDER_FAILURE
TEMPORARY_INTEGRATION_FAILURE
TIMEOUT
INVALID_EXTERNAL_RESPONSE
STORAGE_FAILURE
DATABASE_FAILURE
PERMANENT_UNSUPPORTED_INPUT

Business exceptions remain separate.

75. Graceful Degradation

If an AI provider is unavailable:

preserve invoice;
preserve document;
queue/retry work;
show operational status;
do not lose work;
do not incorrectly mark business data invalid.

If an ERP is unavailable:

preserve accounting-ready state;
retry safely;
do not duplicate posting.
76. Security Requirements

Final V1 requires at minimum:

production authentication;
server-side authorization;
RBAC;
segregation of duties;
tenant isolation;
secure secret management;
HTTPS/TLS;
secure document storage;
appropriate encryption;
upload security;
rate limiting where appropriate;
secure headers;
dependency/security scanning;
production configuration separation;
audit trail;
backup/recovery;
logging without leaking unnecessary secrets/sensitive information.
77. Secret Handling

Secrets must never be:

committed to Git;
bundled into frontend code;
included in ZIP snapshots;
written to normal logs;
returned through API errors.
78. Backups and Recovery

Before launch:

database backups must exist;
document backups/redundancy must exist;
restore procedure must be documented;
restoration must actually be tested.

A backup that has never been restored is not considered verified.

79. Database Migrations

Production migrations must:

be version-controlled;
be reviewed;
preserve financial evidence;
be tested against PostgreSQL;
avoid silent destructive transformations;
provide deliberate data migrations where necessary.

SQLite-only tests are insufficient evidence for PostgreSQL migrations.

80. Testing Philosophy

Tests verify business behavior and invariants, not merely endpoints.

Testing layers should include:

UNIT
DOMAIN
DATABASE/POSTGRESQL
INTEGRATION
CONCURRENCY
SECURITY
COMPLIANCE
AI CONTRACT
FRONTEND
END-TO-END
FAILURE/RECOVERY
81. Core Acceptance Scenarios

Final V1 should successfully handle a substantial scenario suite.

Required categories include:

Document
clean PDF;
scanned invoice;
rotated invoice;
multi-page invoice;
unusual layout;
low-confidence field;
unreadable field;
non-invoice attachment;
duplicate document.
Vendor
known vendor;
fuzzy vendor match;
unknown vendor;
conflicting vendor identity;
new vendor;
bank-detail change.
Duplicate
exact invoice duplicate;
duplicate through different intake channel;
near duplicate;
similar but legitimate invoices.
PO
clean 2-way match;
clean 3-way match;
price variance within tolerance;
price variance outside tolerance;
quantity variance;
partial GRN;
multiple GRNs;
partial invoice;
missing PO;
invalid PO.
Non-PO
normal non-PO invoice;
contract match;
missing expense context;
policy violation.
GST
correct GST;
arithmetic mismatch;
GSTIN mismatch;
CGST/SGST/IGST inconsistency;
external reconciliation match;
external reconciliation mismatch/missing.
E-Invoice
applicable and valid evidence;
expected evidence missing;
inconsistent e-invoice information;
non-applicable case.
TDS
not applicable;
applicable;
threshold boundary;
cumulative threshold;
rule-effective-date boundary;
missing classification information.
MSME/MSE
non-applicable vendor;
applicable MSE;
approaching deadline;
overdue;
missing vendor status information.
Approval
single approver;
amount threshold;
two-level approval;
rejection;
send-back;
unauthorized approval;
delegated approval;
segregation-of-duties conflict.
Recovery
AI provider timeout;
temporary AI outage;
ERP unavailable;
worker crash;
duplicate job;
network timeout after operation;
retry after failure.
Security
cross-tenant invoice access;
cross-tenant document access;
spoofed identity;
unauthorized approval;
unauthorized policy modification;
chat attempting unauthorized action;
bank-change authorization bypass.
82. Launch Quality Gates

Final V1 does not launch merely because development is “finished.”

Launch requires:

Security
zero known Critical security defects;
zero known High tenant-isolation/authorization defects;
production authentication operational;
RBAC operational;
consequential actions protected.
Financial correctness
zero known Critical/High money-calculation defects;
deterministic financial calculations tested;
no floating-point financial authority.
Workflow
no known Critical/High workflow corruption;
idempotency for consequential operations;
safe retry/recovery;
concurrency tests for critical operations.
Audit
material actions audited;
approval evidence preserved;
AI/deterministic/human decisions distinguishable.
Compliance
supported compliance scope documented;
rules effective-dated/versioned;
critical compliance scenarios tested;
authoritative sources recorded internally for rule maintenance.
Operations
monitoring;
error reporting;
backup;
tested restore;
worker recovery;
deployment process.
Product
command center operational;
attention queue operational;
invoice workspace operational;
real backend data only;
no mock production flows.
83. Explicit Final V1 Non-Goals

To maintain execution discipline, Final V1 does not require:

autonomous release of customer bank funds;
every Indian ERP/accounting platform;
international tax/compliance;
every industry-specific AP edge case;
generic multi-agent infrastructure;
other AI Employee roles;
native mobile applications;
microservices for their own sake;
custom foundation-model training;
voice AI;
fully autonomous sensitive vendor/bank-master changes.

These may be future capabilities.

84. Final V1 Success Criteria

Final V1 succeeds when a real supported Indian business can connect its AP operation and the AI Employee can reliably handle the majority of ordinary invoice-processing work with materially less manual effort while preserving financial control.

The product should demonstrate:

Automation

Routine invoices progress with minimal human intervention.

Intelligence

Messy/unstructured inputs are understood and recovered where possible.

AP depth

The system handles more than extraction:

vendor
duplicate
PO/GRN
non-PO
policy
GST
TDS
MSME
risk
approval
accounting
payment readiness
reconciliation
Control

Humans retain appropriate consequential authority.

Trust

Every important decision has evidence and explanation.

Reliability

Temporary failures do not lose or corrupt work.

Security

Tenants, documents and financial actions are appropriately protected.

Usability

Humans manage exceptions and decisions rather than manually operating the entire AP process.

85. Architectural Decision Rule

When implementation convenience conflicts with this specification:

Do not silently weaken the product specification.

The engineer/Codex must identify the conflict.

Then one of three things happens:

CHANGE IMPLEMENTATION
CHANGE ARCHITECTURE
OR
MAKE AN EXPLICIT PRODUCT DECISION

Codex must not silently redefine Final V1 because a feature is difficult to implement.

86. Source-of-Truth Hierarchy

For future development:

Product truth

FINAL_V1_PRODUCT_SPEC.md

Defines what we are building.

Architecture truth

ARCHITECTURE.md

Defines how the system is intended to work.

Security/authority truth

SECURITY_AND_AUTHORITY.md

Defines who/what may do what.

Current implementation truth

Actual source code + database migrations.

Defines what exists today.

Current progress truth

CURRENT_STATE.md

Defines:

DONE
PARTIAL
BROKEN
MISSING
CURRENT MILESTONE
KNOWN ISSUES
Build-order truth

IMPLEMENTATION_ROADMAP.md

Defines dependency-aware implementation order.

Documentation must never falsely claim a capability exists merely because it is specified here.

87. Definition of “AI Employee”

For this product, an AI Employee is not defined by the presence of an LLM.

The AI Accounts Payable Employee is the combination of:

AI REASONING
+
DETERMINISTIC FINANCIAL ENGINES
+
BUSINESS POLICIES
+
CONTROLLED ACTIONS
+
MEMORY/STATE
+
INTEGRATIONS
+
HUMAN AUTHORITY
+
AUDITABILITY
+
RECOVERY
+
USER EXPERIENCE

The Employee is successful when it performs the AP job, not when it merely produces AI output.

88. Final Product Standard

The internal shorthand may be “beast V1.”

The actual engineering standard is:

A serious, secure, explainable, highly automated and operationally useful AI Accounts Payable Employee that an Indian business can trust with real AP work.

We are deliberately choosing a more ambitious Final V1 instead of shipping a basic invoice-processing demonstration.

Ambition must be matched by:

ARCHITECTURAL DISCIPLINE
TESTING
SECURITY
CONTROLLED AUTHORITY
FINANCIAL CORRECTNESS
AND PRODUCT FOCUS
89. Final Boundary

Final V1 should automate as much AP work as safely practical.

But the product must always prefer:

SAFE ESCALATION

over:

UNSAFE AUTOMATION

and:

EXPLICIT UNCERTAINTY

over:

FALSE CONFIDENCE

The strongest AI Employee is not the one that never asks a human.

It is the one that knows what work it can safely finish itself, what it can recover itself, and exactly when human authority is genuinely required.

Locked Final V1 Statement

Final V1 is an AI Accounts Payable Employee for Indian businesses that operationally owns AP invoice work from intake through document understanding, vendor identification, duplicate detection, PO/non-PO processing, PO/GRN/contract matching, GST/ITC/e-invoice controls, TDS, MSME/MSE compliance, fraud and bank-change controls, exception recovery, communication, policy-driven human approvals, accounting handoff, payment prioritization/readiness and reconciliation, supported by controlled AI actions, deterministic financial engines, strong security, complete auditability, durable background execution and an AP command-center user experience.