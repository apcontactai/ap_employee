# Project Context

## Purpose and Current State

This document records the current product and engineering context for the project.

The project is building the first AI employee in a broader effort to create AI employees that perform real business jobs.

The first employee is an **AI Accounts Payable Employee**.

The backend foundation, AI-assisted invoice understanding, deterministic validation, controlled V1 workflow, workflow API, audit handling, tests, and frontend foundation are already implemented.

The polished frontend product UI has **not** yet been built.

## Locked Product Direction

The first employee is an **AI Accounts Payable Employee**.

It is the first product in a broader company effort to build AI employees that perform real business jobs.

The AP Employee is not the final company product.

The long-term direction is:

```text
Company
    ↓
AI Employees
    ├── AP Employee
    ├── Sales Employee
    ├── HR Employee
    ├── Finance Employee
    └── Future Employees
```

Each employee should eventually have:

* Identity
* Role and responsibilities
* Goals
* Knowledge
* Tools
* Permissions
* Schedule
* Decision rules
* Escalation rules
* Memory/state
* Performance metrics
* Audit logs

The LLM is only one component.

Reliable AI employees require deterministic validation, application state, business rules, permissions, integrations, human approval, and auditability.

## Product Definition

Do not define the AP Employee as:

* An invoice OCR tool
* A chatbot
* A generic AI assistant
* A payment app
* An accounting-system replacement
* A generic AI-agent framework

OCR, LLMs, and other AI technologies are implementation components.

The product is the employee and its ability to perform and coordinate real AP work.

## Core AP Job

The long-term AP employee should progressively take responsibility for:

* Invoice intake
* Invoice understanding
* Validation
* Duplicate detection
* PO matching
* Receipt matching
* Approval routing
* Exception handling
* Follow-ups
* Vendor communication
* AP records
* Accounting integrations
* Reconciliation
* Payment preparation
* Recurring invoice handling
* Month-end AP assistance
* Auditability and performance measurement

These capabilities are introduced incrementally.

## V1 Product Scope

V1 is intentionally focused.

The implemented V1 workflow is:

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

### Status meanings

`RECEIVED`

The invoice exists in the system.

`PROCESSING`

The AI employee is working on the invoice.

`NEEDS_REVIEW`

The invoice is understood, but a business/data issue requires human attention.

Example: a required business field is missing or deterministic validation fails.

`READY_FOR_APPROVAL`

Automated checks have passed and the invoice is ready for explicit human approval.

`APPROVED`

An authorized human has explicitly approved the invoice.

`COMPLETED`

V1 AP processing is complete.

This does **not** mean that payment was made or accounting was posted.

`EXCEPTION`

An operational or processing problem prevents safe continuation.

Example: extraction or another processing operation failed.

`VALIDATION_REQUIRED` / `VALIDATED`

Legacy states retained for compatibility with the original validation workflow and existing records.

## NEEDS_REVIEW vs EXCEPTION

These states must remain distinct.

### NEEDS_REVIEW

The invoice is sufficiently understood, but a business/data issue requires human attention.

### EXCEPTION

The system cannot safely continue because of an operational or processing problem.

This distinction is important for the eventual AP work queue because the human needs to know whether they are reviewing a business issue or recovering from a system/process failure.

## V1 Out of Scope

V1 intentionally excludes:

* PO matching
* Receipt/GRN matching
* Accounting posting
* Tally integration
* Zoho integration
* Payment execution
* Vendor creation
* Vendor onboarding automation
* Vendor email automation
* Email intake
* Advanced reconciliation
* Recurring invoice automation
* Month-end AP assistance
* Multi-agent swarm
* Large generalized AI-agent framework
* Full enterprise integrations
* Autonomous financial execution
* Production deployment infrastructure
* Production authentication
* Production object storage

These are later-stage capabilities.

## Current Backend Implementation

The current backend uses:

* FastAPI
* PostgreSQL
* SQLAlchemy
* Alembic
* Python
* pytest

The backend contains:

* Organization
* User
* Vendor
* Invoice
* InvoiceDocument
* InvoiceValidation
* AuditEvent
* InvoiceExtraction

The invoice status model contains:

* RECEIVED
* PROCESSING
* NEEDS_REVIEW
* READY_FOR_APPROVAL
* APPROVED
* COMPLETED
* EXCEPTION
* VALIDATION_REQUIRED
* VALIDATED

The centralized transition map controls allowed workflow movement.

## Current Workflow Service

`InvoiceWorkflowService` implements:

* `process`
* `move_to_review`
* `mark_ready_for_approval`
* `approve`
* `complete`
* `exception`
* `restart`

Workflow actions:

* Validate the current state
* Preserve tenant boundaries
* Persist state changes
* Record audit events
* Reject invalid transitions
* Preserve human approval requirements

The API exposes:

```text
POST /{invoice_id}/workflow/process

POST /{invoice_id}/workflow/ready-for-approval

POST /{invoice_id}/workflow/approve

POST /{invoice_id}/workflow/complete

POST /{invoice_id}/workflow/exception

POST /{invoice_id}/workflow/restart
```

Invalid workflow transitions return HTTP 409.

Missing invoices return HTTP 404.

## Extraction Architecture

Gemini is used as the current invoice extraction provider through the Google Gen AI SDK.

The extraction service:

1. Verifies the invoice/document.
2. Moves compatible invoices into processing.
3. Sends the invoice PDF to the extraction provider.
4. Receives structured candidate data.
5. Validates the extraction result.
6. Persists the extraction result and provenance.
7. Moves invalid extraction results to `NEEDS_REVIEW`.
8. Persists failed extraction attempts.
9. Moves extraction failures to `EXCEPTION`.

The provider is isolated behind an application service boundary.

The LLM is treated as an untrusted extraction component.

## Important AI Safety Boundary

Gemini output does **not** automatically become trusted invoice accounting data.

The current extraction implementation intentionally does not automatically populate the authoritative invoice fields from the model output.

The model is explicitly prevented from:

* Guessing
* Making approval decisions
* Creating vendors
* Making accounting decisions

Deterministic validation remains responsible for financial consistency.

## Two Validation Layers

The project intentionally has two separate validation concepts.

### Extraction Validation

Checks whether the AI-produced extraction candidate is structurally trustworthy.

Current checks include:

* Vendor name
* Invoice number
* Invoice date
* ISO date format
* Currency
* Three-letter currency code
* Total
* Non-negative monetary values
* Subtotal/tax when supplied
* Subtotal + tax = total
* Missing amount-component warnings

### Invoice Validation

Checks the actual invoice/business record.

Current checks include:

* Organization/vendor relationship
* Invoice number/date/currency
* Monetary validity
* Amount consistency
* Duplicate invoice detection

These validators must not be collapsed into one generic validator.

## Approval Safety

The current V1 system does not autonomously approve invoices.

An invoice must reach:

```text
READY_FOR_APPROVAL
```

before the explicit human approval operation.

Approval then moves it to:

```text
APPROVED
```

Completion then moves it to:

```text
COMPLETED
```

No payment or accounting posting occurs as part of completion.

## Audit

Audit events are recorded for important workflow operations.

The existing audit model uses:

```text
occurred_at
```

as the event timestamp.

Do not rename this to `created_at` merely for consistency with another model.

Important workflow events include:

* Processing started
* Workflow transition
* Validation execution
* Approval
* Completion
* Exception
* Exception restart
* Extraction-related events

Audit logging is part of the backend architecture rather than a frontend-only feature.

## Database and Migration State

Database:

```text
PostgreSQL 17
```

Database name:

```text
ap_employee
```

The V1 workflow migration is:

```text
0003_v1_workflow
```

Its down revision is:

```text
0002_add_invoice_extraction
```

The migration adds the V1 workflow enum values:

* NEEDS_REVIEW
* READY_FOR_APPROVAL
* APPROVED
* COMPLETED

The migration intentionally does not attempt to remove PostgreSQL enum values during downgrade because enum-value removal is unsafe/non-trivial.

Existing records must be preserved.

Database changes must use Alembic migrations.

Do not reset or wipe the database.

## Storage

Development uses a local filesystem storage abstraction.

The application enforces safe paths and a document-size limit.

Large invoice documents are not stored directly in PostgreSQL.

Production object storage will be selected later.

## Multi-Tenancy

Development tenant context uses:

```text
X-Organization-ID
X-User-ID
```

Tenant ownership must be respected throughout the backend.

Never allow an invoice, vendor, document, extraction, validation result, or audit record from one organization to be accessed through another organization's context.

## Frontend

The frontend foundation has already been created under:

```text
frontend/
```

It uses:

* Next.js
* TypeScript
* Tailwind CSS
* App Router
* `src/` directory

The frontend foundation was created successfully with `create-next-app`.

The polished UI has not yet been started.

Do not replace the frontend architecture with a different stack.

Do not move the core backend to Supabase or Lovable.

The authoritative business logic remains in FastAPI/PostgreSQL.

## Frontend Product Direction

The frontend should answer:

* What is my AI employee doing?
* What needs my attention?
* What is ready for approval?
* What has been completed?

Core screens:

1. Dashboard / work queue
2. Invoice list
3. Invoice detail
4. Human review
5. Approval
6. Completed
7. Audit
8. Settings later

The frontend should look like an actual business application, not developer tooling.

## Branding Checkpoint

Before polished frontend work, the company/product identity needs to be discussed with the user's brother.

The focused branding checkpoint should establish:

* Company name
* Basic logo direction
* Company visual theme
* AP Employee name
* AP Employee personality/visual direction

A complete brand book is not required.

The goal is to establish enough shared identity to create a coherent frontend design system.

Company branding should provide shared DNA across future AI employees.

Individual employees may have subtle role-specific accents and personality without becoming completely unrelated products.

## Business Strategy

The product should eventually be positioned around:

> AI employee that actually performs AP work.

It should not overclaim autonomy.

V1 is a controlled AP workflow product, not a fully autonomous financial employee.

The product should compete through:

* Workflow execution
* Reliability
* Exception handling
* Usability
* Auditability
* Controlled autonomy
* Customer-specific automation
* Integration capability

The AP automation market is competitive.

Do not claim that the project is entering an empty market.

## Initial Customer Direction

The initial target is Indian SMB and lower-mid-market companies with meaningful recurring AP workload.

Typical characteristics may include:

* Approximately 50–500 employees
* Approximately 100–1,000 supplier invoices per month
* Finance/AP team of roughly 2–10 people
* Existing accounting or ERP software
* Invoice-heavy email/PDF workflows
* Manual approval and exception handling

These are target characteristics, not hard eligibility rules.

## Pricing

Pricing is **not locked**.

Earlier hypothetical pricing such as:

* ₹2,999/month
* ₹5,999/month
* ₹12,999/month
* Custom Business

is only a pricing hypothesis.

It must not be presented as final pricing until validated with real customers.

## Development Constraints

The project is being developed incrementally.

The user is a beginner in coding and intends to use AI heavily while learning technical concepts as needed.

The project should therefore favor:

* Understandable architecture
* Small changes
* Clear reasoning
* Strong verification
* Practical business value
* Minimal unnecessary infrastructure

Do not turn the project into a generalized AI platform prematurely.

## Coding Change Discipline

Before changing code:

1. Inspect the current implementation.
2. Understand dependencies and side effects.
3. Preserve existing functionality.
4. Make the smallest reasonable change.
5. Verify the result.

Do not:

* Delete `.venv`
* Reset Git history
* Reinitialize Git
* Force push
* Reset the database
* Wipe existing records
* Destructively migrate without explicit approval
* Remove dependencies without a real reason
* Remove working configuration unnecessarily
* Modify tests unnecessarily

`tests/test_extraction.py` should not be repeatedly rewritten. Add separate tests for new concerns when practical.

If a destructive change is genuinely necessary, explain it and obtain approval first.

## Current Verification State

The previously verified local state had:

```text
32 tests passed
compileall clean
git diff --check clean
```

The new workflow tests are in:

```text
tests/test_invoice_workflow.py
```

They cover:

* Valid workflow sequence
* Invalid transitions
* Tenant isolation
* Exception/restart
* Readiness checks
* Extraction validation → review
* Extraction failure → exception
* No automatic approval

The current ZIP review confirmed that the repository structure and implementation are aligned with the locked project direction.

The remaining Git cleanup is limited to ensuring that line-ending-only changes do not create unnecessary diff noise and that the corrected documentation is staged intentionally.

## Next Build Order

After the branding checkpoint:

```text
Brand/product identity
    ↓
Frontend design system
    ↓
AP dashboard / work queue
    ↓
Invoice list
    ↓
Invoice detail
    ↓
Human review
    ↓
Approval
    ↓
Completed
    ↓
Audit
    ↓
FastAPI integration
    ↓
Full V1 workflow testing
```

Do not begin unrelated features during this phase.

## Current Project Position

The project is currently at:

```text
Backend foundation       READY
AI extraction            READY
Deterministic validation READY
V1 workflow              READY
Database migration       APPLIED
Workflow tests           PASSING
Frontend foundation      CREATED
Polished frontend        NOT STARTED
Brand identity           NEEDS BROTHER DISCUSSION
```

The next immediate technical goal is a clean, verified Git commit of the current state.

The next product-development goal after that is the branding checkpoint followed by the frontend design system and AP work queue.