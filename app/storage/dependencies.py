from app.core.config import get_settings
from app.storage.local import LocalFilesystemDocumentStorage


def get_document_storage() -> LocalFilesystemDocumentStorage:
    settings = get_settings()
    return LocalFilesystemDocumentStorage(
        root=settings.document_storage_root,
        max_size_bytes=settings.max_document_size_bytes,
    )

