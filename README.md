# AI Accounts Payable Employee

AI Accounts Payable Employee helps finance teams move invoices from upload to human approval. AI reads the document; application rules check the extracted fields and flag potential duplicates; an authorized person decides whether the invoice can move forward. The system records what changed and who acted.

## What the project does today

- Upload invoice documents and associate them with an organization.
- Extract invoice data with Gemini and record the provider, model, and processing result.
- Validate extracted fields and business rules, and flag potential duplicate invoices for review.
- Route invoices through review, approval, exception handling, and completion.
- Record workflow events for audit and allow eligible failed processing to be restarted.
- Provide a Next.js frontend for interacting with the application and a FastAPI backend for its API and workflow rules.

**Completion is not payment.** A completed invoice has finished this application's review workflow. The app does not release funds, post accounting entries, or approve invoices on its own. Purchase-order and receipt matching and ERP integrations are outside the documented V1 scope.

## How an invoice moves through the app

1. **Upload.** The app receives the invoice document and creates a record.
2. **Extract.** Gemini proposes invoice fields. The original document and the extraction result remain distinct.
3. **Validate.** Application rules check the extracted data and look for duplicates. An invoice that needs correction or hits an operational error goes to review or an exception state.
4. **Approve.** An authorized human reviews the invoice and approves it before completion.
5. **Complete.** The app records the outcome and its audit history. It does not send payment instructions.

## Repository layout

| Path | Contents |
| --- | --- |
| [`app/`](app/) | FastAPI API, invoice services, and workflow rules |
| [`frontend/`](frontend/) | Next.js and TypeScript web app |
| [`alembic/`](alembic/) | PostgreSQL schema migrations |
| [`tests/`](tests/) | Backend and workflow tests |
| [`docs/`](docs/) | Database roles, operations, and implementation notes |

## Local development

The backend requires Python 3.11+ and a PostgreSQL database with the application's schema and runtime role already provisioned. The commands below are for a **development database**, not a production deployment.

```bash
git clone https://github.com/apcontactai/ap_employee.git
cd ap_employee
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
```

In Windows PowerShell, activate the environment with `.\.venv\Scripts\Activate.ps1` instead of `source`.

Set `DATABASE_URL` to your restricted development PostgreSQL connection string, then start the backend:

```bash
python -m uvicorn app.main:app --reload
```

The API exposes [health status](http://localhost:8000/health) and [interactive documentation](http://localhost:8000/docs). Review [BACKEND.md](BACKEND.md) and [Database roles](docs/DATABASE_ROLES.md) before creating a database, running migrations, configuring authentication or enabling real extraction. Do not use migration credentials as the application's runtime credentials.

In a second terminal, from the repository root:

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). Starting the web server alone does not provision a user, configure sign-in, or make a workspace available. See [BACKEND.md](BACKEND.md) for those prerequisites and the isolated test-suite setup.

## Data and feedback

Use fictional invoices for demos and tests. Keep API keys, database credentials, and real invoice documents out of Git and public issue reports.

For a bug report, include the expected behavior, actual behavior, and steps to reproduce it with a fictional invoice. The [Architecture notes](ARCHITECTURE.md) explain where workflow rules and approval decisions belong.
