# Backend foundation

## Prerequisites

- Python 3.11 or newer
- A local PostgreSQL instance and a database for this project

No cloud storage, AI provider, queue, or frontend is required. Document uploads are saved beneath the controlled local path configured by `DOCUMENT_STORAGE_ROOT`.

## Configuration

Set these environment variables as applicable:

- `DATABASE_URL` — restricted application-runtime PostgreSQL SQLAlchemy URL, for example `postgresql+psycopg://<runtime-user>:<password>@localhost:5432/ap_employee`
- `MIGRATION_DATABASE_URL` — dedicated schema/migration PostgreSQL SQLAlchemy URL required by Alembic, for example `postgresql+psycopg://<migration-user>:<password>@localhost:5432/ap_employee`; Alembic never falls back to `DATABASE_URL`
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
$env:MIGRATION_DATABASE_URL = "postgresql+psycopg://<migration-user>:<password>@localhost:5432/ap_employee"
alembic upgrade head
$env:DATABASE_URL = "postgresql+psycopg://<runtime-user>:<password>@localhost:5432/ap_employee"
uvicorn app.main:app --reload
```

The health endpoint is `GET /health`; interactive API documentation is available at `/docs`.

The current API uses `X-Organization-ID` and `X-User-ID` headers as a temporary development tenant context. The user must belong to the requested organization. This is deliberately not production authentication and must not be exposed as an internet-facing authorization mechanism.

Organization and user provisioning are not API features of this increment. Create them through controlled local administration before calling tenant-scoped vendor or invoice endpoints.

## Test suite

```powershell
py -m pytest
```

Most tests use an explicitly isolated in-memory SQLite database to run quickly
without a local PostgreSQL service. PostgreSQL-specific RLS tests run only when
an explicit, safe `TEST_DATABASE_URL` identifies an empty disposable database;
the test fixture supplies that already-validated URL to Alembic as
`MIGRATION_DATABASE_URL` and never substitutes `DATABASE_URL`.
