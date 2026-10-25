from __future__ import annotations

from dataclasses import dataclass
from typing import BinaryIO, Protocol
from uuid import UUID


@dataclass(frozen=True)
class StoredDocument:
    storage_reference: str
    size_bytes: int
    content_sha256: str


class DocumentStorage(Protocol):
    """Storage boundary; callers only persist opaque storage references."""

    def store(
        self,
        *,
        organization_id: UUID,
        document_id: UUID,
        source: BinaryIO,
    ) -> StoredDocument: ...

    def delete(self, storage_reference: str) -> None:
        """Idempotent failed/staging cleanup after proof of no retained reference."""

    def open_document(self, storage_reference: str) -> BinaryIO:
        """Retrieve the document content only through the storage abstraction."""

    def inspect(self, storage_reference: str) -> StoredDocument:
        """Stream and hash actual stored bytes; no caller metadata is trusted."""

    def read_verified(
        self,
        storage_reference: str,
        *,
        expected_size_bytes: int,
        expected_sha256: str | None,
    ) -> bytes:
        """Read bytes after checking all available durable integrity metadata."""
