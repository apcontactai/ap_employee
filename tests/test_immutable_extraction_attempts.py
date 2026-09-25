from __future__ import annotations

import asyncio
from decimal import Decimal
from io import BytesIO

import pytest
from sqlalchemy import func, select

import app.services.extraction as extraction_module
from app.ai.extraction import (
    CandidateEvidenceAnchor,
    CandidateField,
    ExtractionProviderResultError,
    FakeExtractionService,
    InvoiceExtractionCandidate,
)
from app.domain.enums import ExtractionFieldValueState, ExtractionStatus
from app.domain.models import (
    AuditEvent,
    EvidenceAnchor,
    ExtractionField,
    Invoice,
    InvoiceExtraction,
    InvoiceVersion,
    Vendor,
)
from app.services.extraction import extract_invoice_document
from app.services.invoice import attach_document, create_invoice
from app.services.workflow import InvoiceWorkflowService
from app.storage.local import LocalFilesystemDocumentStorage


def _aggregate(api_context, seeded_tenant, *, number: str = "IMMUTABLE-001"):
    db = api_context.session_factory()
    vendor = Vendor(
        organization_id=seeded_tenant.organization_one_id,
        name=f"Immutable vendor {number}",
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
        original_filename="immutable.pdf",
        content_type="application/pdf",
        source=BytesIO(b"immutable evidence"),
    )
    return db, invoice, document, storage


def _extract(db, seeded_tenant, invoice, document, storage, provider=None):
    return asyncio.run(
        extract_invoice_document(
            db,
            storage=storage,
            extraction_service=provider or FakeExtractionService(),
            organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id,
            invoice_id=invoice.id,
            document_id=document.id,
        )
    )


def test_typed_candidate_states_and_optional_evidence():
    anchor = CandidateEvidenceAnchor(
        anchor_position=1,
        page_number=2,
        source_text="Total 118.00",
        location_schema="rect-v1",
        location_value={"x": 1, "y": 2},
    )
    field = CandidateField(
        name="total",
        normalized_value="118.00",
        raw_value="₹118.00",
        confidence=Decimal("0.9500"),
        evidence=(anchor,),
    )
    assert field.value_state == "PRESENT"
    assert CandidateField(name="currency", normalized_value=None).value_state == (
        "NOT_OBSERVED"
    )
    with pytest.raises(ExtractionProviderResultError):
        CandidateEvidenceAnchor(anchor_position=1)
    with pytest.raises(ExtractionProviderResultError):
        CandidateField(name="line_items", normalized_value="unsupported")


def test_successful_attempt_persists_complete_immutable_candidate_without_evidence(
    api_context, seeded_tenant,
):
    db, invoice, document, storage = _aggregate(api_context, seeded_tenant)
    try:
        before_pointer = invoice.current_version_id
        before_row_version = invoice.row_version
        result = _extract(db, seeded_tenant, invoice, document, storage)
        assert result.status == ExtractionStatus.COMPLETED
        assert len(result.fields) == 7
        assert all(field.raw_value is None for field in result.fields)
        assert all(field.confidence is None for field in result.fields)
        assert all(field.evidence == () for field in result.fields)
        assert result.extracted_data == {
            "currency": "INR",
            "invoice_date": "2024-01-01",
            "invoice_number": "INV-12345",
            "subtotal": "1000.00",
            "tax": "180.00",
            "total": "1180.00",
            "vendor_name": "Fake Vendor Corp",
        }
        saved_invoice = db.get(Invoice, invoice.id)
        assert saved_invoice.current_version_id == before_pointer
        assert saved_invoice.row_version == before_row_version
        assert db.scalar(
            select(func.count()).select_from(InvoiceVersion).where(
                InvoiceVersion.invoice_id == invoice.id
            )
        ) == 1
        attempt = db.get(InvoiceExtraction, result.id)
        assert attempt.legacy_extracted_data is None
        assert attempt.legacy_metadata_json is None
        assert attempt.legacy_error_message is None
        assert attempt.provider_metadata_json is None
        assert db.scalar(select(func.count()).select_from(EvidenceAnchor)) == 0
    finally:
        db.close()


def test_not_observed_field_is_explicit_and_validation_does_not_fail_extraction(
    api_context, seeded_tenant,
):
    db, invoice, document, storage = _aggregate(
        api_context, seeded_tenant, number="NOT-OBSERVED"
    )
    provider = FakeExtractionService(
        fixed_result={
            "vendor_name": "Observed Vendor",
            "invoice_number": "OBS-1",
            "invoice_date": "2026-09-25",
            "currency": None,
            "subtotal": "100.00",
            "tax": "18.00",
            "total": "118.00",
        }
    )
    try:
        result = _extract(db, seeded_tenant, invoice, document, storage, provider)
        assert result.status == ExtractionStatus.COMPLETED
        currency = next(field for field in result.fields if field.field_name == "currency")
        assert currency.value_state == ExtractionFieldValueState.NOT_OBSERVED
        assert currency.normalized_value is None
        assert result.metadata_json["validation"]["is_valid"] is False
    finally:
        db.close()


class _CountingProvider(FakeExtractionService):
    def __init__(self, *, fail: bool = False):
        super().__init__()
        self.calls = 0
        self.fail = fail

    async def extract(self, request, content, content_type):
        self.calls += 1
        if self.fail:
            raise RuntimeError("sensitive provider detail that must not persist")
        return await super().extract(request, content, content_type)


class _MetadataProvider(FakeExtractionService):
    model_name = "safe-model-v1"

    async def extract(self, request, content, content_type):
        candidate = await super().extract(request, content, content_type)
        return InvoiceExtractionCandidate(
            document_id=candidate.document_id,
            fields=candidate.fields,
            provider_metadata={
                "provider": "fake",
                "model": self.model_name,
                "raw_response": "must not persist",
                "prompt": "must not persist",
                "usage": {
                    "prompt_token_count": 10,
                    "candidates_token_count": 20,
                    "total_token_count": 30,
                    "unbounded_provider_detail": "must not persist",
                    "prompt_tokens_details": [
                        {"modality": "DOCUMENT", "token_count": 10},
                        {"modality": "X" * 65, "token_count": 1},
                    ],
                },
            },
        )


def test_start_audit_failure_rolls_back_attempt_and_never_invokes_provider(
    api_context, seeded_tenant, monkeypatch,
):
    db, invoice, document, storage = _aggregate(
        api_context, seeded_tenant, number="START-ROLLBACK"
    )
    provider = _CountingProvider()
    original = extraction_module.record_audit_event

    def fail_started(*args, **kwargs):
        if kwargs.get("event_type") == "invoice_extraction.started":
            raise RuntimeError("audit unavailable")
        return original(*args, **kwargs)

    monkeypatch.setattr(extraction_module, "record_audit_event", fail_started)
    try:
        with pytest.raises(RuntimeError, match="audit unavailable"):
            _extract(db, seeded_tenant, invoice, document, storage, provider)
        assert provider.calls == 0
        assert db.scalar(
            select(func.count()).select_from(InvoiceExtraction).where(
                InvoiceExtraction.invoice_id == invoice.id
            )
        ) == 0
    finally:
        db.close()


def test_terminal_audit_failure_leaves_processing_attempt_without_candidate(
    api_context, seeded_tenant, monkeypatch,
):
    db, invoice, document, storage = _aggregate(
        api_context, seeded_tenant, number="TERMINAL-ROLLBACK"
    )
    provider = _CountingProvider()
    original = extraction_module.record_audit_event

    def fail_completed(*args, **kwargs):
        if kwargs.get("event_type") == "invoice_extraction.completed":
            raise RuntimeError("terminal audit unavailable")
        return original(*args, **kwargs)

    monkeypatch.setattr(extraction_module, "record_audit_event", fail_completed)
    try:
        with pytest.raises(RuntimeError, match="terminal audit unavailable"):
            _extract(db, seeded_tenant, invoice, document, storage, provider)
        assert provider.calls == 1
        attempt = db.scalar(
            select(InvoiceExtraction).where(InvoiceExtraction.invoice_id == invoice.id)
        )
        assert attempt.status == ExtractionStatus.PROCESSING
        assert db.scalar(
            select(func.count()).select_from(ExtractionField).where(
                ExtractionField.extraction_id == attempt.id
            )
        ) == 0
        events = list(
            db.scalars(
                select(AuditEvent.event_type).where(
                    AuditEvent.entity_id == attempt.id
                )
            )
        )
        assert events == ["invoice_extraction.started"]
    finally:
        db.close()


def test_live_provider_metadata_is_allowlisted_and_raw_output_is_not_persisted(
    api_context, seeded_tenant,
):
    db, invoice, document, storage = _aggregate(
        api_context, seeded_tenant, number="SAFE-METADATA"
    )
    try:
        result = _extract(
            db,
            seeded_tenant,
            invoice,
            document,
            storage,
            _MetadataProvider(),
        )
        attempt = db.get(InvoiceExtraction, result.id)
        assert attempt.model_name == "safe-model-v1"
        assert attempt.provider_metadata_json == {
            "usage": {
                "prompt_token_count": 10,
                "candidates_token_count": 20,
                "total_token_count": 30,
                "prompt_tokens_details": [
                    {"modality": "DOCUMENT", "token_count": 10}
                ],
            }
        }
        assert "raw_response" not in attempt.provider_metadata_json
        assert "prompt" not in attempt.provider_metadata_json
        assert "must not persist" not in str(attempt.provider_metadata_json)
    finally:
        db.close()


def test_downstream_failure_cannot_rewrite_completed_attempt(
    api_context, seeded_tenant, monkeypatch,
):
    db, invoice, document, storage = _aggregate(
        api_context, seeded_tenant, number="DOWNSTREAM-COMPLETED"
    )
    provider = FakeExtractionService(
        fixed_result={
            "vendor_name": "Vendor",
            "invoice_number": None,
            "invoice_date": "2026-09-25",
            "currency": "INR",
            "subtotal": "100.00",
            "tax": "18.00",
            "total": "118.00",
        }
    )

    def fail_downstream(*args, **kwargs):
        raise RuntimeError("downstream workflow failed")

    monkeypatch.setattr(InvoiceWorkflowService, "move_to_review", fail_downstream)
    try:
        with pytest.raises(RuntimeError, match="downstream workflow failed"):
            _extract(db, seeded_tenant, invoice, document, storage, provider)
        db.rollback()
        attempt = db.scalar(
            select(InvoiceExtraction).where(InvoiceExtraction.invoice_id == invoice.id)
        )
        assert attempt.status == ExtractionStatus.COMPLETED
        assert attempt.failure_stage is None
        assert db.scalar(
            select(func.count()).select_from(ExtractionField).where(
                ExtractionField.extraction_id == attempt.id
            )
        ) == 7
        event_types = set(
            db.scalars(
                select(AuditEvent.event_type).where(AuditEvent.entity_id == attempt.id)
            )
        )
        assert event_types == {
            "invoice_extraction.started",
            "invoice_extraction.completed",
        }
    finally:
        db.close()


def test_downstream_failure_cannot_rewrite_failed_attempt(
    api_context, seeded_tenant, monkeypatch,
):
    db, invoice, document, storage = _aggregate(
        api_context, seeded_tenant, number="DOWNSTREAM-FAILED"
    )
    provider = _CountingProvider(fail=True)

    def fail_downstream(*args, **kwargs):
        raise RuntimeError("downstream exception transition failed")

    monkeypatch.setattr(InvoiceWorkflowService, "exception", fail_downstream)
    try:
        with pytest.raises(RuntimeError, match="downstream exception transition failed"):
            _extract(db, seeded_tenant, invoice, document, storage, provider)
        db.rollback()
        attempt = db.scalar(
            select(InvoiceExtraction).where(InvoiceExtraction.invoice_id == invoice.id)
        )
        assert attempt.status == ExtractionStatus.FAILED
        assert attempt.failure_code == "provider_invocation_failed"
        assert "sensitive" not in (attempt.failure_message or "")
        assert attempt.legacy_error_message is None
        assert db.scalar(
            select(func.count()).select_from(ExtractionField).where(
                ExtractionField.extraction_id == attempt.id
            )
        ) == 0
    finally:
        db.close()


def test_repeated_successful_attempts_are_distinct_and_latest_is_deterministic(
    api_context, seeded_tenant,
):
    db, invoice, document, storage = _aggregate(
        api_context, seeded_tenant, number="REPEATED"
    )
    try:
        first = _extract(db, seeded_tenant, invoice, document, storage)
        second = _extract(
            db,
            seeded_tenant,
            invoice,
            document,
            storage,
            FakeExtractionService(
                fixed_result={
                    "vendor_name": "Second vendor observation",
                    "invoice_number": "SECOND",
                    "invoice_date": "2026-09-25",
                    "currency": "INR",
                    "subtotal": "1.00",
                    "tax": "0.00",
                    "total": "1.00",
                }
            ),
        )
        assert first.id != second.id
        assert db.scalar(
            select(func.count()).select_from(InvoiceExtraction).where(
                InvoiceExtraction.invoice_id == invoice.id
            )
        ) == 2
        assert db.scalar(
            select(func.count()).select_from(ExtractionField).join(
                InvoiceExtraction,
                InvoiceExtraction.id == ExtractionField.extraction_id,
            ).where(InvoiceExtraction.invoice_id == invoice.id)
        ) == 14
    finally:
        db.close()


def test_history_api_lists_and_reads_attempts_without_archive_exposure(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        "document.read",
    )
    db, invoice, document, storage = _aggregate(
        api_context, seeded_tenant, number="HISTORY-API"
    )
    try:
        first = _extract(db, seeded_tenant, invoice, document, storage)
        second = _extract(db, seeded_tenant, invoice, document, storage)
    finally:
        db.close()
    base = (
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice.id}/extractions"
    )
    listed = api_context.client.get(
        base,
        headers=seeded_tenant.headers_for_one(),
    )
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [str(second.id), str(first.id)]
    detail = api_context.client.get(
        f"{base}/{first.id}",
        headers=seeded_tenant.headers_for_one(),
    )
    assert detail.status_code == 200
    payload = detail.json()
    assert len(payload["fields"]) == 7
    assert "legacy_extracted_data" not in payload
    assert "legacy_metadata_json" not in payload
    assert "legacy_error_message" not in payload
