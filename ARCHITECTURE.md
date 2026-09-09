# Architecture Baseline

## Purpose

This document defines the initial technical direction for the AI Accounts Payable Employee. It is an implementation baseline, not permission to build every component described here. Future work must remain incremental, scoped, and consistent with the product and safety decisions in the project documentation.

The product progressively performs real AP work within business rules, permissions, human-approval boundaries, and an auditable workflow. It is not an invoice OCR product, chatbot, payment application, accounting-system replacement, or generic agent platform.

## Initial technology direction

| Area | Direction |
| --- | --- |
| Backend | Python with FastAPI |
| Database | PostgreSQL with SQLAlchemy and Alembic |
| Frontend | Next.js with TypeScript, in a subsequent increment after the backend foundation is reviewed and committed |
| Testing | pytest for backend |
| Background work | A simple Python-based worker/job system only when a concrete requirement arises |
| Document storage | A shared storage abstraction: local filesystem adapter for development and S3-compatible or equivalent object storage in production |
| AI | A future extraction-service interface; provider implementation is not part of the first increment |

Begin as a modular monolith. Do not introduce Redis, Kafka, Celery, Kubernetes, microservices, or comparable infrastructure without a concrete requirement.

This is the current implementation baseline, rather than a wholly undecided technical stack. The production hosting and deployment model, production authentication provider, production object-storage provider, first accounting integration, production infrastructure configuration, final scaling/deployment architecture, exact database design, UI structure, and approval-rule configuration model remain intentionally undecided.

## High-level architecture

```text
External inputs
    -> intake layer
    -> document storage
    -> invoice record
    -> AI extraction / understanding
    -> deterministic validation
    -> AP workflow / state machine
    -> approval and exception handling
    -> accounting integration
    -> audit trail
```

The frontend communicates with the backend only through explicit APIs. The backend owns business rules, workflow state, permissions, validation, AI orchestration, integrations, and audit events. The frontend must not contain authoritative financial or business rules.

Conceptual backend boundaries are:

- `api`: HTTP request handling and response contracts
- `domain`: AP entities and business concepts
- `services`: application use cases and orchestration
- `repositories`: PostgreSQL persistence boundary
- `integrations`: external-system adapters
- `ai`: provider abstraction and extraction services
- `workflow`: state transitions, tasks, approvals, and exceptions
- `rules`: deterministic company policy evaluation
- `audit`: audit-event recording and retrieval
- `storage`: document storage abstraction

These are conceptual boundaries, not a required folder structure. Prefer a simpler structure when implementation inspection supports it.

## Core domain model

The initial model should remain small and explicit. Entity responsibilities and key relationships are:

| Entity | Responsibility and relationships |
| --- | --- |
| Organization | Tenant or company identity. Owns all business records and configuration. |
| User | A person operating within an organization. Has roles and permissions. |
| Role / Permission | Defines what a user may view, approve, modify, or execute; enforced server-side. |
| Vendor | Supplier identity and relevant metadata for one organization. Referenced by invoices. |
| Invoice | The AP business record. Belongs to an organization, links to documents, lines, validations, approvals, tasks, exceptions, and audit history. |
| InvoiceDocument | Original uploaded or received document metadata and storage reference. Belongs to an invoice and organization. |
| InvoiceLineItem | Structured line data belonging to an invoice. |
| PurchaseOrder | Future matching source for invoices; belongs to an organization. |
| Receipt / GRN | Future goods-receipt matching source; belongs to an organization and may relate to a PO. |
| ApprovalRule | Company-defined, deterministic routing logic for an organization. |
| ApprovalRequest | A concrete approval instance for an invoice, created from applicable rules. |
| WorkflowTask | Work assigned to the employee or a human, such as review, follow-up, or resolution. |
| Exception | A detected problem that needs resolution or escalation. Links to the affected invoice and workflow. |
| AuditEvent | An immutable or otherwise reliable record of an important action, decision, or state change. |
| IntegrationConnection | Connection and configuration metadata for an authorized external business system. Secrets are stored through a secure secret-management mechanism, not as ordinary application data. |
| AIExtraction | Future structured output of an AI extraction or understanding operation, with provenance and status. Links to the invoice and relevant document; it is not required as a persistence model for the first backend foundation. |

This is a conceptual model, not a complete schema. Avoid prematurely adding entities or abstractions without a requirement.

## Multi-tenancy and authorization

Tenant ownership is explicit from the start. Organizations own vendors, invoices, documents, approval rules, workflow tasks, exceptions, audit events, and related business records. Never assume a single global company.

The exact production isolation strategy may evolve, but the domain model, persistence queries, API authorization, background jobs, storage references, and audit records must consistently respect organization ownership. Users, roles, and permissions must be modeled rather than hard-coding a single user. Authorization checks happen on the server for every protected operation.

## Invoice lifecycle and workflow control

The initial conceptual lifecycle is:

```text
RECEIVED
  -> PROCESSING
  -> EXTRACTED
  -> VALIDATION_REQUIRED
  -> VALIDATED
  -> MATCHING_REQUIRED
  -> APPROVAL_REQUIRED
  -> APPROVED
  -> READY_FOR_POSTING
  -> POSTED
```

`EXCEPTION` and `REJECTED` are controlled outcomes that may be reached from relevant processing, validation, matching, approval, or posting stages. Resolution of an exception returns an invoice only to a valid prior or next workflow state. The final state machine, transition conditions, and allowable retries must be designed carefully during implementation.

The frontend cannot set invoice state arbitrarily. Backend business logic controls transitions, records their reason and actor, applies permissions and rules, and creates workflow tasks or exceptions as needed.

The first backend foundation implements only the controlled transitions required for invoice creation, document attachment, deterministic validation, and persistence of the validation outcome. It does not implement extraction, matching, approval, posting, or the complete conceptual lifecycle above.

## Document, AI, and validation architecture

Large invoice documents are stored through the storage abstraction. Development uses a local filesystem storage adapter; production will use S3-compatible or equivalent object storage through the same abstraction. PostgreSQL stores document metadata, ownership, storage references, processing status, and associations to invoices. Do not store large invoice files directly in PostgreSQL without a specific justified reason, and do not expose arbitrary filesystem paths through the API.

Invoice understanding follows this flow:

```text
Document
  -> extraction / understanding model
  -> structured candidate data
  -> deterministic validation
  -> confidence and quality evaluation
  -> workflow decision
```

The first backend foundation creates only an extraction-service interface or boundary. It must not call OpenAI, Gemini, Claude, or another external AI provider; generate fake AI results; or represent manually entered data as AI-generated. Actual AI extraction is a subsequent increment. When it is implemented, AI calls are isolated behind application services and an internal provider abstraction, so the application is not permanently coupled to one LLM provider. LLM output must not directly execute arbitrary database or financial operations.

When AI extraction is implemented, each extraction should preserve enough provenance to determine:

- provider and model used
- time of execution
- operation performed
- relevant input or document reference
- structured output
- validation result
- whether a human corrected the output

Do not rely solely on an LLM confidence score. Use deterministic validation wherever possible and route low-quality, contradictory, or uncertain results into the workflow for review or exception handling.

## Rules engine

Company-specific AP rules are separate from AI prompts. Examples include approval thresholds, required POs, department routing, vendor restrictions, escalation timing, duplicate rules, and exception policies.

Rules should be explicit, testable, versionable where appropriate, and deterministic when possible. Important financial policy must not exist only in natural-language prompts.

## Human-in-the-loop and auditability

Authorized humans may correct extracted invoice data, resolve exceptions, approve or reject invoices, override specific decisions, and review unusual transactions. Consequential actions require appropriate authorization. The system records the person who performed or approved an important action.

Audit logging is a core backend concern, not an optional UI feature. Important events include:

- invoice received
- document processed
- extraction completed
- invoice data corrected
- validation failed
- duplicate detected
- approval requested
- reminder sent
- approval granted or rejected
- exception created or resolved
- accounting export or posting performed

Audit events must contain sufficient context for operational review while avoiding secrets and unnecessary sensitive data exposure.

## Integration architecture

The AP domain must not depend directly on a specific accounting platform. Use an adapter boundary:

```text
AP Core
  -> AccountingIntegration interface
      -> TallyAdapter
      -> ZohoBooksAdapter
      -> OtherAdapter
```

Do not implement these adapters yet. Tally is an important initial or future candidate and provides external integration capabilities including XML, JSON, and ODBC. Keep those platform-specific details within the adapter, not throughout the domain layer. Email ingestion follows the same boundary: the eventual dedicated AP inbox is an integration, and Gmail or Google Workspace integration is not part of the initial implementation slice.

## Security and data safety

- Never store secrets in source code, documentation, logs, Git commits, or example configuration.
- API keys, tokens, and passwords use environment variables or suitable secret-management mechanisms.
- Use least-privilege integration credentials and explicit permissions for external actions.
- Enforce tenant isolation and server-side authorization.
- Handle sensitive financial data carefully and avoid exposing secrets in logs or errors.
- Do not use production credentials in tests.
- Use PostgreSQL as the intended production database; do not treat SQLite as the production default.
- Database changes use migrations, preserve existing data, are reversible where practical, and never silently drop tables or columns. Destructive changes require review and explicit approval.

## First implementation slice

The first coding increment is backend only. It must not include the Next.js frontend, actual AI extraction, or an external AI-provider call. It should establish only:

1. Backend application and project skeleton
2. PostgreSQL connection
3. Organization and user foundation
4. Invoice and invoice-document domain models
5. Database migrations
6. Local filesystem document-storage adapter behind a storage abstraction
7. Invoice creation, listing, and retrieval API
8. Document-upload API
9. Deterministic invoice-validation service
10. Validation-result persistence
11. Controlled invoice-status transitions required by this increment
12. Audit-event persistence and service
13. Basic future AI extraction-service interface only
14. Automated backend tests
15. Backend API documentation and run instructions where necessary

Do not include a frontend, payment execution, Gmail ingestion, Tally integration, automated approval chasing, approval automation, vendor onboarding, accounts receivable, reconciliation, procurement, fraud or analytics platforms, Redis, Kubernetes, production cloud infrastructure, autonomous financial actions, complete three-way matching, production billing, or advanced analytics in this slice. Do not require MinIO, AWS, or another cloud service for local development.

## Phased implementation order

The backend foundation comes first. After backend verification and commit, the intended order is:

```text
backend foundation
  -> backend verification/commit
  -> frontend implementation
  -> AI extraction implementation
  -> workflow/approval implementation
  -> integrations
```

Each phase remains subject to scoped review; this order does not make later capabilities part of the first coding increment.

## Local development

The initial development environment should be straightforward to run on Windows with VS Code. The only required local service for the first backend foundation is PostgreSQL. Document storage uses the local filesystem adapter; no MinIO, AWS, or other cloud service is required. Configuration needs environment-provided values for the database and a controlled local document-storage location; it must not expose filesystem paths through the API. AI-provider configuration is not required for this increment, and no production authentication, object-storage, or deployment provider is selected until a concrete implementation task requires it.

## Non-goals and priorities

This architecture is not intended to build a generic agent framework, multi-service enterprise platform, immediate support for every accounting system, all AP functions at once, autonomous payments, an ERP replacement, or technical complexity for its own sake.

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

## Intentionally undecided assumptions

The production authentication provider, production object-storage provider, first accounting integration, production hosting and deployment model, production infrastructure configuration, final scaling/deployment architecture, exact schema design, UI structure, and approval-rule configuration model remain intentionally undecided. Resolve them through scoped product and implementation work rather than assuming them here.
