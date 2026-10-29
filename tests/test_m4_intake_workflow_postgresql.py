"""Slice 6 seams at exact 0033; real PG/worker/local OCR, synthetic transports/scanner."""
from contextlib import contextmanager
from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace
from uuid import UUID, uuid4
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db, get_audit_db, establish_validated_tenant_context
from app.domain.email_intake import EmailIntakeRoute
from app.domain.enums import MembershipStatus
from app.domain.models import (Organization, User, OrganizationMembership, Role, Permission,
    RolePermission, MembershipRoleAssignment, ServiceIdentity, Vendor, InvoiceVersion)
from app.scanning.base import ScanResult, ScanOutcome
from app.schemas.document_review import ReopenReview
from app.services.authorization import TenantContext, AuthorizationDeniedError
from app.services.errors import ResourceNotFoundError
from app.services.intake_workflow import list_workflow, read_workflow
from app.services.document_retrieval import DocumentNotReleasedError
from app.services.document_understanding_read import read_understanding
from app.services import document_review as review
from app.storage.dependencies import get_document_storage
from app.storage.local import LocalFilesystemDocumentStorage
from tests import test_m4_intake_channels_postgresql as channels
from tests import test_m4_document_review_postgresql as trusted
from tests.understanding_documents import pdf

crypto = channels.crypto


def clear_fixture_rows(engine):
    with engine.begin() as c:
        tables = c.scalars(text("SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r' AND relname NOT IN ('alembic_version','permissions') ORDER BY 1")).all()
        c.execute(text("TRUNCATE " + ",".join('public."' + name + '"' for name in tables) + " CASCADE"))


@pytest.fixture(scope="module")
def pg():
    from app.db.migration_target import verify_test_identities
    urls = verify_test_identities()
    engine = create_engine(urls["TEST_DATABASE_URL"], hide_parameters=True)
    with engine.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r'")) == 0
    channels.migrate("upgrade", channels.HEAD)
    runtime = create_engine(urls["TEST_RUNTIME_DATABASE_URL"], hide_parameters=True)
    p = SimpleNamespace(engine=engine, migration=engine, runtime=runtime, urls=urls)
    try:
        with p.engine.begin() as c:
            # Established human API grants used by accepted Slice 4/5 fixtures.
            c.execute(text("GRANT SELECT ON users,external_human_identities,organization_memberships,roles,role_permissions,membership_role_assignments,permissions,audit_events,legal_entities,membership_legal_entity_scopes TO ap_employee_user"))
            c.execute(text("GRANT INSERT ON audit_events TO ap_employee_user"))
            c.execute(text("GRANT SELECT,INSERT ON invoices,vendors TO ap_employee_user"))
            c.execute(text("GRANT UPDATE ON invoices TO ap_employee_user"))
            assert c.scalar(text("SELECT version_num FROM alembic_version")) == channels.HEAD
        yield p
    finally:
        p.runtime.dispose()
        clear_fixture_rows(engine)
        channels.migrate("downgrade", "base")
        with engine.begin() as c:
            c.execute(text("DROP TABLE alembic_version"))
        engine.dispose()


@pytest.fixture
def work(pg, tmp_path):
    with Session(pg.engine, expire_on_commit=False) as db:
        tenants = []
        for _ in range(2):
            org = Organization(name="Synthetic M4 seam " + str(uuid4()))
            db.add(org); db.flush()
            user = User(organization_id=org.id, email=str(uuid4()) + "@example.test")
            db.add(user); db.flush()
            member = OrganizationMembership(organization_id=org.id, user_id=user.id, status=MembershipStatus.ACTIVE)
            role = Role(organization_id=org.id, key=str(uuid4()), name="Synthetic finance")
            db.add_all([member, role]); db.flush()
            for code in ("document.read", "document.upload", "invoice.read", "invoice.review", "invoice.correct", "invoice.create", "vendor.read"):
                db.add(RolePermission(role_id=role.id, permission_id=db.scalar(select(Permission.id).where(Permission.code == code))))
            db.add(MembershipRoleAssignment(organization_id=org.id, membership_id=member.id, role_id=role.id))
            tenants.append(TenantContext(org.id, user.id))
        ids = {}
        for name, purpose, role in (("A", "MACHINE_INTAKE", "ap_employee_worker_test_a"),
            ("A2", "DOCUMENT_SECURITY_SCAN", "ap_employee_worker_test_a2"),
            ("B", "EMAIL_INTAKE", "ap_employee_worker_test_b"),
            ("UNMAPPED", "DOCUMENT_UNDERSTANDING", "ap_employee_worker_test_unmapped")):
            identity = ServiceIdentity(organization_id=tenants[0].organization_id, database_role_name=role, purpose=purpose, status="ACTIVE")
            if name == "A":
                identity.machine_issuer, identity.machine_subject, identity.machine_audience = channels.ISSUER, "client-a", channels.AUDIENCE
            db.add(identity); db.flush(); ids[name] = identity.id
        route = EmailIntakeRoute(organization_id=tenants[0].organization_id, processor_service_identity_id=ids["B"],
            provider="synthetic", mailbox_identity="synthetic-exclusive", inbound_address="ap@example.test", source_retention_confirmed=True)
        vendor = Vendor(organization_id=tenants[0].organization_id, name="Synthetic supplier")
        db.execute(text("SELECT set_config('app.current_organization_id',:org,true)"), {"org": str(tenants[0].organization_id)})
        db.add_all([route, vendor]); db.commit()
        result = SimpleNamespace(a=tenants[0], b=tenants[1], org=tenants[0].organization_id,
            other=tenants[1].organization_id, ids=ids, route=route.id, vendor_id=vendor.id,
            storage=LocalFilesystemDocumentStorage(tmp_path, 20 * 1024 * 1024))
    try:
        yield result
    finally:
        # Exact accepted Slice 5 disposable-fixture teardown; retained production
        # evidence is never deleted by an application command or downgrade.
        clear_fixture_rows(pg.engine)
        get_settings.cache_clear()


@contextmanager
def human(pg, work):
    from app.main import app
    def session():
        with Session(pg.runtime) as db:
            yield db
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_audit_db] = session
    app.dependency_overrides[get_document_storage] = lambda: work.storage
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, app_environment="testing",
        database_url="sqlite+pysqlite://", development_auth_enabled=True)
    try:
        with TestClient(app) as client:
            yield client, {"X-Organization-ID": str(work.org), "X-User-ID": str(work.a.user_id)}
    finally:
        app.dependency_overrides.clear()


def ingress(pg, work, crypto, channel, content=None):
    content = content or pdf()
    if channel == "WEB":
        with human(pg, work) as (client, headers):
            response = client.post(f"/api/v1/organizations/{work.org}/intake-submissions", headers={**headers, "Idempotency-Key": "web"},
                files=[("files", ("invoice.pdf", content, "application/pdf"))])
            assert response.status_code == 202, response.text
            return response.json()
    if channel == "API":
        with channels.machine(pg, work, crypto) as client:
            first = channels.request(client, work, crypto, content=content)
            again = channels.request(client, work, crypto, content=content)
            assert first.status_code == again.status_code == 202
            assert first.json()["id"] == again.json()["id"]
            conflict = channels.request(client, work, crypto, content=pdf((("Invoice", "Different document"),)))
            assert conflict.status_code == 409
            return first.json()
    worker = channels.email_worker(pg, work, raw=channels.message([("invoice.pdf", "application/pdf", content)]))
    try:
        worker.discover(); assert worker.run_once()["job_status"] == "COMPLETED"
        worker.discover()
        assert worker.run_once() == "IDLE"
    finally:
        worker.close()
    with Session(pg.runtime) as db:
        return list_workflow(db, tenant=work.a)["items"][0]


def run_worker(work, monkeypatch, kind, *, scanner=None, provider=None):
    from app.scan_worker import ScanWorker
    from app.understanding_worker import UnderstandingWorker
    scan = kind == "scan"
    monkeypatch.setenv("WORKER_DATABASE_URL", os.environ["TEST_WORKER_A2_DATABASE_URL" if scan else "TEST_WORKER_UNMAPPED_DATABASE_URL"])
    monkeypatch.setenv("WORKER_SERVICE_IDENTITY_ID", str(work.ids["A2" if scan else "UNMAPPED"]))
    monkeypatch.setenv("WORKER_ORGANIZATION_ID", str(work.org))
    monkeypatch.setenv("DOCUMENT_STORE_BACKEND", "local")
    get_settings.cache_clear()
    worker = (ScanWorker if scan else UnderstandingWorker)()
    worker.storage = work.storage
    if scan:
        worker.scanner = scanner or getattr(work, "scanner", None) or SimpleNamespace(scan=lambda source: ScanResult(ScanOutcome.CLEAN, "POLICY_ACCEPTED",
            engine_version="1.5.4", definition_version="28000", definition_time=datetime.now(timezone.utc)))
    elif provider:
        worker.provider = provider
    try:
        assert worker.run_once() == "RECORDED"
    finally:
        worker.close()


@pytest.mark.parametrize("channel", ["WEB", "EMAIL", "API"])
def test_channel_to_durable_workers_real_local_candidates_review_and_promotion(pg, work, crypto, monkeypatch, channel):
    receipt = ingress(pg, work, crypto, channel)
    sid = UUID(receipt["id"])
    doc = UUID(receipt["attachments"][0]["document_id"])
    with Session(pg.runtime) as db:
        before = read_workflow(db, tenant=work.a, submission_id=sid)
        assert not before["attachments"][0]["released"]
        assert before["attachments"][0]["understanding"] is None
        with pytest.raises(DocumentNotReleasedError):
            read_understanding(db, tenant=work.a, document_id=doc)
    run_worker(work, monkeypatch, "scan")
    with Session(pg.runtime) as db:
        released = read_workflow(db, tenant=work.a, submission_id=sid)["attachments"][0]
        assert released["released"] and released["understanding"]["job_status"] == "PENDING"
    # New process object and transaction after ingress and scan have committed.
    run_worker(work, monkeypatch, "understand")
    with Session(pg.runtime) as db:
        state = read_workflow(db, tenant=work.a, submission_id=sid)
        attachment = state["attachments"][0]
        assert state["channel"] == channel and state["attention_required"]
        assert attachment["understanding"]["classification"] == "INVOICE"
        assert attachment["review"]["state"] == "NEEDS_REVIEW"
        candidates = read_understanding(db, tenant=work.a, document_id=doc)
        assert candidates["candidate_only"] and candidates["headers"] and candidates["lines"]
        assert any(f["evidence"] for f in candidates["headers"])
        source = doc, UUID(candidates["attempt_id"])
    opened = trusted.initialize(pg, work, source)
    saved = trusted.save(pg, work, source, opened)
    with pytest.raises(review.ReviewError) as stale:
        trusted.save(pg, work, source, opened, key="stale-save")
    assert stale.value.status == 412
    promoted = trusted.promote(pg, work, source, saved)
    assert trusted.promote(pg, work, source, saved) == promoted
    with Session(pg.runtime) as db:
        final = read_workflow(db, tenant=work.a, submission_id=sid)
        assert not final["attention_required"]
        assert final["attachments"][0]["review"]["promotion"]["invoice_version_id"] == promoted["invoice_version_id"]
        version = db.get(InvoiceVersion, UUID(promoted["invoice_version_id"]))
        assert version.invoice_number == "INV-123" and version.total == 200
        assert list_workflow(db, tenant=work.a, attention_only=True)["items"] == []
    with Session(pg.runtime) as db:
        with pytest.raises(ResourceNotFoundError):
            read_workflow(db, tenant=work.b, submission_id=sid)
    with Session(pg.runtime) as db:
        current = review.read_review(db, tenant=work.a, document_id=doc)
        review.reopen_review(db, tenant=work.a, document_id=doc,
            payload=ReopenReview(expected_invoice_row_version=1), expected=current["row_version"], key="reopen")
        pending = read_workflow(db, tenant=work.a, submission_id=sid)["attachments"][0]["review"]
        assert pending["invoice_id"] == promoted["invoice_id"] and pending["promotion"] is None
        assert db.get(InvoiceVersion, UUID(promoted["invoice_version_id"])).total == 200
    # A machine bearer has no human route authority, even for its own source.
    with human(pg, work) as (client, headers):
        response = client.get(f"/api/v1/organizations/{work.org}/intake-workflow/{sid}", headers=headers)
        assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
        for forbidden in ("storage_reference", "content_sha256", "provider", "snapshot", "source_text"):
            assert forbidden not in response.text
        from app.api import identity
        from app.main import app
        monkeypatch.setattr(identity, "get_oidc_token_verifier", lambda settings: crypto.verifier())
        app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None,
            app_environment="testing", database_url="sqlite+pysqlite://", development_auth_enabled=False)
        denied = client.post(f"/api/v1/organizations/{work.org}/documents/{doc}/review/promote",
            headers={"Authorization": "Bearer " + crypto.token(), "X-Organization-ID": str(work.org)}, json={})
        assert denied.status_code == 403


def test_receipt_pagination_privacy_errors_and_scope(pg, work, crypto):
    receipt = ingress(pg, work, crypto, "WEB")
    ingress(pg, work, crypto, "API")  # same bytes share Document, distinct transport receipt
    with Session(pg.runtime) as db:
        first = list_workflow(db, tenant=work.a, limit=1)
        second = list_workflow(db, tenant=work.a, limit=1, offset=first["next_offset"])
        assert len(first["items"]) == len(second["items"]) == 1
        assert first["items"][0]["id"] != second["items"][0]["id"]
        assert first["items"][0]["attachments"][0]["document_id"] == second["items"][0]["attachments"][0]["document_id"]
    with Session(pg.runtime) as db:
        assert list_workflow(db, tenant=work.b)["items"] == []
    with human(pg, work) as (client, headers):
        path = f"/api/v1/organizations/{work.org}/intake-workflow"
        for suffix, status in (("?limit=26", 422), ("/not-a-uuid", 422), ("/" + str(uuid4()), 404)):
            response = client.get(path + suffix, headers=headers)
            assert response.status_code == status
            assert response.headers["cache-control"] == "private, no-store"
        denied = client.get(path, headers={"X-Organization-ID": str(work.org)})
        assert denied.status_code == 401 and "no-store" in denied.headers["cache-control"]


def test_read_service_rejects_machine_principal(pg, work):
    service = channels.runtime(pg, work)
    try:
        service.startup()
        with Session(service.engine) as db:
            principal, _ = service.bind(db)
            with pytest.raises(AuthorizationDeniedError):
                list_workflow(db, tenant=principal)
    finally:
        service.close()


@pytest.mark.parametrize("promoted", [False, True])
def test_unpromoted_and_promoted_entity_scope_hides_whole_receipt(pg, work, crypto, monkeypatch, promoted):
    receipt = ingress(pg, work, crypto, "WEB")
    sid, doc = UUID(receipt["id"]), UUID(receipt["attachments"][0]["document_id"])
    run_worker(work, monkeypatch, "scan"); run_worker(work, monkeypatch, "understand")
    with Session(pg.runtime) as db:
        attempt = UUID(read_understanding(db, tenant=work.a, document_id=doc)["attempt_id"])
    source = doc, attempt
    opened = trusted.initialize(pg, work, source)
    entity = uuid4()
    with pg.engine.begin() as c:
        c.execute(text("INSERT INTO legal_entities(id,organization_id,name,status) VALUES(:id,:org,'Synthetic scope','ACTIVE')"), {"id": entity, "org": work.org})
        c.execute(text("INSERT INTO membership_legal_entity_scopes(id,organization_id,membership_id,legal_entity_id) SELECT :id,:org,id,:entity FROM organization_memberships WHERE user_id=:usr AND organization_id=:org"),
            {"id": uuid4(), "org": work.org, "usr": work.a.user_id, "entity": entity})
    snapshot = trusted.ready_snapshot(opened, work); snapshot["legal_entity_id"] = str(entity)
    saved = trusted.save(pg, work, source, opened, snapshot)
    if promoted:
        trusted.promote(pg, work, source, saved)
    with pg.engine.begin() as c:
        c.execute(text("DELETE FROM membership_legal_entity_scopes WHERE legal_entity_id=:id"), {"id": entity})
    with Session(pg.runtime) as db:
        with pytest.raises(AuthorizationDeniedError):
            read_workflow(db, tenant=work.a, submission_id=sid)
    with Session(pg.runtime) as db:
        assert list_workflow(db, tenant=work.a)["items"] == []
    with human(pg, work) as (client, headers):
        denied = client.get(f"/api/v1/organizations/{work.org}/intake-workflow/{sid}", headers=headers)
        assert denied.status_code == 403 and "invoice.pdf" not in denied.text


@pytest.mark.parametrize("stage", ["scan", "understand"])
def test_transient_failure_projection_retains_retry_and_quarantine_boundary(pg, work, crypto, monkeypatch, stage):
    from app.understanding.contract import failure
    receipt = ingress(pg, work, crypto, "WEB")
    if stage == "scan":
        scanner = SimpleNamespace(scan=lambda source: ScanResult(ScanOutcome.TECHNICAL_ERROR, "SCANNER_TIMEOUT"))
        run_worker(work, monkeypatch, "scan", scanner=scanner)
    else:
        run_worker(work, monkeypatch, "scan")
        provider = SimpleNamespace(understand=lambda *args, **kwargs: failure("PROVIDER_TIMEOUT"))
        run_worker(work, monkeypatch, "understand", provider=provider)
    with Session(pg.runtime) as db:
        state = read_workflow(db, tenant=work.a, submission_id=UUID(receipt["id"]))["attachments"][0]
        if stage == "scan":
            assert state["scan_job_status"] == "RETRY" and state["scan_next_attempt_at"]
            assert not state["released"] and state["understanding"] is None
        else:
            assert state["released"] and state["understanding"]["job_status"] == "RETRY"
            assert state["understanding"]["problem"] == "PROVIDER_TIMEOUT" and state["understanding"]["next_attempt_at"]
            assert state["review"] is None  # technical retry is not a human assertion
