from __future__ import annotations

import asyncio
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import pytest
from sqlalchemy import func, select

import app.services.invoice as invoice_service_module
from app.domain.enums import (
    DocumentSecurityStatus,
    DocumentSource,
    ExtractionStatus,
    LegalEntityStatus,
)
from app.domain.models import (
    AuditEvent,
    Document,
    DocumentLink,
    Invoice,
    InvoiceExtraction,
    InvoiceVersion,
    LegalEntity,
    MembershipLegalEntityScope,
    OrganizationMembership,
    Vendor,
)
from app.services.extraction import extract_invoice_document
from app.services.invoice import attach_document, create_invoice
from app.storage.local import (
    DocumentIntegrityError,
    DocumentTooLargeError,
    LocalFilesystemDocumentStorage,
)


def _create_invoice(api_context, seeded_tenant, *, number: str = "DOC-001"):
    with api_context.session_factory() as db:
        vendor = Vendor(
            organization_id=seeded_tenant.organization_one_id,
            name=f"Document vendor {uuid4()}",
        )
        db.add(vendor)
        db.commit()
        invoice = create_invoice(
            db,
            organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id,
            vendor_id=vendor.id,
            invoice_number=number,
            invoice_date=None,
            currency="INR",
            subtotal=None,
            tax=None,
            total=None,
        )
        return invoice.id


def _storage(api_context, *, maximum: int = 1024 * 1024):
    return LocalFilesystemDocumentStorage(
        api_context.storage_root,
        max_size_bytes=maximum,
    )


def test_local_storage_hash_opaque_key_no_overwrite_and_integrity(tmp_path):
    storage = LocalFilesystemDocumentStorage(tmp_path, max_size_bytes=1024)
    organization_id = uuid4()
    document_id = uuid4()
    content = b"exact source bytes"

    stored = storage.store(
        organization_id=organization_id,
        document_id=document_id,
        source=BytesIO(content),
    )

    assert stored.storage_reference == f"{organization_id}/{document_id}"
    assert stored.size_bytes == len(content)
    assert stored.content_sha256 == sha256(content).hexdigest()
    assert storage.read_verified(
        stored.storage_reference,
        expected_size_bytes=len(content),
        expected_sha256=stored.content_sha256,
    ) == content

    with pytest.raises(FileExistsError):
        storage.store(
            organization_id=organization_id,
            document_id=document_id,
            source=BytesIO(b"replacement"),
        )
    assert storage.read_verified(
        stored.storage_reference,
        expected_size_bytes=len(content),
        expected_sha256=stored.content_sha256,
    ) == content

    with pytest.raises(DocumentIntegrityError, match="size"):
        storage.read_verified(
            stored.storage_reference,
            expected_size_bytes=len(content) + 1,
            expected_sha256=stored.content_sha256,
        )
    with pytest.raises(DocumentIntegrityError, match="hash"):
        storage.read_verified(
            stored.storage_reference,
            expected_size_bytes=len(content),
            expected_sha256="0" * 64,
        )

    storage.delete(stored.storage_reference)
    with pytest.raises(DocumentIntegrityError, match="unavailable"):
        storage.read_verified(
            stored.storage_reference,
            expected_size_bytes=len(content),
            expected_sha256=stored.content_sha256,
        )


def test_local_storage_cleans_partial_oversize_object(tmp_path):
    storage = LocalFilesystemDocumentStorage(tmp_path, max_size_bytes=3)
    with pytest.raises(DocumentTooLargeError):
        storage.store(
            organization_id=uuid4(),
            document_id=uuid4(),
            source=BytesIO(b"too large"),
        )
    assert list(tmp_path.rglob("*.*")) == []


def test_legacy_attachment_history_preserves_truth_and_authority(
    api_context,
    seeded_tenant,
    grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        "document.upload",
        "document.read",
    )
    invoice_id = _create_invoice(api_context, seeded_tenant)
    content = b"same evidence bytes"

    # Historical M2 evidence remains readable. New HTTP uploads are now routed
    # to quarantined intake; use the legacy service only to seed this history.
    with api_context.session_factory() as db:
        for name in ("first.pdf", "replacement.pdf"):
            attach_document(db, storage=LocalFilesystemDocumentStorage(api_context.storage_root, 1024*1024),
                organization_id=seeded_tenant.organization_one_id, actor_user_id=seeded_tenant.user_one_id,
                invoice_id=invoice_id, original_filename=name, content_type="application/pdf", source=BytesIO(content))

    with api_context.session_factory() as db:
        documents = list(
            db.scalars(
                select(Document)
                .where(Document.organization_id == seeded_tenant.organization_one_id)
                .order_by(Document.created_at, Document.id)
            )
        )
        links = list(
            db.scalars(
                select(DocumentLink).where(DocumentLink.invoice_id == invoice_id)
            )
        )
        invoice = db.get(Invoice, invoice_id)
        versions = list(
            db.scalars(select(InvoiceVersion).where(InvoiceVersion.invoice_id == invoice_id))
        )
        events = list(
            db.scalars(
                select(AuditEvent).where(
                    AuditEvent.event_type == "invoice_document.attached",
                    AuditEvent.entity_id.in_([document.id for document in documents]),
                )
            )
        )

        assert len(documents) == len(links) == len(events) == 2
        assert documents[0].id != documents[1].id
        assert {document.content_sha256 for document in documents} == {
            sha256(content).hexdigest()
        }
        assert {document.source for document in documents} == {
            DocumentSource.MANUAL_UPLOAD
        }
        assert {document.security_status for document in documents} == {
            DocumentSecurityStatus.UNASSESSED
        }
        assert {document.created_by_actor_type for document in documents} == {"HUMAN"}
        assert {document.created_by_user_id for document in documents} == {
            seeded_tenant.user_one_id
        }
        assert {link.created_by_actor_type for link in links} == {"HUMAN"}
        assert {link.created_by_user_id for link in links} == {
            seeded_tenant.user_one_id
        }
        assert len(versions) == 1
        assert invoice.current_version_id == versions[0].id


def test_document_link_and_audit_rollback_removes_only_new_storage_object(
    api_context,
    seeded_tenant,
    monkeypatch,
):
    invoice_id = _create_invoice(api_context, seeded_tenant, number="DOC-ROLLBACK")
    storage = _storage(api_context)

    def fail_audit(*args, **kwargs):
        raise RuntimeError("simulated audit failure")

    monkeypatch.setattr(invoice_service_module, "record_audit_event", fail_audit)
    with api_context.session_factory() as db:
        with pytest.raises(RuntimeError, match="simulated audit failure"):
            attach_document(
                db,
                storage=storage,
                organization_id=seeded_tenant.organization_one_id,
                actor_user_id=seeded_tenant.user_one_id,
                invoice_id=invoice_id,
                original_filename="rollback.pdf",
                content_type="application/pdf",
                source=BytesIO(b"rollback bytes"),
            )
        assert db.scalar(select(func.count()).select_from(Document)) == 0
        assert db.scalar(select(func.count()).select_from(DocumentLink)) == 0
        assert db.scalar(
            select(func.count()).select_from(AuditEvent).where(
                AuditEvent.event_type == "invoice_document.attached"
            )
        ) == 0
    assert [path for path in api_context.storage_root.rglob("*") if path.is_file()] == []


def test_late_commit_failure_rolls_back_document_link_and_audit(
    api_context,
    seeded_tenant,
    monkeypatch,
):
    invoice_id = _create_invoice(api_context, seeded_tenant, number="DOC-LATE-ROLLBACK")
    storage = _storage(api_context)
    with api_context.session_factory() as db:
        def fail_after_staged_flush() -> None:
            db.flush()
            assert db.scalar(select(func.count()).select_from(Document)) == 1
            assert db.scalar(select(func.count()).select_from(DocumentLink)) == 1
            assert db.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.event_type == "invoice_document.attached"
                )
            ) == 1
            raise RuntimeError("simulated late commit failure")

        monkeypatch.setattr(db, "commit", fail_after_staged_flush)
        with pytest.raises(RuntimeError, match="simulated late commit failure"):
            attach_document(
                db,
                storage=storage,
                organization_id=seeded_tenant.organization_one_id,
                actor_user_id=seeded_tenant.user_one_id,
                invoice_id=invoice_id,
                original_filename="late-rollback.pdf",
                content_type="application/pdf",
                source=BytesIO(b"late rollback bytes"),
            )
        assert db.scalar(select(func.count()).select_from(Document)) == 0
        assert db.scalar(select(func.count()).select_from(DocumentLink)) == 0
        assert db.scalar(
            select(func.count()).select_from(AuditEvent).where(
                AuditEvent.event_type == "invoice_document.attached"
            )
        ) == 0
    assert [path for path in api_context.storage_root.rglob("*") if path.is_file()] == []


class _CountingExtractionService:
    provider_name = "must-not-run"

    def __init__(self) -> None:
        self.calls = 0

    async def extract(self, request, content, content_type):
        self.calls += 1
        raise AssertionError("provider must not receive unverified bytes")


@pytest.mark.parametrize("tamper", ["missing", "size", "hash"])
def test_extraction_integrity_failure_prevents_provider_call(
    api_context,
    seeded_tenant,
    tamper,
):
    invoice_id = _create_invoice(
        api_context,
        seeded_tenant,
        number=f"DOC-INTEGRITY-{tamper}",
    )
    storage = _storage(api_context)
    with api_context.session_factory() as db:
        projection = attach_document(
            db,
            storage=storage,
            organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id,
            invoice_id=invoice_id,
            original_filename="integrity.pdf",
            content_type="application/pdf",
            source=BytesIO(b"original"),
        )
        document = db.get(Document, projection.id)
        assert document is not None
        if tamper == "missing":
            storage.delete(document.storage_reference)
        else:
            path = next(
                path
                for path in api_context.storage_root.rglob("*")
                if path.is_file()
            )
            path.write_bytes(b"different-size" if tamper == "size" else b"tampered")

        provider = _CountingExtractionService()
        extraction = asyncio.run(
            extract_invoice_document(
                db,
                storage=storage,
                extraction_service=provider,
                organization_id=seeded_tenant.organization_one_id,
                actor_user_id=seeded_tenant.user_one_id,
                invoice_id=invoice_id,
                document_id=document.id,
            )
        )
        assert extraction.status == ExtractionStatus.FAILED
        assert provider.calls == 0


def test_upload_requires_explicit_scope_for_nonnull_legal_entity(
    api_context,
    seeded_tenant,
    grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        "document.upload",
        "document.read",
        "invoice.process",
    )
    invoice_id = _create_invoice(api_context, seeded_tenant, number="DOC-ENTITY")
    with api_context.session_factory.begin() as db:
        entity = LegalEntity(
            organization_id=seeded_tenant.organization_one_id,
            name=f"Document entity {uuid4()}",
            status=LegalEntityStatus.ACTIVE,
        )
        db.add(entity)
        db.flush()
        db.get(Invoice, invoice_id).legal_entity_id = entity.id
        legal_entity_id = entity.id

    denied = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/documents",
        headers=seeded_tenant.headers_for_one(),
        files={"file": ("denied.pdf", b"denied", "application/pdf")},
    )
    assert denied.status_code == 403
    assert [path for path in api_context.storage_root.rglob("*") if path.is_file()] == []

    with api_context.session_factory.begin() as db:
        membership = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.user_id == seeded_tenant.user_one_id,
                OrganizationMembership.organization_id
                == seeded_tenant.organization_one_id,
            )
        )
        db.add(
            MembershipLegalEntityScope(
                organization_id=seeded_tenant.organization_one_id,
                membership_id=membership.id,
                legal_entity_id=legal_entity_id,
            )
        )

    allowed = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/documents",
        headers=seeded_tenant.headers_for_one(),
        files={"file": ("allowed.pdf", b"allowed", "application/pdf")},
    )
    assert allowed.status_code == 410
    with api_context.session_factory() as db:
        historical = attach_document(db, storage=LocalFilesystemDocumentStorage(api_context.storage_root,1024*1024),
            organization_id=seeded_tenant.organization_one_id, actor_user_id=seeded_tenant.user_one_id,
            invoice_id=invoice_id, original_filename="allowed.pdf", content_type="application/pdf", source=BytesIO(b"allowed"))
        document_id = str(historical.id)
    allowed_extract = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/documents/{document_id}/extract",
        headers=seeded_tenant.headers_for_one(),
    )
    assert allowed_extract.status_code == 200
    extraction_id = allowed_extract.json()["id"]
    with api_context.session_factory() as db:
        assert db.get(Invoice, invoice_id).legal_entity_id == legal_entity_id
        scope = db.scalar(
            select(MembershipLegalEntityScope).where(
                MembershipLegalEntityScope.legal_entity_id == legal_entity_id
            )
        )
        db.delete(scope)
        db.commit()

    denied_read = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/documents/{document_id}",
        headers=seeded_tenant.headers_for_one(),
    )
    denied_extract = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/documents/{document_id}/extract",
        headers=seeded_tenant.headers_for_one(),
    )
    assert denied_read.status_code == 403
    assert denied_extract.status_code == 403
    for path in (
        f"/invoices/{invoice_id}/extraction",
        f"/invoices/{invoice_id}/extractions",
        f"/invoices/{invoice_id}/extractions/{extraction_id}",
    ):
        denied_history = api_context.client.get(
            f"/api/v1/organizations/{seeded_tenant.organization_one_id}{path}",
            headers=seeded_tenant.headers_for_one(),
        )
        assert denied_history.status_code == 403
