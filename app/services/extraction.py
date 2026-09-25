from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Mapping
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.extraction import (
    EXTRACTION_FIELD_NAMES,
    ExtractionProviderResultError,
    InvoiceExtractionCandidate,
    InvoiceExtractionRequest,
    InvoiceExtractionService,
)
from app.audit.service import record_audit_event
from app.domain.enums import (
    ExtractionFailureStage,
    ExtractionFieldValueState,
    ExtractionInputIntegrityStatus,
    ExtractionRecordOrigin,
    ExtractionStatus,
)
from app.domain.models import (
    Document,
    DocumentLink,
    EvidenceAnchor,
    ExtractionField,
    InvoiceExtraction,
)
from app.services.errors import InvalidInvoiceStatusTransition, ResourceNotFoundError
from app.services.extraction_history import (
    InvoiceExtractionProjection,
    attempt_query,
    get_extraction_attempt,
    to_extraction_projection,
)
from app.services.invoice import authorize_invoice_evidence_access
from app.services.workflow import InvoiceWorkflowService
from app.storage.base import DocumentStorage
from app.storage.local import DocumentIntegrityError
from app.validation.extraction import validate_extraction_candidate


EXTRACTOR_VERSION = "invoice-header-v1"


@dataclass(frozen=True)
class _ExpectedExtractionFailure:
    stage: ExtractionFailureStage
    code: str
    message: str
    integrity_status: ExtractionInputIntegrityStatus


async def extract_invoice_document(
    db: Session,
    *,
    storage: DocumentStorage,
    extraction_service: InvoiceExtractionService,
    organization_id: UUID,
    actor_user_id: UUID,
    invoice_id: UUID,
    document_id: UUID,
) -> InvoiceExtractionProjection:
    """Create and terminalize one immutable extraction attempt.

    Provider execution occurs after the PROCESSING attempt and its audit event
    commit. Terminal candidate/failure state and terminal audit commit together.
    Downstream workflow changes happen only after terminal history is durable.
    """

    authorize_invoice_evidence_access(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        invoice_id=invoice_id,
    )
    document = _get_linked_document(
        db,
        organization_id=organization_id,
        invoice_id=invoice_id,
        document_id=document_id,
    )
    InvoiceWorkflowService(db).prepare_extraction_start(
        organization_id=organization_id,
        invoice_id=invoice_id,
        actor_user_id=actor_user_id,
    )
    extraction = _start_attempt(
        db,
        extraction_service=extraction_service,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        invoice_id=invoice_id,
        document_id=document.id,
    )

    integrity_status = ExtractionInputIntegrityStatus.NOT_RECORDED
    try:
        try:
            content = storage.read_verified(
                document.storage_reference,
                expected_size_bytes=document.size_bytes,
                expected_sha256=document.content_sha256,
            )
        except (DocumentIntegrityError, FileNotFoundError, ValueError):
            failure = _ExpectedExtractionFailure(
                stage=ExtractionFailureStage.DOCUMENT_READ,
                code="document_integrity_failed",
                message="Stored document evidence could not be verified.",
                integrity_status=ExtractionInputIntegrityStatus.FAILED,
            )
            result = _terminalize_failure(
                db,
                extraction_id=extraction.id,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                failure=failure,
            )
            _move_failed_attempt_to_exception(
                db,
                organization_id=organization_id,
                invoice_id=invoice_id,
                actor_user_id=actor_user_id,
            )
            return result

        integrity_status = (
            ExtractionInputIntegrityStatus.HASH_VERIFIED
            if document.content_sha256 is not None
            else ExtractionInputIntegrityStatus.LEGACY_SIZE_VERIFIED
        )
        if not content:
            failure = _ExpectedExtractionFailure(
                stage=ExtractionFailureStage.DOCUMENT_VALIDATION,
                code="document_empty",
                message="Stored document evidence is empty.",
                integrity_status=integrity_status,
            )
            result = _terminalize_failure(
                db,
                extraction_id=extraction.id,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                failure=failure,
            )
            _move_failed_attempt_to_exception(
                db,
                organization_id=organization_id,
                invoice_id=invoice_id,
                actor_user_id=actor_user_id,
            )
            return result

        request = InvoiceExtractionRequest(
            organization_id=organization_id,
            invoice_id=invoice_id,
            document_id=document.id,
        )
        try:
            candidate = await extraction_service.extract(
                request,
                content,
                document.content_type,
            )
        except ExtractionProviderResultError:
            failure = _ExpectedExtractionFailure(
                stage=ExtractionFailureStage.PROVIDER_RESULT,
                code="provider_result_invalid",
                message="Extraction provider returned an invalid result.",
                integrity_status=integrity_status,
            )
            result = _terminalize_failure(
                db,
                extraction_id=extraction.id,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                failure=failure,
            )
            _move_failed_attempt_to_exception(
                db,
                organization_id=organization_id,
                invoice_id=invoice_id,
                actor_user_id=actor_user_id,
            )
            return result
        except Exception:
            failure = _ExpectedExtractionFailure(
                stage=ExtractionFailureStage.PROVIDER,
                code="provider_invocation_failed",
                message="Extraction provider could not complete the request.",
                integrity_status=integrity_status,
            )
            result = _terminalize_failure(
                db,
                extraction_id=extraction.id,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                failure=failure,
            )
            _move_failed_attempt_to_exception(
                db,
                organization_id=organization_id,
                invoice_id=invoice_id,
                actor_user_id=actor_user_id,
            )
            return result

        try:
            _validate_candidate(candidate, document.id)
            normalized = candidate.normalized_fields
            validation_result = validate_extraction_candidate(normalized)
            provider_metadata = _allowlisted_provider_metadata(
                candidate.provider_metadata
            )
            model_name = _model_name(candidate.provider_metadata)
        except ExtractionProviderResultError:
            failure = _ExpectedExtractionFailure(
                stage=ExtractionFailureStage.NORMALIZATION,
                code="candidate_normalization_failed",
                message="Extraction candidate could not be normalized safely.",
                integrity_status=integrity_status,
            )
            result = _terminalize_failure(
                db,
                extraction_id=extraction.id,
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                failure=failure,
            )
            _move_failed_attempt_to_exception(
                db,
                organization_id=organization_id,
                invoice_id=invoice_id,
                actor_user_id=actor_user_id,
            )
            return result

        result = _terminalize_success(
            db,
            extraction_id=extraction.id,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            candidate=candidate,
            model_name=model_name,
            provider_metadata=provider_metadata,
            validation_result=validation_result.as_dict(),
            integrity_status=integrity_status,
        )
    except Exception:
        # Persistence/audit failures are not reclassified. The start commit is
        # truthful PROCESSING history and no partial terminal candidate survives.
        db.rollback()
        raise

    # This is deliberately outside the extraction terminalization try/except.
    # A downstream failure cannot rewrite the already committed attempt.
    if not validation_result.is_valid:
        InvoiceWorkflowService(db).move_to_review(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=actor_user_id,
            reason="extraction_validation_failed",
        )
    return result


def _get_linked_document(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
    document_id: UUID,
) -> Document:
    document = db.scalar(
        select(Document)
        .join(
            DocumentLink,
            (DocumentLink.document_id == Document.id)
            & (DocumentLink.organization_id == Document.organization_id),
        )
        .where(
            Document.id == document_id,
            DocumentLink.invoice_id == invoice_id,
            Document.organization_id == organization_id,
            DocumentLink.organization_id == organization_id,
        )
    )
    if document is None:
        raise ResourceNotFoundError(
            "Invoice document not found in this organization."
        )
    return document


def _start_attempt(
    db: Session,
    *,
    extraction_service: InvoiceExtractionService,
    organization_id: UUID,
    actor_user_id: UUID,
    invoice_id: UUID,
    document_id: UUID,
) -> InvoiceExtraction:
    started_at = datetime.now(timezone.utc)
    extraction = InvoiceExtraction(
        organization_id=organization_id,
        invoice_id=invoice_id,
        document_id=document_id,
        status=ExtractionStatus.PROCESSING,
        provider=_provider_name(extraction_service),
        model_name=_service_model_name(extraction_service),
        record_origin=ExtractionRecordOrigin.LIVE_EXTRACTION,
        requested_by_actor_type="HUMAN",
        requested_by_user_id=actor_user_id,
        extractor_version=_extractor_version(extraction_service),
        input_integrity_status=ExtractionInputIntegrityStatus.NOT_RECORDED,
        started_at=started_at,
        created_at=started_at,
    )
    try:
        db.add(extraction)
        db.flush()
        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            event_type="invoice_extraction.started",
            entity_type="invoice_extraction",
            entity_id=extraction.id,
            metadata={
                "invoice_id": str(invoice_id),
                "document_id": str(document_id),
                "provider": extraction.provider,
                "model": extraction.model_name,
                "extractor_version": extraction.extractor_version,
            },
        )
        db.commit()
        return extraction
    except Exception:
        db.rollback()
        raise


def _terminalize_success(
    db: Session,
    *,
    extraction_id: UUID,
    organization_id: UUID,
    actor_user_id: UUID,
    candidate: InvoiceExtractionCandidate,
    model_name: str | None,
    provider_metadata: dict[str, object] | None,
    validation_result: dict[str, object],
    integrity_status: ExtractionInputIntegrityStatus,
) -> InvoiceExtractionProjection:
    extraction = _lock_processing_attempt(
        db,
        organization_id=organization_id,
        extraction_id=extraction_id,
    )
    anchor_count = 0
    for candidate_field in candidate.fields:
        field = ExtractionField(
            organization_id=organization_id,
            extraction_id=extraction.id,
            field_name=candidate_field.name,
            value_state=ExtractionFieldValueState(candidate_field.value_state),
            raw_value_json=candidate_field.raw_value,
            normalized_value_json=candidate_field.normalized_value,
            confidence=candidate_field.confidence,
        )
        db.add(field)
        db.flush()
        for candidate_anchor in candidate_field.evidence:
            db.add(
                EvidenceAnchor(
                    organization_id=organization_id,
                    extraction_field_id=field.id,
                    anchor_position=candidate_anchor.anchor_position,
                    page_number=candidate_anchor.page_number,
                    source_text=candidate_anchor.source_text,
                    location_schema=candidate_anchor.location_schema,
                    location_json=(
                        dict(candidate_anchor.location_value)
                        if candidate_anchor.location_value is not None
                        else None
                    ),
                )
            )
            anchor_count += 1
    # Candidate rows must be durable within the transaction before the parent
    # changes state; PostgreSQL rejects child inserts after terminalization.
    db.flush()
    extraction.status = ExtractionStatus.COMPLETED
    extraction.model_name = model_name or extraction.model_name
    extraction.input_integrity_status = integrity_status
    extraction.provider_metadata_json = provider_metadata
    extraction.validation_result_json = validation_result
    extraction.completed_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="invoice_extraction.completed",
        entity_type="invoice_extraction",
        entity_id=extraction.id,
        metadata={
            "invoice_id": str(extraction.invoice_id),
            "document_id": str(extraction.document_id),
            "provider": extraction.provider,
            "model": extraction.model_name,
            "extractor_version": extraction.extractor_version,
            "field_count": len(candidate.fields),
            "anchor_count": anchor_count,
            "validation_passed": validation_result["is_valid"],
            "validation_failed_checks": len(
                validation_result["failed_checks"]
            ),
            "validation_warnings": len(validation_result["warnings"]),
        },
    )
    try:
        db.flush()
        db.expire(extraction, ["fields"])
        extraction = db.scalar(
            attempt_query().where(InvoiceExtraction.id == extraction.id)
        )
        assert extraction is not None
        result = to_extraction_projection(extraction)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def _terminalize_failure(
    db: Session,
    *,
    extraction_id: UUID,
    organization_id: UUID,
    actor_user_id: UUID,
    failure: _ExpectedExtractionFailure,
) -> InvoiceExtractionProjection:
    extraction = _lock_processing_attempt(
        db,
        organization_id=organization_id,
        extraction_id=extraction_id,
    )
    extraction.status = ExtractionStatus.FAILED
    extraction.input_integrity_status = failure.integrity_status
    extraction.failure_stage = failure.stage
    extraction.failure_code = failure.code
    extraction.failure_message = failure.message[:512]
    extraction.completed_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="invoice_extraction.failed",
        entity_type="invoice_extraction",
        entity_id=extraction.id,
        metadata={
            "invoice_id": str(extraction.invoice_id),
            "document_id": str(extraction.document_id),
            "provider": extraction.provider,
            "failure_stage": failure.stage.value,
            "failure_code": failure.code,
        },
    )
    try:
        db.flush()
        result = to_extraction_projection(extraction)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def _lock_processing_attempt(
    db: Session,
    *,
    organization_id: UUID,
    extraction_id: UUID,
) -> InvoiceExtraction:
    extraction = db.scalar(
        select(InvoiceExtraction)
        .where(
            InvoiceExtraction.id == extraction_id,
            InvoiceExtraction.organization_id == organization_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if extraction is None:
        raise ResourceNotFoundError(
            "Invoice extraction not found in this organization."
        )
    if extraction.status != ExtractionStatus.PROCESSING:
        raise RuntimeError("Extraction attempt is already terminal.")
    return extraction


def _move_failed_attempt_to_exception(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
    actor_user_id: UUID,
) -> None:
    try:
        InvoiceWorkflowService(db).exception(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=actor_user_id,
            reason="invoice_extraction_failed",
        )
    except InvalidInvoiceStatusTransition:
        db.rollback()


def _validate_candidate(
    candidate: object,
    expected_document_id: UUID,
) -> None:
    if not isinstance(candidate, InvoiceExtractionCandidate):
        raise ExtractionProviderResultError(
            "Extraction provider returned an unsupported candidate type."
        )
    if candidate.document_id != expected_document_id:
        raise ExtractionProviderResultError(
            "Extraction provider returned a result for the wrong document."
        )
    if {field.name for field in candidate.fields} != set(EXTRACTION_FIELD_NAMES):
        raise ExtractionProviderResultError(
            "Extraction provider omitted required candidate fields."
        )


def _allowlisted_provider_metadata(
    metadata: Mapping[str, object] | None,
) -> dict[str, object] | None:
    if not metadata:
        return None
    usage = metadata.get("usage")
    if not isinstance(usage, Mapping):
        return None
    safe_usage: dict[str, object] = {}
    for key in (
        "prompt_token_count",
        "candidates_token_count",
        "total_token_count",
        "thoughts_token_count",
    ):
        value = usage.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 10**9:
            safe_usage[key] = value
    details = usage.get("prompt_tokens_details")
    if isinstance(details, list):
        safe_details: list[dict[str, object]] = []
        for item in details[:16]:
            if not isinstance(item, Mapping):
                continue
            modality = item.get("modality")
            token_count = item.get("token_count")
            if (
                isinstance(modality, str)
                and 0 < len(modality) <= 64
                and isinstance(token_count, int)
                and not isinstance(token_count, bool)
                and 0 <= token_count <= 10**9
            ):
                safe_details.append(
                    {"modality": modality, "token_count": token_count}
                )
        if safe_details:
            safe_usage["prompt_tokens_details"] = safe_details
    return {"usage": safe_usage} if safe_usage else None


def _provider_name(extraction_service: InvoiceExtractionService) -> str:
    provider_name = getattr(extraction_service, "provider_name", None)
    if isinstance(provider_name, str) and provider_name.strip():
        return provider_name.strip().lower()[:100]
    return extraction_service.__class__.__name__.removesuffix(
        "ExtractionService"
    ).lower()[:100]


def _extractor_version(extraction_service: InvoiceExtractionService) -> str:
    version = getattr(extraction_service, "adapter_version", None)
    if isinstance(version, str) and version.strip():
        return version.strip()[:100]
    return EXTRACTOR_VERSION


def _service_model_name(
    extraction_service: InvoiceExtractionService,
) -> str | None:
    model_name = getattr(extraction_service, "model_name", None)
    if isinstance(model_name, str) and model_name.strip():
        return model_name.strip()[:100]
    return None


def _model_name(metadata: Mapping[str, object] | None) -> str | None:
    if not metadata:
        return None
    model = metadata.get("model")
    if isinstance(model, str) and model.strip():
        return model.strip()[:100]
    return None


__all__ = [
    "extract_invoice_document",
    "get_extraction_attempt",
]
