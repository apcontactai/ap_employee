"""Private S3-compatible storage. Domain code sees only opaque UUID references."""
from base64 import b64encode
from hashlib import sha256
from tempfile import SpooledTemporaryFile
from uuid import UUID

from app.storage.base import StoredDocument
from app.storage.local import DocumentIntegrityError, DocumentTooLargeError


class StorageUnavailableError(RuntimeError):
    pass


class S3DocumentStorage:
    def __init__(self, *, client, bucket: str, max_size_bytes: int):
        self.client, self.bucket, self.max_size_bytes = client, bucket, max_size_bytes
        if not 0 < max_size_bytes <= 20 * 1024 * 1024:
            raise ValueError("STORAGE_CONFIGURATION_INVALID")

    @staticmethod
    def _key(reference):
        try:
            tenant, identity = reference.split("/")
            if reference != f"{UUID(tenant)}/{UUID(identity)}":
                raise ValueError
            return reference
        except (ValueError, AttributeError):
            raise ValueError("STORAGE_REFERENCE_INVALID") from None

    def _call(self, operation, **kwargs):
        try:
            return getattr(self.client, operation)(Bucket=self.bucket, **kwargs)
        except Exception as error:
            # Provider exception strings may include credentials/URLs. Never
            # expose them through this boundary, including exception chaining.
            response = getattr(error, "response", {})
            code = response.get("Error", {}).get("Code") if isinstance(response, dict) else None
            if operation == "get_bucket_policy_status" and code == "NoSuchBucketPolicy":
                return {"PolicyStatus": {"IsPublic": False}}
            if code in ("NoSuchKey", "NotFound", "404"):
                raise FileNotFoundError("STORAGE_OBJECT_MISSING") from None
            if code in ("PreconditionFailed", "412", "ConditionalRequestConflict"):
                raise FileExistsError("STORAGE_OBJECT_EXISTS") from None
            raise StorageUnavailableError("STORAGE_UNAVAILABLE") from None

    def store(self, *, organization_id: UUID, document_id: UUID, source):
        if not isinstance(organization_id, UUID) or not isinstance(document_id, UUID):
            raise ValueError("STORAGE_REFERENCE_INVALID")
        key = f"{organization_id}/{document_id}"
        digest, size = sha256(), 0
        with SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b") as spool:
            while chunk := source.read(64 * 1024):
                size += len(chunk)
                if size > self.max_size_bytes:
                    raise DocumentTooLargeError("STORAGE_SIZE_LIMIT")
                digest.update(chunk)
                spool.write(chunk)
            if not size:
                raise DocumentIntegrityError("STORAGE_EMPTY_CONTENT")
            spool.seek(0)
            self._call("put_object", Key=key, Body=spool, ContentLength=size,
                       ContentType="application/octet-stream", IfNoneMatch="*",
                       ServerSideEncryption="AES256", ChecksumSHA256=b64encode(digest.digest()).decode("ascii"),
                       Metadata={"sha256": digest.hexdigest()})
        # Never compensate an uncertain PUT by deleting: Slice 1's persisted
        # staging lease/watch owns cleanup and proves retained-reference absence.
        return StoredDocument(key, size, digest.hexdigest())

    def verify_private_bucket(self):
        """Fail closed on public ACL/policy or an unverifiable deployment.

        Deployment credentials need read access to these two security controls.
        This never changes bucket configuration or makes an object public.
        """
        acl = self._call("get_bucket_acl")
        if not isinstance(acl.get("Grants"), list):
            raise StorageUnavailableError("STORAGE_BUCKET_PRIVACY_UNVERIFIED")
        public_groups = {
            "http://acs.amazonaws.com/groups/global/AllUsers",
            "http://acs.amazonaws.com/groups/global/AuthenticatedUsers",
        }
        if any(grant.get("Grantee", {}).get("URI") in public_groups for grant in acl.get("Grants", [])):
            raise StorageUnavailableError("STORAGE_BUCKET_PUBLIC")
        policy = self._call("get_bucket_policy_status")
        if policy.get("PolicyStatus", {}).get("IsPublic") is not False:
            raise StorageUnavailableError("STORAGE_BUCKET_PRIVACY_UNVERIFIED")

    def head(self, reference):
        result = self._call("head_object", Key=self._key(reference), ChecksumMode="ENABLED")
        if type(result.get("ContentLength")) is not int or not 0 < result["ContentLength"] <= self.max_size_bytes:
            raise DocumentIntegrityError("STORAGE_SIZE_INVALID")
        if result.get("ServerSideEncryption") not in ("AES256", "aws:kms", "aws:kms:dsse"):
            raise DocumentIntegrityError("STORAGE_ENCRYPTION_UNVERIFIED")
        return result

    def open_document(self, reference):
        result = self._call("get_object", Key=self._key(reference), ChecksumMode="ENABLED")
        body = result.get("Body")
        size = result.get("ContentLength")
        if body is None or type(size) is not int or not 0 < size <= self.max_size_bytes:
            if body is not None:
                body.close()
            raise DocumentIntegrityError("STORAGE_SIZE_INVALID")
        if result.get("ServerSideEncryption") not in ("AES256", "aws:kms", "aws:kms:dsse"):
            body.close()
            raise DocumentIntegrityError("STORAGE_ENCRYPTION_UNVERIFIED")
        return _BoundedBody(body, size, self.max_size_bytes)

    def inspect(self, reference):
        digest, size = sha256(), 0
        with self.open_document(reference) as source:
            while chunk := source.read(64 * 1024):
                size += len(chunk)
                digest.update(chunk)
        return StoredDocument(reference, size, digest.hexdigest())

    def read_verified(self, reference, *, expected_size_bytes, expected_sha256):
        with self.open_document(reference) as source:
            data = source.read()
        if len(data) != expected_size_bytes or (expected_sha256 is not None and sha256(data).hexdigest() != expected_sha256):
            raise DocumentIntegrityError("STORAGE_INTEGRITY_MISMATCH")
        return data

    def delete(self, reference):
        # Internal staging cleanup only; caller must prove no retained reference.
        # No retrieval/API endpoint exposes this capability.
        self._call("delete_object", Key=self._key(reference))

    def close(self):
        try:self.client.close()
        except Exception:raise StorageUnavailableError("STORAGE_CLOSE_FAILED") from None


class _BoundedBody:
    def __init__(self, body, expected, limit):
        self.body, self.expected, self.limit, self.count = body, expected, limit, 0

    def read(self, size=-1):
        try:
            data = self.body.read(min(self.limit - self.count + 1, size) if size >= 0 else self.limit - self.count + 1)
        except Exception:
            raise StorageUnavailableError("STORAGE_READ_FAILED") from None
        self.count += len(data)
        if self.count > self.expected or self.count > self.limit or (not data and self.count != self.expected):
            raise DocumentIntegrityError("STORAGE_LENGTH_MISMATCH")
        return data

    def close(self):
        try:
            self.body.close()
        except Exception:
            raise StorageUnavailableError("STORAGE_CLOSE_FAILED") from None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
