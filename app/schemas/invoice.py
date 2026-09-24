from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.enums import ExtractionStatus, InvoiceStatus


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
    passed_checks: list[ValidationCheckRead]
    failed_checks: list[ValidationCheckRead]
    warnings: list[ValidationCheckRead]
    performed_at: datetime


class InvoiceExtractionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    invoice_id: UUID
    document_id: UUID
    status: ExtractionStatus
    provider: str | None
    model_name: str | None
    extracted_data: dict[str, object] | None
    error_message: str | None
    metadata_json: dict[str, object] | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
