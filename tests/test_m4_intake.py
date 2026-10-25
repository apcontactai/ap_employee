"""Bounded byte validation, HTTP contract and SQLite-compatible read models."""
from io import BytesIO
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.domain.intake import DocumentContentIdentity, IntakeAttachment, IntakeStoredObject, IntakeSubmission
from app.domain.models import APWorkItem, AuditEvent, BackgroundJob, Document, Invoice
from app.services.authorization import TenantContext
from app.services.intake import IntakeError, UploadInput, prepare_uploads, safe_filename, submit_intake
from app.storage.local import LocalFilesystemDocumentStorage

from tests.intake_documents import PDF, PNG, JPEG, pdf_bytes


def settings(**kw):
    return Settings(_env_file=None, app_environment="testing", database_url="sqlite+pysqlite://", **kw)


@pytest.mark.parametrize("filename,expected", [
    ("../../invoice.pdf", "invoice.pdf"), (r"C:\secret\invoice.pdf", "invoice.pdf"),
    ("\x00ab\u202ecd.pdf", "abcd.pdf"), (" . ", "document"),
    ("a"*300, "a"*255), ("cafe\u0301.pdf", "café.pdf"),
])
def test_safe_filename(filename, expected):
    assert safe_filename(filename) == expected


@pytest.mark.parametrize("content,name,mime,code", [
    (b"", "a.pdf", "application/pdf", "EMPTY"),
    (b"%PDF-1.7\nbroken", "a.pdf", "application/pdf", "MALFORMED"),
    (b"<script>x</script>", "a.pdf", "application/pdf", "MALFORMED"),
    (b"PK\x03\x04archive", "a.zip", "application/zip", "MALFORMED"),
    (PDF, "a.png", "application/pdf", "EXTENSION"),
    (PDF, "a.pdf", "image/png", "CONTENT_TYPE"),
])
def test_bad_content_is_bounded(content, name, mime, code):
    with pytest.raises(IntakeError, match=code):
        prepare_uploads([UploadInput(name, mime, BytesIO(content))], settings())


def test_streamed_hash_and_rewind():
    result = prepare_uploads([UploadInput("a.pdf", "application/octet-stream", BytesIO(PDF))], settings())
    try:
        assert result[0].digest == sha256(PDF).hexdigest()
        assert result[0].size == len(PDF)
        assert result[0].source.read() == PDF
    finally:result[0].source.close()


@pytest.mark.parametrize("count,total,per_file", [(11, 10000, 1000), (2, len(PDF), 1000), (1, 1000, 10)])
def test_count_aggregate_and_file_limits(count, total, per_file):
    with pytest.raises(IntakeError):
        prepare_uploads([UploadInput("a.pdf", "application/pdf", BytesIO(PDF)) for _ in range(count)],
                        settings(intake_max_total_bytes=total, max_document_size_bytes=per_file))


def test_nonseekable_input_is_spooled_and_bounded():
    class Stream:
        def __init__(self):self.data = BytesIO(PDF)
        def read(self, n):
            assert n <= 65536
            return self.data.read(n)
    p = prepare_uploads([UploadInput("a.pdf", None, Stream())], settings())[0]
    assert p.source.read() == PDF
    p.source.close()


def upload(api_context, seeded_tenant, key="same", content=PDF, files=None, headers=None, channel="WEB"):
    return api_context.client.post(f"/api/v1/organizations/{seeded_tenant.organization_one_id}/intake-submissions?channel={channel}",
        headers={**(headers or seeded_tenant.headers_for_one()), "Idempotency-Key": key},
        files=files or [("files", ("a.pdf", content, "application/pdf"))])


@pytest.fixture
def allowed(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "document.upload", "document.read")
    return api_context, seeded_tenant


def test_http_multifile_replay_status_and_no_business_work(allowed):
    ctx, tenant = allowed
    files = [("files", (f"{n}.pdf", PDF, "application/pdf")) for n in range(2)]
    first = upload(ctx, tenant, files=files)
    assert first.status_code == 202, first.json()
    body = first.json()
    assert body["status"] == "QUARANTINED"
    assert len(body["attachments"]) == 2
    assert len({a["document_id"] for a in body["attachments"]}) == 1
    replay = upload(ctx, tenant, files=files)
    assert replay.json() == body
    response = ctx.client.get(f"/api/v1/organizations/{tenant.organization_one_id}/intake-submissions/{body['id']}", headers=tenant.headers_for_one())
    assert response.json() == body
    assert "storage_reference" not in response.text and "content_sha256" not in response.text
    with ctx.session_factory() as db:
        for model, count in ((IntakeSubmission,1), (IntakeAttachment,2), (Document,1), (DocumentContentIdentity,1), (Invoice,0), (APWorkItem,0), (BackgroundJob,0)):
            assert db.scalar(select(func.count()).select_from(model)) == count
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.event_type=="intake.attachment_finalized")) == 2


def test_http_same_key_different_bytes_conflicts(allowed):
    ctx, tenant = allowed
    assert upload(ctx, tenant).status_code == 202
    changed = pdf_bytes(width=144)
    result = upload(ctx, tenant, content=changed)
    assert result.status_code == 409


def test_api_style_has_same_service_no_browser_state(allowed):
    ctx, tenant = allowed
    result = upload(ctx, tenant, channel="API")
    assert result.status_code == 202 and result.json()["channel"] == "API"


def test_http_requires_permission_and_rejects_wrong_org(api_context, seeded_tenant):
    assert upload(api_context, seeded_tenant).status_code == 403
    assert upload(api_context, seeded_tenant, headers=seeded_tenant.headers_for_two()).status_code == 403


def test_status_cross_tenant_not_found(allowed, grant_permissions):
    ctx, tenant = allowed
    result = upload(ctx, tenant).json()
    grant_permissions(tenant.user_two_id, tenant.organization_two_id, "document.read")
    response = ctx.client.get(f"/api/v1/organizations/{tenant.organization_two_id}/intake-submissions/{result['id']}", headers=tenant.headers_for_two())
    assert response.status_code == 404


@pytest.mark.parametrize("content,name,mime", [(b"", "a.pdf", "application/pdf"), (b"bad", "a.pdf", "application/pdf"), (PDF, "a.zip", "application/pdf"), (PDF,"a.pdf","text/html")])
def test_http_invalid_files_create_no_receipt(allowed, content, name, mime):
    ctx, tenant = allowed
    response = upload(ctx, tenant, files=[("files", (name, content, mime))])
    assert response.status_code == 400
    with ctx.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(IntakeSubmission)) == 0


def test_http_too_many_files(allowed):
    ctx, tenant = allowed
    assert upload(ctx, tenant, files=[("files",("a.pdf",PDF,"application/pdf"))]*11).status_code == 413


def test_storage_inspection_and_exclusive_write(tmp_path):
    storage = LocalFilesystemDocumentStorage(tmp_path, 1024)
    org, identity = uuid4(), uuid4()
    stored = storage.store(organization_id=org, document_id=identity, source=BytesIO(PDF))
    assert storage.inspect(stored.storage_reference) == stored
    with pytest.raises(FileExistsError):storage.store(organization_id=org, document_id=identity, source=BytesIO(PDF))
    with pytest.raises(FileNotFoundError):storage.inspect(f"{org}/{uuid4()}")
    with pytest.raises(ValueError):storage.inspect("../../outside")


def test_storage_partial_failure_cleans_only_its_write(tmp_path):
    class Broken:
        def read(self, n):raise OSError("synthetic")
    storage = LocalFilesystemDocumentStorage(tmp_path, 1024)
    org, identity = uuid4(), uuid4()
    with pytest.raises(OSError):storage.store(organization_id=org, document_id=identity, source=Broken())
    assert list(tmp_path.rglob(str(identity))) == []


def test_legacy_http_upload_is_deprecated_without_writing(allowed, grant_permissions):
    from tests.test_document_evidence import _create_invoice
    ctx,tenant=allowed
    identity=_create_invoice(ctx,tenant)
    response=ctx.client.post(f"/api/v1/organizations/{tenant.organization_one_id}/invoices/{identity}/documents",
        headers=tenant.headers_for_one(),files={"file":("a.pdf",PDF,"application/pdf")})
    assert response.status_code==410
    with ctx.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Document))==0


def test_invalid_idempotency_key_rejected(allowed):
    ctx,tenant=allowed
    assert upload(ctx,tenant,key="bad key").status_code==400


@pytest.mark.parametrize("path",["/intake-submissions","/invoices/example/documents"])
def test_stream_body_limit_cannot_be_bypassed_by_content_length(path):
    import asyncio
    from fastapi import HTTPException
    from app.api.routers.intake import IntakeBodyLimit
    async def exercise():
        async def child(scope,receive,send):
            while (await receive()).get("more_body"):pass
        async def receive():return {"type":"http.request","body":b"x"*(1024*1024),"more_body":True}
        with pytest.raises(HTTPException) as error:
            await IntakeBodyLimit(child)({"type":"http","method":"POST","path":path},receive,None)
        assert error.value.status_code==413
    asyncio.run(exercise())


def test_api_operational_error_is_bounded_without_exception_text(allowed,monkeypatch):
    import app.api.routers.intake as router
    ctx,tenant=allowed
    def fail(*a,**kw):raise OSError("SYNTHETIC_PRIVATE_MARKER")
    monkeypatch.setattr(router,"submit_intake",fail)
    response=upload(ctx,tenant)
    assert response.status_code==503
    assert response.json()=={"detail":"INTAKE_TEMPORARILY_UNAVAILABLE"}


@pytest.mark.parametrize("mime,content,name",[
    ("image/png", PNG, "a.png"),
    ("image/jpeg", JPEG, "a.jpg"),
])
def test_genuine_images_are_validated_without_security_release(mime,content,name):
    p=prepare_uploads([UploadInput(name,mime,BytesIO(content))],settings())[0]
    assert p.detected_type==mime
    p.source.close()


def test_orchestrator_refuses_to_commit_unrelated_pending_changes(allowed):
    from app.domain.models import Organization
    ctx,tenant=allowed
    with ctx.session_factory() as db:
        db.add(Organization(name="Unrelated uncommitted work"))
        with pytest.raises(IntakeError,match="CLEAN_SESSION"):
            submit_intake(db,storage=LocalFilesystemDocumentStorage(ctx.storage_root,1024*1024),
                tenant=TenantContext(tenant.organization_one_id,tenant.user_one_id),idempotency_key="key",
                inputs=[UploadInput("a.pdf","application/pdf",BytesIO(PDF))],settings=settings())
        db.rollback()
    with ctx.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(IntakeSubmission))==0


@pytest.mark.parametrize("aggregate",[False,True])
def test_http_file_and_aggregate_limits_are_enforced_before_reservation(allowed,aggregate):
    from app.main import app
    from app.core.config import get_settings
    ctx,tenant=allowed
    original=app.dependency_overrides[get_settings]
    app.dependency_overrides[get_settings]=lambda: Settings(_env_file=None,app_environment="testing",
        database_url="sqlite+pysqlite://",development_auth_enabled=True,
        max_document_size_bytes=len(PDF) if aggregate else len(PDF)-1,intake_max_total_bytes=len(PDF))
    try:
        files=[("files",("a.pdf",PDF,"application/pdf"))]*(2 if aggregate else 1)
        assert upload(ctx,tenant,files=files).status_code==413
        with ctx.session_factory() as db:
            assert db.scalar(select(func.count()).select_from(IntakeSubmission))==0
    finally:app.dependency_overrides[get_settings]=original


def test_http_requires_authenticated_human(allowed):
    ctx,tenant=allowed
    result=ctx.client.post(f"/api/v1/organizations/{tenant.organization_one_id}/intake-submissions",
        headers={"Idempotency-Key":"key"},files=[("files",("a.pdf",PDF,"application/pdf"))])
    assert result.status_code==401
