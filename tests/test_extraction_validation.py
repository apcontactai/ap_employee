from __future__ import annotations

import asyncio
from io import BytesIO

from sqlalchemy import select

from app.ai.extraction import FakeExtractionService
from app.domain.enums import ExtractionStatus
from app.domain.models import InvoiceExtraction, Vendor
from app.services.extraction import extract_invoice_document
from app.services.invoice import attach_document, create_invoice
from app.storage.local import LocalFilesystemDocumentStorage
from app.validation.extraction import validate_extraction_candidate


def test_valid_extraction_candidate_passes_validation():
    candidate = FakeExtractionService().fixed_result

    result = validate_extraction_candidate(candidate)

    assert result.is_valid is True
    assert result.failed_checks == []
    assert result.warnings == []


def test_missing_required_field_fails_validation():
    candidate = {
        "vendor_name": "Test Vendor",
        "invoice_number": None,
        "invoice_date": "2024-01-01",
        "currency": "INR",
        "subtotal": "1000.00",
        "tax": "180.00",
        "total": "1180.00",
    }

    result = validate_extraction_candidate(candidate)

    assert result.is_valid is False
    assert any(
        check.code == "invoice_number_present"
        for check in result.failed_checks
    )


def test_invalid_date_fails_validation():
    candidate = {
        "vendor_name": "Test Vendor",
        "invoice_number": "INV-001",
        "invoice_date": "not-a-date",
        "currency": "INR",
        "subtotal": "1000.00",
        "tax": "180.00",
        "total": "1180.00",
    }

    result = validate_extraction_candidate(candidate)

    assert result.is_valid is False
    assert any(
        check.code == "invoice_date_format"
        for check in result.failed_checks
    )


def test_invalid_money_value_fails_validation():
    candidate = {
        "vendor_name": "Test Vendor",
        "invoice_number": "INV-001",
        "invoice_date": "2024-01-01",
        "currency": "INR",
        "subtotal": "1000.00",
        "tax": "not-a-number",
        "total": "1180.00",
    }

    result = validate_extraction_candidate(candidate)

    assert result.is_valid is False
    assert any(
        check.code == "tax_format"
        for check in result.failed_checks
    )


def test_amount_mismatch_fails_validation():
    candidate = {
        "vendor_name": "Test Vendor",
        "invoice_number": "INV-001",
        "invoice_date": "2024-01-01",
        "currency": "INR",
        "subtotal": "1000.00",
        "tax": "200.00",
        "total": "1180.00",
    }

    result = validate_extraction_candidate(candidate)

    assert result.is_valid is False
    assert any(
        check.code == "amount_components_match_total"
        for check in result.failed_checks
    )


def test_optional_missing_amounts_generate_warning():
    candidate = {
        "vendor_name": "Test Vendor",
        "invoice_number": "INV-001",
        "invoice_date": "2024-01-01",
        "currency": "INR",
        "subtotal": None,
        "tax": None,
        "total": "1180.00",
    }

    result = validate_extraction_candidate(candidate)

    assert result.is_valid is True
    assert any(
        check.code == "amount_components_match_total"
        for check in result.warnings
    )


def test_extraction_workflow_persists_validation_result(
    api_context,
    seeded_tenant,
):
    db = api_context.session_factory()

    vendor = Vendor(
        organization_id=seeded_tenant.organization_one_id,
        name="Validation Test Vendor",
    )
    db.add(vendor)
    db.commit()
    db.refresh(vendor)

    invoice = create_invoice(
        db,
        organization_id=seeded_tenant.organization_one_id,
        actor_user_id=seeded_tenant.user_one_id,
        vendor_id=vendor.id,
        invoice_number="INV-VALIDATION-001",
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
        original_filename="validation-invoice.pdf",
        content_type="application/pdf",
        source=BytesIO(b"fake invoice document"),
    )

    try:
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
        assert extraction.metadata_json is not None
        assert "validation" in extraction.metadata_json

        validation = extraction.metadata_json["validation"]

        assert validation["is_valid"] is True
        assert validation["failed_checks"] == []
        assert validation["warnings"] == []

        saved = db.scalar(
            select(InvoiceExtraction).where(
                InvoiceExtraction.id == extraction.id,
            )
        )

        assert saved is not None
        assert saved.validation_result_json is not None
        assert saved.validation_result_json["is_valid"] is True
    finally:
        db.close()
