from __future__ import annotations

import asyncio
from io import BytesIO
from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.ai.extraction import FakeExtractionService
from app.domain.enums import InvoiceStatus
from app.domain.models import AuditEvent, Invoice, InvoiceExtraction, InvoiceValidation, Vendor
from app.main import app
from app.services.errors import InvalidInvoiceStatusTransition
from app.services.extraction import extract_invoice_document
from app.services.invoice import attach_document, create_invoice
from app.services.invoice_status import transition_invoice_status
from app.storage.local import LocalFilesystemDocumentStorage


def create_vendor(api_context, tenant, name="Workflow Vendor") -> UUID:
    vendor = Vendor(
        organization_id=tenant.organization_one_id,
        name=name,
    )
    db = api_context.session_factory()
    try:
        db.add(vendor)
        db.commit()
        db.refresh(vendor)
        return vendor.id
    finally:
        db.close()


def create_invoice(api_context, tenant, vendor_id: UUID, **overrides) -> UUID:
    payload = {
        "vendor_id": str(vendor_id),
        "invoice_number": "INV-WF-001",
        "invoice_date": "2026-09-11",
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


def attach_minimal_invoice_document(api_context, tenant, invoice_id: UUID) -> None:
    db = api_context.session_factory()
    try:
        storage = LocalFilesystemDocumentStorage(
            api_context.storage_root,
            max_size_bytes=1024 * 1024,
        )
        attach_document(
            db,
            storage=storage,
            organization_id=tenant.organization_one_id,
            actor_user_id=tenant.user_one_id,
            invoice_id=invoice_id,
            original_filename="invoice.pdf",
            content_type="application/pdf",
            source=BytesIO(b"fake invoice document"),
        )
    finally:
        db.close()


def workflow_url(tenant, invoice_id: UUID, action: str) -> str:
    return (
        f"/api/v1/organizations/{tenant.organization_one_id}"
        f"/invoices/{invoice_id}/workflow/{action}"
    )


def test_valid_workflow_sequence_and_audit_events(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.create", "invoice.process", "document.read", "invoice.review", "approval.decide", "invoice.complete")
    vendor_id = create_vendor(api_context, seeded_tenant)
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)
    attach_minimal_invoice_document(api_context, seeded_tenant, invoice_id)
    headers = seeded_tenant.headers_for_one()

    for action, expected in [
        ("process", "PROCESSING"),
        ("ready-for-approval", "READY_FOR_APPROVAL"),
        ("approve", "APPROVED"),
        ("complete", "COMPLETED"),
    ]:
        response = api_context.client.post(
            workflow_url(seeded_tenant, invoice_id, action), headers=headers
        )
        assert response.status_code == 200, response.json()
        assert response.json()["status"] == expected

    db = api_context.session_factory()
    try:
        invoice = db.get(Invoice, invoice_id)
        assert invoice is not None
        assert invoice.status == InvoiceStatus.COMPLETED

        events = list(
            db.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.entity_type == "invoice",
                    AuditEvent.entity_id == invoice_id,
                )
                .order_by(AuditEvent.occurred_at, AuditEvent.id)
            )
        )
        event_types = [event.event_type for event in events]
        assert event_types.count("invoice.workflow.transitioned") == 4
        assert "invoice.approved" in event_types
        assert "invoice.completed" in event_types
        approval_event = next(event for event in events if event.event_type == "invoice.approved")
        completion_event = next(event for event in events if event.event_type == "invoice.completed")
        assert approval_event.actor_user_id == seeded_tenant.user_one_id
        assert approval_event.event_metadata["authorization"] == {
            "decision": "ALLOWED",
            "required_permissions": ["approval.decide"],
        }
        assert approval_event.event_metadata["actor_type"] == "HUMAN"
        assert completion_event.event_metadata["authorization"] == {
            "decision": "ALLOWED",
            "required_permissions": ["invoice.complete"],
        }
        assert completion_event.event_metadata["actor_type"] == "HUMAN"
    finally:
        db.close()


def test_invalid_transitions_are_rejected(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.create", "approval.decide", "invoice.complete")
    vendor_id = create_vendor(api_context, seeded_tenant, name="Invalid Transition Vendor")
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)
    headers = seeded_tenant.headers_for_one()

    approve = api_context.client.post(
        workflow_url(seeded_tenant, invoice_id, "approve"), headers=headers
    )
    assert approve.status_code == 409

    complete = api_context.client.post(
        workflow_url(seeded_tenant, invoice_id, "complete"), headers=headers
    )
    assert complete.status_code == 409

    db = api_context.session_factory()
    try:
        invoice = db.get(Invoice, invoice_id)
        assert invoice is not None
        with pytest.raises(InvalidInvoiceStatusTransition):
            transition_invoice_status(invoice, InvoiceStatus.APPROVED)
    finally:
        db.close()


def test_tenant_isolation_for_workflow(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.create")
    grant_permissions(seeded_tenant.user_two_id, seeded_tenant.organization_two_id, "invoice.process", "document.read")
    vendor_id = create_vendor(api_context, seeded_tenant, name="Tenant Isolation Workflow Vendor")
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_two_id}"
        f"/invoices/{invoice_id}/workflow/process",
        headers=seeded_tenant.headers_for_two(),
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    (
        "action",
        "initial_status",
        "permissions",
        "body",
        "needs_document",
    ),
    [
        (
            "process",
            InvoiceStatus.RECEIVED,
            ("invoice.process", "document.read"),
            None,
            True,
        ),
        (
            "ready-for-approval",
            InvoiceStatus.VALIDATED,
            ("invoice.review",),
            None,
            False,
        ),
        (
            "approve",
            InvoiceStatus.READY_FOR_APPROVAL,
            ("approval.decide",),
            None,
            False,
        ),
        (
            "complete",
            InvoiceStatus.APPROVED,
            ("invoice.complete",),
            None,
            False,
        ),
        (
            "exception",
            InvoiceStatus.PROCESSING,
            ("invoice.review",),
            {"reason": "Pointer must be valid before exceptioning"},
            False,
        ),
        (
            "restart",
            InvoiceStatus.EXCEPTION,
            ("invoice.review",),
            None,
            False,
        ),
    ],
)
def test_pointerless_invoice_rejects_workflow_mutation_before_side_effects(
    api_context,
    seeded_tenant,
    grant_permissions,
    action,
    initial_status,
    permissions,
    body,
    needs_document,
):
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        "invoice.create",
        *permissions,
    )
    vendor_id = create_vendor(
        api_context,
        seeded_tenant,
        name=f"Pointerless {action} vendor",
    )
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)
    if needs_document:
        attach_minimal_invoice_document(api_context, seeded_tenant, invoice_id)

    with api_context.session_factory.begin() as db:
        invoice = db.get(Invoice, invoice_id)
        invoice.status = initial_status
        invoice.current_version_id = None

    with api_context.session_factory() as db:
        audit_count_before = db.scalar(
            select(func.count()).select_from(AuditEvent)
        )
        extraction_count_before = db.scalar(
            select(func.count()).select_from(InvoiceExtraction)
        )

    request_kwargs = {"headers": seeded_tenant.headers_for_one()}
    if body is not None:
        request_kwargs["json"] = body
    response = api_context.client.post(
        workflow_url(seeded_tenant, invoice_id, action),
        **request_kwargs,
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Invoice has no valid authoritative current version."
    }
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, invoice_id)
        assert invoice.status == initial_status
        assert db.scalar(
            select(func.count()).select_from(AuditEvent)
        ) == audit_count_before
        assert db.scalar(
            select(func.count()).select_from(InvoiceExtraction)
        ) == extraction_count_before


def test_exception_and_restart_flow(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.create", "invoice.process", "document.read", "invoice.review")
    vendor_id = create_vendor(api_context, seeded_tenant, name="Exception Workflow Vendor")
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)
    attach_minimal_invoice_document(api_context, seeded_tenant, invoice_id)
    headers = seeded_tenant.headers_for_one()

    process = api_context.client.post(
        workflow_url(seeded_tenant, invoice_id, "process"), headers=headers
    )
    assert process.status_code == 200

    exception = api_context.client.post(
        workflow_url(seeded_tenant, invoice_id, "exception"),
        headers=headers,
        json={"reason": "Document needs human attention"},
    )
    assert exception.status_code == 200
    assert exception.json()["status"] == "EXCEPTION"

    restart = api_context.client.post(
        workflow_url(seeded_tenant, invoice_id, "restart"), headers=headers
    )
    assert restart.status_code == 200
    assert restart.json()["status"] == "PROCESSING"


def test_ready_for_approval_runs_deterministic_invoice_checks(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.create", "invoice.process", "document.read", "invoice.review")
    vendor_id = create_vendor(api_context, seeded_tenant, name="Ready Vendor")
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)
    attach_minimal_invoice_document(api_context, seeded_tenant, invoice_id)
    headers = seeded_tenant.headers_for_one()

    process = api_context.client.post(
        workflow_url(seeded_tenant, invoice_id, "process"), headers=headers
    )
    assert process.status_code == 200

    ready = api_context.client.post(
        workflow_url(seeded_tenant, invoice_id, "ready-for-approval"), headers=headers
    )
    assert ready.status_code == 200, ready.json()
    assert ready.json()["status"] == "READY_FOR_APPROVAL"
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, invoice_id)
        validation = db.scalar(
            select(InvoiceValidation)
            .where(InvoiceValidation.invoice_id == invoice_id)
            .order_by(InvoiceValidation.performed_at.desc(), InvoiceValidation.id.desc())
        )
        assert invoice is not None
        assert validation is not None
        assert validation.source_invoice_version_id == invoice.current_version_id


def test_ready_for_approval_sends_invalid_invoice_to_review(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.create", "invoice.process", "document.read", "invoice.review")
    vendor_id = create_vendor(api_context, seeded_tenant, name="Review Vendor")
    invoice_id = create_invoice(
        api_context,
        seeded_tenant,
        vendor_id,
        currency=None,
    )
    attach_minimal_invoice_document(api_context, seeded_tenant, invoice_id)
    headers = seeded_tenant.headers_for_one()

    process = api_context.client.post(
        workflow_url(seeded_tenant, invoice_id, "process"), headers=headers
    )
    assert process.status_code == 200

    ready = api_context.client.post(
        workflow_url(seeded_tenant, invoice_id, "ready-for-approval"), headers=headers
    )
    assert ready.status_code == 200, ready.json()
    assert ready.json()["status"] == "NEEDS_REVIEW"


def test_extraction_validation_failure_moves_invoice_to_review(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.create")
    vendor_id = create_vendor(api_context, seeded_tenant, name="Extraction Review Vendor")
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)

    db = api_context.session_factory()
    try:
        storage = LocalFilesystemDocumentStorage(
            api_context.storage_root,
            max_size_bytes=1024 * 1024,
        )
        document = attach_document(
            db,
            storage=storage,
            organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id,
            invoice_id=invoice_id,
            original_filename="review.pdf",
            content_type="application/pdf",
            source=BytesIO(b"fake invoice document"),
        )
        extraction_service = FakeExtractionService(
            fixed_result={
                "vendor_name": "Fake Vendor Corp",
                "invoice_number": "INV-12345",
                "invoice_date": "2024-01-01",
                "currency": None,
                "subtotal": "1000.00",
                "tax": "180.00",
                "total": "1180.00",
            }
        )

        extraction = asyncio.run(
            extract_invoice_document(
                db,
                storage=storage,
                extraction_service=extraction_service,
                organization_id=seeded_tenant.organization_one_id,
                actor_user_id=seeded_tenant.user_one_id,
                invoice_id=invoice_id,
                document_id=document.id,
            )
        )
        assert extraction.status.value == "COMPLETED"

        invoice = db.get(Invoice, invoice_id)
        assert invoice is not None
        assert invoice.status == InvoiceStatus.NEEDS_REVIEW
    finally:
        db.close()


def test_extraction_failure_moves_invoice_to_exception(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.create")
    vendor_id = create_vendor(api_context, seeded_tenant, name="Extraction Exception Vendor")
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)

    db = api_context.session_factory()
    try:
        storage = LocalFilesystemDocumentStorage(
            api_context.storage_root,
            max_size_bytes=1024 * 1024,
        )
        document = attach_document(
            db,
            storage=storage,
            organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id,
            invoice_id=invoice_id,
            original_filename="failure.pdf",
            content_type="application/pdf",
            source=BytesIO(b"fake invoice document"),
        )

        class FailingService:
            async def extract(self, request, content, content_type):
                raise RuntimeError("provider unavailable")

        extraction = asyncio.run(
            extract_invoice_document(
                db,
                storage=storage,
                extraction_service=FailingService(),
                organization_id=seeded_tenant.organization_one_id,
                actor_user_id=seeded_tenant.user_one_id,
                invoice_id=invoice_id,
                document_id=document.id,
            )
        )
        assert extraction.status.value == "FAILED"

        invoice = db.get(Invoice, invoice_id)
        assert invoice is not None
        assert invoice.status == InvoiceStatus.EXCEPTION

        saved = db.scalar(
            select(InvoiceExtraction).where(InvoiceExtraction.id == extraction.id)
        )
        assert saved is not None
        assert saved.status.value == "FAILED"
    finally:
        db.close()


def test_approval_is_not_automatic(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "invoice.create", "invoice.process", "document.read", "invoice.read")
    vendor_id = create_vendor(api_context, seeded_tenant, name="No Auto Approval Vendor")
    invoice_id = create_invoice(api_context, seeded_tenant, vendor_id)
    attach_minimal_invoice_document(api_context, seeded_tenant, invoice_id)

    response = api_context.client.post(
        workflow_url(seeded_tenant, invoice_id, "process"),
        headers=seeded_tenant.headers_for_one(),
    )
    assert response.status_code == 200

    invoice = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{invoice_id}",
        headers=seeded_tenant.headers_for_one(),
    )
    assert invoice.status_code == 200
    assert invoice.json()["status"] == "PROCESSING"
