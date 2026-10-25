from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from app.storage.base import StoredDocument


class DocumentTooLargeError(ValueError):
    pass


class DocumentIntegrityError(ValueError):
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
        document_id: UUID,
        source: BinaryIO,
    ) -> StoredDocument:
        # The reference is generated only from server-owned identifiers. User
        # filenames and paths never influence the storage location.
        reference = f"{organization_id}/{document_id}"
        target = self._path_for_reference(reference)
        target.parent.mkdir(parents=True, exist_ok=True)

        bytes_written = 0
        digest = sha256()
        created = False
        try:
            with target.open("xb") as destination:
                created = True
                while chunk := source.read(64 * 1024):
                    bytes_written += len(chunk)
                    if bytes_written > self.max_size_bytes:
                        raise DocumentTooLargeError("Document exceeds the configured maximum size")
                    digest.update(chunk)
                    destination.write(chunk)
        except Exception:
            if created:
                target.unlink(missing_ok=True)
            raise

        return StoredDocument(
            storage_reference=reference,
            size_bytes=bytes_written,
            content_sha256=digest.hexdigest(),
        )

    def delete(self, storage_reference: str) -> None:
        self._path_for_reference(storage_reference).unlink(missing_ok=True)

    def open_document(self, storage_reference: str) -> BinaryIO:
        path = self._path_for_reference(storage_reference)
        if not path.exists():
            raise FileNotFoundError(f"Document not found at {storage_reference}")
        return path.open("rb")

    def read_verified(
        self,
        storage_reference: str,
        *,
        expected_size_bytes: int,
        expected_sha256: str | None,
    ) -> bytes:
        try:
            with self.open_document(storage_reference) as document_file:
                content = document_file.read()
        except FileNotFoundError as error:
            raise DocumentIntegrityError("Stored document is unavailable.") from error

        if len(content) != expected_size_bytes:
            raise DocumentIntegrityError("Stored document size does not match evidence metadata.")
        if expected_sha256 is not None and sha256(content).hexdigest() != expected_sha256:
            raise DocumentIntegrityError("Stored document hash does not match evidence metadata.")
        return content

    def inspect(self, storage_reference: str) -> StoredDocument:
        digest = sha256()
        size = 0
        with self.open_document(storage_reference) as source:
            while chunk := source.read(64 * 1024):
                size += len(chunk)
                if size > self.max_size_bytes:
                    raise DocumentTooLargeError("Stored object exceeds the configured limit")
                digest.update(chunk)
        return StoredDocument(storage_reference, size, digest.hexdigest())

    def _path_for_reference(self, storage_reference: str) -> Path:
        target = (self.root / storage_reference).resolve()
        try:
            target.relative_to(self.root)
        except ValueError as error:
            raise ValueError("Invalid document storage reference") from error
        return target
