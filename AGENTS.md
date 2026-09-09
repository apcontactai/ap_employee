# Project Agent Instructions

## Project

We are building an AI Accounts Payable Employee. It is the first product in a broader effort to build AI employees that perform defined business functions reliably, with appropriate permissions, controls, auditability, and human oversight.

The AP employee is intended to perform real accounts-payable work rather than only invoice OCR or chatbot interactions.

## Product direction

The product may eventually cover:

- invoice intake
- invoice data extraction
- supplier validation
- duplicate detection
- purchase-order and receipt matching
- business policy and rule checks
- discrepancy detection
- exception handling
- approval routing
- AP record creation and updates
- controlled supplier communication
- audit trails
- additional AP operations as the product develops

These are product goals, not existing functionality. Never represent planned functionality as implemented functionality.

## Engineering principles

- Understand the existing implementation before making substantial changes.
- Prefer simple, maintainable architecture over unnecessary abstraction or infrastructure.
- Use deterministic validation and business rules where appropriate; do not delegate deterministic financial logic entirely to an LLM.
- Keep business logic, data handling, permissions, and external integrations explicit and testable.
- Build incrementally. Do not implement large amounts of unrelated functionality without a clear requirement.
- Keep documentation consistent with the actual implementation.
- Do not introduce dependencies, services, databases, frameworks, or infrastructure without a concrete reason.

## Preservation and change safety

Existing code, files, configuration, database schemas, database records, and working functionality must be preserved unless a change is explicitly required by the task.

Before modifying an existing component:

1. Inspect the relevant implementation and its dependencies.
2. Determine what existing behavior must remain unchanged.
3. Make the smallest appropriate change.
4. Verify that existing functionality has not been unnecessarily affected.

Never:

- delete or overwrite files simply to simplify development
- reset or wipe a database
- drop tables or columns without explicit approval
- replace existing data with test data
- remove working functionality without a stated requirement
- recreate configuration files when an existing configuration can be extended safely
- make destructive migrations as a shortcut

If a database schema or existing data must change, use a safe, reversible migration where practical, preserve existing records, and clearly state what will change before applying a destructive operation.

If a potentially destructive operation is genuinely necessary and has not been explicitly authorized, stop and request approval.

## Financial safety

Financially consequential actions require appropriate controls. Early versions must keep human approval where necessary.

Never invent financial records, supplier information, invoice values, approval decisions, or accounting results.

All important financial operations should be traceable through appropriate records or audit information.

## Security

Never place API keys, passwords, access tokens, credentials, private financial information, or other secrets in source code, documentation, logs, or Git commits.

Use environment variables or appropriate secret-management mechanisms.

Do not expose sensitive information in error messages or debugging output.

## AI agent behavior

- Do not assume that a requested feature already exists.
- Do not guess unclear requirements when the decision could affect architecture, data, security, or financial behavior.
- Do not make broad refactors when a focused change is sufficient.
- Review changes before considering a task complete.
- Run appropriate tests or validation when available.
- Explain significant architectural or data-model changes briefly.
- Keep changes limited to the task being performed.

The repository is currently at the beginning of development. Build the system through small, reviewable, working increments.
