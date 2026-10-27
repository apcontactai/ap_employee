# Backend foundation

## Prerequisites

- Python 3.11 or newer
- A local PostgreSQL instance and a database for this project

No cloud storage, AI provider, queue, or frontend is required. Document uploads are saved beneath the controlled local path configured by `DOCUMENT_STORAGE_ROOT`.

## Configuration

Set these environment variables as applicable:

- `DATABASE_URL` — restricted application-runtime PostgreSQL SQLAlchemy URL, for example `postgresql+psycopg://<runtime-user>:<password>@localhost:5432/ap_employee`
- `MIGRATION_DATABASE_URL`: explicit migration-role configuration for guarded online Alembic; never inferred from application settings or `DATABASE_URL`
- `MIGRATION_TARGET_MODE`: explicit `TEST` or deliberately authorized `PRIMARY`; no default. See `docs/PRIMARY_AUTHORITY_REMEDIATION.md` for exact identity/revision guards
- `DOCUMENT_STORAGE_ROOT` — optional local directory for uploaded files; defaults to `data/documents`
- `MAX_DOCUMENT_SIZE_BYTES` — optional maximum upload size; defaults to 20 MiB

Do not put real credentials in this file or in source control.
See `docs/DATABASE_ROLES.md` for the manual administrative role setup and
ownership-normalization procedure. Application startup does not require or use
`MIGRATION_DATABASE_URL`.

New migration-owned tables and sequences receive no automatic runtime access.
The migration introducing an object must explicitly grant only the operations
its runtime behavior requires. The current schema uses application-generated
UUID identifiers and does not require sequence privileges.

## Run locally

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -e ".[dev]"
# For a disposable test schema only, first supply all seven private TEST_* URLs.
# This helper verifies them and launches a fresh sanitized TEST Alembic process.
py -B scripts/run_test_migration.py upgrade 0032_review_runtime_authority
# Application startup below assumes a separately authorized, verified schema.
$env:DATABASE_URL = "postgresql+psycopg://<runtime-user>:<password>@localhost:5432/ap_employee"
uvicorn app.main:app --reload
```

The health endpoint is `GET /health`; interactive API documentation is available at `/docs`.

Production/staging human identity comes from server-validated OIDC credentials,
either directly as a bearer token or through the opaque browser session created
by the provider-neutral OIDC Authorization Code + PKCE login flow. The backend
maps the validated issuer/subject pair to an existing local user and derives
authority from current server-side membership and RBAC records. If the required
OIDC browser configuration is absent, login fails closed with service
unavailable; a production identity provider has not been configured or
end-to-end validated merely by running this repository locally.

Browser clients start login at `GET /api/v1/auth/login`, bootstrap authenticated
state from `GET /api/v1/me`, obtain CSRF material from `GET /api/v1/auth/csrf`
for unsafe cookie-authenticated requests, and revoke the current session with
`POST /api/v1/auth/logout`.

`X-User-ID` is only a development/testing adapter. It is disabled by default,
requires `DEVELOPMENT_AUTH_ENABLED=true`, is rejected outside development and
testing even if the flag is set, and cannot be combined with bearer or browser
credentials. It is never production authentication.

Organization-scoped business routes require the same organization UUID in the
route and `X-Organization-ID`. The header selects request context only: active
membership, permission grants, resource scope and database tenant context are
verified server-side. Repeated raw `Authorization`, `X-User-ID`, or
`X-Organization-ID` fields are rejected as ambiguous before authority is
established. The authenticated frontend binds both the route prefix and the
single organization header to the sole selected active `/me` membership rather
than accepting caller-supplied authority headers.

Organization and user provisioning are not API features of this increment. Create them through controlled local administration before calling tenant-scoped vendor or invoice endpoints.

## Test suite

```powershell
py -B scripts/run_authority_repair_tests.py --real-security -q
```

Most tests use an explicitly isolated in-memory SQLite database to run quickly
without a local PostgreSQL service. PostgreSQL-specific RLS tests run only when
an explicit, safe `TEST_DATABASE_URL` identifies an empty disposable database;
the accepted runner requires all seven explicit TEST identities at loopback:5433 /
`ap_employee_test`, verifies them read-only, and supplies fixed TEST configuration
to a fresh subprocess. For the complete collection, configure the real OCR paths
and isolated security-service prerequisites described in
`docs/PRIMARY_AUTHORITY_REMEDIATION.md`. Older in-process runner entry points do
not establish this new boundary by themselves. Never switch targets after import.

Primary is postgres-owned at `0032_review_runtime_authority`. Repair 0032 is
implemented, independently accepted, committed/pushed, deployed and
post-deployment verified on 27 October 2026; the authority incident is CLOSED.
The restricted runtime read-only guard smoke passed, with roles, memberships,
privileges, RLS, policies and application data unchanged. Complete pre-deployment
backup, isolated restore and FORCE-RLS completeness passed; recovery evidence is
retained. WAL archiving/PITR remains off: snapshot-only recovery. This quick-start
authorizes no primary migration or worker activation. Slice 5 is PAUSED / READY
TO RESUME AS 0033 after repository state-sync closure and separate authorization.
See `docs/PRIMARY_AUTHORITY_REMEDIATION.md` for the deployment/closure record.
