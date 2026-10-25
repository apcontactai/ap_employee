"""Verify complete exact bytes before exposing them to scanner or client."""
from contextlib import contextmanager
from hashlib import sha256
from tempfile import SpooledTemporaryFile

from app.storage.local import DocumentIntegrityError


@contextmanager
def verified_spool(storage, reference, *, expected_size: int, expected_sha256: str):
    if not 0 < expected_size <= 20 * 1024 * 1024 or not expected_sha256:
        raise DocumentIntegrityError("STORAGE_IDENTITY_INVALID")
    with SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b") as spool:
        size, digest = 0, sha256()
        try:
            with storage.open_document(reference) as source:
                while chunk := source.read(64 * 1024):
                    size += len(chunk)
                    if size > expected_size:
                        raise DocumentIntegrityError("STORAGE_INTEGRITY_MISMATCH")
                    digest.update(chunk)
                    spool.write(chunk)
        except FileNotFoundError:
            raise DocumentIntegrityError("STORAGE_OBJECT_MISSING") from None
        if size != expected_size or digest.hexdigest() != expected_sha256:
            raise DocumentIntegrityError("STORAGE_INTEGRITY_MISMATCH")
        spool.seek(0)
        yield spool
