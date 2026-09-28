from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.enums import (
    ExtractionFailureStage,
    ExtractionFieldValueState,
    ExtractionInputIntegrityStatus,
    ExtractionRecordOrigin,
    ExtractionStatus,
    InvoiceStatus,
)


class InvoiceCreate(BaseModel):
    vendor_id: UUID
    invoice_number: str | None = Field(default=None, max_length=128)
    invoice_date: date | None = None
    currency: str | None = Field(default=None, max_length=3)
    subtotal: Decimal | None = Field(
        default=None,
        max_digits=18,
        decimal_places=2,
    )
    tax: Decimal | None = Field(
        default=None,
        max_digits=18,
        decimal_places=2,
    )
    total: Decimal | None = Field(
        default=None,
        max_digits=18,
        decimal_places=2,
    )

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        return value.strip().upper() if value else value


class InvoiceReviewUpdate(BaseModel):
    """
    Explicit human correction submitted while an invoice is under review.

    This is a complete authoritative correction command. Nullable fields
    must still be supplied explicitly; ``null`` means intentional clearing.
    Values are never populated automatically from AI extraction.
    """

    model_config = ConfigDict(extra="forbid")

    vendor_id: UUID
    invoice_number: str | None = Field(
        max_length=128,
    )
    invoice_date: date | None
    currency: str | None = Field(
        max_length=3,
    )
    subtotal: Decimal | None = Field(
        max_digits=18,
        decimal_places=2,
    )
    tax: Decimal | None = Field(
        max_digits=18,
        decimal_places=2,
    )
    total: Decimal | None = Field(
        max_digits=18,
        decimal_places=2,
    )
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("Currency cannot be blank.")
        return normalized

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Correction reason cannot be blank.")
        return normalized


class InvoiceCandidatePromotionRequest(BaseModel):
    """Explicit human acceptance of one immutable extraction candidate."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Promotion reason cannot be blank.")
        return normalized


class WorkflowExceptionRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Exception reason cannot be blank.")
        return value


class InvoiceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    legal_entity_id: UUID | None
    current_version_id: UUID
    current_version_number: int
    row_version: int
    vendor_id: UUID
    invoice_number: str | None
    invoice_date: date | None
    currency: str | None
    subtotal: Decimal | None
    tax: Decimal | None
    total: Decimal | None
    status: InvoiceStatus
    created_at: datetime
    updated_at: datetime


class InvoiceDocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    invoice_id: UUID
    original_filename: str
    content_type: str | None
    size_bytes: int
    created_at: datetime


class ValidationCheckRead(BaseModel):
    code: str
    outcome: str
    message: str


class InvoiceValidationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    invoice_id: UUID
    source_invoice_version_id: UUID | None
    authority_freshness_state: str
    freshness_state: str
    passed_checks: list[ValidationCheckRead]
    failed_checks: list[ValidationCheckRead]
    warnings: list[ValidationCheckRead]
    performed_at: datetime


class InvoiceReconciliationRead(BaseModel):
    id: UUID
    organization_id: UUID
    invoice_id: UUID
    extraction_id: UUID
    source_invoice_version_id: UUID | None
    overall_status: str
    results: object
    performed_at: datetime
    freshness_state: str


class EvidenceAnchorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    anchor_position: int
    page_number: int | None
    source_text: str | None
    location_schema: str | None
    location: dict[str, object] | None
    created_at: datetime


class ExtractionFieldRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    field_name: str
    value_state: ExtractionFieldValueState
    raw_value: object | None
    normalized_value: object | None
    confidence: Decimal | None
    evidence: tuple[EvidenceAnchorRead, ...]
    created_at: datetime


class InvoiceExtractionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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
    fields: tuple[ExtractionFieldRead, ...]
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
