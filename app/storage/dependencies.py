from functools import lru_cache
from app.core.config import get_settings
from app.storage.local import LocalFilesystemDocumentStorage
from app.storage.base import DocumentStorage
from app.storage.configuration import create_object_storage, load_storage_settings


@lru_cache(maxsize=1)
def get_document_storage() -> DocumentStorage:
    settings = get_settings()
    storage = load_storage_settings(settings.app_environment)
    if storage.backend == "s3":
        return create_object_storage(storage, settings.max_document_size_bytes)
    return LocalFilesystemDocumentStorage(
        root=settings.document_storage_root,
        max_size_bytes=settings.max_document_size_bytes,
    )

