from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, selectinload

from app.domain.enums import (
    ExtractionFailureStage,
    ExtractionFieldValueState,
    ExtractionInputIntegrityStatus,
    ExtractionRecordOrigin,
    ExtractionStatus,
)
from app.domain.models import EvidenceAnchor, ExtractionField, InvoiceExtraction
from app.services.errors import ResourceNotFoundError


@dataclass(frozen=True)
class EvidenceAnchorProjection:
    id: UUID
    anchor_position: int
    page_number: int | None
    source_text: str | None
    location_schema: str | None
    location: dict[str, object] | None
    created_at: datetime


@dataclass(frozen=True)
class ExtractionFieldProjection:
    id: UUID
    field_name: str
    value_state: ExtractionFieldValueState
    raw_value: object | None
    normalized_value: object | None
    confidence: Decimal | None
    evidence: tuple[EvidenceAnchorProjection, ...]
    created_at: datetime


@dataclass(frozen=True)
class InvoiceExtractionProjection:
    id: UUID
    organization_id: UUID
    invoice_id: UUID
    document_id: UUID
    status: ExtractionStatus
    provider: str | None
    model_name: str | None
    record_origin: ExtractionRecordOrigin
    requested_by_actor_type: str | None
    requested_by_user_id: UUID | None
    extractor_version: str | None
    input_integrity_status: ExtractionInputIntegrityStatus
    failure_stage: ExtractionFailureStage | None
    failure_code: str | None
    promoted_invoice_version_id: UUID | None
    extracted_data: dict[str, object] | None
    error_message: str | None
    metadata_json: dict[str, object] | None
    fields: tuple[ExtractionFieldProjection, ...]
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


def attempt_query() -> Select[tuple[InvoiceExtraction]]:
    return select(InvoiceExtraction).options(
        selectinload(InvoiceExtraction.fields).selectinload(
            ExtractionField.evidence_anchors
        ),
        selectinload(InvoiceExtraction.promoted_invoice_version),
    )


def get_latest_extraction_attempt(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> InvoiceExtraction | None:
    return db.scalar(
        attempt_query()
        .where(
            InvoiceExtraction.organization_id == organization_id,
            InvoiceExtraction.invoice_id == invoice_id,
        )
        .order_by(
            InvoiceExtraction.created_at.desc(),
            InvoiceExtraction.id.desc(),
        )
        .limit(1)
    )


def get_latest_terminal_extraction_attempt(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> InvoiceExtraction | None:
    return db.scalar(
        attempt_query()
        .where(
            InvoiceExtraction.organization_id == organization_id,
            InvoiceExtraction.invoice_id == invoice_id,
            InvoiceExtraction.status.in_(
                (ExtractionStatus.COMPLETED, ExtractionStatus.FAILED)
            ),
        )
        .order_by(
            InvoiceExtraction.created_at.desc(),
            InvoiceExtraction.id.desc(),
        )
        .limit(1)
    )


def get_latest_completed_extraction_attempt(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> InvoiceExtraction | None:
    return db.scalar(
        attempt_query()
        .where(
            InvoiceExtraction.organization_id == organization_id,
            InvoiceExtraction.invoice_id == invoice_id,
            InvoiceExtraction.status == ExtractionStatus.COMPLETED,
        )
        .order_by(
            InvoiceExtraction.created_at.desc(),
            InvoiceExtraction.id.desc(),
        )
        .limit(1)
    )


def get_extraction_attempt(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
    extraction_id: UUID,
) -> InvoiceExtraction:
    extraction = db.scalar(
        attempt_query().where(
            InvoiceExtraction.id == extraction_id,
            InvoiceExtraction.invoice_id == invoice_id,
            InvoiceExtraction.organization_id == organization_id,
        )
    )
    if extraction is None:
        raise ResourceNotFoundError(
            "Invoice extraction not found in this organization."
        )
    return extraction


def list_extraction_attempts(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
    limit: int,
) -> list[InvoiceExtraction]:
    return list(
        db.scalars(
            attempt_query()
            .where(
                InvoiceExtraction.organization_id == organization_id,
                InvoiceExtraction.invoice_id == invoice_id,
            )
            .order_by(
                InvoiceExtraction.created_at.desc(),
                InvoiceExtraction.id.desc(),
            )
            .limit(limit)
        )
    )


def candidate_mapping(extraction: InvoiceExtraction) -> dict[str, object]:
    return {
        field.field_name: (
            field.normalized_value_json
            if field.value_state == ExtractionFieldValueState.PRESENT
            else None
        )
        for field in extraction.fields
    }


def to_extraction_projection(
    extraction: InvoiceExtraction,
) -> InvoiceExtractionProjection:
    fields = tuple(
        ExtractionFieldProjection(
            id=field.id,
            field_name=field.field_name,
            value_state=field.value_state,
            raw_value=field.raw_value_json,
            normalized_value=field.normalized_value_json,
            confidence=field.confidence,
            evidence=tuple(
                _anchor_projection(anchor)
                for anchor in sorted(
                    field.evidence_anchors,
                    key=lambda item: (item.anchor_position, item.id),
                )
            ),
            created_at=field.created_at,
        )
        for field in sorted(extraction.fields, key=lambda item: item.field_name)
    )
    extracted_data = (
        candidate_mapping(extraction)
        if extraction.status == ExtractionStatus.COMPLETED
        else None
    )
    metadata: dict[str, object] = dict(
        extraction.provider_metadata_json or {}
    )
    if extraction.provider is not None:
        metadata.setdefault("provider", extraction.provider)
    if extraction.model_name is not None:
        metadata.setdefault("model", extraction.model_name)
    if extraction.validation_result_json is not None:
        metadata["validation"] = extraction.validation_result_json

    error_message: str | None = None
    if extraction.status == ExtractionStatus.FAILED:
        error_message = extraction.failure_message
        if error_message is None:
            error_message = (
                "Legacy extraction failed."
                if extraction.record_origin
                == ExtractionRecordOrigin.LEGACY_MIGRATED
                else "Invoice extraction failed."
            )

    return InvoiceExtractionProjection(
        id=extraction.id,
        organization_id=extraction.organization_id,
        invoice_id=extraction.invoice_id,
        document_id=extraction.document_id,
        status=extraction.status,
        provider=extraction.provider,
        model_name=extraction.model_name,
        record_origin=extraction.record_origin,
        requested_by_actor_type=extraction.requested_by_actor_type,
        requested_by_user_id=extraction.requested_by_user_id,
        extractor_version=extraction.extractor_version,
        input_integrity_status=extraction.input_integrity_status,
        failure_stage=extraction.failure_stage,
        failure_code=extraction.failure_code,
        promoted_invoice_version_id=(
            extraction.promoted_invoice_version.id
            if extraction.promoted_invoice_version is not None
            else None
        ),
        extracted_data=extracted_data,
        error_message=error_message,
        metadata_json=metadata or None,
        fields=fields,
        started_at=extraction.started_at,
        completed_at=extraction.completed_at,
        created_at=extraction.created_at,
        updated_at=extraction.updated_at,
    )


def _anchor_projection(anchor: EvidenceAnchor) -> EvidenceAnchorProjection:
    return EvidenceAnchorProjection(
        id=anchor.id,
        anchor_position=anchor.anchor_position,
        page_number=anchor.page_number,
        source_text=anchor.source_text,
        location_schema=anchor.location_schema,
        location=anchor.location_json,
        created_at=anchor.created_at,
    )
