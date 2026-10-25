from decimal import Decimal
from io import BytesIO
from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.domain.enums import InvoiceStatus
from app.domain.models import (
    AuditEvent,
    Invoice,
    InvoiceLineVersion,
    InvoiceValidation,
    InvoiceVersion,
    Vendor,
)
from app.services.errors import InvalidInvoiceStatusTransition
from app.services.invoice import create_invoice as create_invoice_service
from app.services.invoice import attach_document
from app.schemas.invoice import InvoiceDocumentRead
from app.storage.local import LocalFilesystemDocumentStorage
from app.services.invoice_status import transition_invoice_status
from tests.conftest import ApiTestContext, SeededTenant


def create_vendor(api_context: ApiTestContext, tenant: SeededTenant) -> UUID:
    response = api_context.client.post(
        f"/api/v1/organizations/{tenant.organization_one_id}/vendors",
        headers=tenant.headers_for_one(),
        json={"name": "Invoice Vendor"},
    )
    assert response.status_code == 201
    return UUID(response.json()["id"])


def create_invoice(
    api_context: ApiTestContext,
    tenant: SeededTenant,
    vendor_id: UUID,
    **overrides,
) -> UUID:
    payload = {
        "vendor_id": str(vendor_id),
        "invoice_number": "INV-100",
        "invoice_date": "2026-09-09",
        "currency": "INR",
        "subtotal": "100.00",
        "tax": "18.00",
        "total": "118.00",
    }
    payload.update(overrides)
    response = api_context.client.post(
        f"/api/v1/organizations/{tenant.organization_one_id}/invoices",
        headers=tenant.headers_for_one(),
        json=payload,
    )
    assert response.status_code == 201, response.json()
    assert response.headers["etag"] == '"1"'
    return UUID(response.json()["id"])


def test_invoice_creation_listing_retrieval_vendor_relationship_and_decimal_handling(
    api_context: ApiTestContext, seeded_tenant: SeededTenant, grant_permissions) -> None:
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "vendor.create", "invoice.create", "invoice.read")
    grant_permissions(seeded_tenant.user_two_id, seeded_tenant.organization_two_id, "invoice.read")
    vendor_id = create_vendor(api_context, seeded_tenant)
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)

    listed = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices",
        headers=seeded_tenant.headers_for_one(),
    )
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [str(invoice_id)]

    retrieved = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{invoice_id}",
        headers=seeded_tenant.headers_for_one(),
    )
    assert retrieved.status_code == 200
    assert retrieved.json()["vendor_id"] == str(vendor_id)
    assert retrieved.json()["total"] == "118.00"

    cross_tenant = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_two_id}/invoices/{invoice_id}",
        headers=seeded_tenant.headers_for_two(),
    )
    assert cross_tenant.status_code == 404

    session = api_context.session_factory()
    try:
        invoice = session.get(Invoice, invoice_id)
        assert isinstance(invoice.total, Decimal)
        assert invoice.total == Decimal("118.00")
    finally:
        session.close()


def test_invoice_creation_atomically_establishes_authoritative_version_one(
    api_context: ApiTestContext,
    seeded_tenant: SeededTenant,
    grant_permissions,
) -> None:
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        "vendor.create",
        "invoice.create",
    )
    vendor_id = create_vendor(api_context, seeded_tenant)

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices",
        headers=seeded_tenant.headers_for_one(),
        json={
            "vendor_id": str(vendor_id),
            "invoice_number": "  INV-V1  ",
            "invoice_date": "2026-09-10",
            "currency": "inr",
            "subtotal": "200.00",
            "tax": "36.00",
            "total": "236.00",
        },
    )

    assert response.status_code == 201, response.json()
    payload = response.json()
    assert payload["legal_entity_id"] is None
    assert payload["current_version_number"] == 1
    assert payload["row_version"] == 1

    with api_context.session_factory() as session:
        invoice = session.get(Invoice, UUID(payload["id"]))
        versions = list(
            session.scalars(
                select(InvoiceVersion).where(
                    InvoiceVersion.invoice_id == invoice.id
                )
            )
        )
        line_count = session.scalar(
            select(func.count())
            .select_from(InvoiceLineVersion)
            .where(InvoiceLineVersion.invoice_version_id == versions[0].id)
        )

        assert len(versions) == 1
        version = versions[0]
        assert invoice.current_version_id == version.id
        assert payload["current_version_id"] == str(version.id)
        assert version.version_number == 1
        assert version.supersedes_version_id is None
        assert version.origin == "DIRECT_ENTRY"
        assert version.created_by_actor_type == "HUMAN"
        assert version.created_by_user_id == seeded_tenant.user_one_id
        assert version.source_recorded_at is None
        assert version.reason is None
        assert version.vendor_id == vendor_id
        assert version.invoice_number == "INV-V1"
        assert version.invoice_date.isoformat() == "2026-09-10"
        assert version.currency == "INR"
        assert version.subtotal == Decimal("200.00")
        assert version.tax == Decimal("36.00")
        assert version.total == Decimal("236.00")
        assert invoice.legal_entity_id is None
        assert line_count == 0


def test_invoice_creation_rolls_back_staged_invoice_version_and_audit_event(
    api_context: ApiTestContext,
    seeded_tenant: SeededTenant,
    monkeypatch,
) -> None:
    with api_context.session_factory.begin() as session:
        vendor = Vendor(
            organization_id=seeded_tenant.organization_one_id,
            name="Atomic create vendor",
        )
        session.add(vendor)
        session.flush()
        vendor_id = vendor.id

    with api_context.session_factory() as session:
        def fail_after_flush() -> None:
            session.flush()
            raise RuntimeError("simulated late commit failure")

        monkeypatch.setattr(session, "commit", fail_after_flush)

        with pytest.raises(RuntimeError, match="simulated late commit failure"):
            create_invoice_service(
                session,
                organization_id=seeded_tenant.organization_one_id,
                actor_user_id=seeded_tenant.user_one_id,
                vendor_id=vendor_id,
                invoice_number="ROLLBACK-V1",
                invoice_date=None,
                currency="INR",
                subtotal=None,
                tax=None,
                total=Decimal("1.00"),
            )

        assert session.scalar(
            select(func.count())
            .select_from(Invoice)
            .where(Invoice.invoice_number == "ROLLBACK-V1")
        ) == 0
        assert session.scalar(
            select(func.count()).select_from(InvoiceVersion)
        ) == 0
        assert session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.event_type == "invoice.created")
        ) == 0


def test_invoice_list_and_detail_use_current_version_not_legacy_columns(
    api_context: ApiTestContext,
    seeded_tenant: SeededTenant,
    grant_permissions,
) -> None:
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        "vendor.create",
        "invoice.create",
        "invoice.read",
    )
    vendor_id = create_vendor(api_context, seeded_tenant)
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)

    with api_context.session_factory.begin() as session:
        legacy_vendor = Vendor(
            organization_id=seeded_tenant.organization_one_id,
            name="Legacy-only vendor",
        )
        session.add(legacy_vendor)
        session.flush()
        invoice = session.get(Invoice, invoice_id)
        invoice.vendor_id = legacy_vendor.id
        invoice.invoice_number = "STALE-LEGACY"
        invoice.invoice_date = None
        invoice.currency = "USD"
        invoice.subtotal = Decimal("999.00")
        invoice.tax = Decimal("99.00")
        invoice.total = Decimal("1098.00")

    list_response = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices",
        headers=seeded_tenant.headers_for_one(),
    )
    detail_response = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}",
        headers=seeded_tenant.headers_for_one(),
    )

    assert list_response.status_code == 200
    assert detail_response.status_code == 200
    assert detail_response.headers["etag"] == '"1"'
    for payload in (list_response.json()[0], detail_response.json()):
        assert payload["vendor_id"] == str(vendor_id)
        assert payload["invoice_number"] == "INV-100"
        assert payload["invoice_date"] == "2026-09-09"
        assert payload["currency"] == "INR"
        assert payload["subtotal"] == "100.00"
        assert payload["tax"] == "18.00"
        assert payload["total"] == "118.00"
        assert payload["current_version_number"] == 1
        assert payload["row_version"] == 1


def test_invoice_reads_reject_missing_current_version_without_legacy_fallback(
    api_context: ApiTestContext,
    seeded_tenant: SeededTenant,
    grant_permissions,
) -> None:
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        "vendor.create",
        "invoice.create",
        "invoice.read",
    )
    vendor_id = create_vendor(api_context, seeded_tenant)
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)

    with api_context.session_factory.begin() as session:
        session.get(Invoice, invoice_id).current_version_id = None

    list_response = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices",
        headers=seeded_tenant.headers_for_one(),
    )
    detail_response = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}",
        headers=seeded_tenant.headers_for_one(),
    )

    assert list_response.status_code == 409
    assert detail_response.status_code == 409
    assert list_response.json() == {
        "detail": "Invoice has no valid authoritative current version."
    }
    assert detail_response.json() == list_response.json()


def test_invoice_rejects_vendor_from_another_organization(
    api_context: ApiTestContext, seeded_tenant: SeededTenant, grant_permissions) -> None:
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.create")
    session = api_context.session_factory()
    try:
        other_vendor = Vendor(
            organization_id=seeded_tenant.organization_two_id,
            name="Other Organization Vendor",
        )
        session.add(other_vendor)
        session.commit()
        other_vendor_id = other_vendor.id
    finally:
        session.close()

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices",
        headers=seeded_tenant.headers_for_one(),
        json={"vendor_id": str(other_vendor_id), "total": "1.00"},
    )
    assert response.status_code == 404


def test_document_attachment_metadata_and_organization_isolation(
    api_context: ApiTestContext, seeded_tenant: SeededTenant, grant_permissions) -> None:
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "vendor.create", "invoice.create", "document.upload", "document.read")
    grant_permissions(seeded_tenant.user_two_id, seeded_tenant.organization_two_id, "document.read")
    vendor_id = create_vendor(api_context, seeded_tenant)
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)

    attached = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{invoice_id}/documents",
        headers=seeded_tenant.headers_for_one(),
        files={"file": ("supplier-invoice.pdf", b"%PDF-test-content", "application/pdf")},
    )
    assert attached.status_code == 410, attached.json()
    with api_context.session_factory() as db:
        historical = attach_document(db, storage=LocalFilesystemDocumentStorage(api_context.storage_root,1024*1024),
            organization_id=seeded_tenant.organization_one_id, actor_user_id=seeded_tenant.user_one_id,
            invoice_id=invoice_id, original_filename="supplier-invoice.pdf", content_type="application/pdf",
            source=BytesIO(b"%PDF-test-content"))
        document = InvoiceDocumentRead.model_validate(historical,from_attributes=True).model_dump(mode="json")
    assert document["original_filename"] == "supplier-invoice.pdf"
    assert document["size_bytes"] == len(b"%PDF-test-content")
    assert "storage_reference" not in document

    retrieved = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{invoice_id}/documents/{document['id']}",
        headers=seeded_tenant.headers_for_one(),
    )
    assert retrieved.status_code == 200
    assert retrieved.json()["id"] == document["id"]
    assert any(api_context.storage_root.rglob("*"))

    cross_tenant = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_two_id}/invoices/{invoice_id}/documents/{document['id']}",
        headers=seeded_tenant.headers_for_two(),
    )
    assert cross_tenant.status_code == 404


def test_validation_persistence_status_and_audit_events(
    api_context: ApiTestContext, seeded_tenant: SeededTenant, grant_permissions) -> None:
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "vendor.create", "invoice.create", "invoice.process")
    vendor_id = create_vendor(api_context, seeded_tenant)
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{invoice_id}/validate",
        headers=seeded_tenant.headers_for_one(),
    )
    assert response.status_code == 200, response.json()
    assert response.json()["failed_checks"] == []
    assert response.json()["warnings"] == []
    assert {item["code"] for item in response.json()["passed_checks"]} >= {
        "vendor_organization",
        "duplicate_invoice",
        "amount_components_match_total",
    }

    session = api_context.session_factory()
    try:
        invoice = session.get(Invoice, invoice_id)
        validation = session.scalar(
            select(InvoiceValidation).where(InvoiceValidation.invoice_id == invoice_id)
        )
        events = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.organization_id == seeded_tenant.organization_one_id
                )
            )
        )
        assert invoice.status == InvoiceStatus.VALIDATED
        assert validation is not None
        assert validation.failed_checks == []
        assert {
            "invoice.created",
            "invoice.validation_executed",
            "invoice.status_changed",
        }.issubset({event.event_type for event in events})
    finally:
        session.close()


def test_validation_rejects_missing_negative_and_inconsistent_values(
    api_context: ApiTestContext, seeded_tenant: SeededTenant, grant_permissions) -> None:
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "vendor.create", "invoice.create", "invoice.process", "invoice.read")
    vendor_id = create_vendor(api_context, seeded_tenant)
    invoice_id = create_invoice(
        api_context,
        seeded_tenant,
        vendor_id,
        invoice_number=None,
        invoice_date=None,
        currency=None,
        subtotal="-10.00",
        tax="2.00",
        total="-1.00",
    )

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{invoice_id}/validate",
        headers=seeded_tenant.headers_for_one(),
    )
    assert response.status_code == 200
    failed_codes = {item["code"] for item in response.json()["failed_checks"]}
    assert {
        "invoice_number_present",
        "invoice_date_valid",
        "currency_present",
        "total_non_negative",
        "subtotal_non_negative",
        "amount_components_match_total",
    }.issubset(failed_codes)

    invoice = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{invoice_id}",
        headers=seeded_tenant.headers_for_one(),
    )
    assert invoice.json()["status"] == "EXCEPTION"


def test_duplicate_detection_and_invalid_status_transition(
    api_context: ApiTestContext, seeded_tenant: SeededTenant, grant_permissions) -> None:
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "vendor.create", "invoice.create", "invoice.process")
    vendor_id = create_vendor(api_context, seeded_tenant)
    first_invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)
    second_invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)

    duplicate_validation = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{second_invoice_id}/validate",
        headers=seeded_tenant.headers_for_one(),
    )
    assert duplicate_validation.status_code == 200
    assert "duplicate_invoice" in {
        item["code"] for item in duplicate_validation.json()["failed_checks"]
    }

    invalid_rerun = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{second_invoice_id}/validate",
        headers=seeded_tenant.headers_for_one(),
    )
    assert invalid_rerun.status_code == 409

    session = api_context.session_factory()
    try:
        first_invoice = session.get(Invoice, first_invoice_id)
        with pytest.raises(InvalidInvoiceStatusTransition):
            transition_invoice_status(first_invoice, InvoiceStatus.VALIDATED)
    finally:
        session.close()


def test_invalid_invoice_date_is_rejected_by_the_api(
    api_context: ApiTestContext, seeded_tenant: SeededTenant, grant_permissions) -> None:
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "vendor.create", "invoice.create")
    vendor_id = create_vendor(api_context, seeded_tenant)

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices",
        headers=seeded_tenant.headers_for_one(),
        json={
            "vendor_id": str(vendor_id),
            "invoice_date": "not-a-date",
            "total": "1.00",
        },
    )
    assert response.status_code == 422
