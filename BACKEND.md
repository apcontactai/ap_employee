# Backend foundation

## Prerequisites

- Python 3.11 or newer
- A local PostgreSQL instance and a database for this project

No cloud storage, AI provider, queue, or frontend is required. Document uploads are saved beneath the controlled local path configured by `DOCUMENT_STORAGE_ROOT`.

## Configuration

Set these environment variables before running the application or migrations:

- `DATABASE_URL` — PostgreSQL SQLAlchemy URL, for example `postgresql+psycopg://<user>:<password>@localhost:5432/ap_employee`
- `DOCUMENT_STORAGE_ROOT` — optional local directory for uploaded files; defaults to `data/documents`
- `MAX_DOCUMENT_SIZE_BYTES` — optional maximum upload size; defaults to 20 MiB

Do not put real credentials in this file or in source control.

## Run locally

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -e ".[dev]"
$env:DATABASE_URL = "postgresql+psycopg://<user>:<password>@localhost:5432/ap_employee"
alembic upgrade head
uvicorn app.main:app --reload
```

The health endpoint is `GET /health`; interactive API documentation is available at `/docs`.

The current API uses `X-Organization-ID` and `X-User-ID` headers as a temporary development tenant context. The user must belong to the requested organization. This is deliberately not production authentication and must not be exposed as an internet-facing authorization mechanism.

Organization and user provisioning are not API features of this increment. Create them through controlled local administration before calling tenant-scoped vendor or invoice endpoints.

## Test suite

```powershell
py -m pytest
```

Tests use an explicitly isolated in-memory SQLite database only to run quickly without a local PostgreSQL service. The application and Alembic configuration require PostgreSQL outside the test environment.

