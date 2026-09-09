# Project Context

## Purpose and current state

This document records the current product and engineering context for the project. The repository is at the beginning of development and contains initial documentation and agent instructions; no application functionality should be assumed unless it is present in the repository.

The product direction and V1 workflow below are decisions and plans, not claims that any capability has been implemented.

## Locked product

The first employee is an **AI Accounts Payable Employee**. It is the first product in a broader company effort to build AI employees that perform real business jobs.

The AP employee is not the final product. It should progressively take ownership of real accounts-payable work within explicit business rules, permissions, controls, auditability, and human-approval boundaries.

Do not define the product as an invoice OCR product, chatbot, generic AI assistant, payment app, accounting-system replacement, or generic AI-employee platform. OCR, LLMs, and other AI may be implementation components, but they are not the complete product.

## Initial target customer

The initial target is Indian SMB and lower-mid-market companies with meaningful recurring AP workload. Typical characteristics include:

- approximately 50–500 employees
- approximately 100–1,000 supplier invoices per month
- a finance or AP team of roughly 2–10 people, or a similarly small finance function
- existing accounting or ERP software such as Tally, Zoho Books, or another business accounting system
- invoices commonly arriving through email or PDF, and potentially other channels
- approvals involving managers, finance staff, founders, or department heads
- meaningful manual work to collect invoices, validate them, route approvals, follow up, resolve exceptions, and prepare accounting entries

These are target characteristics, not hard eligibility requirements. Do not assume every business in this range has the same workflow.

## AI employee model

An AI employee has a clearly defined job, responsibilities, goals, access to specific business tools, permissions, company-specific instructions and rules, useful state or memory, action capabilities, decision boundaries, escalation rules, human approval for consequential actions, an audit trail, and measurable performance.

An LLM is only one component. Reliable execution also requires deterministic validation, structured data, application state, business rules, permissions, integrations, AI reasoning, human approval, and audit logging. Do not rely on an LLM alone for financial correctness.

## Core AP job

The initial job of the AP employee is to take incoming supplier invoices, understand and validate them, determine what needs to happen, route them through the company's approval workflow, follow up on stalled actions, handle routine exceptions when it can do so safely, escalate cases requiring human judgment, and prepare clean accounting-ready transaction data.

The product is the employee and its workflow, not merely invoice OCR.

## Intended V1 workflow

This describes the broader intended V1 workflow, not the first coding increment. The current implementation sequence is defined in `ARCHITECTURE.md`.

### 1. Invoice intake

- Use a dedicated AP inbox and/or controlled upload.
- Ingest invoice documents and relevant attachments.

### 2. Invoice understanding

Extract structured invoice information, including vendor, invoice number, dates, amounts, taxes, line items, PO reference, payment terms, and other relevant fields.

### 3. Validation

Apply required-field, arithmetic, duplicate-detection, vendor-matching, tax or GST-related basic validation where appropriate, PO or reference, and other deterministic business checks.

### 4. Matching

- Match invoices to POs where PO data exists and to receipts or GRNs where receipt data exists.
- Support 2-way and 3-way matching concepts.
- Clearly identify mismatches and missing evidence.

### 5. Approval routing

Route invoices using company-defined approval rules. Rules may consider amount, department, vendor, PO status, exception status, and other approved factors.

### 6. Approval follow-up

- Notify approvers and track pending approvals.
- Send reminders and escalate according to configured rules.
- Record all follow-up actions.

### 7. Exception handling

- Classify exceptions and explain why an invoice is blocked.
- Resolve routine, low-risk issues only where deterministic rules or sufficiently reliable logic permit it.
- Escalate uncertain, unusual, high-risk, or financially consequential cases to people.

### 8. Accounting-ready output

- Produce structured, validated transaction data.
- Establish a clean integration boundary for accounting and ERP systems.
- Do not hard-code the architecture around one accounting platform.

Tally is an important initial or future integration candidate because it supports XML, JSON, ODBC, and external read/write integration. The core employee must not depend on Tally-specific assumptions.

### 9. Audit trail

Maintain sufficient history for operational review and auditability, including invoice lifecycle state, important validations, decisions, automated actions, human approvals or rejections, escalations, and exceptions.

## Product philosophy and competitive reality

Build for real business value rather than an impressive demo. The first usable version should solve a real AP job well enough that a business could reasonably pay for it.

Prefer reliable execution, clear business outcomes, measurable time or effort reduction, strong exception handling, controlled autonomy, auditability, simple workflows, and maintainable architecture. Avoid unnecessary dashboards, excessive configuration, generic AI features, competitor-driven features, premature platform-building, unnecessary replacement of accounting systems, and autonomous financial actions without appropriate controls.

AP automation is a competitive market. Existing products include TallyIra / Docs by Ira, Zoho Books BillPay, Stampli, BILL, Tipalti, APilot, Billacle, AccuRaik, NexumFlow, TaskAutomate, and other AP or invoice-automation products. Do not claim this project is entering an empty market or use lack of competition as the reason for the product.

The strategy is to compete through product quality, workflow execution, reliability, customer-specific automation, integration, usability, and the employee's ability to own work rather than merely extract documents.

## V1 out of scope

Unless later approved, V1 excludes:

- autonomous bank or payment execution
- a full payment platform
- a vendor-onboarding platform
- a complete procurement suite
- accounts receivable
- bank reconciliation
- GST return filing
- a full fraud-investigation platform
- every ERP or accounting integration
- a mobile application
- a WhatsApp-first product
- multi-country tax compliance
- a large analytics or BI suite
- unrelated finance workflows

These may become future capabilities after the core AP employee proves useful.

## Human control, auditability, and security

The system must not blindly execute consequential financial actions. It must not autonomously release significant payments or take other high-impact financial actions without explicitly designed controls and approval.

Human review is required or strongly preferred for unusual or high-value transactions, unresolved exceptions, ambiguous accounting treatment, risky vendor changes, payment release, and actions outside configured authority.

Important operations should record what the system received, determined, checked, proposed or took, who approved consequential actions, and what happened afterward.

Never place API keys, passwords, tokens, credentials, private financial information, or other secrets in source code, documentation, logs, Git commits, or example configuration. Use appropriate environment or secret-management mechanisms and least-privilege access. Do not expose sensitive information in errors or debugging output.

## V1 success definition

The intended business outcome is:

> Give the employee the AP inbox and configured company rules; it processes routine supplier invoices, identifies and explains exceptions, routes approvals, follows up on stalled actions, and leaves the finance team primarily with work that genuinely requires human judgment.

The goal is not 100% autonomous AP. The goal is reliable reduction of routine AP work while maintaining control.

## Current implementation technology baseline

The current development baseline is Python and FastAPI for the backend; PostgreSQL, SQLAlchemy, and Alembic for database work; Next.js and TypeScript for a subsequent frontend increment; and pytest for backend testing. These are the technologies intended for development, not claims that they are already implemented.

Development document storage will use a local filesystem adapter behind a storage abstraction. A production object-storage provider will be selected later.

## Product decisions still not locked

- exact pricing
- exact initial customer-acquisition strategy
- exact accounting integration chosen for the first pilot
- production hosting and deployment model
- production authentication provider
- production object-storage provider
- production infrastructure configuration and final scaling/deployment architecture
- exact database design
- exact UI structure
- exact approval-rule configuration model

Do not invent answers for these decisions.

## Engineering direction and change discipline

Build incrementally. Do not create a large AI-employee platform before the first employee has a valuable real workflow. Reuse architecture where it is natural, but avoid premature abstraction.

Prefer simple, understandable components over unnecessary frameworks or infrastructure. Keep business-critical decisions explicit and testable; validate AI-generated decisions wherever deterministic validation is possible. External actions need clear boundaries and failure handling.

When modifying the project:

- Inspect existing work and dependencies before changing them.
- Preserve files, code, configuration, data, schemas, and working behavior unless the task explicitly requires a change.
- Make the smallest reasonable change and verify existing behavior afterward.
- Do not introduce dependencies, services, databases, frameworks, or infrastructure without a concrete reason.
- Do not wipe or reset databases, replace existing data with test data, perform destructive migrations without explicit approval, or remove dependencies or configuration without a clear reason.
- Do not rewrite working systems unnecessarily or make changes outside the requested task.
- Explain significant architectural or data-model changes.

If a potentially destructive change is necessary but has not been explicitly authorized, stop and request approval. Use safe, reversible migrations where practical and preserve existing records.
