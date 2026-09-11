# AI Accounts Payable Employee

## Vision

AI Accounts Payable Employee is the first product in a broader effort to build AI employees that perform real business jobs, not chatbots or isolated AI demonstrations.

Our long-term direction is an AI workforce for businesses: specialized AI employees that can carry out defined business functions within appropriate permissions, policies, and human oversight. Each employee should take responsibility for meaningful, reliable work while escalating decisions and exceptions that require people.

## First Product

The AI Accounts Payable Employee is intended to handle a meaningful portion of a company's accounts-payable workflow. It will work with real business inputs and systems, rather than focusing only on invoice OCR or a demo experience.

Over time, the product is expected to support:

- Invoice intake through email and upload
- Invoice data extraction
- Supplier and vendor validation
- Duplicate invoice detection
- Purchase-order and receipt matching
- Business-policy and rule checks
- Discrepancy detection
- Exception handling and queueing
- Approval routing
- AP record creation and updates
- Controlled business communication
- Audit trails

## Safety and Control

The system will use deterministic validation and business rules where they are appropriate; it will not rely entirely on an LLM for financial workflows. In early versions, consequential financial actions will require human approval.

Permissions, auditability, reliability, and clear escalation paths are core product requirements. The goal is to increase the amount of AP work the AI employee can reliably own while keeping business controls explicit and reviewable.

## Current State

The backend foundation and the first AI-assisted invoice-understanding workflow are implemented.

Current capabilities include:

- FastAPI backend with PostgreSQL, SQLAlchemy, and Alembic
- Organization/user tenant foundation
- Vendor and invoice APIs
- Invoice document upload and local document storage abstraction
- Gemini-backed invoice extraction behind an application service boundary
- Persisted extraction records with provider/model provenance and processing status
- Deterministic validation of extracted invoice fields
- Persisted validation results and extraction audit events
- Automated backend tests, including provider-failure, tenant-isolation, and validation cases

The current extraction workflow is intentionally limited to **understanding and validating invoice data**. It does not make approval decisions, create vendors, post accounting entries, send financial instructions, or execute payments.

The following remain future work:

- Frontend
- Email intake
- Duplicate detection
- Purchase-order and receipt matching
- Complete workflow/state machine
- Approval routing and human review UI
- Accounting integrations
- Automated follow-up/communication
- Production authentication, deployment, and object storage

We are building toward a real, sellable product that can expand from accounts payable to additional AI employees and business functions.
