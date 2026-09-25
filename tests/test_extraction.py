from __future__ import annotations

import asyncio
from io import BytesIO
from uuid import UUID

import pytest
from sqlalchemy import select

from app.ai.dependencies import get_extraction_service
from app.ai.extraction import FakeExtractionService
from app.domain.enums import ExtractionStatus
from app.domain.models import (
    AuditEvent,
    EvidenceAnchor,
    ExtractionField,
    Invoice,
    InvoiceExtraction,
    InvoiceVersion,
    Vendor,
)
from app.main import app
from app.services.extraction import extract_invoice_document
from app.services.invoice import attach_document, create_invoice
from app.storage.local import LocalFilesystemDocumentStorage


def _create_invoice_with_document(api_context, seeded_tenant):
    db = api_context.session_factory()

    vendor = Vendor(
        organization_id=seeded_tenant.organization_one_id,
        name="Test Vendor",
    )
    db.add(vendor)
    db.commit()
    db.refresh(vendor)

    invoice = create_invoice(
        db,
        organization_id=seeded_tenant.organization_one_id,
        actor_user_id=seeded_tenant.user_one_id,
        vendor_id=vendor.id,
        invoice_number="INV-001",
        invoice_date=None,
        currency="INR",
        subtotal=None,
        tax=None,
        total=None,
    )

    storage = LocalFilesystemDocumentStorage(
        api_context.storage_root,
        max_size_bytes=1024 * 1024,
    )

    document = attach_document(
        db,
        storage=storage,
        organization_id=seeded_tenant.organization_one_id,
        actor_user_id=seeded_tenant.user_one_id,
        invoice_id=invoice.id,
        original_filename="invoice.pdf",
        content_type="application/pdf",
        source=BytesIO(b"fake invoice document"),
    )

    return db, invoice, document


def test_extract_invoice_document_persists_completed_result(
    api_context,
    seeded_tenant,
):
    db, invoice, document = _create_invoice_with_document(
        api_context,
        seeded_tenant,
    )

    try:
        storage = LocalFilesystemDocumentStorage(
            api_context.storage_root,
            max_size_bytes=1024 * 1024,
        )

        extraction = asyncio.run(
            extract_invoice_document(
                db,
                storage=storage,
                extraction_service=FakeExtractionService(),
                organization_id=seeded_tenant.organization_one_id,
                actor_user_id=seeded_tenant.user_one_id,
                invoice_id=invoice.id,
                document_id=document.id,
            )
        )

        assert extraction.status == ExtractionStatus.COMPLETED
        assert extraction.provider == "fake"
        assert extraction.extracted_data is not None
        assert extraction.extracted_data["vendor_name"] == "Fake Vendor Corp"
        assert extraction.extracted_data["invoice_number"] == "INV-12345"
        assert extraction.extracted_data["currency"] == "INR"
        assert extraction.extracted_data["total"] == "1180.00"
        assert extraction.started_at is not None
        assert extraction.completed_at is not None
        assert extraction.error_message is None
        assert extraction.record_origin.value == "LIVE_EXTRACTION"
        assert extraction.requested_by_actor_type == "HUMAN"
        assert extraction.requested_by_user_id == seeded_tenant.user_one_id
        assert extraction.extractor_version == "invoice-header-v1"
        assert extraction.input_integrity_status.value == "HASH_VERIFIED"
        assert len(extraction.fields) == 7

        saved = db.scalar(
            select(InvoiceExtraction).where(
                InvoiceExtraction.id == extraction.id
            )
        )

        assert saved is not None
        assert saved.status == ExtractionStatus.COMPLETED
        assert len(saved.fields) == 7
        assert db.scalar(
            select(ExtractionField).where(
                ExtractionField.extraction_id == extraction.id,
                ExtractionField.field_name == "currency",
            )
        ).normalized_value_json == "INR"
        assert db.scalars(
            select(EvidenceAnchor).join(ExtractionField).where(
                ExtractionField.extraction_id == extraction.id
            )
        ).all() == []
        saved_invoice = db.get(Invoice, invoice.id)
        assert saved_invoice.current_version_id == invoice.current_version_id
        assert db.scalar(
            select(InvoiceVersion.version_number).where(
                InvoiceVersion.id == saved_invoice.current_version_id
            )
        ) == 1

        events = list(
            db.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.entity_type == "invoice_extraction",
                    AuditEvent.entity_id == extraction.id,
                )
                .order_by(AuditEvent.occurred_at)
            )
        )

        assert [event.event_type for event in events] == [
            "invoice_extraction.started",
            "invoice_extraction.completed",
        ]
    finally:
        db.close()


class FailingExtractionService:
    async def extract(self, request, content, content_type):
        raise RuntimeError("Test extraction provider failure")


def test_extract_invoice_document_persists_failed_result(
    api_context,
    seeded_tenant,
):
    db, invoice, document = _create_invoice_with_document(
        api_context,
        seeded_tenant,
    )

    try:
        storage = LocalFilesystemDocumentStorage(
            api_context.storage_root,
            max_size_bytes=1024 * 1024,
        )

        extraction = asyncio.run(
            extract_invoice_document(
                db,
                storage=storage,
                extraction_service=FailingExtractionService(),
                organization_id=seeded_tenant.organization_one_id,
                actor_user_id=seeded_tenant.user_one_id,
                invoice_id=invoice.id,
                document_id=document.id,
            )
        )

        assert extraction.status == ExtractionStatus.FAILED
        assert extraction.error_message == (
            "Extraction provider could not complete the request."
        )
        assert extraction.started_at is not None
        assert extraction.completed_at is not None
        assert extraction.extracted_data is None
        assert extraction.failure_stage.value == "PROVIDER"
        assert extraction.failure_code == "provider_invocation_failed"

        events = list(
            db.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.entity_type == "invoice_extraction",
                    AuditEvent.entity_id == extraction.id,
                )
                .order_by(AuditEvent.occurred_at)
            )
        )

        assert [event.event_type for event in events] == [
            "invoice_extraction.started",
            "invoice_extraction.failed",
        ]
    finally:
        db.close()


def test_extract_invoice_document_cannot_cross_organizations(
    api_context,
    seeded_tenant,
):
    db, invoice, document = _create_invoice_with_document(
        api_context,
        seeded_tenant,
    )

    try:
        storage = LocalFilesystemDocumentStorage(
            api_context.storage_root,
            max_size_bytes=1024 * 1024,
        )

        with pytest.raises(
            Exception,
            match="not found in this organization",
        ):
            asyncio.run(
                extract_invoice_document(
                    db,
                    storage=storage,
                    extraction_service=FakeExtractionService(),
                    organization_id=seeded_tenant.organization_two_id,
                    actor_user_id=seeded_tenant.user_two_id,
                    invoice_id=invoice.id,
                    document_id=document.id,
                )
            )
    finally:
        db.close()


def test_extraction_api_returns_completed_result(
    api_context,
    seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.process", "document.read")
    db, invoice, document = _create_invoice_with_document(
        api_context,
        seeded_tenant,
    )
    db.close()

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice.id}/documents/{document.id}/extract",
        headers=seeded_tenant.headers_for_one(),
    )

    assert response.status_code == 200, response.json()

    payload = response.json()

    assert payload["status"] == "COMPLETED"
    assert payload["provider"] == "fake"
    assert payload["invoice_id"] == str(invoice.id)
    assert payload["document_id"] == str(document.id)
    assert payload["extracted_data"]["vendor_name"] == "Fake Vendor Corp"
    assert payload["extracted_data"]["invoice_number"] == "INV-12345"
    assert payload["extracted_data"]["currency"] == "INR"
    assert payload["extracted_data"]["total"] == "1180.00"
    assert payload["error_message"] is None


def test_extraction_api_returns_failed_result_when_provider_fails(
    api_context,
    seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.process", "document.read")
    db, invoice, document = _create_invoice_with_document(
        api_context,
        seeded_tenant,
    )
    db.close()

    app.dependency_overrides[get_extraction_service] = (
        lambda: FailingExtractionService()
    )

    try:
        response = api_context.client.post(
            f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
            f"/invoices/{invoice.id}/documents/{document.id}/extract",
            headers=seeded_tenant.headers_for_one(),
        )
    finally:
        app.dependency_overrides[get_extraction_service] = (
            lambda: FakeExtractionService()
        )

    assert response.status_code == 200, response.json()

    payload = response.json()

    assert payload["status"] == "FAILED"
    assert payload["provider"] == "failing"
    assert payload["error_message"] == (
        "Extraction provider could not complete the request."
    )
    assert payload["extracted_data"] is None

    session = api_context.session_factory()
    try:
        extraction_id = UUID(payload["id"])

        saved = session.scalar(
            select(InvoiceExtraction).where(
                InvoiceExtraction.id == extraction_id
            )
        )

        assert saved is not None
        assert saved.status == ExtractionStatus.FAILED
    finally:
        session.close()


def test_extraction_api_rejects_cross_organization_access(
    api_context,
    seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_two_id, seeded_tenant.organization_two_id, "invoice.process", "document.read")
    db, invoice, document = _create_invoice_with_document(
        api_context,
        seeded_tenant,
    )
    db.close()

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_two_id}"
        f"/invoices/{invoice.id}/documents/{document.id}/extract",
        headers=seeded_tenant.headers_for_two(),
    )

    assert response.status_code == 404


def test_extraction_api_rejects_document_from_different_invoice(
    api_context,
    seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.process", "document.read")
    db, first_invoice, document = _create_invoice_with_document(
        api_context,
        seeded_tenant,
    )

    vendor = db.scalar(
        select(Vendor).where(
            Vendor.organization_id == seeded_tenant.organization_one_id,
        )
    )

    second_invoice = create_invoice(
        db,
        organization_id=seeded_tenant.organization_one_id,
        actor_user_id=seeded_tenant.user_one_id,
        vendor_id=vendor.id,
        invoice_number="INV-002",
        invoice_date=None,
        currency="INR",
        subtotal=None,
        tax=None,
        total=None,
    )

    db.close()

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{second_invoice.id}/documents/{document.id}/extract",
        headers=seeded_tenant.headers_for_one(),
    )

    assert response.status_code == 404
