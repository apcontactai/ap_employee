from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Mapping, Protocol
from uuid import UUID

from google import genai
from google.genai import types


@dataclass(frozen=True)
class InvoiceExtractionRequest:
    organization_id: UUID
    invoice_id: UUID
    document_id: UUID


@dataclass(frozen=True)
class InvoiceExtractionCandidate:
    """Provider output before deterministic validation and persistence."""

    document_id: UUID
    fields: Mapping[str, object]
    provider_metadata: Mapping[str, object] | None = None


class InvoiceExtractionService(Protocol):
    """Boundary for real and fake extraction providers."""

    async def extract(
        self,
        request: InvoiceExtractionRequest,
        content: bytes,
        content_type: str | None,
    ) -> InvoiceExtractionCandidate: ...


class GeminiExtractionService:
    """Gemini-backed invoice extraction provider.

    Gemini is responsible only for extracting information from the document.
    Business validation and workflow decisions happen elsewhere.
    """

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
                "vendor_name": {
                    "type": "STRING",
                    "nullable": True,
                },
                "invoice_number": {
                    "type": "STRING",
                    "nullable": True,
                },
                "invoice_date": {
                    "type": "STRING",
                    "nullable": True,
                },
                "currency": {
                    "type": "STRING",
                    "nullable": True,
                },
                "subtotal": {
                    "type": "STRING",
                    "nullable": True,
                },
                "tax": {
                    "type": "STRING",
                    "nullable": True,
                },
                "total": {
                    "type": "STRING",
                    "nullable": True,
                },
            },
        }

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=response_schema,
        )

        # The current SDK call is synchronous. Run it outside the FastAPI
        # event loop so document extraction does not block other requests.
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

        return InvoiceExtractionCandidate(
            document_id=request.document_id,
            fields=fields,
            provider_metadata={
                "provider": "gemini",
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
        """Return a validated mapping containing only expected extraction fields."""

        expected_fields = {
            "vendor_name",
            "invoice_number",
            "invoice_date",
            "currency",
            "subtotal",
            "tax",
            "total",
        }

        parsed = getattr(response, "parsed", None)

        if isinstance(parsed, Mapping):
            raw_fields = parsed
        else:
            text = getattr(response, "text", None)

            if not isinstance(text, str) or not text.strip():
                raise ValueError("Gemini returned no structured extraction result.")

            try:
                decoded = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    "Gemini returned invalid JSON for invoice extraction."
                ) from exc

            if not isinstance(decoded, Mapping):
                raise ValueError(
                    "Gemini extraction result must be a JSON object."
                )

            raw_fields = decoded

        return {
            field: raw_fields.get(field)
            for field in expected_fields
        }


class FakeExtractionService:
    """Test provider that returns predictable results without calling an API."""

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
        return InvoiceExtractionCandidate(
            document_id=request.document_id,
            fields=self.fixed_result,
            provider_metadata={"provider": "fake"},
        )