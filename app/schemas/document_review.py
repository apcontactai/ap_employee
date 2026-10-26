"""Versioned, bounded human commands. Machine observations are references, never edits."""
import hashlib
import json
import math
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.review_facts import HEADER_COLUMNS, LINE_COLUMNS


def canonical(value: object) -> str:
    # Match PostgreSQL jsonb scalar formatting, including tiny source-coordinate
    # floats and negative zero. Authoritative money is always a string here.
    if isinstance(value, dict):
        return "{" + ",".join(json.dumps(key, ensure_ascii=False) + ":" + canonical(value[key]) for key in sorted(value)) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical(item) for item in value) + "]"
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("REVIEW_NONFINITE_JSON")
        return format(Decimal(str(abs(value) if value == 0 else value)), "f")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value: object) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class HumanCitation(Strict):
    document_id: UUID
    page: int = Field(ge=1, le=20)
    box: tuple[float, float, float, float]
    text: str = Field(min_length=1, max_length=400)

    @model_validator(mode="after")
    def bounds(self):
        x, y, right, bottom = self.box
        if not (0 <= x < right <= 1 and 0 <= y < bottom <= 1) or not self.text.strip():
            raise ValueError("REVIEW_CITATION_BOUNDS")
        return self


class ReviewedValue(Strict):
    value: str | None = Field(default=None, max_length=2000)
    state: Literal["RESOLVED", "MISSING", "UNREADABLE", "AMBIGUOUS", "CONFLICTING", "NEEDS_REVIEW"] = "MISSING"
    basis: Literal["MACHINE_CANDIDATE", "HUMAN_SOURCE_READING", "HUMAN_ASSERTION", "EXISTING_AUTHORITY"] = "HUMAN_ASSERTION"
    source_field_id: UUID | None = None
    evidence_ids: list[UUID] = Field(default_factory=list, max_length=4)
    citation: HumanCitation | None = None

    @model_validator(mode="after")
    def shape(self):
        if (self.state == "RESOLVED") != (self.value is not None):
            raise ValueError("REVIEW_VALUE_STATE")
        if self.value is not None and not self.value.strip():
            raise ValueError("REVIEW_VALUE_EMPTY")
        if self.basis == "MACHINE_CANDIDATE" and self.source_field_id is None:
            raise ValueError("REVIEW_CANDIDATE_REQUIRED")
        if self.evidence_ids and self.source_field_id is None:
            raise ValueError("REVIEW_EVIDENCE_PARENT")
        if (self.basis == "HUMAN_SOURCE_READING") != (self.citation is not None):
            raise ValueError("REVIEW_CITATION_BASIS")
        if self.basis == "HUMAN_ASSERTION" and self.evidence_ids:
            raise ValueError("REVIEW_ASSERTION_EVIDENCE")
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("REVIEW_EVIDENCE_DUPLICATE")
        return self


class ReviewLine(Strict):
    id: UUID
    origin: Literal["MACHINE", "HUMAN", "BASELINE"]
    source_line_position: int | None = Field(default=None, ge=1, le=200)
    baseline_line_id: UUID | None = None
    disposition: Literal["INCLUDED", "EXCLUDED_BY_HUMAN", "UNRESOLVED"]
    fields: dict[str, ReviewedValue]

    @model_validator(mode="after")
    def contract(self):
        if set(self.fields) != set(LINE_COLUMNS):
            raise ValueError("REVIEW_LINE_FIELDS")
        if (self.origin == "MACHINE") != (self.source_line_position is not None):
            raise ValueError("REVIEW_LINE_ORIGIN")
        return self


class ReviewSnapshot(Strict):
    schema_version: Literal[1] = 1
    classification: Literal["INVOICE", "SUPPORTING_DOCUMENT", "OTHER", "UNKNOWN"]
    source_complete: bool = False
    multiple_invoices: bool = False
    context_basis: Literal["AUTHORIZED_CONTEXT"] = "AUTHORIZED_CONTEXT"
    vendor_id: UUID | None = None
    legal_entity_id: UUID | None = None
    target_invoice_id: UUID | None = None
    headers: dict[str, ReviewedValue]
    lines: list[ReviewLine] = Field(default_factory=list, max_length=400)

    @model_validator(mode="after")
    def contract(self):
        if set(self.headers) != set(HEADER_COLUMNS):
            raise ValueError("REVIEW_HEADER_FIELDS")
        if len({line.id for line in self.lines}) != len(self.lines):
            raise ValueError("REVIEW_LINE_IDENTITY")
        positions = [line.source_line_position for line in self.lines if line.source_line_position is not None]
        if len(set(positions)) != len(positions):
            raise ValueError("REVIEW_MACHINE_LINE_DUPLICATE")
        if sum(line.disposition == "INCLUDED" for line in self.lines) > 200:
            raise ValueError("REVIEW_TOO_LARGE")
        if len(canonical(self.model_dump(mode="json")).encode()) > 1024 * 1024:
            raise ValueError("REVIEW_TOO_LARGE")
        return self


class InitializeReview(Strict):
    source_attempt_id: UUID
    target_invoice_id: UUID | None = None


class SaveReview(Strict):
    source_attempt_id: UUID
    snapshot: ReviewSnapshot


class ReopenReview(Strict):
    expected_invoice_row_version: int = Field(ge=1)


class PromoteReview(Strict):
    review_revision_id: UUID
    expected_invoice_row_version: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def normalized_reason(self):
        self.reason = self.reason.strip()
        if not self.reason:
            raise ValueError("REVIEW_REASON_REQUIRED")
        return self
