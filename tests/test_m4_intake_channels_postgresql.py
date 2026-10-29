"""Real isolated PG channel authority, fencing and replay; no real provider claim."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
from uuid import uuid4, UUID

from fastapi.testclient import TestClient
import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
import pytest
from sqlalchemy import create_engine, text, select, event
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.migration_target import verify_test_identities
from app.domain.models import Organization, ServiceIdentity
from app.domain.email_intake import EmailIntakeRoute
from app.email_ingress.runtime import ServiceRuntime
from app.services.intake import submit_intake, UploadInput, IntakeConflict
from app.storage.local import LocalFilesystemDocumentStorage
from app.machine_api import MachineSettings, create_app
from app.security.oidc import OidcTokenVerifier, OidcVerifierConfiguration
from tests.intake_documents import PDF, PNG
from tests.test_m4_intake_channels import message

ROOT = Path(__file__).resolve().parents[1]
HEAD = "0033_supported_email_machine_intake"
PARENT = "0032_review_runtime_authority"
ISSUER = "https://machine.example.test"
AUDIENCE = "synthetic-intake"


def migrate(direction, revision, check=True):
    result = subprocess.run(
        [sys.executable, "-B", "scripts/run_test_migration.py", direction, revision],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if check:
        assert result.returncode == 0, result.stderr
    return result


def restored_catalog(value):
    """Only PostgreSQL's two exact constant-array cast renderings normalize.

    Re-parsing pg_get_expr moves varchar[] -> text[] casts onto constants.
    No roles, conditions, policy commands, NULL checks or grants normalize.
    """
    if isinstance(value, tuple) or hasattr(value, "_mapping"):
        return tuple(restored_catalog(v) for v in value)
    if not isinstance(value, str):
        return value
    for items in (
        ("AP_WORK_ITEM_STEP", "DOCUMENT_SECURITY_SCAN", "DOCUMENT_UNDERSTANDING"),
        ("DOCUMENT_SECURITY_SCAN", "DOCUMENT_UNDERSTANDING"),
    ):
        whole = (
            "((ARRAY["
            + ", ".join("'" + i + "'::character varying" for i in items)
            + "])::text[])"
        )
        per_item = (
            "(ARRAY["
            + ", ".join("('" + i + "'::character varying)::text" for i in items)
            + "])"
        )
        value = value.replace(per_item, whole)
    return value


@pytest.fixture(scope="module")
def pg():
    urls = verify_test_identities()
    engine = create_engine(urls["TEST_DATABASE_URL"], hide_parameters=True)
    with engine.connect() as c:
        revision = (
            c.scalar(text("SELECT version_num FROM alembic_version"))
            if c.scalar(
                text("SELECT to_regclass('public.alembic_version') IS NOT NULL")
            )
            else None
        )
    if revision is None:
        migrate("upgrade", PARENT)
    elif revision == HEAD:
        migrate("downgrade", PARENT)
    else:
        assert revision == PARENT
    with engine.connect() as c:
        old_function = c.scalar(
            text(
                "SELECT prosrc FROM pg_proc WHERE oid='ap_execution.enqueue_document_scan(uuid)'::regprocedure"
            )
        )
    with engine.begin() as c:
        c.execute(
            text(
                "GRANT SELECT ON users,organization_memberships,roles,role_permissions,membership_role_assignments,permissions,audit_events TO ap_employee_user"
            )
        )
        c.execute(text("GRANT INSERT ON audit_events TO ap_employee_user"))
    from tests.test_m4_document_security_postgresql import security_catalog

    with engine.connect() as c:
        before_catalog = security_catalog(c)
    migrate("upgrade", HEAD)
    value = SimpleNamespace(engine=engine, urls=urls, old_scan_function=old_function)
    try:
        yield value
    finally:
        migrate("downgrade", PARENT)
        with engine.connect() as c:
            assert (
                c.scalar(
                    text(
                        "SELECT prosrc FROM pg_proc WHERE oid='ap_execution.enqueue_document_scan(uuid)'::regprocedure"
                    )
                )
                == old_function
            )
            assert restored_catalog(security_catalog(c)) == restored_catalog(
                before_catalog
            )
        migrate("downgrade", "base")
        with engine.begin() as c:
            c.execute(text("DROP TABLE alembic_version"))
        engine.dispose()


@pytest.fixture
def work(pg, tmp_path, request):
    with Session(pg.engine) as db:
        org = Organization(name="Synthetic channels")
        other = Organization(name="Synthetic other")
        db.add_all([org, other])
        db.flush()
        ids = {}
        for name, purpose, oid, subject in [
            ("A", "MACHINE_INTAKE", org.id, "client-a"),
            ("A2", "MACHINE_INTAKE", org.id, "client-a2"),
            ("B", "EMAIL_INTAKE", org.id, None),
            ("UNMAPPED", "MACHINE_INTAKE", other.id, "other"),
        ]:
            if name == "A2" and getattr(request, "param", None) == "email_replacement":
                purpose, subject = "EMAIL_INTAKE", None
            if name == "A2" and getattr(request, "param", None) == "scanner_A2":
                purpose, subject = "DOCUMENT_SECURITY_SCAN", None
            if name == "A2" and getattr(request, "param", None) in {
                "AP_WORK_ITEM_STEP",
                "DOCUMENT_SECURITY_SCAN",
                "DOCUMENT_UNDERSTANDING",
            }:
                purpose, subject = request.param, None
            role = {
                "A": "ap_employee_worker_test_a",
                "A2": "ap_employee_worker_test_a2",
                "B": "ap_employee_worker_test_b",
                "UNMAPPED": "ap_employee_worker_test_unmapped",
            }[name]
            s = ServiceIdentity(
                organization_id=oid,
                database_role_name=role,
                purpose=purpose,
                status="ACTIVE",
            )
            if subject:
                s.machine_issuer, s.machine_subject, s.machine_audience = (
                    ISSUER,
                    subject,
                    AUDIENCE,
                )
            db.add(s)
            db.flush()
            ids[name] = s.id
        route = EmailIntakeRoute(
            organization_id=org.id,
            processor_service_identity_id=ids["B"],
            provider="synthetic",
            mailbox_identity="synthetic-exclusive",
            inbound_address="ap@example.test",
            source_retention_confirmed=True,
        )
        db.add(route)
        db.commit()
        result = SimpleNamespace(
            org=org.id,
            other=other.id,
            ids=ids,
            route=route.id,
            storage=LocalFilesystemDocumentStorage(tmp_path, 20 * 1024 * 1024),
        )
    try:
        yield result
    finally:
        with pg.engine.begin() as c:
            tables = (
                c.execute(
                    text(
                        "SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r' AND relname NOT IN ('alembic_version','permissions') ORDER BY 1"
                    )
                )
                .scalars()
                .all()
            )
            # Only this disposable module's synthetic fixture data. No runtime
            # behavior bypasses row policies, history guards or tenant context.
            c.execute(
                text(
                    "TRUNCATE "
                    + ",".join('public."' + name + '"' for name in tables)
                    + " CASCADE"
                )
            )


def runtime(pg, work, name="A"):
    key = {
        "A": "TEST_WORKER_A_DATABASE_URL",
        "A2": "TEST_WORKER_A2_DATABASE_URL",
        "B": "TEST_WORKER_B_DATABASE_URL",
        "UNMAPPED": "TEST_WORKER_UNMAPPED_DATABASE_URL",
    }[name]
    return ServiceRuntime(
        os.environ[key],
        work.ids[name],
        work.other if name == "UNMAPPED" else work.org,
        "EMAIL_INTAKE" if name == "B" else "MACHINE_INTAKE",
        environment="testing",
    )


def submit(service, work, key="command", content=PDF):
    with Session(service.engine) as db:
        principal, _ = service.bind(db)
        db.commit()
        return submit_intake(
            db,
            storage=work.storage,
            tenant=principal,
            idempotency_key=key,
            inputs=[UploadInput("invoice.pdf", "application/pdf", BytesIO(content))],
            settings=service.canonical_settings,
            channel="API",
        )


def counts(pg, work):
    with pg.engine.connect() as c:
        c.execute(
            text("SELECT set_config('app.current_organization_id',:org,true)"),
            {"org": str(work.org)},
        )
        return {
            t: c.scalar(
                text(
                    "SELECT count(*) FROM public." + t + " WHERE organization_id=:org"
                ),
                {"org": work.org},
            )
            for t in (
                "intake_submissions",
                "documents",
                "document_content_identities",
                "document_scan_requests",
                "invoices",
                "invoice_versions",
                "document_reviews",
                "document_promotions",
            )
        }


def test_machine_canonical_replay_and_no_financial_authority(pg, work):
    service = runtime(pg, work)
    service.startup()
    failures = []
    event.listen(
        service.engine,
        "handle_error",
        lambda ctx: failures.append(
            getattr(
                getattr(ctx.original_exception, "diag", None),
                "message_primary",
                type(ctx.original_exception).__name__,
            )
        ),
    )
    try:
        first = submit(service, work)
        assert first["status"] == "QUARANTINED", failures
        assert submit(service, work) == first
        second = submit(service, work, key="different")
        assert second["id"] != first["id"]
        assert (
            first["attachments"][0]["document_id"]
            == second["attachments"][0]["document_id"]
        )
        state = counts(pg, work)
        assert (
            state["intake_submissions"] == 2
            and state["documents"] == state["document_scan_requests"] == 1
        )
        assert all(
            state[t] == 0
            for t in (
                "invoices",
                "invoice_versions",
                "document_reviews",
                "document_promotions",
            )
        )
        assert first["status"] == "QUARANTINED"
    finally:
        service.close()


@pytest.mark.parametrize(
    "function",
    [
        "public.review_runtime()",
        "ap_execution.scan_claim()",
        "ap_execution.understanding_claim()",
        "ap_execution.claim_next_step(1)",
    ],
)
def test_integrations_cannot_acquire_review_scanner_or_AP_authority(pg, work, function):
    service = runtime(pg, work)
    try:
        with Session(service.engine) as db:
            with pytest.raises(DBAPIError):
                db.execute(text("SELECT " + function))
            db.rollback()
    finally:
        service.close()


@pytest.mark.parametrize(
    "table",
    [
        "intake_submissions",
        "documents",
        "invoice_versions",
        "document_reviews",
        "document_promotions",
        "inbound_messages",
    ],
)
def test_worker_has_no_direct_write_authority(pg, work, table):
    service = runtime(pg, work)
    try:
        with Session(service.engine) as db:
            assert not db.scalar(
                text(
                    "SELECT has_table_privilege(session_user,:table,'INSERT,UPDATE,DELETE,TRUNCATE')"
                ),
                {"table": "public." + table},
            )
    finally:
        service.close()


def test_empty_lifecycle_and_populated_refusal(pg, work):
    # Binding/route provisioning itself is protected evidence, independent of RLS.
    result = migrate("downgrade", PARENT, check=False)
    assert (
        result.returncode != 0
        and "INGRESS_DOWNGRADE_PROTECTED_EVIDENCE" in result.stderr
    )
    with pg.engine.connect() as c:
        assert c.scalar(text("SELECT version_num FROM alembic_version")) == HEAD


@pytest.fixture(scope="module")
def crypto():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update(kid="synthetic", alg="RS256", use="sig")

    def verifier():
        def transport(request):
            return httpx.Response(
                200,
                json=(
                    {"issuer": ISSUER, "jwks_uri": ISSUER + "/keys"}
                    if request.url.path.endswith("openid-configuration")
                    else {"keys": [jwk]}
                ),
            )

        return OidcTokenVerifier(
            OidcVerifierConfiguration(
                ISSUER,
                AUDIENCE,
                ISSUER + "/.well-known/openid-configuration",
                ("RS256",),
            ),
            http_client=httpx.Client(transport=httpx.MockTransport(transport)),
        )

    def token(subject="client-a", **changes):
        import time

        claims = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": subject,
            "iat": int(time.time()),
            "exp": int(time.time()) + 300,
        }
        claims.update(changes)
        return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "synthetic"})

    return SimpleNamespace(verifier=verifier, token=token)


@contextmanager
def machine(pg, work, crypto, name="A"):
    key = {
        "A": "TEST_WORKER_A_DATABASE_URL",
        "A2": "TEST_WORKER_A2_DATABASE_URL",
        "UNMAPPED": "TEST_WORKER_UNMAPPED_DATABASE_URL",
    }[name]
    settings = MachineSettings(
        _env_file=None,
        database_url=os.environ[key],
        service_identity_id=work.ids[name],
        organization_id=work.other if name == "UNMAPPED" else work.org,
        issuer=ISSUER,
        audience=AUDIENCE,
        discovery_url=ISSUER + "/.well-known/openid-configuration",
        app_environment="testing",
    )
    with TestClient(
        create_app(settings=settings, verifier=crypto.verifier(), storage=work.storage)
    ) as client:
        yield client


def request(
    client, work, crypto, *, key="api", token=None, org=None, metadata=None, content=PDF
):
    oid = org or work.org
    return client.post(
        "/api/v1/organizations/" + str(oid) + "/integrations/intake-submissions",
        headers={
            "Authorization": "Bearer " + (token or crypto.token()),
            "X-Organization-ID": str(oid),
            "Idempotency-Key": key,
        },
        files=[("files", ("invoice.pdf", content, "application/pdf"))],
        data=metadata,
    )


def test_real_local_crypto_machine_route_replay_metadata_and_lost_response(
    pg, work, crypto
):
    with machine(pg, work, crypto) as client:
        first = request(client, work, crypto, metadata={"source_system": "synthetic"})
        assert first.status_code == 202, first.text
        retry = request(client, work, crypto, metadata={"source_system": "synthetic"})
        assert retry.json() == first.json()
        changed = request(client, work, crypto, metadata={"source_system": "changed"})
        assert changed.status_code == 409
        receipt = client.get(
            "/api/v1/organizations/"
            + str(work.org)
            + "/integrations/intake-submissions/"
            + first.json()["id"],
            headers={
                "Authorization": "Bearer " + crypto.token(),
                "X-Organization-ID": str(work.org),
            },
        )
        assert (
            receipt.status_code == 200
            and receipt.headers["cache-control"] == "no-store"
        )


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "https://wrong.example.test"},
        {"aud": "wrong"},
        {"sub": "human-user"},
        {"exp": 1},
        {"nbf": 9999999999},
    ],
)
def test_machine_crypto_and_binding_fail_closed(pg, work, crypto, claims):
    with machine(pg, work, crypto) as client:
        response = request(client, work, crypto, token=crypto.token(**claims))
        assert response.status_code in (401, 403)
        assert counts(pg, work)["intake_submissions"] == 0


@pytest.mark.parametrize(
    "field",
    [
        "user_id",
        "organization_id",
        "invoice_id",
        "vendor_id",
        "legal_entity_id",
        "promotion",
    ],
)
def test_machine_rejects_authority_metadata(pg, work, crypto, field):
    with machine(pg, work, crypto) as client:
        assert (
            request(client, work, crypto, metadata={field: str(uuid4())}).status_code
            == 400
        )


def test_machine_wrong_tenant_and_cross_client_receipt(pg, work, crypto):
    with machine(pg, work, crypto) as client:
        assert request(client, work, crypto, org=work.other).status_code == 403
        first = request(client, work, crypto)
        assert first.status_code == 202, first.text
    with machine(pg, work, crypto, "A2") as other:
        read = other.get(
            "/api/v1/organizations/"
            + str(work.org)
            + "/integrations/intake-submissions/"
            + first.json()["id"],
            headers={
                "Authorization": "Bearer " + crypto.token("client-a2"),
                "X-Organization-ID": str(work.org),
            },
        )
        assert read.status_code == 404


def test_machine_revocation_blocks_new_intake(pg, work, crypto):
    with machine(pg, work, crypto) as client:
        with pg.engine.begin() as c:
            c.execute(
                text("UPDATE service_identities SET status='INACTIVE' WHERE id=:id"),
                {"id": work.ids["A"]},
            )
        assert request(client, work, crypto).status_code == 403


def test_machine_duplicate_authority_header_rejected(pg, work, crypto):
    with machine(pg, work, crypto) as client:
        response = client.post(
            "/api/v1/organizations/"
            + str(work.org)
            + "/integrations/intake-submissions",
            headers=[
                ("Authorization", "Bearer " + crypto.token()),
                ("Authorization", "Bearer " + crypto.token()),
                ("X-Organization-ID", str(work.org)),
                ("Idempotency-Key", "dup"),
            ],
            files={"files": ("x.pdf", PDF, "application/pdf")},
        )
        assert response.status_code == 400


def test_simultaneous_machine_commands_share_exact_bytes(pg, work):
    services = [runtime(pg, work), runtime(pg, work)]
    try:
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda s: submit(s, work), services))
        assert results[0]["id"] == results[1]["id"]
        assert counts(pg, work)["documents"] == 1
    finally:
        for s in services:
            s.close()


def email_worker(pg, work, *, raw=None, provider=None, name="B"):
    from app.email_worker import EmailWorker
    from app.email_ingress.runtime import IngressSettings
    from app.email_ingress.provider import Discovery, MailboxFailure

    class Provider:
        def discover(self, cursor):
            return Discovery("1", ({"uid": "1", "received_at": None},), max(cursor, 1))

        def fetch(self, epoch, uid):
            if raw is None:
                raise MailboxFailure("SOURCE_UNAVAILABLE")
            return BytesIO(raw)

        def close(self):
            pass

    key = "TEST_WORKER_B_DATABASE_URL" if name == "B" else "TEST_WORKER_A2_DATABASE_URL"
    settings = IngressSettings(
        _env_file=None,
        database_url=os.environ[key],
        service_identity_id=work.ids[name],
        organization_id=work.org,
        route_id=work.route,
        mailbox_identity="synthetic-exclusive",
        host="mailbox.example.test",
        username="synthetic",
        password="synthetic-fixture-only",
        app_environment="testing",
    )
    result = EmailWorker(
        settings, provider=provider or Provider(), storage=work.storage
    )
    result.startup()
    return result


def email_state(pg, work):
    with pg.engine.connect() as c:
        c.execute(
            text("SELECT set_config('app.current_organization_id',:org,true)"),
            {"org": str(work.org)},
        )
        rows = c.execute(
            text(
                "SELECT m.id,m.current_job_id,m.plan_sha256,m.outcome_code,j.status,j.attempt_count,m.recovery_generation,m.correlation_id=j.correlation_id FROM inbound_messages m JOIN background_jobs j ON j.id=m.current_job_id WHERE m.organization_id=:org ORDER BY m.id"
            ),
            {"org": work.org},
        ).all()
        return [tuple(r) for r in rows]


def test_email_singleton_rediscovery_multiple_occurrences_and_scan_intent(pg, work):
    worker = email_worker(
        pg,
        work,
        raw=message(
            [("one.pdf", "application/pdf", PDF), ("two.pdf", "application/pdf", PDF)]
        ),
    )
    try:
        assert worker.discover()["received"] == 1
        assert worker.discover()["replayed"] == 1
        result = worker.run_once()
        assert result["job_status"] == "COMPLETED", result
        assert worker.run_once() == "IDLE"
        state = email_state(pg, work)
        assert len(state) == 1 and state[0][3] == "CANONICALIZED" and state[0][7]
        c = counts(pg, work)
        assert (
            c["intake_submissions"]
            == c["documents"]
            == c["document_scan_requests"]
            == 1
        )
        assert (
            c["invoices"]
            == c["invoice_versions"]
            == c["document_reviews"]
            == c["document_promotions"]
            == 0
        )
        with pg.engine.connect() as db:
            assert (
                db.scalar(
                    text(
                        "SELECT count(*) FROM inbound_message_parts WHERE intake_attachment_id IS NOT NULL"
                    )
                )
                == 2
            )
    finally:
        worker.close()


@pytest.mark.parametrize(
    "raw,outcome",
    [
        (message(), "NO_SUPPORTED_ATTACHMENT"),
        (b"Subject: a\r\nSubject: b\r\n\r\n", "MALFORMED_MIME"),
        (message([("bad.zip", "application/zip", b"PK")]), "NO_SUPPORTED_ATTACHMENT"),
    ],
)
def test_email_terminal_handled_without_intake_or_financial_consequence(
    pg, work, raw, outcome
):
    worker = email_worker(pg, work, raw=raw)
    try:
        worker.discover()
        assert worker.run_once()["job_status"] == "COMPLETED"
        assert email_state(pg, work)[0][3] == outcome
        assert (
            counts(pg, work)["intake_submissions"] == counts(pg, work)["documents"] == 0
        )
    finally:
        worker.close()


def test_source_disappearance_is_explicit_dead_letter(pg, work):
    worker = email_worker(pg, work)
    try:
        worker.discover()
        assert worker.run_once()["job_status"] == "DEAD_LETTER"
        assert email_state(pg, work)[0][3] == "SOURCE_UNAVAILABLE"
        assert counts(pg, work)["documents"] == 0
    finally:
        worker.close()


def test_uid_validity_change_pauses_discovery(pg, work):
    worker = email_worker(pg, work, raw=message())
    try:
        worker.discover()
        result = worker.phase(
            "SELECT ap_execution.email_discover(:route,:epoch,CAST(:messages AS jsonb),:cursor)",
            {"route": work.route, "epoch": "2", "messages": "[]", "cursor": 1},
        )
        assert result["code"] == "UID_RECONCILIATION_REQUIRED"
        assert worker.discover() == "UID_RECONCILIATION_REQUIRED"
        assert len(email_state(pg, work)) == 1
    finally:
        worker.close()


def test_uncommitted_claim_cannot_authorize_parse_plan(pg, work):
    worker = email_worker(pg, work, raw=message())
    try:
        worker.discover()
        with Session(worker.runtime.engine) as db:
            worker.runtime.bind(db)
            claim = db.scalar(text("SELECT ap_execution.email_claim()"))
            with pytest.raises(DBAPIError):
                db.execute(
                    text(
                        'SELECT ap_execution.email_plan(:r,:j,:run,:a,\'{"context":{},"parts":[]}\'::jsonb)'
                    ),
                    {
                        "r": claim["inbound_message_id"],
                        "j": claim["job_id"],
                        "run": claim["run_id"],
                        "a": claim["attempt_number"],
                    },
                )
            db.rollback()
        assert email_state(pg, work)[0][4] == "PENDING"
    finally:
        worker.close()


def test_plan_is_immutable_and_expired_worker_is_fenced(pg, work):
    worker = email_worker(pg, work, raw=message())
    try:
        worker.discover()
        claim = worker.phase("SELECT ap_execution.email_claim()")
        args = {
            "receipt": claim["inbound_message_id"],
            "job": claim["job_id"],
            "run": claim["run_id"],
            "attempt": claim["attempt_number"],
            "plan": json.dumps({"context": {"subject": "synthetic"}, "parts": []}),
        }
        first = worker.phase(
            "SELECT ap_execution.email_plan(:receipt,:job,:run,:attempt,CAST(:plan AS jsonb))",
            args,
        )
        assert (
            worker.phase(
                "SELECT ap_execution.email_plan(:receipt,:job,:run,:attempt,CAST(:plan AS jsonb))",
                args,
            )
            == first
        )
        with pytest.raises(DBAPIError):
            worker.phase(
                "SELECT ap_execution.email_plan(:receipt,:job,:run,:attempt,CAST(:plan AS jsonb))",
                {
                    **args,
                    "plan": json.dumps(
                        {"context": {"subject": "changed"}, "parts": []}
                    ),
                },
            )
        with pg.engine.begin() as db:
            db.execute(
                text("SELECT set_config('app.current_organization_id',:org,true)"),
                {"org": str(work.org)},
            )
            db.execute(
                text(
                    "UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id"
                ),
                {"id": claim["job_id"]},
            )
        with pytest.raises(DBAPIError):
            worker.phase(
                "SELECT ap_execution.email_plan(:receipt,:job,:run,:attempt,CAST(:plan AS jsonb))",
                args,
            )
        assert worker.phase("SELECT ap_execution.email_recover()") == 1
        assert email_state(pg, work)[0][4] == "RETRY"
    finally:
        worker.close()


def test_concurrent_collectors_have_one_durable_receipt(pg, work):
    workers = [
        email_worker(pg, work, raw=message()),
        email_worker(pg, work, raw=message()),
    ]
    try:
        with ThreadPoolExecutor(2) as pool:
            values = list(pool.map(lambda w: w.discover(), workers))
        assert (
            sum(v["received"] for v in values) == 1 and len(email_state(pg, work)) == 1
        )
    finally:
        for worker in workers:
            worker.close()


def test_crash_after_canonical_commit_reuses_submission_on_retry(pg, work, monkeypatch):
    import app.email_worker as implementation

    real = implementation.submit_intake
    lost = [False]

    def after_commit(*args, **kwargs):
        result = real(*args, **kwargs)
        if not lost[0]:
            lost[0] = True
            raise OSError("synthetic lost response")
        return result

    monkeypatch.setattr(implementation, "submit_intake", after_commit)
    worker = email_worker(
        pg, work, raw=message([("invoice.pdf", "application/pdf", PDF)])
    )
    try:
        worker.discover()
        assert worker.run_once()["job_status"] == "RETRY"
        assert counts(pg, work)["documents"] == 1
        with pg.engine.begin() as db:
            db.execute(
                text("SELECT set_config('app.current_organization_id',:org,true)"),
                {"org": str(work.org)},
            )
            db.execute(
                text(
                    "UPDATE background_jobs SET run_after=clock_timestamp() WHERE job_type='EMAIL_INTAKE'"
                )
            )
        assert worker.run_once()["job_status"] == "COMPLETED"
        assert (
            counts(pg, work)["intake_submissions"] == counts(pg, work)["documents"] == 1
        )
        assert email_state(pg, work)[0][5] == 2
    finally:
        worker.close()


def test_completion_lost_ack_reconciles_without_repeating_consequence(
    pg, work, monkeypatch
):
    from sqlalchemy.exc import OperationalError

    worker = email_worker(pg, work, raw=message())
    real = worker.phase

    def lost(sql, values=None):
        result = real(sql, values)
        if "email_finish" in sql:
            raise OperationalError("synthetic lost ack", {}, Exception())
        return result

    monkeypatch.setattr(worker, "phase", lost)
    try:
        worker.discover()
        assert worker.run_once()["result_kind"] == "RECORDED"
        assert email_state(pg, work)[0][4] == "COMPLETED"
    finally:
        worker.close()


@pytest.mark.parametrize("work", ["email_replacement"], indirect=True)
def test_manual_recovery_and_worker_replacement_preserve_original_receipt(pg, work):
    first = email_worker(pg, work)
    try:
        first.discover()
        first.run_once()
        old = email_state(pg, work)[0]
    finally:
        first.close()
    with pg.engine.begin() as db:
        db.execute(
            text(
                "UPDATE email_intake_routes SET processor_service_identity_id=:id WHERE id=:route"
            ),
            {"id": work.ids["A2"], "route": work.route},
        )
        db.execute(
            text("SELECT ap_execution.email_requeue(:receipt)"), {"receipt": old[0]}
        )
    replacement = email_worker(
        pg, work, raw=message([("invoice.pdf", "application/pdf", PDF)]), name="A2"
    )
    try:
        assert replacement.run_once()["job_status"] == "COMPLETED"
        now = email_state(pg, work)[0]
        assert now[0] == old[0] and now[1] != old[1] and now[6] == 1
        assert counts(pg, work)["intake_submissions"] == 1
    finally:
        replacement.close()


@pytest.mark.parametrize(
    "attack",
    [
        "UPDATE email_intake_routes SET organization_id=:other WHERE id=:id",
        "UPDATE email_intake_routes SET mailbox_identity='new' WHERE id=:id",
        "DELETE FROM email_intake_routes WHERE id=:id",
    ],
)
def test_route_identity_and_history_are_immutable(pg, work, attack):
    with pg.engine.begin() as db:
        with pytest.raises(DBAPIError):
            db.execute(text(attack), {"id": work.route, "other": work.other})


def test_email_retry_exhaustion_and_fenced_concurrent_claims(pg, work):
    from app.email_ingress.provider import MailboxFailure

    class Unavailable:
        def fetch(self, *args):
            raise MailboxFailure("PROVIDER_UNAVAILABLE")

        def discover(self, cursor):
            from app.email_ingress.provider import Discovery

            return Discovery("1", ({"uid": "1", "received_at": None},), max(cursor, 1))

        def close(self):
            pass

    workers = [email_worker(pg, work, provider=Unavailable()) for _ in range(2)]
    try:
        workers[0].discover()
        with ThreadPoolExecutor(2) as pool:
            claims = list(
                pool.map(
                    lambda w: w.phase("SELECT ap_execution.email_claim()"), workers
                )
            )
        claim = next(c for c in claims if c)
        assert sum(c is not None for c in claims) == 1
        with pg.engine.begin() as db:
            db.execute(
                text("SELECT set_config('app.current_organization_id',:org,true)"),
                {"org": str(work.org)},
            )
            db.execute(
                text(
                    "UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=:id"
                ),
                {"id": claim["job_id"]},
            )
        assert workers[0].phase("SELECT ap_execution.email_recover()") == 1
        for expected in ("RETRY", "DEAD_LETTER"):
            with pg.engine.begin() as db:
                db.execute(
                    text("SELECT set_config('app.current_organization_id',:org,true)"),
                    {"org": str(work.org)},
                )
                db.execute(
                    text(
                        "UPDATE background_jobs SET run_after=clock_timestamp() WHERE id=:id"
                    ),
                    {"id": claim["job_id"]},
                )
            assert workers[0].run_once()["job_status"] == expected
        with pg.engine.connect() as db:
            db.execute(
                text("SELECT set_config('app.current_organization_id',:org,true)"),
                {"org": str(work.org)},
            )
            assert (
                db.scalar(
                    text("SELECT count(*) FROM background_job_runs WHERE job_id=:id"),
                    {"id": claim["job_id"]},
                )
                == 3
            )
        assert email_state(pg, work)[0][5] == 3
    finally:
        for w in workers:
            w.close()


def test_process_disappears_after_durable_claim(pg, work):
    worker = email_worker(pg, work, raw=message())
    try:
        worker.discover()
        env = dict(
            os.environ, CHANNEL_SERVICE=str(work.ids["B"]), CHANNEL_ORG=str(work.org)
        )
        code = """import os
from uuid import UUID
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.email_ingress.runtime import ServiceRuntime
r=ServiceRuntime(os.environ['TEST_WORKER_B_DATABASE_URL'],UUID(os.environ['CHANNEL_SERVICE']),UUID(os.environ['CHANNEL_ORG']),'EMAIL_INTAKE',environment='testing')
with Session(r.engine) as db:
 r.bind(db);assert db.scalar(text('SELECT ap_execution.email_claim()'));db.commit()
os._exit(73)
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", code],
            env=env,
            cwd=ROOT,
            capture_output=True,
            timeout=20,
        )
        assert result.returncode == 73 and email_state(pg, work)[0][4] == "RUNNING"
        with pg.engine.begin() as db:
            db.execute(
                text("SELECT set_config('app.current_organization_id',:org,true)"),
                {"org": str(work.org)},
            )
            db.execute(
                text(
                    "UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE job_type='EMAIL_INTAKE'"
                )
            )
        assert worker.phase("SELECT ap_execution.email_recover()") == 1
        assert email_state(pg, work)[0][4] == "RETRY"
    finally:
        worker.close()


@pytest.mark.parametrize(
    "kind",
    ["invalid", "oversize", "multifile", "changed_bytes", "rate", "cross_process_lock"],
)
def test_machine_validation_and_ingress_bounds(pg, work, crypto, kind):
    with machine(pg, work, crypto) as client:
        if kind == "invalid":
            assert (
                request(client, work, crypto, content=b"%PDF-broken").status_code == 400
            )
        elif kind == "oversize":
            assert (
                request(
                    client, work, crypto, content=b"x" * (20 * 1024 * 1024 + 1)
                ).status_code
                == 413
            )
        elif kind == "changed_bytes":
            assert request(client, work, crypto).status_code == 202
            assert (
                request(client, work, crypto, content=PNG).status_code == 400
            )  # claimed PDF mismatch is rejected before replay
        elif kind == "multifile":
            response = client.post(
                "/api/v1/organizations/"
                + str(work.org)
                + "/integrations/intake-submissions",
                headers={
                    "Authorization": "Bearer " + crypto.token(),
                    "X-Organization-ID": str(work.org),
                    "Idempotency-Key": "multi",
                },
                files=[
                    ("files", ("x.pdf", PDF, "application/pdf")),
                    ("files", ("y.png", PNG, "image/png")),
                ],
            )
            assert (
                response.status_code == 202 and len(response.json()["attachments"]) == 2
            )
        elif kind == "rate":
            from app.machine_api import RateBound

            client.app.state.rate = RateBound(lambda: 0.0)
            for _ in range(5):
                assert request(client, work, crypto).status_code == 202
            assert request(client, work, crypto).status_code == 429
        else:
            with pg.engine.connect() as db:
                db.execute(
                    text("SELECT pg_advisory_lock(hashtextextended(:key,0))"),
                    {"key": "machine-upload:" + str(work.ids["A"])},
                )
                try:
                    assert request(client, work, crypto).status_code == 429
                finally:
                    db.execute(
                        text("SELECT pg_advisory_unlock(hashtextextended(:key,0))"),
                        {"key": "machine-upload:" + str(work.ids["A"])},
                    )


def test_new_table_force_rls_exact_worker_acl_and_no_public_execution(pg, work):
    with pg.engine.connect() as db:
        rows = db.execute(
            text(
                "SELECT relname,pg_get_userbyid(relowner),relrowsecurity,relforcerowsecurity FROM pg_class WHERE relnamespace='public'::regnamespace AND relname IN ('email_intake_routes','inbound_messages','inbound_message_parts') ORDER BY 1"
            )
        ).all()
        assert len(rows) == 3 and all(
            tuple(r[1:]) == ("ap_employee_migration", True, True) for r in rows
        )
        assert not db.scalar(
            text(
                "SELECT EXISTS(SELECT 1 FROM pg_proc p,LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.pronamespace='ap_execution'::regnamespace AND (p.proname LIKE 'email_%' OR p.proname LIKE 'intake_%') AND a.grantee=0)"
            )
        )
        assert not db.scalar(
            text(
                "SELECT has_table_privilege('ap_employee_worker','public.inbound_messages','INSERT,UPDATE,DELETE,TRUNCATE')"
            )
        )
    service = runtime(pg, work)
    try:
        with Session(service.engine) as db:
            service.bind(db)
            assert db.scalar(text("SELECT count(*) FROM inbound_messages")) == 0
            assert db.scalar(text("SELECT count(*) FROM email_intake_routes")) == 0
            with pytest.raises(DBAPIError):
                db.execute(text("SELECT ap_execution.email_claim()"))
    finally:
        service.close()


@pytest.mark.parametrize("owner", ["ap_employee_migration", "postgres"])
def test_email_and_machine_supported_owner_profiles(pg, work, owner):
    from tests.test_review_runtime_authority_postgresql import topology

    with topology(pg, owner):
        worker = email_worker(
            pg, work, raw=message([("email.pdf", "application/pdf", PDF)])
        )
        service = runtime(pg, work)
        try:
            worker.discover()
            assert worker.run_once()["job_status"] == "COMPLETED"
            assert submit(service, work)["status"] == "QUARANTINED"
            assert counts(pg, work)["documents"] == 1
            human = create_engine(
                pg.urls["TEST_RUNTIME_DATABASE_URL"], hide_parameters=True
            )
            try:
                with human.connect() as db:
                    db.execute(text("SELECT public.review_runtime()"))
            finally:
                human.dispose()
        finally:
            worker.close()
            service.close()


def test_human_status_is_document_read_scoped_and_does_not_expose_source(pg, work):
    from app.domain.models import (
        User,
        OrganizationMembership,
        Role,
        RolePermission,
        MembershipRoleAssignment,
        Permission,
    )
    from app.domain.enums import MembershipStatus
    from app.main import app
    from app.db.session import get_db, get_audit_db
    from app.core.config import Settings, get_settings

    worker = email_worker(
        pg, work, raw=message([("invoice.pdf", "application/pdf", PDF)])
    )
    worker.discover()
    worker.run_once()
    worker.close()
    users = []
    with Session(pg.engine) as db:
        for org, can_read in ((work.org, True), (work.other, True), (work.org, False)):
            user = User(organization_id=org, email=str(uuid4()) + "@example.test")
            db.add(user)
            db.flush()
            membership = OrganizationMembership(
                organization_id=org, user_id=user.id, status=MembershipStatus.ACTIVE
            )
            role = Role(organization_id=org, key=str(uuid4()), name="Synthetic reader")
            db.add_all([membership, role])
            db.flush()
            if can_read:
                db.add(
                    RolePermission(
                        role_id=role.id,
                        permission_id=db.scalar(
                            select(Permission.id).where(
                                Permission.code == "document.read"
                            )
                        ),
                    )
                )
            db.add(
                MembershipRoleAssignment(
                    organization_id=org, membership_id=membership.id, role_id=role.id
                )
            )
            users.append((user.id, org))
        db.commit()
    engine = create_engine(pg.urls["TEST_RUNTIME_DATABASE_URL"], hide_parameters=True)

    def session():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_audit_db] = session
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        app_environment="testing",
        database_url="sqlite+pysqlite://",
        development_auth_enabled=True,
    )
    try:
        with TestClient(app) as client:
            headers = lambda n: {
                "X-User-ID": str(users[n][0]),
                "X-Organization-ID": str(users[n][1]),
            }
            path = "/api/v1/organizations/" + str(work.org)
            listing = client.get(path + "/inbound-messages", headers=headers(0))
            assert listing.status_code == 200, listing.text
            assert len(listing.json()["messages"]) == 1
            mid = listing.json()["messages"][0]["id"]
            detail = client.get(path + "/inbound-messages/" + mid, headers=headers(0))
            assert detail.status_code == 200, detail.text
            assert (
                detail.json()["job_status"] == "COMPLETED"
                and detail.json()["submission_id"]
            )
            assert not any(
                word in detail.text
                for word in (
                    "source_reference",
                    "storage_reference",
                    "database_role_name",
                    "password",
                )
            )
            assert detail.headers["cache-control"] == "no-store"
            assert (
                client.get(
                    path + "/inbound-messages/" + mid, headers=headers(2)
                ).status_code
                == 403
            )
            assert (
                client.get(
                    "/api/v1/organizations/"
                    + str(work.other)
                    + "/inbound-messages/"
                    + mid,
                    headers=headers(1),
                ).status_code
                == 404
            )
            assert (
                client.get(path + "/email-intake-route", headers=headers(0)).json()[
                    "routes"
                ][0]["address"]
                == "ap@example.test"
            )
            with engine.connect() as db:
                assert db.scalar(text("SELECT current_user")) == "ap_employee_user"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


@pytest.mark.parametrize(
    "work",
    ["AP_WORK_ITEM_STEP", "DOCUMENT_SECURITY_SCAN", "DOCUMENT_UNDERSTANDING"],
    indirect=True,
)
def test_wrong_service_purpose_cannot_enter_canonical_intake(pg, work):
    service = runtime(pg, work, "A2")
    try:
        with pytest.raises((DBAPIError, ValueError)):
            service.startup()
    finally:
        service.close()


def test_writable_tenant_guc_cannot_expand_ingress_ceiling(pg, work):
    service = runtime(pg, work)
    try:
        with Session(service.engine) as db:
            db.execute(
                text("SELECT set_config('app.current_organization_id',:org,true)"),
                {"org": str(work.other)},
            )
            with pytest.raises(DBAPIError):
                service.bind(db)
    finally:
        service.close()


def test_uncommitted_receipt_and_job_rollback_then_rediscovery(pg, work):
    worker = email_worker(pg, work, raw=message())
    try:
        with Session(worker.runtime.engine) as db:
            worker.runtime.bind(db)
            db.execute(
                text(
                    "SELECT ap_execution.email_discover(:route,'1','[{\"uid\":\"1\"}]'::jsonb,1)"
                ),
                {"route": work.route},
            )
            db.rollback()
        assert email_state(pg, work) == []
        assert worker.discover()["received"] == 1
    finally:
        worker.close()


@pytest.mark.parametrize(
    "boundary",
    [
        "provider_fetch",
        "parse",
        "after_parse",
        "plan",
        "storage",
        "canonical_commit",
        "completion_commit",
    ],
)
def test_real_email_process_crash_windows_recover_one_consequence(pg, work, boundary, tmp_path, monkeypatch):
    import base64
    import tempfile
    from app.email_ingress import spool

    # Dedicated scratch area: no historical/unrelated operator temp files.
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setenv("TEMP", str(tmp_path))
    monkeypatch.setenv("TMP", str(tmp_path))

    raw = message([("invoice.pdf", "application/pdf", PDF)])
    worker = email_worker(pg, work, raw=raw)
    worker.discover()
    env = dict(
        os.environ,
        CHANNEL_SERVICE=str(work.ids["B"]),
        CHANNEL_ORG=str(work.org),
        CHANNEL_ROUTE=str(work.route),
        CHANNEL_RAW=base64.b64encode(raw).decode(),
        CHANNEL_ROOT=str(work.storage.root),
        CHANNEL_BOUNDARY=boundary,
    )
    code = """import os,base64
from io import BytesIO
from uuid import UUID
import app.email_worker as implementation
from app.email_ingress.runtime import IngressSettings
from app.storage.local import LocalFilesystemDocumentStorage
raw=base64.b64decode(os.environ['CHANNEL_RAW']);boundary=os.environ['CHANNEL_BOUNDARY']
class Provider:
 def fetch(self,*args):
  if boundary=='provider_fetch':os._exit(73)
  return BytesIO(raw)
 def close(self):pass
class Storage(LocalFilesystemDocumentStorage):
 def store(self,**kwargs):
  if boundary=='storage':os._exit(73)
  return super().store(**kwargs)
c=IngressSettings(_env_file=None,database_url=os.environ['TEST_WORKER_B_DATABASE_URL'],service_identity_id=UUID(os.environ['CHANNEL_SERVICE']),organization_id=UUID(os.environ['CHANNEL_ORG']),route_id=UUID(os.environ['CHANNEL_ROUTE']),mailbox_identity='synthetic-exclusive',host='mailbox.example.test',username='synthetic',password='fixture-only',app_environment='testing')
w=implementation.EmailWorker(c,provider=Provider(),storage=Storage(__import__('pathlib').Path(os.environ['CHANNEL_ROOT']),20*1024*1024));w.startup()
phase=w.phase
if boundary in ('plan','completion_commit'):
 def lost(sql,values=None):
  result=phase(sql,values)
  if ('email_plan' in sql and boundary=='plan') or ('email_finish' in sql and boundary=='completion_commit'):os._exit(73)
  return result
 w.phase=lost
if boundary=='parse':
 def lost(*a,**k):os._exit(73)
 implementation.parse_message=lost
if boundary=='after_parse':
 from contextlib import contextmanager
 original_parse=implementation.parse_message
 @contextmanager
 def lost(*a,**k):
  with original_parse(*a,**k) as parsed:
   os._exit(73)
   yield parsed
 implementation.parse_message=lost
if boundary=='canonical_commit':
 original=implementation.submit_intake
 def lost(*a,**k):
  original(*a,**k);os._exit(73)
 implementation.submit_intake=lost
w.run_once()
raise AssertionError('boundary not reached')
"""
    try:
        process = subprocess.run(
            [sys.executable, "-B", "-c", code],
            env=env,
            cwd=ROOT,
            capture_output=True,
            timeout=35,
        )
        assert process.returncode == 73, process.stderr.decode(errors="replace")[-800:]
        if boundary in {"after_parse", "plan", "storage", "canonical_commit"}:
            roots = list(spool.spool_root().glob("gen-*"))
            assert len(roots) == 1
            root = roots[0]
            assert (root / "source").is_file()
            before_cleanup = counts(pg, work)
            assert spool.cleanup_spools() == 0
            metadata = json.loads((root / "owner.json").read_text())
            metadata["created"] -= spool.RETENTION_SECONDS + 1
            (root / "owner.json").write_text(json.dumps(metadata))
            # Actual worker startup after process death reclaims the stale
            # scratch without changing a receipt/submission/document/job.
            before_receipts = email_state(pg, work)
            worker.startup()
            assert not root.exists()
            assert counts(pg, work) == before_cleanup
            assert email_state(pg, work) == before_receipts
        if boundary == "completion_commit":
            assert worker.run_once() == "IDLE"
        else:
            if boundary == "storage":
                from tests.test_m4_intake_postgresql import expire

                expire(
                    SimpleNamespace(migration=pg.engine),
                    SimpleNamespace(organization_id=work.org),
                )
            with pg.engine.begin() as db:
                db.execute(
                    text("SELECT set_config('app.current_organization_id',:org,true)"),
                    {"org": str(work.org)},
                )
                db.execute(
                    text(
                        "UPDATE background_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE job_type='EMAIL_INTAKE'"
                    )
                )
            assert worker.phase("SELECT ap_execution.email_recover()") == 1
            with pg.engine.begin() as db:
                db.execute(
                    text("SELECT set_config('app.current_organization_id',:org,true)"),
                    {"org": str(work.org)},
                )
                db.execute(
                    text(
                        "UPDATE background_jobs SET run_after=clock_timestamp() WHERE job_type='EMAIL_INTAKE'"
                    )
                )
            assert worker.run_once()["job_status"] == "COMPLETED"
        c = counts(pg, work)
        assert (
            c["intake_submissions"]
            == c["documents"]
            == c["document_scan_requests"]
            == 1
        )
        assert c["invoices"] == c["invoice_versions"] == c["document_promotions"] == 0
        assert len(email_state(pg, work)) == 1
    finally:
        worker.close()


def test_machine_audit_replay_conflict_denial_and_private_metadata(pg, work, crypto):
    with machine(pg, work, crypto) as client:
        assert request(client, work, crypto).status_code == 202
        assert request(client, work, crypto).status_code == 202
        assert (
            request(
                client, work, crypto, metadata={"source_system": "changed"}
            ).status_code
            == 409
        )
        assert request(client, work, crypto, org=work.other).status_code == 403
    with pg.engine.connect() as db:
        db.execute(
            text("SELECT set_config('app.current_organization_id',:org,true)"),
            {"org": str(work.org)},
        )
        events = db.execute(
            text(
                "SELECT event_type,metadata::jsonb,actor_user_id,actor_service_identity_id FROM audit_events WHERE actor_service_identity_id=:id"
            ),
            {"id": work.ids["A"]},
        ).all()
        assert {
            "intake.reserved",
            "intake.replayed",
            "intake.conflict",
            "intake.authorization_denied",
        } <= {r[0] for r in events}
        assert all(r[2] is None and r[3] == work.ids["A"] for r in events)
        assert not any(
            k in r[1]
            for r in events
            for k in (
                "subject",
                "body",
                "from",
                "to",
                "filename",
                "token",
                "password",
                "source_system",
                "external_reference",
            )
        )


def test_exact_ingress_protected_function_inventory(pg, work):
    executable = {
        "intake_context",
        "intake_write",
        "email_route",
        "email_discover",
        "email_claim",
        "email_plan",
        "email_finish",
        "email_reconcile",
        "email_recover",
    }
    expected = executable | {
        "intake_identity",
        "email_audit",
        "email_guard",
        "email_requeue",
    }
    with pg.engine.connect() as db:
        rows = db.execute(
            text(
                "SELECT proname,pg_get_userbyid(proowner),prosecdef,provolatile,proparallel,proconfig,has_function_privilege('ap_employee_worker',oid,'EXECUTE') FROM pg_proc WHERE pronamespace='ap_execution'::regnamespace AND (proname LIKE 'email_%' OR proname LIKE 'intake_%')"
            )
        ).all()
        assert {r[0] for r in rows} == expected and len(rows) == len(expected)
        for name, owner, security, volatility, parallel, path, worker_execute in rows:
            assert owner == (
                "ap_employee_migration"
                if name == "email_requeue"
                else "ap_employee_execution_owner"
            )
            assert security == (
                name not in {"email_audit", "email_guard", "email_requeue"}
            )
            assert (volatility, parallel, path) == (
                "v",
                "u",
                ["search_path=pg_catalog, ap_execution, pg_temp"],
            )
            assert worker_execute == (name in executable)
        assert not db.scalar(
            text(
                "SELECT has_function_privilege('ap_employee_worker','ap_execution.enqueue_document_scan(uuid)','EXECUTE')"
            )
        )


def test_provider_auth_configuration_failure_is_recoverable_dead_letter(pg, work):
    from app.email_ingress.provider import MailboxFailure

    worker = email_worker(pg, work)

    def rejected(*args):
        raise MailboxFailure("PROVIDER_AUTH_CONFIG")

    worker.provider.fetch = rejected
    try:
        worker.discover()
        assert worker.run_once()["job_status"] == "DEAD_LETTER"
        assert email_state(pg, work)[0][3] == "PROVIDER_AUTH_CONFIG"
    finally:
        worker.close()


def test_canonical_configured_size_rejection_is_visible_and_handled(pg, work):
    worker = email_worker(
        pg, work, raw=message([("invoice.pdf", "application/pdf", PDF)])
    )
    worker.runtime.canonical_settings.max_document_size_bytes = 50
    try:
        worker.discover()
        assert worker.run_once()["job_status"] == "COMPLETED"
        assert email_state(pg, work)[0][3] == "NO_SUPPORTED_ATTACHMENT"
        with pg.engine.connect() as db:
            assert (
                db.scalar(
                    text(
                        "SELECT disposition FROM inbound_message_parts WHERE filename='invoice.pdf'"
                    )
                )
                == "INTAKE_SIZE_LIMIT"
            )
        assert counts(pg, work)["documents"] == 0
    finally:
        worker.close()
