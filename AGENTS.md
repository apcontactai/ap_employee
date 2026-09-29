# Agent Instructions

## Purpose and sources of truth

This repository builds an AI Accounts Payable Employee that performs defined AP work with explicit permissions, controls, auditability, and human oversight. Consult the authoritative documents for product scope; never present planned behavior as implemented.

Use this order when sources conflict:

1. `docs/FINAL_V1_PRODUCT_SPEC.md` - product behavior (what).
2. `docs/ARCHITECTURE.md` - architecture (how).
3. `docs/SECURITY_AND_AUTHORITY.md` - authority, permissions, and controls.
4. Source code and migrations - implementation truth.
5. `docs/CURRENT_STATE.md` - current implementation and status.
6. `docs/IMPLEMENTATION_ROADMAP.md` - implementation order.

Inspect the repository before assuming details. Never guess function names, imports, schema fields, migration state, or existing behavior. Surface conflicts and apply the hierarchy rather than silently choosing. Keep documentation consistent with the implementation.

## Engineering and change discipline

- Inspect relevant code and dependencies before substantial changes; preserve existing behavior and data unless the task requires a change.
- Make the smallest coherent change. Avoid unrelated cleanup, broad refactors, and scope expansion without a clear requirement.
- If ambiguity could affect architecture, data integrity, security, tenant isolation, permissions, or financial behavior, surface it and stop rather than guessing.
- Prefer simple, maintainable design; add dependencies, services, databases, frameworks, or infrastructure only for a concrete need.
- Keep deterministic financial and business controls deterministic and testable; do not delegate them blindly to an LLM.
- Keep permissions, external effects, and financial authority explicit and testable.
- Preserve established transaction ownership; justify any new commit or rollback boundary in the design.
- Do not delete files, remove working functionality, or recreate configuration merely to simplify implementation.
- Never discard unrelated working-tree changes silently. Inspect and report unexpected pre-existing changes before overwriting them.

## Database and migration safety

- PostgreSQL integration tests that create, migrate, write, downgrade, truncate, or clean data may operate **only** on the disposable `ap_employee_test` database.
- Before any mutating PostgreSQL integration test, require explicit test migration and runtime URLs. Parse both database names and verify each is exactly `ap_employee_test`; if either URL is missing or names another database, **stop**. Never substitute `ap_employee`, `postgres`, `template0`, `template1`, or any other database.
- Never print database passwords or full credential URLs.
- Before applying a migration to a non-disposable or primary development database, verify that its migration URL is configured, then verify the actual connected database identity, role and authority, and current revision. Perform migration-specific data preflight for a safe upgrade. Never infer the target from configuration names alone.
- Preserve records and historical evidence. Account for valid historical rows when adding stricter constraints. Prefer safe, reversible migrations where practical.
- Never reset or wipe databases, replace existing data with test data, or use destructive migration shortcuts. Seek explicit approval before an unrequested destructive operation.

## Tenancy, security, and financial authority

- Never bypass RLS, tenant isolation, RBAC, role separation, or authority gates to simplify implementation or tests. Do not use superuser or `BYPASSRLS` shortcuts for runtime behavior.
- Fail closed when tenant or authority context is missing. Consequential actions require explicit controls and appropriate authority.
- Do not invent financial records, values, approvals, supplier facts, accounting outcomes, or evidence. Preserve audit trails, provenance, and history.
- Never store secrets, credentials, tokens, or private financial data in source, documentation, logs, tests, or Git. Do not expose them in errors or debug output; use appropriate secret management.

## Validation and task closure

- Run focused tests for changed behavior and relevant regressions for affected foundations. Do not weaken tests merely to make a change pass.
- Validate PostgreSQL-specific behavior with real PostgreSQL where practical, including RLS, grants and role separation, migrations, row locking, `SKIP LOCKED`, concurrency, leases and fencing, and constraint or policy semantics.
- Validate migrations structurally and behaviorally where relevant. Do not claim PostgreSQL behavior is fully validated if tests were skipped because explicit test URLs were unavailable.
- Preserve exact-equality security and schema assertions when they intentionally detect unexpected authority or schema drift.
- Review changes and run `git diff --check` before considering a coding task complete. Report skipped tests and validation gaps accurately.
- Keep changes within the task. Do not commit or push unless explicitly requested or the task clearly includes that step.
