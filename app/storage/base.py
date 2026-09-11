from __future__ import annotations

from dataclasses import dataclass
from typing import BinaryIO, Protocol
from uuid import UUID


@dataclass(frozen=True)
class StoredDocument:
    storage_reference: str
    size_bytes: int


class DocumentStorage(Protocol):
    """Storage boundary; callers only persist opaque storage references."""

    def store(
        self,
        *,
        organization_id: UUID,
        invoice_id: UUID,
        document_id: UUID,
        original_filename: str,
        source: BinaryIO,
    ) -> StoredDocument: ...

    def delete(self, storage_reference: str) -> None:
        """Remove only a document written by a failed attachment operation."""

    def open_document(self, storage_reference: str) -> BinaryIO:
        """Retrieve the document content only through the storage abstraction."""

