# Architecture Baseline

## Purpose

This document defines the technical direction for the AI Accounts Payable Employee.

The product progressively performs real AP work within business rules, permissions, human-approval boundaries, and an auditable workflow.

It is not an invoice OCR product, chatbot, payment application, accounting-system replacement, or generic agent platform.

Future work must remain incremental and consistent with the product and safety decisions documented in this repository.

## Technology Direction

| Area             | Direction                                                                                                           |
| ---------------- | ------------------------------------------------------------------------------------------------------------------- |
| Backend          | Python with FastAPI                                                                                                 |
| Database         | PostgreSQL with SQLAlchemy and Alembic                                                                              |
| Frontend         | Next.js with TypeScript and Tailwind CSS                                                                            |
| Testing          | pytest for backend                                                                                                  |
| Background work  | Simple Python-based worker/job system only when a concrete requirement arises                                       |
| Document storage | Storage abstraction with local filesystem adapter for development and S3-compatible/equivalent object storage later |
| AI               | Application-level extraction service with provider abstraction; Gemini is the current provider                      |

The project begins as a modular monolith.

Do not introduce Redis, Kafka, Celery, Kubernetes, microservices, or comparable infrastructure without a concrete requirement.

Production hosting, deployment, authentication, object storage, accounting integrations, scaling architecture, and final infrastructure remain intentionally undecided.

## High-Level Architecture

```text
External inputs
    ↓
Intake layer
    ↓
Document storage
    ↓
Invoice record
    ↓
AI extraction / understanding
    ↓
Deterministic validation
    ↓
AP workflow / state machine
    ↓
Human review / approval / exception handling
    ↓
Future accounting integrations
    ↓
Audit trail
```

The frontend communicates with the backend only through explicit APIs.

The backend owns:

* Business rules
* Workflow state
* Permissions
* Validation
* AI orchestration
* Integrations
* Audit events
* Authoritative financial/business behavior

The frontend must not contain authoritative financial or business rules.

## Conceptual Backend Boundaries

The main conceptual boundaries are:

* `api` — HTTP request handling and response contracts
* `domain` — AP entities and business concepts
* `services` — application use cases and orchestration
* `repositories` — persistence boundaries where needed
* `integrations` — external-system adapters
* `ai` — provider abstraction and extraction services
* `workflow` — state transitions, approvals, tasks, and exceptions
* `rules` — deterministic company policy evaluation
* `audit` — audit-event recording and retrieval
* `storage` — document storage abstraction

These are conceptual boundaries rather than a requirement to create a large number of folders or abstractions.

Prefer a simpler structure when it is sufficient.

## Core Domain Model

The conceptual model includes:

| Entity                | Responsibility                                            |
| --------------------- | --------------------------------------------------------- |
| Organization          | Tenant/company identity and owner of business records     |
| User                  | Human operating within an organization                    |
| Role / Permission     | Server-enforced authorization                             |
| Vendor                | Supplier identity and metadata                            |
| Invoice               | AP business record and workflow subject                   |
| InvoiceDocument       | Uploaded/received document metadata and storage reference |
| InvoiceLineItem       | Structured invoice line information                       |
| PurchaseOrder         | Future PO matching source                                 |
| Receipt / GRN         | Future receipt matching source                            |
| ApprovalRule          | Company-defined approval routing logic                    |
| ApprovalRequest       | Concrete approval instance                                |
| WorkflowTask          | Work assigned to the AI employee or human                 |
| Exception             | Problem requiring resolution or escalation                |
| AuditEvent            | Important action, decision, or state-change history       |
| IntegrationConnection | Authorized external-system connection metadata            |
| AIExtraction          | Persisted AI extraction result and provenance             |

The current implementation deliberately uses a smaller subset of this conceptual model.

Do not prematurely add entities or abstractions without a concrete requirement.

## Multi-Tenancy and Authorization

Tenant ownership is explicit.

Organizations own business records including vendors, invoices, documents, extraction records, validation results, workflow-related records, and audit events.

The exact production isolation strategy may evolve, but organization ownership must consistently be respected by:

* Database queries
* API operations
* Background jobs
* Storage references
* AI extraction records
* Audit records
* Future integrations

Authorization is enforced on the server.

Users, roles, and permissions must not be reduced to a hard-coded single-user assumption.

## V1 Invoice Lifecycle

The implemented V1 lifecycle is:

```text
RECEIVED
    ↓
PROCESSING
    ├──→ NEEDS_REVIEW
    ├──→ READY_FOR_APPROVAL
    ├──→ EXCEPTION
    └──→ VALIDATION_REQUIRED   [legacy]
                                  ↓
                              VALIDATED [legacy]
                                  ↓
                         READY_FOR_APPROVAL

NEEDS_REVIEW
    ├──→ PROCESSING
    ├──→ READY_FOR_APPROVAL
    └──→ EXCEPTION

EXCEPTION
    ├──→ PROCESSING
    └──→ NEEDS_REVIEW

READY_FOR_APPROVAL
    ├──→ APPROVED
    └──→ EXCEPTION

APPROVED
    ↓
COMPLETED
```

`COMPLETED` is terminal for the current V1 workflow.

The meaning of each current state is:

* `RECEIVED` — invoice exists in the system.
* `PROCESSING` — the AI employee is working on it.
* `NEEDS_REVIEW` — the invoice is understood but a business/data issue requires human attention.
* `READY_FOR_APPROVAL` — automated checks passed and explicit human approval is required.
* `APPROVED` — an authorized human approved the invoice.
* `COMPLETED` — V1 AP processing is complete.
* `EXCEPTION` — an operational/processing issue prevents safe continuation.
* `VALIDATION_REQUIRED` / `VALIDATED` — legacy compatibility states retained for the original validation workflow.

`NEEDS_REVIEW` and `EXCEPTION` are deliberately different.

`NEEDS_REVIEW` means the invoice is sufficiently understood but requires human attention because of a business/data issue.

`EXCEPTION` means an operational or processing problem prevents safe continuation.

The backend controls all state transitions. The frontend cannot arbitrarily assign invoice statuses.

## Workflow Service

The current implementation contains a centralized workflow service.

The workflow service supports:

* Processing
* Moving an invoice to human review
* Preparing an invoice for approval
* Human approval
* Completion
* Exception creation
* Exception restart

The transition map is centralized in the invoice-status service.

Workflow actions record audit events.

Invalid transitions are rejected by the backend and exposed by the API as conflict responses rather than silently changing state.

## Readiness for Approval

An invoice cannot simply be marked ready because an API caller requests it.

The readiness operation:

1. Verifies the invoice and tenant.
2. Checks that the current invoice state allows the operation.
3. Checks the latest extraction safety state when extraction exists.
4. Runs deterministic invoice validation.
5. Persists the validation result.
6. Records the validation audit event.
7. Moves the invoice to:

   * `READY_FOR_APPROVAL` when checks pass
   * `NEEDS_REVIEW` when validation fails

Legacy `VALIDATED` records remain supported.

This prevents AI extraction output from becoming an approval decision by itself.

## Approval and Completion

Approval is explicitly human-controlled.

An invoice may only move from:

```text
READY_FOR_APPROVAL → APPROVED
```

through the approval workflow.

Completion may only occur from:

```text
APPROVED → COMPLETED
```

Completion represents completion of V1 AP processing.

It does **not** mean:

* Payment was released
* Payment was made
* Accounting was posted
* Tally was updated
* Zoho Books was updated

Those capabilities belong to later integrations.

## Exception Handling

Operational failures may move an invoice into `EXCEPTION`.

Examples include:

* Extraction failure
* Processing failure
* Other operational problems preventing safe continuation

Exceptions can be restarted into processing or moved to review where the controlled transition allows it.

Exception operations record the reason and audit history.

## Document, AI, and Validation Architecture

Documents are stored through the storage abstraction.

Development uses local filesystem storage.

Production storage will use an object-storage provider selected later.

PostgreSQL stores document metadata and relationships rather than large binary invoice files.

The implemented invoice-understanding flow is:

```text
InvoiceDocument
    ↓
Extraction Service
    ↓
Gemini Provider
    ↓
Structured Candidate Data
    ↓
Extraction Validation
    ↓
Persisted AIExtraction
    ↓
Invoice / Business Validation
    ↓
Workflow Decision
```

The current provider is Gemini through the Google Gen AI SDK.

The application communicates with the provider through an application service boundary so the AP domain is not directly coupled to a single provider.

## AI Trust Boundary

The LLM is treated as an **untrusted extraction component**.

It is not the authority for:

* Approval
* Payment
* Accounting decisions
* Vendor creation
* Business policy
* Financial correctness

The extraction prompt explicitly prevents guessing and business decisions.

AI output is parsed into the expected structured format and checked deterministically.

The current extraction validation checks:

* Required vendor name
* Required invoice number
* Required invoice date
* ISO date format
* Three-letter currency code
* Required non-negative decimal total
* Optional subtotal and tax as valid decimal values
* Subtotal + tax = total when all required components are available
* Missing amount-component warnings where appropriate

Extraction validation and invoice/business validation are separate concepts and must remain separate.

### Extraction Validation

Extraction validation determines whether the AI-produced candidate is structurally trustworthy.

### Invoice Validation

Invoice validation evaluates the invoice as a business record and includes checks such as:

* Organization/vendor consistency
* Invoice number/date/currency
* Monetary validity
* Amount consistency
* Duplicate invoice detection

Do not collapse these into one generic validator.

## Extraction Failure Handling

The extraction service:

1. Verifies the invoice and document.
2. Starts processing when the invoice is in a compatible state.
3. Calls the configured extraction provider.
4. Persists the extraction result and provenance.
5. Applies extraction validation.
6. Moves invalid extraction results to `NEEDS_REVIEW`.
7. Persists failed extraction attempts.
8. Moves operational extraction failures to `EXCEPTION`.

The extraction service does not automatically copy Gemini's output into the trusted invoice accounting fields.

This is intentional.

## AI Extraction Provenance

Each persisted extraction records, where available:

* Provider
* Model name
* Processing status
* Execution timestamps
* Invoice reference
* Source document reference
* Structured extracted data
* Validation metadata
* Provider metadata
* Failure information

The application currently uses retries for transient provider failures.

Do not rely solely on an LLM confidence score.

Use deterministic checks wherever possible and route uncertain or contradictory results into the controlled workflow.

## Rules Engine

Company-specific AP rules are separate from AI prompts.

Examples include:

* Approval thresholds
* Required PO policies
* Department routing
* Vendor restrictions
* Duplicate rules
* Escalation timing
* Exception policies

Rules should be explicit, testable, and deterministic wherever possible.

Important financial policy must not exist only inside a natural-language prompt.

## Human-in-the-Loop

Authorized humans may eventually:

* Correct extracted invoice data
* Resolve exceptions
* Approve or reject invoices
* Review unusual transactions
* Override controlled decisions where permitted

Consequential financial actions require appropriate authorization.

V1 does not autonomously release payments or perform accounting postings.

## Auditability

Audit logging is a core backend concern.

Important events include:

* Invoice received
* Document processed
* Extraction started
* Extraction completed
* Extraction failed
* Validation executed
* Validation failed
* Duplicate detected
* Workflow transition
* Approval
* Completion
* Exception
* Exception restart
* Future human corrections
* Future approval requests
* Future accounting exports/posting

Audit events use the existing `occurred_at` field for event time.

Audit records must provide enough context for operational review without exposing secrets or unnecessary sensitive information.

## Integration Architecture

The AP domain must not depend directly on a specific accounting platform.

The future integration boundary is:

```text
AP Core
    ↓
AccountingIntegration
    ├── TallyAdapter
    ├── ZohoBooksAdapter
    └── OtherAdapter
```

Do not implement these adapters as part of the current V1 slice.

Tally is an important future integration candidate, but the AP core must not contain Tally-specific assumptions.

Email intake follows the same principle:

```text
AP Core
    ↓
Email Intake Interface
    └── Gmail / Google Workspace Adapter
```

Email intake is future work.

## Security and Data Safety

* Never store secrets in source code.
* Never commit API keys, passwords, tokens, or private keys.
* Do not place credentials in documentation or logs.
* Use environment variables or appropriate secret-management mechanisms.
* Use least-privilege credentials for external integrations.
* Enforce tenant isolation.
* Enforce server-side authorization.
* Avoid exposing sensitive information in API errors or debugging output.
* Do not use production credentials in tests.
* Use PostgreSQL as the intended production database.
* Use migrations for database changes.
* Preserve existing records wherever practical.
* Avoid destructive database operations.
* Destructive changes require explicit review and approval.

## Current Implementation Slice

The current repository contains:

1. Backend application skeleton
2. PostgreSQL connection
3. Organization and user foundation
4. Vendor model and API
5. Invoice model and API
6. Invoice document model and upload API
7. Local filesystem document-storage abstraction
8. Database migrations
9. Deterministic extraction validation
10. Deterministic invoice/business validation
11. Duplicate invoice detection
12. Persisted validation results
13. Gemini-backed extraction service
14. Persisted AI extraction records
15. Extraction failure handling
16. Controlled V1 invoice workflow
17. Centralized invoice-status transition rules
18. Human approval workflow action
19. Completion workflow action
20. Exception/restart workflow actions
21. Workflow API routes
22. Workflow audit events
23. Tenant-isolation protections
24. Automated backend tests for the implemented functionality
25. Next.js/TypeScript/Tailwind frontend foundation

The frontend foundation exists, but the polished AP product UI has not yet been built.

## Next Implementation Order

After the current technical verification and commit, the intended product build order is:

```text
Brand/product identity checkpoint
    ↓
Frontend design system
    ↓
AP dashboard / work queue
    ↓
Invoice list
    ↓
Invoice detail workspace
    ↓
Human review flow
    ↓
Approval flow
    ↓
Completed view
    ↓
Audit view
    ↓
FastAPI integration
    ↓
End-to-end workflow testing
```

Do not begin polished frontend implementation until the company/product identity checkpoint is sufficiently settled.

## Local Development

The project is designed to run on Windows with VS Code.

PostgreSQL is required for the application database.

Development document storage uses the local filesystem adapter.

No MinIO, AWS, or other cloud service is required for the current development setup.

Configuration uses environment-provided values for the database and controlled local document-storage location.

Filesystem paths must never be exposed directly through the API.

Gemini configuration is required only when exercising the real provider.

Automated tests inject fake extraction behavior where appropriate and do not require external AI credentials.

## Non-Goals

This architecture is not intended to build:

* A generic AI-agent framework
* A multi-agent swarm
* A microservice platform
* An ERP replacement
* A payment platform
* Autonomous payment execution
* Every accounting integration immediately
* Every AP function simultaneously
* Technical complexity for its own sake

The product should earn additional complexity through real requirements.

## Engineering Priorities

Prioritize decisions in this order:

1. Financial correctness
2. Data safety
3. Tenant isolation and security
4. Auditability
5. Reliable workflow execution
6. Human control
7. Maintainability
8. AI capability
9. Scale

Do not sacrifice financial correctness or data safety for AI autonomy.

## Intentionally Undecided

The following remain intentionally undecided:

* Company branding
* Final logo
* AP Employee name
* Exact pricing
* Exact first-pilot customer acquisition strategy
* First accounting integration
* Production authentication provider
* Production object-storage provider
* Production hosting/deployment model
* Production infrastructure
* Final scaling architecture
* Exact future approval-rule configuration model
* Full production UI structure

These decisions should be resolved through focused product work rather than invented prematurely.