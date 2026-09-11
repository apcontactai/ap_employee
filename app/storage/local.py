from __future__ import annotations

from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from app.storage.base import StoredDocument


class DocumentTooLargeError(ValueError):
    pass


class LocalFilesystemDocumentStorage:
    """Development-only storage that never returns a filesystem path to callers."""

    def __init__(self, root: Path, max_size_bytes: int) -> None:
        self.root = root.resolve()
        self.max_size_bytes = max_size_bytes

    def store(
        self,
        *,
        organization_id: UUID,
        invoice_id: UUID,
        document_id: UUID,
        original_filename: str,
        source: BinaryIO,
    ) -> StoredDocument:
        extension = self._safe_extension(original_filename)
        reference = f"{organization_id}/{invoice_id}/{document_id}{extension}"
        target = self._path_for_reference(reference)
        target.parent.mkdir(parents=True, exist_ok=True)

        bytes_written = 0
        try:
            with target.open("xb") as destination:
                while chunk := source.read(64 * 1024):
                    bytes_written += len(chunk)
                    if bytes_written > self.max_size_bytes:
                        raise DocumentTooLargeError("Document exceeds the configured maximum size")
                    destination.write(chunk)
        except Exception:
            target.unlink(missing_ok=True)
            raise

        return StoredDocument(storage_reference=reference, size_bytes=bytes_written)

    def delete(self, storage_reference: str) -> None:
        self._path_for_reference(storage_reference).unlink(missing_ok=True)

    def open_document(self, storage_reference: str) -> BinaryIO:
        path = self._path_for_reference(storage_reference)
        if not path.exists():
            raise FileNotFoundError(f"Document not found at {storage_reference}")
        return path.open("rb")

    def _path_for_reference(self, storage_reference: str) -> Path:
        target = (self.root / storage_reference).resolve()
        try:
            target.relative_to(self.root)
        except ValueError as error:
            raise ValueError("Invalid document storage reference") from error
        return target

    @staticmethod
    def _safe_extension(original_filename: str) -> str:
        extension = Path(original_filename).suffix.lower()
        if extension and extension[1:].isalnum() and len(extension) <= 11:
            return extension
        return ""

