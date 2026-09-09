# Project Context

## Purpose and current state

This document records the current product and engineering context for the project. The repository is at the beginning of development and contains initial documentation and agent instructions; no application functionality should be assumed unless it is present in the repository.

The direction below is not a claim that any listed capability has been implemented.

## Product direction

The first product is an **AI Accounts Payable Employee**. It is the first employee in a broader effort to build AI employees that perform real business jobs.

The product is not merely an invoice OCR tool, finance chatbot, generic AI assistant, dashboard, or replacement for accounting software. It should progressively take ownership of real AP work within explicit business rules, permissions, controls, and human-approval boundaries.

The product should generally work with a customer's existing accounting, ERP, and business systems rather than replace them. Potential systems may include Tally, Zoho Books, QuickBooks, ERPNext, NetSuite, SAP, and others. Do not hard-code an accounting platform before the target customer and workflow justify it.

## AI employee model

An AI employee has a clearly defined job, responsibilities, goals, access to specific business tools, permissions, company-specific instructions and rules, useful state or memory, action capabilities, decision boundaries, escalation rules, human approval for consequential actions, an audit trail, and measurable performance.

An LLM is only one component. Reliable execution also requires structured data, deterministic business logic, application state, permissions, validation, integrations, and explicit controls where appropriate.

## AP product direction

The eventual employee should operate across the AP workflow, not only read invoices. Potential areas include:

- invoice intake, understanding, and extraction
- vendor identification and validation
- duplicate detection
- PO and receipt matching
- company-policy checks
- accounting or GL coding assistance
- discrepancy and exception handling
- approval routing and follow-up
- controlled vendor communication
- payment preparation
- accounting-system synchronization
- audit history

These are potential capabilities, not a final V1 specification. Do not assume they all belong in V1.

## Product philosophy

Build for real business value rather than an impressive demo. The first usable version should solve a real AP job well enough that a business could reasonably pay for it.

Prefer reliable execution, clear business outcomes, measurable time or effort reduction, strong exception handling, controlled autonomy, auditability, simple workflows, and maintainable architecture. Avoid unnecessary dashboards, excessive configuration, generic AI features, competitor-driven features, premature platform-building, unnecessary replacement of accounting systems, and autonomous financial actions without appropriate controls.

## Human control, auditability, and security

The system must not blindly execute consequential financial actions. Appropriate human approval or control must remain for payment release, sensitive vendor-master changes, unusual or high-risk exceptions, actions outside configured business rules, and other financially consequential actions where risk warrants it.

Important operations should record what the system received, determined, checked, proposed or took, who approved consequential actions, and what happened afterward.

Never place API keys, passwords, tokens, credentials, private financial information, or other secrets in source code, documentation, logs, Git commits, or example configuration. Use appropriate environment or secret-management mechanisms and least-privilege access. Do not expose sensitive information in errors or debugging output.

## Engineering direction

Build incrementally. Do not create a large AI-employee platform before the first employee has a valuable real workflow. Reuse architecture where it is natural, but avoid premature abstraction.

Prefer simple, understandable components over unnecessary frameworks or infrastructure. Keep business-critical decisions explicit and testable; validate AI-generated decisions wherever deterministic validation is possible. External actions need clear boundaries and failure handling.

## Decision status

### Locked

- First product: AI Accounts Payable Employee
- Broader vision: AI employees performing real business jobs
- Build incrementally
- Real business value over demo features
- Human control for consequential financial actions
- Preserve and work with existing customer systems where practical

### Not yet locked

- Exact first customer segment
- Exact V1 workflow and feature set
- Initial accounting or ERP integration
- Pricing
- Deployment model
- Final technical architecture

Resolve these items through product and workflow research before substantial application implementation begins.

## Change discipline for future agents

- Inspect existing work and dependencies before changing them.
- Preserve files, code, configuration, data, schemas, and working behavior unless the task explicitly requires a change.
- Make the smallest reasonable change and verify existing behavior afterward.
- Do not wipe or reset databases, replace existing data with test data, perform destructive migrations without explicit approval, or remove dependencies or configuration without a clear reason.
- Do not rewrite working systems unnecessarily or make changes outside the requested task.
- Explain significant architectural or data-model changes.

If a potentially destructive change is necessary but has not been explicitly authorized, stop and request approval. Use safe, reversible migrations where practical and preserve existing records.
