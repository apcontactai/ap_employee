from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select

from app.domain.enums import InvoiceStatus
from app.domain.models import AuditEvent, Invoice, InvoiceValidation, Vendor
from app.services.errors import InvalidInvoiceStatusTransition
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
    assert attached.status_code == 201, attached.json()
    document = attached.json()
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
