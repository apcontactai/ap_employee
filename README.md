# AI Accounts Payable Employee

## Vision

AI Accounts Payable Employee is the first product in a broader effort to build AI employees that perform real business jobs, not chatbots or isolated AI demonstrations.

Our long-term direction is an AI workforce for businesses: specialized AI employees that can carry out defined business functions within appropriate permissions, policies, and human oversight. Each employee should take responsibility for meaningful, reliable work while escalating decisions and exceptions that require people.

The AP Employee is the first employee in this broader system. Future employees may serve other business functions such as Sales, HR, Finance, or other operational roles.

## First Product

The AI Accounts Payable Employee is intended to handle a meaningful portion of a company's accounts-payable workflow. It works with real business inputs and systems rather than focusing only on invoice OCR or a demo experience.

Over time, the product is expected to support:

* Invoice intake through email and upload
* Invoice data extraction and understanding
* Supplier and vendor validation
* Duplicate invoice detection
* Purchase-order and receipt matching
* Business-policy and rule checks
* Discrepancy detection
* Exception handling and queueing
* Approval routing
* AP record creation and updates
* Controlled business communication
* Audit trails
* Accounting and ERP integrations
* Reconciliation and payment preparation

These capabilities will be introduced incrementally. They are not all part of V1.

## Safety and Control

The system uses deterministic validation and business rules where they are appropriate; it does not rely entirely on an LLM for financial workflows.

AI-generated extraction is treated as untrusted input until it passes deterministic validation and the relevant business checks.

In V1, consequential financial actions require human approval. The product does not autonomously release payments or make accounting postings.

Permissions, auditability, reliability, and clear escalation paths are core product requirements. The goal is to increase the amount of AP work the AI employee can reliably own while keeping business controls explicit and reviewable.

## Current V1 Scope

The current V1 workflow is:

```text
RECEIVED
    ↓
PROCESSING
    ├──→ NEEDS_REVIEW
    ├──→ READY_FOR_APPROVAL
    └──→ EXCEPTION
              ↓
        PROCESSING / NEEDS_REVIEW

READY_FOR_APPROVAL
    ↓
APPROVED
    ↓
COMPLETED
```

Legacy compatibility is intentionally preserved:

```text
PROCESSING
    ↓
VALIDATION_REQUIRED
    ↓
VALIDATED
    ↓
READY_FOR_APPROVAL
```

The V1 statuses mean:

* `RECEIVED` — the invoice exists in the system.
* `PROCESSING` — the AI employee is working on the invoice.
* `NEEDS_REVIEW` — the invoice is understood, but a business or data issue requires human attention.
* `READY_FOR_APPROVAL` — automated checks have passed and explicit human approval is required.
* `APPROVED` — an authorized human has approved the invoice.
* `COMPLETED` — V1 AP processing is complete.
* `EXCEPTION` — an operational or processing problem prevents safe continuation.
* `VALIDATION_REQUIRED` / `VALIDATED` — legacy workflow states retained for compatibility.

`COMPLETED` does **not** mean that payment was made or that an accounting entry was posted.

The current backend supports controlled workflow transitions, deterministic validation, duplicate detection, human approval, completion, exception handling, restart handling, and audit events.

## Current Implementation

The current repository contains the backend foundation and the first controlled V1 invoice workflow.

Current capabilities include:

* FastAPI backend with PostgreSQL, SQLAlchemy, and Alembic
* Organization and user tenant foundation
* Vendor and invoice APIs
* Invoice document upload
* Local filesystem document-storage abstraction
* Gemini-backed invoice extraction behind an application service boundary
* Persisted extraction records with provider/model provenance and processing status
* Deterministic extraction validation
* Deterministic invoice/business validation
* Duplicate invoice detection
* Persisted validation results
* Controlled invoice workflow/state transitions
* Human approval and completion workflow actions
* Exception and restart workflow actions
* Workflow audit events
* Extraction failure handling
* Tenant-isolation protections
* Automated backend tests covering the implemented workflow and extraction behavior
* Next.js/TypeScript frontend foundation

The extraction service intentionally does **not** automatically copy Gemini-extracted values into trusted invoice accounting fields. AI output remains untrusted until the appropriate validation and workflow controls are applied.

The current system does not:

* Make approval decisions autonomously
* Create vendors automatically
* Post accounting entries
* Execute payments
* Send financial instructions
* Perform PO matching
* Perform receipt/GRN matching

## V1 Out of Scope

The following are intentionally deferred:

* Email intake
* PO matching
* Receipt/GRN matching
* Accounting posting
* Tally integration
* Zoho Books integration
* Payment execution
* Vendor creation/onboarding automation
* Vendor email automation
* Multi-agent swarm architecture
* Large generalized AI-agent framework
* Full enterprise integration layer
* Advanced reconciliation
* Recurring-invoice automation
* Month-end AP assistance
* Production authentication
* Production deployment and infrastructure
* Production object storage

These capabilities may be introduced in later versions after the V1 workflow proves useful.

## Product Direction

The product is intended to be positioned as an **AI employee that performs AP work**, rather than as an invoice OCR tool.

The differentiation should come from reliable workflow execution, exception handling, human coordination, auditability, controlled autonomy, and eventually integrations that allow the employee to operate across the company's AP process.

The product is being built for real business use and eventual paid pilots. V1 should be useful enough for a business to evaluate in a real AP workflow, while claims about autonomy remain limited to capabilities that actually exist.

## Frontend Product

The frontend is being built separately from the backend using:

* Next.js
* TypeScript
* Tailwind CSS

The frontend will communicate with FastAPI through explicit APIs.

The intended product experience includes:

1. Dashboard / work queue
2. Invoice list
3. Invoice detail

   * Invoice document/PDF
   * Extracted data
   * Validation findings
   * Workflow state
   * Available actions
4. Human review
5. Approval
6. Completed invoices
7. Audit
8. Settings in a later increment

The frontend is intended to feel like a real business application rather than developer tooling or Swagger UI.

## Architecture

The project uses a modular-monolith approach.

The LLM is only one component of the system. Core business behavior belongs in the backend and is supported by:

* PostgreSQL state
* Deterministic validation
* Business rules
* Workflow transitions
* Permissions
* Human approval
* Audit logging
* Document storage
* External integrations through explicit boundaries

Do not introduce microservices, Redis, Kafka, Celery, Kubernetes, or similar infrastructure without a concrete requirement.

## Development

The backend requires PostgreSQL.

Development document storage uses the local filesystem abstraction.

The real Gemini extraction provider requires the appropriate environment configuration. Automated tests use injected/fake extraction services where appropriate and do not require production AI credentials.

Secrets such as API keys and passwords must never be committed to Git, documentation, source code, or logs.

## Repository State

The repository is the source of truth for the current implementation.

Changes should be made incrementally and should preserve existing files, data, configuration, dependencies, schemas, APIs, and working behavior unless a change is explicitly required.

Database changes must use migrations and preserve existing records wherever practical.

The project is currently transitioning from backend foundation work into the frontend implementation phase. The next major product step is the branding/product-identity discussion followed by the frontend design system and AP work queue.
