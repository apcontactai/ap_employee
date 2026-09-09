from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Protocol
from uuid import UUID


@dataclass(frozen=True)
class InvoiceExtractionRequest:
    organization_id: UUID
    invoice_id: UUID
    document_id: UUID


@dataclass(frozen=True)
class InvoiceExtractionCandidate:
    """Future provider output before deterministic validation and persistence."""

    document_id: UUID
    fields: Mapping[str, object]


class InvoiceExtractionService(Protocol):
    """Future boundary for real extraction providers; no implementation is supplied."""

    def extract(self, request: InvoiceExtractionRequest) -> InvoiceExtractionCandidate: ...
