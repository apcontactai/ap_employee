from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping, Protocol
from uuid import UUID

from google import genai
from google.genai import types


EXTRACTION_FIELD_NAMES = (
    "vendor_name",
    "invoice_number",
    "invoice_date",
    "currency",
    "subtotal",
    "tax",
    "total",
)


class ExtractionProviderResultError(ValueError):
    """The provider response cannot be represented by the extraction contract."""


@dataclass(frozen=True)
class InvoiceExtractionRequest:
    organization_id: UUID
    invoice_id: UUID
    document_id: UUID


@dataclass(frozen=True)
class CandidateEvidenceAnchor:
    anchor_position: int
    page_number: int | None = None
    source_text: str | None = None
    location_schema: str | None = None
    location_value: Mapping[str, object] | None = None

    def __post_init__(self) -> None:
        if self.anchor_position < 1:
            raise ExtractionProviderResultError(
                "Candidate evidence anchor order must be positive."
            )
        if self.page_number is not None and self.page_number < 1:
            raise ExtractionProviderResultError(
                "Candidate evidence page number must be positive."
            )
        if self.source_text is not None:
            if not self.source_text.strip() or len(self.source_text) > 4000:
                raise ExtractionProviderResultError(
                    "Candidate evidence source text is invalid."
                )
        if (self.location_schema is None) != (self.location_value is None):
            raise ExtractionProviderResultError(
                "Candidate evidence location schema and value must be paired."
            )
        if self.location_schema is not None:
            if not self.location_schema.strip() or len(self.location_schema) > 100:
                raise ExtractionProviderResultError(
                    "Candidate evidence location schema is invalid."
                )
        if (
            self.page_number is None
            and self.source_text is None
            and self.location_schema is None
        ):
            raise ExtractionProviderResultError(
                "Candidate evidence anchor must contain evidence."
            )


@dataclass(frozen=True)
class CandidateField:
    name: str
    normalized_value: str | None
    raw_value: str | None = None
    confidence: Decimal | None = None
    evidence: tuple[CandidateEvidenceAnchor, ...] = ()

    def __post_init__(self) -> None:
        if self.name not in EXTRACTION_FIELD_NAMES:
            raise ExtractionProviderResultError(
                "Extraction provider returned an unsupported field."
            )
        if self.normalized_value is not None and not isinstance(
            self.normalized_value, str
        ):
            raise ExtractionProviderResultError(
                "Extraction provider returned a non-text normalized value."
            )
        if self.raw_value is not None and not isinstance(self.raw_value, str):
            raise ExtractionProviderResultError(
                "Extraction provider returned a non-text raw value."
            )
        if self.confidence is not None and not (
            Decimal("0") <= self.confidence <= Decimal("1")
        ):
            raise ExtractionProviderResultError(
                "Extraction confidence must be between zero and one."
            )
        positions = [anchor.anchor_position for anchor in self.evidence]
        if len(positions) != len(set(positions)):
            raise ExtractionProviderResultError(
                "Candidate evidence anchor order must be unique per field."
            )

    @property
    def value_state(self) -> str:
        return "PRESENT" if self.normalized_value is not None else "NOT_OBSERVED"


@dataclass(frozen=True)
class InvoiceExtractionCandidate:
    """Typed, untrusted provider output before deterministic validation."""

    document_id: UUID
    fields: tuple[CandidateField, ...]
    provider_metadata: Mapping[str, object] | None = None

    def __post_init__(self) -> None:
        names = [field.name for field in self.fields]
        if len(names) != len(set(names)):
            raise ExtractionProviderResultError(
                "Extraction provider returned a duplicate field."
            )
        if set(names) != set(EXTRACTION_FIELD_NAMES):
            raise ExtractionProviderResultError(
                "Extraction provider result must represent the complete field contract."
            )

    @classmethod
    def from_mapping(
        cls,
        *,
        document_id: UUID,
        fields: Mapping[str, object],
        provider_metadata: Mapping[str, object] | None = None,
    ) -> InvoiceExtractionCandidate:
        if set(fields) - set(EXTRACTION_FIELD_NAMES):
            raise ExtractionProviderResultError(
                "Extraction provider returned unsupported fields."
            )
        typed_fields: list[CandidateField] = []
        for name in EXTRACTION_FIELD_NAMES:
            value = fields.get(name)
            if value is not None and not isinstance(value, str):
                raise ExtractionProviderResultError(
                    "Extraction provider returned an invalid field value."
                )
            typed_fields.append(CandidateField(name=name, normalized_value=value))
        return cls(
            document_id=document_id,
            fields=tuple(typed_fields),
            provider_metadata=provider_metadata,
        )

    @property
    def normalized_fields(self) -> dict[str, object]:
        return {field.name: field.normalized_value for field in self.fields}


class InvoiceExtractionService(Protocol):
    """Boundary for real and fake extraction providers."""

    async def extract(
        self,
        request: InvoiceExtractionRequest,
        content: bytes,
        content_type: str | None,
    ) -> InvoiceExtractionCandidate: ...


class GeminiExtractionService:
    """Gemini-backed invoice extraction provider for observations only."""

    provider_name = "gemini"
    adapter_version = "invoice-header-v1"

    def __init__(
        self,
        api_key: str,
        model_name: str = "gemini-3.8-flash",
    ) -> None:
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                retry_options=types.HttpRetryOptions(
                    attempts=5,
                    initial_delay=2.0,
                    max_delay=20.0,
                    exp_base=2.0,
                    jitter=1.0,
                    http_status_codes=[408, 429, 500, 502, 503, 504],
                )
            ),
        )
        self.model_name = model_name

    async def extract(
        self,
        request: InvoiceExtractionRequest,
        content: bytes,
        content_type: str | None,
    ) -> InvoiceExtractionCandidate:
        system_instruction = (
            "You are a specialized invoice data extraction assistant. "
            "Extract only information that is actually present in the invoice document. "
            "Never invent, guess, infer, or calculate missing values. "
            "If a field is missing or uncertain, return null. "
            "Do not make business decisions. "
            "Do not approve invoices. "
            "Do not create vendors. "
            "Do not determine accounting treatment. "
            "Return only the requested structured fields. "
            "Normalize invoice dates to YYYY-MM-DD only when confidently possible. "
            "Use ISO 4217 currency codes such as INR, USD, or EUR when explicitly identifiable. "
            "Return monetary values as decimal strings without currency symbols."
        )
        response_schema = {
            "type": "OBJECT",
            "properties": {
                name: {"type": "STRING", "nullable": True}
                for name in EXTRACTION_FIELD_NAMES
            },
        }
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=response_schema,
        )
        response = await asyncio.to_thread(
            self.client.models.generate_content,
            model=self.model_name,
            contents=[
                types.Part.from_bytes(
                    data=content,
                    mime_type=content_type or "application/pdf",
                )
            ],
            config=config,
        )
        fields = self._parse_response(response)
        return InvoiceExtractionCandidate.from_mapping(
            document_id=request.document_id,
            fields=fields,
            provider_metadata={
                "provider": self.provider_name,
                "model": self.model_name,
                "usage": (
                    response.usage_metadata.to_json_dict()
                    if response.usage_metadata
                    else None
                ),
            },
        )

    @staticmethod
    def _parse_response(response: object) -> Mapping[str, object]:
        """Return a validated mapping containing only expected fields."""

        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, Mapping):
            raw_fields = parsed
        else:
            text = getattr(response, "text", None)
            if not isinstance(text, str) or not text.strip():
                raise ExtractionProviderResultError(
                    "Gemini returned no structured extraction result."
                )
            try:
                decoded = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ExtractionProviderResultError(
                    "Gemini returned invalid JSON for invoice extraction."
                ) from exc
            if not isinstance(decoded, Mapping):
                raise ExtractionProviderResultError(
                    "Gemini extraction result must be a JSON object."
                )
            raw_fields = decoded

        if set(raw_fields) - set(EXTRACTION_FIELD_NAMES):
            raise ExtractionProviderResultError(
                "Gemini returned unsupported invoice fields."
            )
        return {field: raw_fields.get(field) for field in EXTRACTION_FIELD_NAMES}


class FakeExtractionService:
    """Test provider that returns predictable results without calling an API."""

    provider_name = "fake"
    adapter_version = "invoice-header-v1"

    def __init__(self, fixed_result: Mapping[str, object] | None = None) -> None:
        self.fixed_result = fixed_result or {
            "vendor_name": "Fake Vendor Corp",
            "invoice_number": "INV-12345",
            "invoice_date": "2024-01-01",
            "currency": "INR",
            "subtotal": "1000.00",
            "tax": "180.00",
            "total": "1180.00",
        }

    async def extract(
        self,
        request: InvoiceExtractionRequest,
        content: bytes,
        content_type: str | None,
    ) -> InvoiceExtractionCandidate:
        return InvoiceExtractionCandidate.from_mapping(
            document_id=request.document_id,
            fields=self.fixed_result,
            provider_metadata={"provider": self.provider_name},
        )
