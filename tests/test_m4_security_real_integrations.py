"""Mandatory real S3/TLS/SSE and ClamAV integration; never silently skipped.

Run with scripts/run_document_security_integrations.py or supply the explicit
isolated test service configuration described in M4_SECURITY_OPERATIONS.md.
Protocol/object fakes live in a different suite and do not satisfy these tests.
"""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from urllib.error import HTTPError
from uuid import uuid4
import ssl

import pytest
from sqlalchemy.orm import Session

from app.scanning.base import ScanOutcome
from app.scanning.clamav import ClamAVScanner
from app.storage.configuration import StorageSettings,create_object_storage
from app.storage.local import DocumentIntegrityError
from tests.intake_documents import PDF,PNG,JPEG
from tests.test_m4_document_security_postgresql import (
    pg,work,configured_worker,snapshot,submit,http_client,
)


@pytest.fixture
def real_storage():
    names=('ENDPOINT','BUCKET','ACCESS_KEY_ID','SECRET_ACCESS_KEY','CA_BUNDLE')
    values={name:os.environ.get('TEST_DOCUMENT_STORE_'+name) for name in names}
    assert all(values.values()),'Explicit isolated TEST_DOCUMENT_STORE_* configuration is required'
    endpoint=urlsplit(values['ENDPOINT'])
    assert endpoint.scheme=='https' and endpoint.hostname in ('localhost','127.0.0.1','::1')
    assert endpoint.username is None and endpoint.password is None and not endpoint.query
    assert Path(values['CA_BUNDLE']).is_file()
    settings=StorageSettings(_env_file=None,backend='s3',bucket=values['BUCKET'],endpoint=values['ENDPOINT'],
        access_key_id=values['ACCESS_KEY_ID'],secret_access_key=values['SECRET_ACCESS_KEY'],ca_bundle=values['CA_BUNDLE'])
    settings.validate_environment('testing')
    storage=create_object_storage(settings,20*1024*1024)
    try:yield storage
    finally:storage.close()


@pytest.fixture
def real_scanner():
    value=os.environ.get('TEST_DOCUMENT_SCANNER_PORT')
    assert value,'Explicit isolated TEST_DOCUMENT_SCANNER_PORT is required'
    return ClamAVScanner(port=int(value))


def test_real_private_tls_sse_exclusive_object_roundtrip(real_storage):
    storage=real_storage
    stored=storage.store(organization_id=uuid4(),document_id=uuid4(),source=BytesIO(PDF))
    try:
        assert stored.content_sha256==sha256(PDF).hexdigest()
        head=storage.head(stored.storage_reference)
        assert head['ContentLength']==len(PDF) and head['ServerSideEncryption']=='AES256'
        assert storage.inspect(stored.storage_reference)==stored
        with storage.open_document(stored.storage_reference) as stream:
            assert stream.read(10)==PDF[:10]  # Interrupted read does not alter evidence.
        assert storage.inspect(stored.storage_reference)==stored
        assert storage.read_verified(stored.storage_reference,expected_size_bytes=len(PDF),expected_sha256=stored.content_sha256)==PDF
        with pytest.raises(FileExistsError):
            tenant,identity=stored.storage_reference.split('/')
            from uuid import UUID
            storage.store(organization_id=UUID(tenant),document_id=UUID(identity),source=BytesIO(b'overwrite'))
        assert storage.inspect(stored.storage_reference)==stored
        # No credential/presigned URL: anonymous access must fail over verified TLS.
        url=os.environ['TEST_DOCUMENT_STORE_ENDPOINT']+'/'+storage.bucket+'/'+stored.storage_reference
        with pytest.raises(HTTPError) as caught:
            urlopen(url,context=ssl.create_default_context(cafile=os.environ['TEST_DOCUMENT_STORE_CA_BUNDLE']),timeout=5)
        assert caught.value.code in (401,403)
    finally:storage.delete(stored.storage_reference)
    with pytest.raises(FileNotFoundError):storage.head(stored.storage_reference)


@pytest.mark.parametrize('content',[PDF,PNG,JPEG],ids=['pdf','png','jpeg'])
def test_real_scanner_clean_with_complete_fresh_provenance(real_scanner,content):
    from datetime import datetime,timezone,timedelta
    result=real_scanner.scan(BytesIO(content))
    assert (result.outcome,result.code)==(ScanOutcome.CLEAN,'POLICY_ACCEPTED')
    assert result.engine_version and result.definition_version
    assert datetime.now(timezone.utc)-timedelta(days=7)<=result.definition_time<=datetime.now(timezone.utc)+timedelta(days=1)


def test_real_uncertain_put_keeps_reconcilable_object(real_storage,monkeypatch):
    from app.storage.s3 import StorageUnavailableError
    storage=real_storage;tenant,identity=uuid4(),uuid4();key=f'{tenant}/{identity}'
    original=storage.client.put_object
    def lost_response(**kwargs):
        original(**kwargs)
        raise ConnectionError('synthetic lost PUT acknowledgement')
    monkeypatch.setattr(storage.client,'put_object',lost_response)
    try:
        with pytest.raises(StorageUnavailableError):storage.store(organization_id=tenant,document_id=identity,source=BytesIO(PDF))
        assert storage.inspect(key).content_sha256==sha256(PDF).hexdigest()
        assert storage.read_verified(key,expected_size_bytes=len(PDF),expected_sha256=sha256(PDF).hexdigest())==PDF
    finally:storage.delete(key)


def test_real_provider_object_tampering_is_detected_from_bytes(real_storage):
    storage=real_storage
    stored=storage.store(organization_id=uuid4(),document_id=uuid4(),source=BytesIO(PDF))
    try:
        # Test operator simulates corruption with lying checksum metadata.
        storage.client.put_object(Bucket=storage.bucket,Key=stored.storage_reference,Body=b'corrupt',
            ServerSideEncryption='AES256',Metadata={'sha256':stored.content_sha256})
        with pytest.raises(DocumentIntegrityError):
            storage.read_verified(stored.storage_reference,expected_size_bytes=stored.size_bytes,expected_sha256=stored.content_sha256)
    finally:storage.delete(stored.storage_reference)


def test_real_scanner_standard_harmless_antivirus_test_is_prohibited(real_scanner):
    # Standard non-malware antivirus test pattern, constructed only in memory.
    content=b'X5O!P%@AP[4'+b'\\PZX54(P^)7CC)7}'+b'$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*'
    result=real_scanner.scan(BytesIO(content))
    assert (result.outcome,result.code)==(ScanOutcome.PROHIBITED,'PROHIBITED_CONTENT')
    assert result.engine_version and result.definition_version


def test_real_storage_scanner_database_release_and_authorized_http(pg,work,monkeypatch,real_storage,real_scanner):
    work.storage=real_storage
    submitted=submit(pg,work)
    assert submitted['status']=='QUARANTINED'
    instance=configured_worker(pg,work,monkeypatch)
    instance.scanner=real_scanner
    try:
        assert instance.run_once()=='RECORDED'
        assert instance.run_once()=='NO_WORK'
        state=snapshot(pg,work.a)
        assert state['document_security_state'][0]['status']=='RELEASED'
        assert len(state['document_security_assessments'])==len(state['background_job_runs'])==1
        doc=submitted['attachments'][0]['document_id']
        with http_client(pg,work) as client:
            response=client.get(f'/api/v1/organizations/{work.a.organization_id}/documents/{doc}/content',
                headers={'X-Organization-ID':str(work.a.organization_id),'X-User-ID':str(work.a.user_id)})
            assert response.status_code==200 and response.content==PDF
    finally:
        # The server/bucket/data are disposable and removed by the runner, while
        # fixture database teardown still proves protected downgrade behavior.
        instance.close()
